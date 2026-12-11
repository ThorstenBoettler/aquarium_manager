"""Schaltprotokoll: Speicher (InfluxDB oder Speicher im Demo-Modus) und Auswertung."""
from __future__ import annotations

import asyncio
import logging
import math
import random
import time
from datetime import datetime, timedelta, timezone
from typing import Protocol
from zoneinfo import ZoneInfo

from .config import get_config

log = logging.getLogger("aquarium.events")
MEASUREMENT = "device_state"

Event = dict  # {"t": ms, "device": str, "on": bool, "source": str, "user": str (optional), "scene": str (optional)}


class EventStore(Protocol):
    async def write(self, ev: Event) -> None: ...
    async def states_before(self, when: datetime) -> dict[str, bool]: ...
    async def query(self, start: datetime, stop: datetime, device: str | None = None) -> list[Event]: ...


class InfluxEventStore:
    def __init__(self) -> None:
        from .influx import get_client

        self.cfg = get_config().influx
        self.client = get_client()
        self.bucket_checked = False

    def _ensure_bucket(self) -> None:
        if self.bucket_checked:
            return
        self.bucket_checked = True
        try:
            api = self.client.buckets_api()
            if api.find_bucket_by_name(self.cfg.app_bucket) is None:
                api.create_bucket(bucket_name=self.cfg.app_bucket, org=self.cfg.org)
                log.info("Bucket %s angelegt", self.cfg.app_bucket)
        except Exception as e:  # noqa: BLE001 - Token hat evtl. keine Rechte dafür
            log.warning("Bucket-Prüfung nicht möglich: %s", e)

    def _write(self, ev: Event) -> None:
        from influxdb_client import Point, WritePrecision
        from influxdb_client.client.write_api import SYNCHRONOUS

        self._ensure_bucket()
        p = (
            Point(MEASUREMENT)
            .tag("device", ev["device"])
            .tag("source", ev["source"])
            .field("on", int(ev["on"]))
            .time(datetime.fromtimestamp(ev["t"] / 1000, timezone.utc), WritePrecision.MS)
        )
        if ev.get("user"):
            p = p.tag("user", ev["user"])
        if ev.get("scene"):
            p = p.tag("scene", ev["scene"])
        self.client.write_api(write_options=SYNCHRONOUS).write(bucket=self.cfg.app_bucket, record=p)

    async def write(self, ev: Event) -> None:
        await asyncio.to_thread(self._write, ev)

    def _flux_base(self, start: str, stop: str) -> str:
        from .influx import esc

        return (
            f'from(bucket: "{esc(self.cfg.app_bucket)}") |> range(start: {start}, stop: {stop}) '
            f'|> filter(fn: (r) => r._measurement == "{MEASUREMENT}" and r._field == "on") '
        )

    def _states_before(self, when: datetime) -> dict[str, bool]:
        stop = when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        flux = self._flux_base("-400d", stop) + '|> group(columns: ["device"]) |> sort(columns: ["_time"]) |> last()'
        out: dict[str, bool] = {}
        for table in self.client.query_api().query(flux):
            for rec in table.records:
                out[rec["device"]] = bool(rec.get_value())
        return out

    async def states_before(self, when: datetime) -> dict[str, bool]:
        return await asyncio.to_thread(self._states_before, when)

    def query_flux(self, start: str, stop: str, device: str | None) -> str:
        """Abfrage der Ereignisse; `device` wird maskiert (kommt aus der Anfrage, siehe api_control.log_events)."""
        from .influx import esc

        flux = self._flux_base(start, stop)
        if device:
            flux += f'|> filter(fn: (r) => r.device == "{esc(device)}") '
        return flux

    def _query(self, start: datetime, stop: datetime, device: str | None) -> list[Event]:
        fmt = lambda d: d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
        flux = self.query_flux(fmt(start), fmt(stop), device)
        flux += '|> keep(columns: ["_time", "_value", "device", "source", "user", "scene"]) |> sort(columns: ["_time"])'
        out: list[Event] = []
        for table in self.client.query_api().query(flux):
            for rec in table.records:
                out.append({"t": int(rec.get_time().timestamp() * 1000), "device": rec["device"],
                            "on": bool(rec.get_value()), "source": rec["source"], "user": rec.values.get("user"),
                            "scene": rec.values.get("scene")})
        out.sort(key=lambda e: e["t"])
        return out

    async def query(self, start: datetime, stop: datetime, device: str | None = None) -> list[Event]:
        return await asyncio.to_thread(self._query, start, stop, device)


