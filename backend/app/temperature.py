"""Temperaturdaten: echte InfluxDB-v2-Abfragen oder Demo-Daten, dazu die Ersatzquelle ioBroker für den aktuellen Wert."""
from __future__ import annotations

import asyncio
import logging
import math
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Protocol

from .config import SeriesCfg, get_config

log = logging.getLogger("aquarium.temperature")
Point = tuple[int, float]  # (epoch_ms, Wert)
FALLBACK_AFTER_S = 300  # InfluxDB-Wert älter als das (oder Fehler): aktuellen Wert direkt aus ioBroker lesen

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


LAST_CACHE_S = 10  # so lange gilt der letzte Messwert als aktuell, ohne die InfluxDB erneut zu fragen


class InfluxProvider:
    def __init__(self) -> None:
        from .influx import get_client

        self.cfg: SeriesCfg = get_config().influx.temperature
        self.client = get_client()
        self.query_api = self.client.query_api()
        self._last: tuple[float, Point | None] | None = None  # (monotonic, Wert) für LAST_CACHE_S

    def _select(self, start: datetime, stop: datetime) -> str:
        s = self.cfg
        q = (
            f'from(bucket: "{_esc(s.bucket)}") '
            f"|> range(start: {_ts(start)}, stop: {_ts(stop)}) "
            f'|> filter(fn: (r) => r._measurement == "{_esc(s.measurement)}") '
            f'|> filter(fn: (r) => r._field == "{_esc(s.field)}") '
        )
        for key, val in s.filter_tags.items():
            q += f'|> filter(fn: (r) => r["{_esc(key)}"] == "{_esc(val)}") '
        return q

    def _base(self, start: datetime, stop: datetime) -> str:
        return self._select(start, stop) + "|> toFloat() |> group() "

    def _scalar(self, flux: str) -> float | None:
        for table in self.query_api.query(flux):
            for rec in table.records:
                v = rec.get_value()
                if v is not None:
                    return float(v)
        return None

    def last(self) -> Point | None:
        """Neuester Messwert der letzten 7 Tage. Direkt nach range/filter kann die InfluxDB `last()` selbst
        beantworten, ohne 7 Tage Daten zu lesen und zu sortieren; bei mehreren Reihen gewinnt die neueste. Für
        LAST_CACHE_S zwischengespeichert: Regelung, Benachrichtigungen und jede offene Übersicht fragen sonst einzeln."""
        hit = self._last
        if hit is not None and time.monotonic() - hit[0] < LAST_CACHE_S:
            return hit[1]
        now = datetime.now(timezone.utc)
        flux = self._select(now - timedelta(days=7), now + timedelta(minutes=5)) + "|> last()"
        best: Point | None = None
        for table in self.query_api.query(flux):
            for rec in table.records:
                try:
                    value = float(rec.get_value())
                except (TypeError, ValueError):
                    continue
                t = int(rec.get_time().timestamp() * 1000)
                if best is None or t > best[0]:
                    best = (t, value)
        self._last = (time.monotonic(), best)
        return best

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
    def _value(t: float, wcs: tuple[tuple[float, float], ...] = (), colds: tuple[tuple[float, float], ...] = ()) -> float:
        day = math.sin((t % 86400) / 86400 * 2 * math.pi - 2.2)
        heater = math.sin(t / 1900) * 0.18
        noise = math.sin(t / 97) * 0.03
        return 25.7 + 0.45 * day + heater + noise + DemoProvider._wc_effect(t, wcs) + DemoProvider._cold_effect(t, colds)

    @staticmethod
    def _cold_effect(t: float, colds: tuple[tuple[float, float], ...]) -> float:
        """Heizstab ausgefallen (Demo-Alarm): das Wasser kühlt ab, nach dem Wiedereinschalten wird es langsam wärmer."""
        for a, b in colds:
            if a <= t <= b:
                return -2.6 * (1 - math.exp(-(t - a) / 2400))
            if b < t < b + 4 * 3600:
                return -2.6 * (1 - math.exp(-(b - a) / 2400)) * math.exp(-(t - b) / 1500)
        return 0.0

    @staticmethod
    def _cold_windows() -> tuple[tuple[float, float], ...]:
        from .alarm_log import demo_cold_window

        a, b = demo_cold_window()
        return ((a.replace(tzinfo=timezone.utc).timestamp(), b.replace(tzinfo=timezone.utc).timestamp()),)

    @staticmethod
    def _wc_effect(t: float, wcs: tuple[tuple[float, float], ...]) -> float:
        """Wasserwechsel: Fühler im sinkenden Wasser/an der Luft, danach etwas kühleres Frischwasser."""
        for a, b in wcs:
            if a <= t <= b:
                return -0.8 * (1 - math.exp(-(t - a) / 900))
            if b < t < b + 4 * 3600:
                return -0.5 * math.exp(-(t - b) / 3600)
        return 0.0

    @staticmethod
    def _wc_windows() -> tuple[tuple[float, float], ...]:
        from .db import demo_water_change_times
        from .events import demo_wc_mode

        if not get_config().waterchange:
            return ()
        out = []
        for wc in demo_water_change_times():
            a, b = demo_wc_mode(wc.replace(tzinfo=timezone.utc))
            out.append((a.timestamp(), b.timestamp()))
        return tuple(out)

    def last(self) -> Point | None:
        now = time.time() - 40
        return int(now * 1000), round(self._value(now, self._wc_windows(), self._cold_windows()), 2)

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
        wcs = tuple(w for w in self._wc_windows() if w[1] + 4 * 3600 >= t and w[0] <= end)
        colds = tuple(w for w in self._cold_windows() if w[1] + 4 * 3600 >= t and w[0] <= end)
        while t <= end:
            out.append((int(t * 1000), round(self._value(t, wcs, colds), 2)))
            t += every_s
        return out


