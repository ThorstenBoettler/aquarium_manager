"""Temperaturdaten: echte InfluxDB-v2-Abfragen oder Demo-Daten."""
from __future__ import annotations

import math
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Protocol

from .config import SeriesCfg, get_config, get_secrets

Point = tuple[int, float]  # (epoch_ms, Wert)

PRESETS = {
    "6h": timedelta(hours=6),
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "90d": timedelta(days=90),
}
TARGET_POINTS = 360


class Provider(Protocol):
    def last(self) -> Point | None: ...
    def mean(self, start: datetime, stop: datetime) -> float | None: ...
    def stats(self, start: datetime, stop: datetime) -> dict[str, float] | None: ...
    def series(self, start: datetime, stop: datetime, every_s: int) -> list[Point]: ...


def window_seconds(start: datetime, stop: datetime) -> int:
    span = (stop - start).total_seconds()
    step = max(60, int(span / TARGET_POINTS))
    # auf "schöne" Werte runden
    for nice in (60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 21600, 43200, 86400):
        if step <= nice:
            return nice
    return 86400


# ---------------------------------------------------------------- InfluxDB
def _esc(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class InfluxProvider:
    def __init__(self) -> None:
        from influxdb_client import InfluxDBClient

        cfg = get_config().influx
        self.cfg: SeriesCfg = cfg.temperature
        self.client = InfluxDBClient(
            url=cfg.url, token=get_secrets().influx_token, org=cfg.org, timeout=10_000
        )
        self.query_api = self.client.query_api()

    def _base(self, start: datetime, stop: datetime) -> str:
        s = self.cfg
        q = (
            f'from(bucket: "{_esc(s.bucket)}") '
            f"|> range(start: {_ts(start)}, stop: {_ts(stop)}) "
            f'|> filter(fn: (r) => r._measurement == "{_esc(s.measurement)}") '
            f'|> filter(fn: (r) => r._field == "{_esc(s.field)}") '
        )
        for key, val in s.filter_tags.items():
            q += f'|> filter(fn: (r) => r["{_esc(key)}"] == "{_esc(val)}") '
        return q + "|> toFloat() |> group() "

    def _scalar(self, flux: str) -> float | None:
        for table in self.query_api.query(flux):
            for rec in table.records:
                v = rec.get_value()
                if v is not None:
                    return float(v)
        return None

    def last(self) -> Point | None:
        now = datetime.now(timezone.utc)
        flux = self._base(now - timedelta(days=7), now + timedelta(minutes=5))
        flux += '|> sort(columns: ["_time"]) |> last()'
        for table in self.query_api.query(flux):
            for rec in table.records:
                return int(rec.get_time().timestamp() * 1000), float(rec.get_value())
        return None

    def mean(self, start: datetime, stop: datetime) -> float | None:
        return self._scalar(self._base(start, stop) + "|> mean()")

    def stats(self, start: datetime, stop: datetime) -> dict[str, float] | None:
        lo = self._scalar(self._base(start, stop) + "|> min()")
        hi = self._scalar(self._base(start, stop) + "|> max()")
        avg = self._scalar(self._base(start, stop) + "|> mean()")
        if lo is None or hi is None or avg is None:
            return None
        return {"min": lo, "max": hi, "avg": avg}

    def series(self, start: datetime, stop: datetime, every_s: int) -> list[Point]:
        flux = self._base(start, stop) + (
            f"|> aggregateWindow(every: {every_s}s, fn: mean, createEmpty: false) "
            '|> keep(columns: ["_time", "_value"])'
        )
        out: list[Point] = []
        for table in self.query_api.query(flux):
            for rec in table.records:
                if rec.get_value() is not None:
                    out.append((int(rec.get_time().timestamp() * 1000), round(float(rec.get_value()), 2)))
        out.sort()
        return out


# -------------------------------------------------------------------- Demo
class DemoProvider:
    """Erzeugt einen glaubwürdigen Temperaturverlauf (Tagesgang + Heizzyklen)."""

    @staticmethod
    def _value(t: float) -> float:
        day = math.sin((t % 86400) / 86400 * 2 * math.pi - 2.2)
        heater = math.sin(t / 1900) * 0.18
        noise = math.sin(t / 97) * 0.03
        return 25.7 + 0.45 * day + heater + noise

    def last(self) -> Point | None:
        now = time.time() - 40
        return int(now * 1000), round(self._value(now), 2)

    def mean(self, start: datetime, stop: datetime) -> float | None:
        pts = self.series(start, stop, 300)
        return sum(v for _, v in pts) / len(pts) if pts else None

    def stats(self, start: datetime, stop: datetime) -> dict[str, float] | None:
        pts = self.series(start, stop, 300)
        if not pts:
            return None
        vals = [v for _, v in pts]
        return {"min": min(vals), "max": max(vals), "avg": sum(vals) / len(vals)}

    def series(self, start: datetime, stop: datetime, every_s: int) -> list[Point]:
        end = min(stop.timestamp(), time.time())
        t = start.timestamp() - start.timestamp() % every_s
        out: list[Point] = []
        while t <= end:
            out.append((int(t * 1000), round(self._value(t), 2)))
            t += every_s
        return out


@lru_cache
def get_provider() -> Provider:
    return DemoProvider() if get_config().app.demo else InfluxProvider()
