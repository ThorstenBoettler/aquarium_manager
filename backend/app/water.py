"""Wasserwerte: Speicher (InfluxDB oder Demo) und Bewertung (Ampel, Erinnerung)."""
from __future__ import annotations

import math
import random
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Protocol

from .config import get_config
from .db import DEFAULT_PARAMS

MEASUREMENT = "water_values"
HISTORY_DAYS = 1095  # so weit zurück wird nach Werten gesucht


class WaterStore(Protocol):
    def write(self, values: dict[str, float], when: datetime) -> None: ...
    def latest(self) -> dict[str, tuple[int, float]]: ...
    def series(self, key: str, start: datetime, stop: datetime) -> list[tuple[int, float]]: ...
    def entries(self, limit: int, key: str | None) -> list[dict]: ...
    def delete(self, key: str, t_ms: int) -> None: ...


def _ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class InfluxWaterStore:
    def __init__(self) -> None:
        from .influx import get_client

        self.cfg = get_config().influx
        self.client = get_client()

    def _base(self, start: str, stop: str = "now()") -> str:
        return (
            f'from(bucket: "{self.cfg.app_bucket}") |> range(start: {start}, stop: {stop}) '
            f'|> filter(fn: (r) => r._measurement == "{MEASUREMENT}" and r._field == "value") '
        )

    def write(self, values: dict[str, float], when: datetime) -> None:
        from influxdb_client import Point, WritePrecision
        from influxdb_client.client.write_api import SYNCHRONOUS

        from .influx import ensure_bucket

        ensure_bucket()
        pts = [Point(MEASUREMENT).tag("parameter", k).field("value", float(v)).time(when, WritePrecision.MS)
               for k, v in values.items()]
        self.client.write_api(write_options=SYNCHRONOUS).write(bucket=self.cfg.app_bucket, record=pts)

    def latest(self) -> dict[str, tuple[int, float]]:
        flux = self._base(f"-{HISTORY_DAYS}d") + '|> group(columns: ["parameter"]) |> sort(columns: ["_time"]) |> last()'
        out: dict[str, tuple[int, float]] = {}
        for table in self.client.query_api().query(flux):
            for rec in table.records:
                out[rec["parameter"]] = (int(rec.get_time().timestamp() * 1000), float(rec.get_value()))
        return out

    def series(self, key: str, start: datetime, stop: datetime) -> list[tuple[int, float]]:
        flux = (self._base(_ts(start), _ts(stop)) + f'|> filter(fn: (r) => r.parameter == "{key}") '
                '|> keep(columns: ["_time", "_value"]) |> sort(columns: ["_time"])')
        return [(int(r.get_time().timestamp() * 1000), float(r.get_value()))
                for t in self.client.query_api().query(flux) for r in t.records]

    def entries(self, limit: int, key: str | None) -> list[dict]:
        flux = self._base(f"-{HISTORY_DAYS}d")
        if key:
            flux += f'|> filter(fn: (r) => r.parameter == "{key}") '
        flux += (f'|> group() |> sort(columns: ["_time"], desc: true) |> limit(n: {int(limit)}) '
                 '|> keep(columns: ["_time", "_value", "parameter"])')
        return [{"key": r["parameter"], "t": int(r.get_time().timestamp() * 1000), "value": float(r.get_value())}
                for t in self.client.query_api().query(flux) for r in t.records]

    def delete(self, key: str, t_ms: int) -> None:
        start = datetime.fromtimestamp(t_ms / 1000, timezone.utc)
        self.client.delete_api().delete(
            start, start + timedelta(milliseconds=1),
            f'_measurement="{MEASUREMENT}" AND parameter="{key}"',
            bucket=self.cfg.app_bucket, org=self.cfg.org,
        )