@lru_cache
def get_provider() -> Provider:
    return DemoProvider() if get_config().app.demo else InfluxProvider()


# ---------------------------------------------------------- aktueller Wert
@dataclass
class Reading:
    point: Point | None              # (ms, °C) oder None; bei einem Sensorausfall der letzte gültige Wert
    source: str = "influx"           # influx | iobroker | shelly (Direktabfrage der Sensorüberwachung)
    influx_error: Exception | None = None  # InfluxDB nicht erreichbar (dann ggf. Wert aus ioBroker)
    fault: str | None = None         # Sensorüberwachung meldet einen Ausfall (Ursache): der Wert gilt nicht


async def read_fallback(state_id: str) -> Point | None:
    """Temperatur direkt aus dem ioBroker-Datenpunkt (Zeit = letzte Aktualisierung `ts`)."""
    from .controls import get_controls

    try:
        states, _ = await get_controls().io.get_many([state_id])
    except Exception as e:  # noqa: BLE001
        log.warning("Ersatz-Temperatur aus ioBroker nicht lesbar: %s", e)
        return None
    st = states.get(state_id) or {}
    val, ts = st.get("val"), st.get("ts") or st.get("lc")
    if isinstance(val, bool):
        return None
    try:
        v = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    return (int(ts) if isinstance(ts, (int, float)) and ts > 0 else int(time.time() * 1000)), v


async def current() -> Reading:
    """Aktueller Messwert für Regelung, Sicherheitsabschaltung, Alarme und Übersicht.

    Mit Direktabfrage der Sensorüberwachung kommt er vom Shelly (die InfluxDB wird trotzdem gefragt, damit ein
    Ausfall der InfluxDB gemeldet wird). Sonst aus der InfluxDB; ist sie nicht erreichbar oder ihr Wert älter als
    FALLBACK_AFTER_S, ersatzweise aus dem eingestellten ioBroker-Datenpunkt (der neuere der beiden Werte gilt).
    Meldet die Sensorüberwachung einen Ausfall, steht die Ursache in `fault` und `point` ist nur der letzte gültige
    Wert (zur Anzeige)."""
    from .sensor_watch import get_watch

    cfg = get_config()
    point, err = None, None
    try:
        point = await asyncio.to_thread(get_provider().last)
    except Exception as e:  # noqa: BLE001 - Aufrufer entscheiden, wie sie einen InfluxDB-Ausfall melden
        err = e
    watch = get_watch()
    fault = watch.fault_cause() if cfg.temperature_source.monitored() else None
    direct = watch.reading()
    if direct is not None:
        return Reading(direct, "shelly", err, fault)
    if fault and watch.last_valid and (point is None or watch.last_valid[0] > point[0]):
        return Reading(watch.last_valid, "shelly", err, fault)
    state = cfg.temperature_source.fallback_state
    if state and not cfg.app.demo and (point is None or time.time() - point[0] / 1000 > FALLBACK_AFTER_S):
        fb = await read_fallback(state)
        if fb and (point is None or fb[0] > point[0]):
            return Reading(fb, "iobroker", err, fault)
    return Reading(point, "influx", err, fault)
