"""Stromverbrauch: Leistung und Energiezähler aus der InfluxDB (von ioBroker geloggt)."""
from __future__ import annotations

import asyncio
import math
import time
from calendar import monthrange
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Protocol
from zoneinfo import ZoneInfo

from .config import MeterCfg, get_config
from .temperature import window_seconds

STALE_POWER_S = 600  # Leistung älter als 10 Min. gilt als "keine Daten"
DAILY_DAYS = 30


class Provider(Protocol):
    def last_power(self, key: str) -> tuple[int, float] | None: ...
    def power_series(self, key: str, start: datetime, stop: datetime, every_s: int) -> dict[int, float]: ...
    def daily_kwh(self, key: str, first: date, last: date) -> dict[str, float]: ...
    def hourly_kwh(self, key: str, first: date, last: date) -> dict[int, float]: ...


def consumers() -> dict[str, str]:
    """Verbraucher (Schlüssel -> Name), für die Leistung oder Energie konfiguriert ist."""
    cfg = get_config()
    out = {k: d.name for k, d in cfg.devices.items() if d.power or d.energy}
    if cfg.pump and (cfg.pump.power or cfg.pump.energy):
        out["pump"] = cfg.pump.name
    return out


def meters(key: str) -> tuple[MeterCfg | None, MeterCfg | None]:
    cfg = get_config()
    src = cfg.pump if key == "pump" else cfg.devices[key]
    return src.power, src.energy  # type: ignore[union-attr]


def _esc(v: str) -> str:
    return v.replace("\\", "\\\\").replace('"', '\\"')


def _ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class InfluxProvider:
    def __init__(self) -> None:
        from .influx import get_client

        self.client = get_client()
        self.default_bucket = get_config().influx.temperature.bucket
        self.tz = get_config().app.timezone

    def _base(self, m: MeterCfg, start: str, stop: str) -> str:
        q = (
            f'from(bucket: "{_esc(m.bucket or self.default_bucket)}") |> range(start: {start}, stop: {stop}) '
            f'|> filter(fn: (r) => r._measurement == "{_esc(m.measurement)}") '
            f'|> filter(fn: (r) => r._field == "{_esc(m.field)}") '
        )
        for k, v in m.filter_tags.items():
            q += f'|> filter(fn: (r) => r["{_esc(k)}"] == "{_esc(v)}") '
        return q + "|> toFloat() |> group() "

    def last_power(self, key: str) -> tuple[int, float] | None:
        power, _ = meters(key)
        if not power:
            return None
        now = datetime.now(timezone.utc)
        flux = self._base(power, _ts(now - timedelta(minutes=30)), _ts(now + timedelta(minutes=2)))
        flux += '|> sort(columns: ["_time"]) |> last()'
        for table in self.client.query_api().query(flux):
            for rec in table.records:
                return int(rec.get_time().timestamp() * 1000), float(rec.get_value())
        return None

    def power_series(self, key: str, start: datetime, stop: datetime, every_s: int) -> dict[int, float]:
        power, _ = meters(key)
        if not power:
            return {}
        flux = self._base(power, _ts(start), _ts(stop)) + (
            f"|> aggregateWindow(every: {every_s}s, fn: mean, createEmpty: false)"
        )
        out: dict[int, float] = {}
        for table in self.client.query_api().query(flux):
            for rec in table.records:
                if rec.get_value() is not None:
                    out[int(rec.get_time().timestamp() * 1000)] = round(float(rec.get_value()), 1)
        return out

    def daily_kwh(self, key: str, first: date, last: date) -> dict[str, float]:
        _, energy = meters(key)
        if not energy:
            return {}
        tz = ZoneInfo(self.tz)
        start = datetime.combine(first - timedelta(days=1), datetime.min.time(), tz)  # 1 Tag Vorlauf für die Differenz
        stop = datetime.now(timezone.utc) + timedelta(minutes=5)
        factor = 1.0 if energy.unit.lower() == "kwh" else 0.001
        flux = (
            'import "timezone"\n'
            f'option location = timezone.location(name: "{_esc(self.tz)}")\n'
            + self._base(energy, _ts(start), _ts(stop))
            + '|> sort(columns: ["_time"]) |> difference(nonNegative: true) '
            + f"|> map(fn: (r) => ({{r with _value: r._value * {factor}}})) "
            + '|> aggregateWindow(every: 1d, fn: sum, timeSrc: "_start", createEmpty: false)'
        )
        out: dict[str, float] = {}
        for table in self.client.query_api().query(flux):
            for rec in table.records:
                if rec.get_value() is None:
                    continue
                d = rec.get_time().astimezone(tz).date()
                if first <= d <= last:
                    out[d.isoformat()] = out.get(d.isoformat(), 0.0) + float(rec.get_value())
        return out

    def hourly_kwh(self, key: str, first: date, last: date) -> dict[int, float]:
        """kWh je Stunde (Schlüssel = Stundenbeginn in ms), für die Bewertung mit dynamischen Strompreisen."""
        _, energy = meters(key)
        if not energy:
            return {}
        tz = ZoneInfo(self.tz)
        start = datetime.combine(first - timedelta(days=1), datetime.min.time(), tz)
        stop = datetime.now(timezone.utc) + timedelta(minutes=5)
        factor = 1.0 if energy.unit.lower() == "kwh" else 0.001
        flux = (
            self._base(energy, _ts(start), _ts(stop))
            + '|> sort(columns: ["_time"]) |> difference(nonNegative: true) '
            + f"|> map(fn: (r) => ({{r with _value: r._value * {factor}}})) "
            + '|> aggregateWindow(every: 1h, fn: sum, timeSrc: "_start", createEmpty: false)'
        )
        out: dict[int, float] = {}
        for table in self.client.query_api().query(flux):
            for rec in table.records:
                if rec.get_value() is None:
                    continue
                t = rec.get_time()
                if first <= t.astimezone(tz).date() <= last:
                    ms = int(t.timestamp() * 1000)
                    out[ms] = out.get(ms, 0.0) + float(rec.get_value())
        return out