def demo_wc_mode(entry: datetime) -> tuple[datetime, datetime]:
    """Demo: Wasserwechsel-Modus zu einem eingetragenen Wechsel (45 Min. davor bis 5 Min. danach)."""
    return entry - timedelta(minutes=45), entry + timedelta(minutes=5)


class MemoryEventStore:
    """Demo: Ereignisse im Speicher, vorbefüllt mit einer glaubwürdigen Woche."""

    def __init__(self) -> None:
        self.events: list[Event] = []
        self._seed()

    def _seed(self) -> None:
        cfg = get_config()
        tz = ZoneInfo(cfg.app.timezone)
        today = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
        rnd = random.Random(7)
        ms = lambda d: int(d.timestamp() * 1000)  # noqa: E731
        start = today - timedelta(days=8)
        for key in cfg.devices:
            if key == "light":
                for d in range(9):
                    day = start + timedelta(days=d)
                    for a, b in ((8, 12), (16, 21)):
                        self.events.append({"t": ms(day + timedelta(hours=a)), "device": key, "on": True, "source": "zeitplan"})
                        self.events.append({"t": ms(day + timedelta(hours=b)), "device": key, "on": False, "source": "zeitplan"})
            elif key == "heater":
                t = start
                while t < datetime.now(tz) - timedelta(hours=1):
                    t += timedelta(hours=rnd.uniform(2.5, 4.5))
                    dur = timedelta(minutes=rnd.uniform(25, 55))
                    self.events.append({"t": ms(t), "device": key, "on": True, "source": "extern"})
                    self.events.append({"t": ms(t + dur), "device": key, "on": False, "source": "extern"})
                    t += dur
            else:
                self.events.append({"t": ms(start), "device": key, "on": True, "source": "unbekannt"})
        for d in range(8):
            t = start + timedelta(days=d, hours=18)
            self.events.append({"t": ms(t), "device": "feeding", "on": True, "source": "app", "user": "admin"})
            self.events.append({"t": ms(t + timedelta(minutes=10)), "device": "feeding", "on": False, "source": "extern"})
        if cfg.waterchange:  # Wasserwechsel-Modus passend zu den eingetragenen Demo-Wasserwechseln
            from .db import demo_water_change_times

            for wc in demo_water_change_times():
                a, b = demo_wc_mode(wc.replace(tzinfo=timezone.utc))
                if a >= start:
                    self.events.append({"t": ms(a), "device": "waterchange", "on": True, "source": "app", "user": "admin"})
                    self.events.append({"t": ms(b), "device": "waterchange", "on": False, "source": "app", "user": "admin"})
        now_ms = int(time.time() * 1000)
        self.events = sorted((e for e in self.events if e["t"] < now_ms - 60_000), key=lambda e: e["t"])

    async def write(self, ev: Event) -> None:
        self.events.append(ev)

    async def states_before(self, when: datetime) -> dict[str, bool]:
        out: dict[str, bool] = {}
        for e in self.events:
            if e["t"] <= when.timestamp() * 1000:
                out[e["device"]] = e["on"]
        return out

    async def query(self, start: datetime, stop: datetime, device: str | None = None) -> list[Event]:
        a, b = start.timestamp() * 1000, stop.timestamp() * 1000
        return [e for e in self.events if a <= e["t"] <= b and (not device or e["device"] == device)]


# ------------------------------------------------------------- Auswertung
def build_intervals(events: list[Event], on_at_start: bool, start_ms: int, stop_ms: int) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    cur: int | None = start_ms if on_at_start else None
    for ev in events:
        if ev["on"] and cur is None:
            cur = ev["t"]
        elif not ev["on"] and cur is not None:
            out.append((cur, ev["t"]))
            cur = None
    if cur is not None:
        out.append((cur, stop_ms))
    return out


def split_by_day(intervals: list[tuple[int, int]], tz: ZoneInfo, days: int, now: datetime) -> list[dict]:
    """Stunden pro lokalem Kalendertag, die letzten `days` Tage bis heute."""
    today = now.astimezone(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    out = []
    for i in range(days - 1, -1, -1):
        d0 = today - timedelta(days=i)
        d1 = (d0 + timedelta(days=1, hours=3)).replace(hour=0, minute=0, second=0, microsecond=0)
        a, b = d0.timestamp() * 1000, d1.timestamp() * 1000
        secs = sum(max(0, min(e, b) - max(s, a)) for s, e in intervals) / 1000
        out.append({"date": d0.strftime("%Y-%m-%d"), "hours": round(secs / 3600, 2)})
    return out


def range_days(start: datetime, stop: datetime) -> int:
    return max(1, math.ceil((stop - start).total_seconds() / 86400))


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
