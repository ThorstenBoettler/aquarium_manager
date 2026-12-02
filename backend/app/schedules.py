"""Lichtzeitpläne: Soll-Zustand berechnen und mit dem Ist-Zustand abgleichen."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .config import get_config
from .controls import get_controls
from .db import Schedule, session

log = logging.getLogger("aquarium.scheduler")


# ------------------------------------------------- reine Logik (ohne I/O)
def _t(hhmm: str) -> time:
    return time(int(hhmm[:2]), int(hhmm[3:5]))


def _span(day: date, start: str, end: str) -> tuple[datetime, datetime]:
    s = datetime.combine(day, _t(start))
    e = datetime.combine(day, _t(end))
    if e <= s:  # über Mitternacht
        e += timedelta(days=1)
    return s, e


def is_active(schedules: list[Schedule], now: datetime) -> bool:
    """now = lokale Zeit ohne Zeitzone. Slots über Mitternacht zählen zum Starttag."""
    for sc in schedules:
        if not sc.enabled:
            continue
        days = sc.day_list
        for offset in (0, -1):
            day = now.date() + timedelta(days=offset)
            if day.weekday() not in days:
                continue
            for sl in sc.slots:
                s, e = _span(day, sl.start, sl.end)
                if s <= now < e:
                    return True
    return False


def today_intervals(schedules: list[Schedule], now: datetime) -> list[list[int]]:
    """Zusammengefasste An-Zeiten des heutigen Tags in Minuten seit 0 Uhr."""
    midnight = datetime.combine(now.date(), time(0))
    raw: list[tuple[int, int]] = []
    for sc in schedules:
        if not sc.enabled:
            continue
        for offset in (0, -1):
            day = now.date() + timedelta(days=offset)
            if day.weekday() not in sc.day_list:
                continue
            for sl in sc.slots:
                s, e = _span(day, sl.start, sl.end)
                a = max(0, int((s - midnight).total_seconds() // 60))
                b = min(1440, int((e - midnight).total_seconds() // 60))
                if b > a:
                    raw.append((a, b))
    merged: list[list[int]] = []
    for a, b in sorted(raw):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


def next_change(schedules: list[Schedule], now: datetime) -> tuple[datetime, bool] | None:
    current = is_active(schedules, now)
    candidates: set[datetime] = set()
    for sc in schedules:
        if not sc.enabled:
            continue
        for offset in range(-1, 9):
            day = now.date() + timedelta(days=offset)
            if day.weekday() not in sc.day_list:
                continue
            for sl in sc.slots:
                s, e = _span(day, sl.start, sl.end)
                candidates.update(t for t in (s, e) if t > now)
    for t in sorted(candidates):
        state = is_active(schedules, t)
        if state != current:
            return t, state
    return None


# ----------------------------------------------------------- Dienst
class Scheduler:
    def __init__(self) -> None:
        self.cfg = get_config()
        self.tz = ZoneInfo(self.cfg.app.timezone)
        self.last_desired: dict[str, bool] = {}
        self.override: set[str] = set()
        self.status: dict[str, dict] = {}

    def local_now(self) -> datetime:
        return datetime.now(self.tz).replace(tzinfo=None, microsecond=0)

    def load(self) -> dict[str, list[Schedule]]:
        with session() as s:
            rows = list(s.scalars(select(Schedule).order_by(Schedule.id)))
        out: dict[str, list[Schedule]] = {}
        for r in rows:
            out.setdefault(r.device_key, []).append(r)
        return out

    def note_change(self, key: str, on: bool, source: str) -> None:
        """Vom Protokoll aufgerufen: manuelles Schalten übersteuert den Zeitplan bis zum nächsten Schaltpunkt."""
        if key not in self.last_desired:
            return
        if source == "app" or (source == "extern" and self.cfg.scheduler.external_overrides):
            self.override.add(key)
            self.status.setdefault(key, {})["override"] = True

    def compute_status(self) -> dict[str, tuple[bool, list[Schedule]]]:
        """Aktualisiert Status/Anzeige und gibt für jedes Gerät mit aktiven Zeitplänen den Soll-Zustand zurück."""
        now = self.local_now()
        by_dev = self.load()
        desired: dict[str, tuple[bool, list[Schedule]]] = {}
        self.status = {}
        for key, dev in self.cfg.devices.items():
            scheds = by_dev.get(key, [])
            if not dev.schedulable or not any(sc.enabled for sc in scheds):
                self.last_desired.pop(key, None)
                self.override.discard(key)
                continue
            want = is_active(scheds, now)
            if self.last_desired.get(key) != want:  # Schaltpunkt erreicht: Übersteuerung endet
                self.override.discard(key)
            self.last_desired[key] = want
            nxt = next_change(scheds, now)
            self.status[key] = {
                "desired": want,
                "override": key in self.override,
                "next_change": int(nxt[0].replace(tzinfo=self.tz).timestamp() * 1000) if nxt else None,
                "next_state": nxt[1] if nxt else None,
                "today": today_intervals(scheds, now),
                "now_min": now.hour * 60 + now.minute,
            }
            desired[key] = (want, scheds)
        return desired

    async def tick(self) -> None:
        ctl = get_controls()
        desired = await asyncio.to_thread(self.compute_status)
        for key, (want, _) in desired.items():
            actual = ctl.on.get(key)
            if actual is None or actual == want or key in self.override:
                continue
            log.info("Zeitplan: %s -> %s", key, "an" if want else "aus")
            try:
                await ctl.set_device(key, want, source="zeitplan")
            except Exception as e:  # noqa: BLE001 - nächster Durchlauf versucht es erneut
                log.warning("Zeitplan konnte %s nicht schalten: %s", key, e)

    async def run(self) -> None:
        await asyncio.sleep(3)  # erst den ersten Status von ioBroker abwarten
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001
                log.exception("Zeitplan-Abgleich fehlgeschlagen")
            await asyncio.sleep(max(5, self.cfg.scheduler.interval_s))


_scheduler: Scheduler | None = None


def get_scheduler() -> Scheduler:
    global _scheduler
    if _scheduler is None:
        _scheduler = Scheduler()
    return _scheduler