class DemoProvider:
    """Glaubwürdige Verbrauchskurven für den Demo-Modus."""

    def __init__(self) -> None:
        self.tz = ZoneInfo(get_config().app.timezone)

    def _w(self, key: str, t: float) -> float:
        hour = datetime.fromtimestamp(t, self.tz).hour
        if key == "heater":
            return 200.0 if math.sin(t / 1900 + 1) > 0.3 else 0.0
        if key == "light":
            return 38.0 if (8 <= hour < 12 or 16 <= hour < 21) else 0.0
        if key == "filter":
            return 11.0 + math.sin(t / 5000)
        if key == "uvc":
            return 9.0
        if key == "pump":
            return 7.0 + math.sin(t / 7000)
        return 0.0

    def last_power(self, key: str) -> tuple[int, float] | None:
        t = time.time() - 20
        return int(t * 1000), round(self._w(key, t), 1)

    def power_series(self, key: str, start: datetime, stop: datetime, every_s: int) -> dict[int, float]:
        end = min(stop.timestamp(), time.time())
        t = math.ceil(start.timestamp() / every_s) * every_s
        out: dict[int, float] = {}
        while t <= end:
            out[int(t * 1000)] = round(self._w(key, t), 1)
            t += every_s
        return out

    def daily_kwh(self, key: str, first: date, last: date) -> dict[str, float]:
        out: dict[str, float] = {}
        d = first
        while d <= last:
            a = datetime.combine(d, datetime.min.time(), self.tz).timestamp()
            b = min(a + 86400, time.time())
            wh, t = 0.0, a
            while t < b:
                wh += self._w(key, t) * 300 / 3600
                t += 300
            out[d.isoformat()] = wh / 1000
            d += timedelta(days=1)
        return out

    def hourly_kwh(self, key: str, first: date, last: date) -> dict[int, float]:
        t = datetime.combine(first, datetime.min.time(), self.tz).timestamp()
        end = min(datetime.combine(last + timedelta(days=1), datetime.min.time(), self.tz).timestamp(), time.time())
        out: dict[int, float] = {}
        while t < end:
            wh, u = 0.0, t
            while u < min(t + 3600, end):
                wh += self._w(key, u) * 1800 / 3600
                u += 1800
            out[int(t * 1000)] = wh / 1000
            t += 3600
        return out


@lru_cache
def get_provider() -> Provider:
    return DemoProvider() if get_config().app.demo else InfluxProvider()


# ------------------------------------------------------------ Auswertung
_cache: dict[str, tuple[float, dict]] = {}


