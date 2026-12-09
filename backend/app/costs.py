"""Gesamtkosten: Strom (aus den Energiezählern) und Wasser (aus den Wasserwechseln) pro Zeitraum."""
from __future__ import annotations

import asyncio
import time
from calendar import monthrange
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from . import power, prices
from .config import get_config
from .db import WaterChange, session

CACHE_S = 120
HISTORY_DAYS = 400  # reicht für 12 volle Kalendermonate
_cache: dict[str, tuple[float, tuple]] = {}


def _tz() -> ZoneInfo:
    return ZoneInfo(get_config().app.timezone)


def today() -> date:
    return datetime.now(_tz()).date()


def _cached(key: str, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_S:
        return hit[1]
    val = fn()
    _cache[key] = (time.time(), val)
    return val


def water_price_per_m3() -> float | None:
    """Aktueller Preis je m³ (Frischwasser + Abwasser); None, wenn nirgends ein Wasserpreis vorliegt."""
    pb = prices.get_prices()
    w = pb.current("water")
    return None if w is None else w + (pb.current("sewage") or 0.0)


def water_price_lookup():
    """Funktion ms -> Preis je m³ zum Zeitpunkt eines Wasserwechsels (bei dynamischen Preisen aus dem Verlauf)."""
    pb = prices.get_prices()
    if not (pb.dynamic("water") or pb.dynamic("sewage")):
        const = water_price_per_m3()
        return lambda ms: const
    now = int(time.time() * 1000)
    first = now - 5 * 365 * 86_400_000
    sw = _cached("steps:water", lambda: pb.steps("water", first, now)) if pb.dynamic("water") else []
    ss = _cached("steps:sewage", lambda: pb.steps("sewage", first, now)) if pb.dynamic("sewage") else []

    def lookup(ms: int) -> float | None:
        w = prices.price_at(sw, ms, pb.fixed("water")) if pb.dynamic("water") else pb.fixed("water")
        if w is None:
            return None
        sew = prices.price_at(ss, ms, pb.fixed("sewage")) if pb.dynamic("sewage") else pb.fixed("sewage")
        return w + (sew or 0.0)

    return lookup


def electricity_data() -> dict:
    """Verbrauch und Kosten je Tag und Gerät für die letzten HISTORY_DAYS Tage (kurz zwischengespeichert).

    Feste Preise: kWh je Tag mal Preis. Dynamische Preise (aus ioBroker): kWh je Stunde mal Preis der Stunde."""
    return _cached("elec", _electricity_data)


def _electricity_data() -> dict:
    cfg = get_config()
    names = power.consumers()
    prov = power.get_provider()
    tz = _tz()
    first, last = today() - timedelta(days=HISTORY_DAYS), today()
    kwh: dict[str, dict[str, float]] = {}
    cost: dict[str, dict[str, float]] = {}
    fixed = cfg.electricity_price_eur_kwh
    dynamic = prices.is_dynamic("electricity")

    with ThreadPoolExecutor(max_workers=max(1, len(names))) as pool:
        if dynamic:
            res = dict(pool.map(lambda k: (k, prov.hourly_kwh(k, first, last)), names))
            steps = prices.get_prices().steps("electricity", int(datetime.combine(first, datetime.min.time(), tz).timestamp() * 1000), int(time.time() * 1000))
            times = [x[0] for x in steps]
            for key, hours in res.items():
                for ms, v in hours.items():
                    d = datetime.fromtimestamp(ms / 1000, tz).date().isoformat()
                    price = prices.price_at(steps, ms, fixed, times) or 0.0
                    kwh.setdefault(d, {})[key] = kwh.get(d, {}).get(key, 0.0) + v
                    cost.setdefault(d, {})[key] = cost.get(d, {}).get(key, 0.0) + v * price
        else:
            res = dict(pool.map(lambda k: (k, prov.daily_kwh(k, first, last)), names))
            for key, days in res.items():
                for d, v in days.items():
                    kwh.setdefault(d, {})[key] = v
                    cost.setdefault(d, {})[key] = v * fixed
    return {"kwh": kwh, "cost": cost, "names": names, "dynamic": dynamic}


def water_daily() -> tuple[dict[str, tuple[float, int, float]], int]:
    """{Datum: (Liter, Anzahl Wechsel, Kosten)} und die Zahl der Wechsel ohne Mengenangabe (nicht berechenbar)."""
    cfg = get_config()
    vol, tz = cfg.tank.volume_l, _tz()
    lookup = water_price_lookup()
    with session() as s:
        rows = list(s.scalars(select(WaterChange)))
    out: dict[str, tuple[float, int, float]] = {}
    unknown = 0
    for c in rows:
        liters = c.liters if c.liters else (vol * c.percent / 100 if vol and c.percent else None)
        if liters is None:
            unknown += 1
            continue
        t = c.time.replace(tzinfo=timezone.utc)
        per_m3 = lookup(int(t.timestamp() * 1000))
        d = t.astimezone(tz).date().isoformat()
        prev_l, n, k = out.get(d, (0.0, 0, 0.0))
        out[d] = (prev_l + liters, n + 1, k + (liters / 1000 * per_m3 if per_m3 is not None else 0.0))
    return out, unknown


def summarize(first: date, last: date) -> dict:
    ed = electricity_data()
    wdaily, _ = water_daily()
    names = ed["names"]
    from_d, to_d = first.isoformat(), last.isoformat()  # ISO-Daten lassen sich als Text vergleichen
    kwh = dict.fromkeys(names, 0.0)
    ecost = dict.fromkeys(names, 0.0)
    for d, per in ed["kwh"].items():
        if from_d <= d <= to_d:
            for k, v in per.items():
                kwh[k] += v
                ecost[k] += ed["cost"][d].get(k, 0.0)
    liters = sum(v[0] for d, v in wdaily.items() if from_d <= d <= to_d)
    changes = sum(v[1] for d, v in wdaily.items() if from_d <= d <= to_d)
    has_price = water_price_per_m3() is not None
    water_cost = sum(v[2] for d, v in wdaily.items() if from_d <= d <= to_d) if has_price else None
    elec_cost = sum(ecost.values())
    return {
        "from": from_d, "to": to_d, "days": (last - first).days + 1,
        "electricity": {"kwh": sum(kwh.values()), "cost": elec_cost,
                        "devices": [{"key": k, "name": names[k], "kwh": v, "cost": ecost[k]} for k, v in kwh.items()]},
        "water": {"liters": liters, "cost": water_cost, "changes": changes},
        "total": elec_cost + (water_cost or 0.0),
    }


def _months_back(d: date, n: int) -> date:
    y, m = d.year, d.month - n
    while m <= 0:
        y, m = y - 1, m + 12
    return date(y, m, 1)


def _overview() -> dict:
    t = today()
    periods = {
        "today": (t, t), "week": (t - timedelta(days=6), t), "month": (t.replace(day=1), t),
        "last30": (t - timedelta(days=29), t), "year": (date(t.year, 1, 1), t),
    }
    months = []
    for i in range(11, -1, -1):
        first = _months_back(t, i)
        last = min(date(first.year, first.month, monthrange(first.year, first.month)[1]), t)
        s = summarize(first, last)
        months.append({"month": first.strftime("%Y-%m"), "electricity_cost": s["electricity"]["cost"], "kwh": s["electricity"]["kwh"],
                       "water_cost": s["water"]["cost"], "liters": s["water"]["liters"], "total": s["total"]})
    cfg = get_config()
    _, unknown = water_daily()
    return {
        "prices": {"electricity_kwh": prices.get_prices().current("electricity"), "water_m3": prices.get_prices().current("water"),
                   "sewage_m3": prices.get_prices().current("sewage"), "water_total_m3": water_price_per_m3(),
                   "electricity_dynamic": prices.is_dynamic("electricity"),
                   "water_dynamic": prices.is_dynamic("water") or prices.is_dynamic("sewage")},
        "periods": {k: summarize(a, b) for k, (a, b) in periods.items()},
        "months": months,
        "unknown_changes": unknown,
        "has_power": bool(power.consumers()),
        "demo": cfg.app.demo,
    }


async def overview() -> dict:
    return await asyncio.to_thread(_overview)


async def range_summary(first: date, last: date) -> dict:
    return await asyncio.to_thread(summarize, first, last)