class MemoryWaterStore:
    """Demo: vorbefüllt mit rund 12 Wochen Messungen."""

    def __init__(self) -> None:
        self.rows: list[dict] = []
        rnd = random.Random(3)
        base = {"ph": 8.2, "gh": 12.0, "kh": 10.0, "ammonium": 0.0, "nitrit": 0.0, "nitrat": 12.0, "leitwert": 620.0, "phosphat": 0.2}
        spread = {"ph": 0.2, "gh": 0.9, "kh": 0.8, "ammonium": 0.0, "nitrit": 0.0, "nitrat": 5.0, "leitwert": 40.0, "phosphat": 0.08}
        ago_days = {"ph": 2, "gh": 3, "kh": 3, "ammonium": 16, "nitrit": 4, "nitrat": 2, "leitwert": 9, "phosphat": 5}
        now = time.time()
        for key, *_ in DEFAULT_PARAMS:  # noqa: B007
            d = ago_days[key]
            while d < 84:
                v = base[key] + rnd.uniform(-1, 1) * spread[key] + math.sin(d / 9) * spread[key] * 0.5
                self.rows.append({"key": key, "t": int((now - d * 86400) * 1000), "value": max(0.0, round(v, 3))})
                d += rnd.choice([6, 7, 7, 8, 14])
        self.rows.sort(key=lambda r: r["t"])

    def write(self, values: dict[str, float], when: datetime) -> None:
        for k, v in values.items():
            self.rows = [r for r in self.rows if not (r["key"] == k and r["t"] == int(when.timestamp() * 1000))]
            self.rows.append({"key": k, "t": int(when.timestamp() * 1000), "value": float(v)})

    def latest(self) -> dict[str, tuple[int, float]]:
        out: dict[str, tuple[int, float]] = {}
        for r in sorted(self.rows, key=lambda r: r["t"]):
            out[r["key"]] = (r["t"], r["value"])
        return out

    def series(self, key: str, start: datetime, stop: datetime) -> list[tuple[int, float]]:
        a, b = start.timestamp() * 1000, stop.timestamp() * 1000
        return sorted((r["t"], r["value"]) for r in self.rows if r["key"] == key and a <= r["t"] <= b)

    def entries(self, limit: int, key: str | None) -> list[dict]:
        rows = [r for r in self.rows if not key or r["key"] == key]
        return sorted(rows, key=lambda r: -r["t"])[:limit]

    def delete(self, key: str, t_ms: int) -> None:
        self.rows = [r for r in self.rows if not (r["key"] == key and r["t"] == t_ms)]


@lru_cache
def get_store() -> WaterStore:
    return MemoryWaterStore() if get_config().app.demo else InfluxWaterStore()


# ------------------------------------------------------------ Bewertung
def value_status(v: float, lo: float | None, hi: float | None) -> str:
    """ok = im Sollbereich, warn = knapp daneben (bis 25 % der Bereichsbreite), alarm = weiter weg."""
    if lo is None and hi is None:
        return "none"
    if (lo is None or v >= lo) and (hi is None or v <= hi):
        return "ok"
    off = (lo - v) if lo is not None and v < lo else (v - hi)  # type: ignore[operator]
    if lo is not None and hi is not None:
        margin = 0.25 * (hi - lo) if hi > lo else max(0.05, 0.02 * abs(hi))  # Bereich ohne Breite, z. B. 0 mg/l
    else:
        margin = max(0.1 * abs(lo if lo is not None else hi), 0.1)  # type: ignore[arg-type]
    return "warn" if off <= margin else "alarm"


def reminder(last_ms: int | None, interval_days: int | None, now_ms: int | None = None) -> dict | None:
    """Fälligkeit: letzter Eintrag + Intervall. 'soon' = in den letzten 15 % (mind. 1 Tag) vor Fälligkeit."""
    if not interval_days:
        return None
    now_ms = now_ms or int(time.time() * 1000)
    if last_ms is None:
        return {"due": None, "state": "overdue", "never": True}
    due = last_ms + interval_days * 86_400_000
    remaining_days = (due - now_ms) / 86_400_000
    state = "overdue" if remaining_days < 0 else "soon" if remaining_days <= max(1.0, 0.15 * interval_days) else "ok"
    return {"due": due, "state": state, "never": False}