def _overview() -> dict:
    from . import costs, prices

    cfg = get_config()
    tz = ZoneInfo(cfg.app.timezone)
    prov = get_provider()
    names = consumers()
    now = datetime.now(tz)
    today = now.date()
    first = today - timedelta(days=DAILY_DAYS)  # 31 Tage, damit der Monatsanfang immer enthalten ist
    pb = prices.get_prices()
    dynamic = pb.dynamic("electricity")
    fixed = pb.current("electricity") or 0.0
    ed = costs.electricity_data() if dynamic else None  # stundengenaue Kosten bei dynamischem Preis

    def fetch(key: str):
        if ed is not None:
            kwh = {d: per[key] for d, per in ed["kwh"].items() if key in per and d >= first.isoformat()}
            cst = {d: per[key] for d, per in ed["cost"].items() if key in per and d >= first.isoformat()}
        else:
            kwh = prov.daily_kwh(key, first, today)
            cst = {d: v * fixed for d, v in kwh.items()}
        return key, prov.last_power(key), kwh, cst

    with ThreadPoolExecutor(max_workers=max(1, len(names))) as pool:
        results = list(pool.map(fetch, names))

    month_start = today.replace(day=1)
    week_start = today - timedelta(days=6)
    rows, total_w, any_power = [], 0.0, False
    daily_keys = [(today - timedelta(days=i)).isoformat() for i in range(DAILY_DAYS - 1, -1, -1)]
    daily = [{"date": d, "devices": {}, "cost": 0.0} for d in daily_keys]
    totals = {"today": 0.0, "yesterday": 0.0, "week": 0.0, "month": 0.0}
    tcosts = {"today": 0.0, "yesterday": 0.0, "week": 0.0, "month": 0.0}
    preds = {
        "today": lambda d: d == today, "yesterday": lambda d: d == today - timedelta(days=1),
        "week": lambda d: d >= week_start, "month": lambda d: d >= month_start,
    }

    for key, last, kwh, cst in results:
        w = None
        if last and time.time() - last[0] / 1000 <= STALE_POWER_S:
            w = last[1]
            total_w += w
            any_power = True

        def s(src: dict[str, float], pred) -> float:
            return sum(v for d, v in src.items() if pred(date.fromisoformat(d)))

        row = {"key": key, "name": names[key], "power_w": w, "has_energy": bool(meters(key)[1])}
        for name, pred in preds.items():
            row[name] = s(kwh, pred)
            totals[name] += row[name]
            tcosts[name] += s(cst, pred)
        row["month_cost"] = s(cst, preds["month"])
        rows.append(row)
        for entry in daily:
            if entry["date"] in kwh:
                entry["devices"][key] = round(kwh[entry["date"]], 3)
                entry["cost"] += cst.get(entry["date"], 0.0)

    projection = None
    elapsed = today.day - 1 + (now.hour + now.minute / 60) / 24
    if today.day >= 2 and elapsed > 0:
        factor = monthrange(today.year, today.month)[1] / elapsed
        projection = {"kwh": totals["month"] * factor, "cost": tcosts["month"] * factor}

    return {
        "configured": bool(names),
        "price": pb.current("electricity"),
        "price_dynamic": dynamic,
        "total_w": total_w if any_power else None,
        "periods": {k: {"kwh": v, "cost": tcosts[k]} for k, v in totals.items()},
        "projection": projection,
        "devices": rows,
        "daily": daily,
        "demo": cfg.app.demo,
    }


async def overview() -> dict:
    hit = _cache.get("overview")
    if hit and time.time() - hit[0] < 20:
        return hit[1]
    data = await asyncio.to_thread(_overview)
    _cache["overview"] = (time.time(), data)
    return data


def _history(start: datetime, stop: datetime) -> dict:
    prov = get_provider()
    names = consumers()
    every = window_seconds(start, stop)
    with ThreadPoolExecutor(max_workers=max(1, len(names))) as pool:
        series = list(pool.map(lambda k: prov.power_series(k, start, stop, every), names))
    step = every * 1000
    t0 = math.ceil(start.timestamp() * 1000 / step) * step
    t1 = int(min(stop.timestamp(), time.time()) * 1000)
    grid = list(range(t0, t1 + 1, step))
    return {
        "start": int(start.timestamp() * 1000), "end": int(stop.timestamp() * 1000), "window_s": every,
        "series": [
            {"key": k, "name": names[k], "points": [[t, data.get(t, 0.0)] for t in grid]}
            for k, data in zip(names, series, strict=True)
        ],
    }


async def history(start: datetime, stop: datetime) -> dict:
    return await asyncio.to_thread(_history, start, stop)
