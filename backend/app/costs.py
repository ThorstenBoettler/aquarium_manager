"""Gesamtkosten: Strom (aus den Energiezählern) und Wasser (aus den Wasserwechseln) pro Zeitraum."""
from __future__ import annotations

import asyncio
import time
from calendar import monthrange
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from . import power
from .config import get_config
from .db import WaterChange, session

CACHE_S = 120
HISTORY_DAYS = 400  # reicht für 12 volle Kalendermonate
_cache: dict[str, tuple[float, tuple]] = {}


def _tz() -> ZoneInfo:
    return ZoneInfo(get_config().app.timezone)


def today() -> date:
    return datetime.now(_tz()).date()


def water_price_per_m3() -> float | None:
    """Frischwasser + Abwasser je m³; None, wenn kein Wasserpreis hinterlegt ist."""
    w = get_config().water
    return None if w.price_eur_m3 is None else w.price_eur_m3 + (w.sewage_eur_m3 or 0.0)


def electricity_daily() -> tuple[dict[str, dict[str, float]], dict[str, str]]:
    """{Datum: {Gerät: kWh}} und {Gerät: Name} für die letzten HISTORY_DAYS Tage (kurz zwischengespeichert)."""
    hit = _cache.get("elec")
    if hit and time.time() - hit[0] < CACHE_S:
        return hit[1]  # type: ignore[return-value]
    names = power.consumers()
    prov = power.get_provider()
    first, last = today() - timedelta(days=HISTORY_DAYS), today()
    with ThreadPoolExecutor(max_workers=max(1, len(names))) as pool:
        res = dict(pool.map(lambda k: (k, prov.daily_kwh(k, first, last)), names))
    daily: dict[str, dict[str, float]] = {}
    for key, days in res.items():
        for d, v in days.items():
            daily.setdefault(d, {})[key] = v
    _cache["elec"] = (time.time(), (daily, names))
    return daily, names


def water_daily() -> tuple[dict[str, tuple[float, int]], int]:
    """{Datum: (Liter, Anzahl Wechsel)} und die Zahl der Wechsel ohne Mengenangabe (nicht berechenbar)."""
    cfg = get_config()
    vol, tz = cfg.tank.volume_l, _tz()
    with session() as s:
        rows = list(s.scalars(select(WaterChange)))
    out: dict[str, tuple[float, int]] = {}
    unknown = 0
    for c in rows:
        liters = c.liters if c.liters else (vol * c.percent / 100 if vol and c.percent else None)
        if liters is None:
            unknown += 1
            continue
        d = c.time.replace(tzinfo=timezone.utc).astimezone(tz).date().isoformat()
        l, n = out.get(d, (0.0, 0))
        out[d] = (l + liters, n + 1)
    return out, unknown


def summarize(first: date, last: date) -> dict:
    cfg = get_config()
    daily, names = electricity_daily()
    wdaily, unknown = water_daily()
    f, l = first.isoformat(), last.isoformat()  # ISO-Daten lassen sich als Text vergleichen
    kwh = {k: 0.0 for k in names}
    for d, per in daily.items():
        if f <= d <= l:
            for k, v in per.items():
                kwh[k] += v
    price = cfg.electricity_price_eur_kwh
    liters = sum(v[0] for d, v in wdaily.items() if f <= d <= l)
    changes = sum(v[1] for d, v in wdaily.items() if f <= d <= l)
    per_m3 = water_price_per_m3()
    elec_cost = sum(kwh.values()) * price
    water_cost = liters / 1000 * per_m3 if per_m3 is not None else None
    return {
        "from": f, "to": l, "days": (last - first).days + 1,
        "electricity": {"kwh": sum(kwh.values()), "cost": elec_cost,
                        "devices": [{"key": k, "name": names[k], "kwh": v, "cost": v * price} for k, v in kwh.items()]},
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
        "prices": {"electricity_kwh": cfg.electricity_price_eur_kwh, "water_m3": cfg.water.price_eur_m3,
                   "sewage_m3": cfg.water.sewage_eur_m3, "water_total_m3": water_price_per_m3()},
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
