"""Preise: feste Werte aus der Konfiguration oder dynamisch aus ioBroker, mit Verlauf für die Kostenberechnung."""
from __future__ import annotations
from .i18n import _

import asyncio
import bisect
import logging
import math
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Protocol

from .config import get_config

log = logging.getLogger("aquarium.prices")
KINDS = ("electricity", "water", "sewage")
LIMITS = {"electricity": 10.0, "water": 100.0, "sewage": 100.0}  # Plausibilitätsgrenze in €/kWh bzw. €/m³
MEASUREMENT = "price"


def demo_price(ms: int) -> float:
    """Dynamischer Demo-Strompreis (€/kWh), stündlich wechselnd."""
    h = int(ms // 3_600_000) % 24
    return round(0.27 + 0.09 * math.sin((h - 9) / 24 * 2 * math.pi), 4)


class PriceStore(Protocol):
    def write(self, kind: str, ms: int, value: float) -> None: ...
    def last(self, kind: str) -> float | None: ...
    def steps(self, kind: str, first_ms: int, last_ms: int) -> list[tuple[int, float]]: ...


class InfluxPriceStore:
    def __init__(self) -> None:
        from .influx import get_client

        self.cfg = get_config().influx
        self.client = get_client()

    def write(self, kind: str, ms: int, value: float) -> None:
        from influxdb_client import Point, WritePrecision
        from influxdb_client.client.write_api import SYNCHRONOUS

        from .influx import ensure_bucket

        ensure_bucket()
        p = Point(MEASUREMENT).tag("kind", kind).field("value", float(value)).time(datetime.fromtimestamp(ms / 1000, timezone.utc), WritePrecision.MS)
        self.client.write_api(write_options=SYNCHRONOUS).write(bucket=self.cfg.app_bucket, record=p)

    def _base(self, kind: str, start: str, stop: str) -> str:
        return (f'from(bucket: "{self.cfg.app_bucket}") |> range(start: {start}, stop: {stop}) '
                f'|> filter(fn: (r) => r._measurement == "{MEASUREMENT}" and r._field == "value" and r.kind == "{kind}") '
                '|> group() |> sort(columns: ["_time"]) ')

    def last(self, kind: str) -> float | None:
        for table in self.client.query_api().query(self._base(kind, "-3650d", "now()") + "|> last()"):
            for rec in table.records:
                return float(rec.get_value())
        return None

    def steps(self, kind: str, first_ms: int, last_ms: int) -> list[tuple[int, float]]:
        f = lambda ms: datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
        api = self.client.query_api()
        out: list[tuple[int, float]] = []
        for table in api.query(self._base(kind, "-3650d", f(first_ms)) + "|> last()"):  # Preis, der zu Beginn schon galt
            for rec in table.records:
                out.append((int(rec.get_time().timestamp() * 1000), float(rec.get_value())))
        for table in api.query(self._base(kind, f(first_ms), f(last_ms + 60_000))):
            for rec in table.records:
                out.append((int(rec.get_time().timestamp() * 1000), float(rec.get_value())))
        return sorted(out)


class MemoryPriceStore:
    """Demo: stündlicher Strompreisverlauf der letzten Jahre (rechnerisch), neue Werte werden zusätzlich gemerkt."""

    def __init__(self) -> None:
        self.extra: dict[str, list[tuple[int, float]]] = {}

    def write(self, kind: str, ms: int, value: float) -> None:
        self.extra.setdefault(kind, []).append((ms, value))

    def last(self, kind: str) -> float | None:
        return demo_price(int(time.time() * 1000)) if kind == "electricity" else None

    def steps(self, kind: str, first_ms: int, last_ms: int) -> list[tuple[int, float]]:
        if kind != "electricity":
            return []
        out, t = [], (first_ms // 3_600_000 - 1) * 3_600_000
        while t <= last_ms:
            out.append((t, demo_price(t)))
            t += 3_600_000
        return out


def price_at(steps: list[tuple[int, float]], ms: int, fallback: float | None, times: list[int] | None = None) -> float | None:
    """Preis zum Zeitpunkt ms: der zuletzt davor gemeldete Wert; ohne Vorgänger der feste Ersatzpreis.

    Bei vielen Abfragen die Zeitenliste (`times`) einmal vorberechnen und mitgeben."""
    i = bisect.bisect_right(times if times is not None else [s[0] for s in steps], ms) - 1
    return steps[i][1] if i >= 0 else fallback


class PriceBook:
    def __init__(self) -> None:
        self.live: dict[str, float | None] = {}
        self.logged_last: dict[str, float | None] = {}
        self._loaded: set[str] = set()
        self.log_error: str | None = None
        self.store: PriceStore = MemoryPriceStore() if get_config().app.demo else InfluxPriceStore()

    @staticmethod
    def source_id(kind: str) -> str | None:
        ps = get_config().price_sources
        return ({"electricity": ps.electricity_id, "water": ps.water_id, "sewage": ps.sewage_id}[kind] or "").strip() or None

    def dynamic(self, kind: str) -> bool:
        return self.source_id(kind) is not None

    @staticmethod
    def fixed(kind: str) -> float | None:
        cfg = get_config()
        return {"electricity": cfg.electricity_price_eur_kwh, "water": cfg.water.price_eur_m3, "sewage": cfg.water.sewage_eur_m3}[kind]

    def current(self, kind: str) -> float | None:
        if self.dynamic(kind):
            for v in (self.live.get(kind), self.logged_last.get(kind)):
                if v is not None:
                    return v
        return self.fixed(kind)

    async def update(self, kind: str, raw: object) -> None:
        """Neuen Wert aus ioBroker übernehmen und jede Preisänderung in der InfluxDB festhalten."""
        try:
            v = float(raw)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return
        if kind == "electricity" and get_config().price_sources.electricity_unit == "ct":
            v /= 100
        if not math.isfinite(v) or v < 0 or v > LIMITS[kind]:
            log.warning("Preis %s außerhalb des plausiblen Bereichs ignoriert: %s", kind, raw)
            return
        self.live[kind] = v
        try:
            if kind not in self._loaded:
                self.logged_last[kind] = await asyncio.to_thread(self.store.last, kind)
                self._loaded.add(kind)
            last = self.logged_last.get(kind)
            if last is None or abs(last - v) > 1e-9:
                await asyncio.to_thread(self.store.write, kind, int(time.time() * 1000), v)
                self.logged_last[kind] = v
            self.log_error = None
        except Exception as e:  # noqa: BLE001
            log.warning("Preisverlauf nicht speicherbar: %s", e)
            self.log_error = _("Der Preisverlauf kann nicht in der InfluxDB gespeichert werden (Schreibrecht auf den Bucket prüfen).")

    def steps(self, kind: str, first_ms: int, last_ms: int) -> list[tuple[int, float]]:
        return self.store.steps(kind, first_ms, last_ms)


_book: PriceBook | None = None


def get_prices() -> PriceBook:
    global _book
    if _book is None:
        _book = PriceBook()
    return _book


def is_dynamic(kind: str) -> bool:
    return get_prices().dynamic(kind)
