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
from .influx import esc

MEASUREMENT = "water_values"
HISTORY_DAYS = 1095  # so weit zurück wird nach Werten gesucht


class WaterStore(Protocol):
    def write(self, values: dict[str, float], when: datetime) -> None: ...
    def latest(self) -> dict[str, tuple[int, float]]: ...
    def series(self, key: str, start: datetime, stop: datetime) -> list[tuple[int, float]]: ...
    def series_all(self, start: datetime, stop: datetime) -> dict[str, list[tuple[int, float]]]: ...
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
            f'from(bucket: "{esc(self.cfg.app_bucket)}") |> range(start: {start}, stop: {stop}) '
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
        flux = (self._base(_ts(start), _ts(stop)) + f'|> filter(fn: (r) => r.parameter == "{esc(key)}") '
                '|> keep(columns: ["_time", "_value"]) |> sort(columns: ["_time"])')
        return [(int(r.get_time().timestamp() * 1000), float(r.get_value()))
                for t in self.client.query_api().query(flux) for r in t.records]

    def series_all(self, start: datetime, stop: datetime) -> dict[str, list[tuple[int, float]]]:
        flux = (self._base(_ts(start), _ts(stop)) + '|> group(columns: ["parameter"]) '
                '|> keep(columns: ["_time", "_value", "parameter"]) |> sort(columns: ["_time"])')
        out: dict[str, list[tuple[int, float]]] = {}
        for t in self.client.query_api().query(flux):
            for r in t.records:
                out.setdefault(r["parameter"], []).append((int(r.get_time().timestamp() * 1000), float(r.get_value())))
        return out

    def entries(self, limit: int, key: str | None) -> list[dict]:
        flux = self._base(f"-{HISTORY_DAYS}d")
        if key:
            flux += f'|> filter(fn: (r) => r.parameter == "{esc(key)}") '
        flux += (f'|> group() |> sort(columns: ["_time"], desc: true) |> limit(n: {int(limit)}) '
                 '|> keep(columns: ["_time", "_value", "parameter"])')
        return [{"key": r["parameter"], "t": int(r.get_time().timestamp() * 1000), "value": float(r.get_value())}
                for t in self.client.query_api().query(flux) for r in t.records]

    def delete(self, key: str, t_ms: int) -> None:
        start = datetime.fromtimestamp(t_ms / 1000, timezone.utc)
        self.client.delete_api().delete(
            start, start + timedelta(milliseconds=1),
            f'_measurement="{MEASUREMENT}" AND parameter="{esc(key)}"',
            bucket=self.cfg.app_bucket, org=self.cfg.org,
        )


class MemoryWaterStore:
    """Demo: vorbefüllt mit rund 12 Wochen Messungen."""

    def __init__(self) -> None:
        self.rows: list[dict] = []
        rnd = random.Random(3)
        base = {"ph": 8.2, "gh": 12.0, "kh": 10.0, "ammonium": 0.0, "nitrit": 0.0, "nitrat": 16.0, "leitwert": 620.0, "phosphat": 0.15}
        spread = {"ph": 0.2, "gh": 0.9, "kh": 0.8, "ammonium": 0.0, "nitrit": 0.0, "nitrat": 1.5, "leitwert": 40.0, "phosphat": 0.03}
        drift = {"nitrat": 0.1, "phosphat": -0.002}  # pro Tag: Nitrat steigt, Phosphat sinkt (zeigt den Trend)
        ago_days = {"ph": 2, "gh": 3, "kh": 3, "ammonium": 16, "nitrit": 4, "nitrat": 2, "leitwert": 9, "phosphat": 5}
        now = time.time()
        for key, *_ in DEFAULT_PARAMS:  # noqa: B007
            d = ago_days[key]
            while d < 84:
                v = base[key] - drift.get(key, 0.0) * d + rnd.uniform(-1, 1) * spread[key] + math.sin(d / 9) * spread[key] * 0.5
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

    def series_all(self, start: datetime, stop: datetime) -> dict[str, list[tuple[int, float]]]:
        a, b = start.timestamp() * 1000, stop.timestamp() * 1000
        out: dict[str, list[tuple[int, float]]] = {}
        for r in sorted(self.rows, key=lambda r: r["t"]):
            if a <= r["t"] <= b:
                out.setdefault(r["key"], []).append((r["t"], r["value"]))
        return out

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


# --------------------------------------------------------------- Trend
TREND_DAYS = 60          # nur Messungen der letzten 60 Tage (ab der letzten Messung) zählen
TREND_MAX_POINTS = 8     # und davon höchstens die letzten 8
TREND_MIN_SPAN_DAYS = 7  # mindestens eine Woche zwischen erster und letzter Messung
TREND_HORIZON_DAYS = 60  # so weit voraus wird ein Verlassen des Sollbereichs gemeldet
_DAY_MS = 86_400_000


def _trend_scale(mean: float, lo: float | None, hi: float | None, decimals: int) -> float:
    """Typische Größenordnung des Werts: Breite des Sollbereichs, sonst halber Betrag."""
    if lo is not None and hi is not None and hi > lo:
        return hi - lo
    ref = max(abs(mean), abs(lo or 0.0), abs(hi or 0.0))
    return max(ref * 0.5, 2 * 10 ** -decimals)


def trend(points: list[tuple[int, float]], lo: float | None, hi: float | None, target: float | None,
          decimals: int = 1) -> dict | None:
    """Trend der letzten Messungen per linearer Regression.

    direction: up/down/stable (stabil = Änderung in 4 Wochen unter 15 % der typischen Größenordnung),
    rating: good (Richtung Ziel/Sollbereich), bad (weg vom Ziel und außerhalb oder bald außerhalb), neutral,
    cross: voraussichtliches Verlassen des Sollbereichs innerhalb von 60 Tagen.
    """
    if not points:
        return None
    pts = sorted(points)
    last_t = pts[-1][0]
    pts = [p for p in pts if p[0] >= last_t - TREND_DAYS * _DAY_MS][-TREND_MAX_POINTS:]
    if len(pts) < 3 or (last_t - pts[0][0]) < TREND_MIN_SPAN_DAYS * _DAY_MS:
        return None
    t0 = pts[0][0]
    xs = [(t - t0) / _DAY_MS for t, _ in pts]
    ys = [v for _, v in pts]
    n = len(pts)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx if sxx else 0.0  # pro Tag
    at = lambda x: my + slope * (x - mx)  # noqa: E731
    start_v, end_v = at(xs[0]), at(xs[-1])

    scale = _trend_scale(my, lo, hi, decimals)
    direction = "stable" if abs(slope * 28) < 0.15 * scale else "up" if slope > 0 else "down"

    last = ys[-1]
    inside = (lo is None or last >= lo) and (hi is None or last <= hi)
    rating, cross = "neutral", None
    if direction != "stable" and (lo is not None or hi is not None or target is not None):
        if lo is not None and last < lo:
            toward = slope > 0
        elif hi is not None and last > hi:
            toward = slope < 0
        else:
            ref = target if target is not None else (lo + hi) / 2 if lo is not None and hi is not None else None
            if ref is not None:
                toward = (slope > 0 and end_v < ref) or (slope < 0 and end_v > ref)
            else:  # nur eine Grenze: weg von ihr ist gut
                toward = (slope < 0) if hi is not None else (slope > 0)
        bound = hi if slope > 0 else lo
        if inside and not toward and bound is not None:
            days = (bound - end_v) / slope
            if 0 < days <= TREND_HORIZON_DAYS:
                cross = {"t": int(last_t + days * _DAY_MS), "bound": bound}
        rating = "good" if toward else "bad" if (not inside or cross) else "neutral"

    r = lambda v: round(v, decimals + 2)  # noqa: E731
    return {
        "direction": direction, "rating": rating, "per_week": r(slope * 7), "n": n, "since": t0,
        "line": [[t0, r(start_v)], [last_t, r(end_v)]], "cross": cross,
    }
