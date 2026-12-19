"""Lichtzeitpläne: Soll-Zustand berechnen und mit dem Ist-Zustand abgleichen."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .config import get_config
from .controls import get_controls
from . import pump_plan, smartdrift_plan, watchdog
from .db import PumpProfile, Schedule, get_setting, session, set_setting

log = logging.getLogger("aquarium.scheduler")
SOURCE_SETTING = "pump_schedule_source"  # Zeitplan der Strömungspumpe: "app" (Pumpenplan der App) oder "pump" (SmartDrift)
COPY_SETTING = "pump_schedule_copy"      # Kopie des zuletzt gelesenen Zeitplans der SmartDrift (landet in der Sicherung)


# ------------------------------------------------- reine Logik (ohne I/O)
def _t(hhmm: str) -> time:
    return time(int(hhmm[:2]), int(hhmm[3:5]))


@lru_cache(maxsize=1024)
def _sun(day: date, lat: float, lon: float, tz: str) -> tuple[datetime, datetime] | None:
    from astral import LocationInfo
    from astral.sun import sun

    try:
        s = sun(LocationInfo("a", "a", tz, lat, lon).observer, date=day, tzinfo=ZoneInfo(tz))
    except ValueError:  # Polartag/-nacht: kein Auf-/Untergang
        return None
    return s["sunrise"].replace(tzinfo=None), s["sunset"].replace(tzinfo=None)


def sun_times(day: date) -> tuple[datetime, datetime] | None:
    """Sonnenauf- und -untergang des Tages in lokaler Zeit (ohne Zeitzone) oder None ohne Standort."""
    cfg = get_config()
    loc = cfg.location
    if not loc.set:
        return None
    return _sun(day, loc.latitude, loc.longitude, cfg.app.timezone)  # type: ignore[arg-type]


def _resolve(day: date, mode: str | None, fixed: str, offset: int | None) -> datetime | None:
    if not mode or mode == "fixed":
        return datetime.combine(day, _t(fixed))
    st = sun_times(day)
    if not st:
        return None
    return (st[0] if mode == "sunrise" else st[1]) + timedelta(minutes=offset or 0)


def _span(day: date, sl) -> tuple[datetime, datetime] | None:  # noqa: ANN001
    s = _resolve(day, getattr(sl, "start_mode", None), sl.start, getattr(sl, "start_offset", 0))
    e = _resolve(day, getattr(sl, "end_mode", None), sl.end, getattr(sl, "end_offset", 0))
    if s is None or e is None:
        return None
    if e <= s:  # über Mitternacht
        e += timedelta(days=1)
    return s, e


def _spans(day: date, sl) -> list[tuple[datetime, datetime]]:  # noqa: ANN001
    """An-Zeiten eines Zeitfensters: das ganze Fenster oder bei Intervall die einzelnen Einschaltphasen.

    Die Phasen beginnen am Fensteranfang und wiederholen sich alle interval_every Minuten; die letzte endet
    spätestens mit dem Fenster. Fenster mit gleichem Start und Ende (nur bei Intervall erlaubt) gehen über 24 Stunden.
    """
    span = _span(day, sl)
    if not span:
        return []
    on, every = getattr(sl, "interval_on", None), getattr(sl, "interval_every", None)
    if not on or not every or on >= every:
        return [span]
    start, end = span
    step, dur = timedelta(minutes=every), timedelta(minutes=on)
    out: list[tuple[datetime, datetime]] = []
    t = start
    while t < end:
        out.append((t, min(t + dur, end)))
        t += step
    return out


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
                if any(a <= now < b for a, b in _spans(day, sl)):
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
                for span in _spans(day, sl):
                    a = max(0, int((span[0] - midnight).total_seconds() // 60))
                    b = min(1440, int((span[1] - midnight).total_seconds() // 60))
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
                for span in _spans(day, sl):
                    candidates.update(t for t in span if t > now)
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
        self.pump_last: int | None = None
        self.pump_override = False
        self.pump_status: dict | None = None
        # Betrieb „Pumpe“ (2.31.0): die SmartDrift fährt ihren eigenen Zeitplan
        self._source: str | None = None
        self.dev_override_until: datetime | None = None  # von Hand übersteuert bis (lokal)
        self.dev_override = False
        self._timer_seen: bool | None = None  # Zeitplan beim letzten Abgleich an (None = gerade nicht maßgeblich)
        self.dev_status: dict | None = None
        self._copy_key: tuple | None = None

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

    def load_pump(self) -> list[PumpProfile]:
        with session() as s:
            return list(s.scalars(select(PumpProfile).order_by(PumpProfile.id)))

    # ----------------------------------------------- Zeitplan von App oder Pumpe
    def source(self) -> str:
        """„pump“, wenn die SmartDrift ihren eigenen Zeitplan fährt (nur bei Ansteuerung über den Adapter), sonst „app“."""
        pump = self.cfg.pump
        if not pump or pump.interface != "smartdrift":
            return "app"
        if self._source is None:
            self._source = "pump" if get_setting(SOURCE_SETTING) == "pump" else "app"
        return self._source

    def device_mode(self) -> bool:
        return self.source() == "pump"

    def set_source(self, value: str) -> None:
        set_setting(SOURCE_SETTING, value)
        self._source = value
        self.dev_override, self.dev_override_until, self._timer_seen = False, None, None
        self.pump_last, self.pump_override = None, False

    def pump_planned(self) -> bool:
        """Folgt die Pumpe einem Plan (App-Pumpenplan oder Zeitplan der Pumpe)? Dann stellt der Plan sie nach
        Wasserwechsel, Fütterung und Szenen wieder her, nicht der vorherige Wert."""
        return self.pump_status is not None or self.device_mode()

    def release_pump(self) -> None:
        """Übersteuerung beenden: der Plan übernimmt beim nächsten Abgleich."""
        if self.pump_status is not None:
            self.pump_override = False
            self.pump_status["override"] = False
        self.dev_override, self.dev_override_until = False, None

    def _device_entries(self) -> list | None:
        from .controls import get_controls

        st = get_controls().pump_device
        return st.slots if st is not None else None

    def set_device_override(self) -> None:
        """Von Hand verstellt: übersteuert den Zeitplan der Pumpe bis zum nächsten Eintrag."""
        now = self.local_now()
        nxt = smartdrift_plan.next_change(self._device_entries() or [], now)
        self.dev_override = True
        self.dev_override_until = nxt[0] if nxt else datetime.combine(now.date() + timedelta(days=1), time(0))
        self._timer_seen = None

    def note_pump_change(self, percent: float, source: str) -> None:
        """Drehzahl manuell verstellt: übersteuert den Pumpenplan bis zum nächsten Schritt (bzw. im Betrieb „Pumpe“
        den Zeitplan der Pumpe bis zum nächsten Eintrag). „wave“ = Modus/Frequenz in der App verstellt."""
        if self.device_mode():
            from .controls import get_controls

            st = get_controls().pump_device
            if source == "extern" and (st is None or st.timer):
                return  # die Pumpe fährt ihren Zeitplan: dessen Wechsel sind kein Eingriff von außen
            if source in ("app", "wave") or (source == "extern" and self.cfg.scheduler.external_overrides):
                self.set_device_override()
            return
        if self.pump_status is None or source == "wave":
            return
        if source == "app" or (source == "extern" and self.cfg.scheduler.external_overrides):
            self.pump_override = True
            self.pump_status["override"] = True

    def compute_pump(self) -> int | None:
        """Aktualisiert den Pumpen-Status für die Anzeige und gibt die Soll-Drehzahl zurück (None = kein aktiver Plan)."""
        pump = self.cfg.pump
        if self.device_mode():  # die App-Pumpenpläne ruhen, solange der Zeitplan der Pumpe gilt
            self.pump_status, self.pump_last, self.pump_override = None, None, False
            return None
        profiles = self.load_pump() if pump else []
        now = self.local_now()
        want = pump_plan.pump_percent(profiles, now) if pump and any(p.enabled for p in profiles) else None
        if want is None:
            self.pump_status, self.pump_last, self.pump_override = None, None, False
            return None
        want = pump.clamp(want)  # type: ignore[union-attr]  # SmartDrift: 1–29 % läuft als 30 %
        if self.pump_last != want:  # nächster Schritt erreicht: Übersteuerung endet
            self.pump_override = False
        self.pump_last = want
        nxt = pump_plan.next_pump_change(profiles, now)
        self.pump_status = {
            "desired": want, "override": self.pump_override, "now_min": now.hour * 60 + now.minute,
            "next_change": int(nxt[0].replace(tzinfo=self.tz).timestamp() * 1000) if nxt else None,
            "next_percent": nxt[1] if nxt else None,
            "curve": pump_plan.day_curve(profiles, now),
        }
        return want

    def compute_status(self) -> dict[str, tuple[bool, list[Schedule]]]:
        """Aktualisiert Status/Anzeige und gibt für jedes Gerät mit aktiven Zeitplänen den Soll-Zustand zurück."""
        now = self.local_now()
        by_dev = self.load()
        desired: dict[str, tuple[bool, list[Schedule]]] = {}
        self.status = {}
        for key, dev in self.cfg.devices.items():
            scheds = by_dev.get(key, [])
            # Der Heizstab der Temperaturregelung folgt keinem Zeitplan
            if not dev.schedulable or key == self.cfg.heater_key() or not any(sc.enabled for sc in scheds):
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
        from . import modes
        from .scenes import held

        ctl = get_controls()
        desired = await asyncio.to_thread(self.compute_status)
        hold = held() | modes.held()  # Szenen mit Dauer, Wasserwechsel und Fütterung halten ihre Geräte
        for key, (want, _) in desired.items():
            actual = ctl.on.get(key)
            if actual is None or actual == want or key in self.override or f"dev:{key}" in hold:
                continue  # Szene mit Dauer bzw. Modus hält das Gerät: erst nach dem Ende wieder nach Plan
            log.info("Zeitplan: %s -> %s", key, "an" if want else "aus")
            try:
                await ctl.set_device(key, want, source="zeitplan")
            except Exception as e:  # noqa: BLE001 - nächster Durchlauf versucht es erneut
                log.warning("Zeitplan konnte %s nicht schalten: %s", key, e)

    def compute_device(self) -> dict | None:
        """Status des Zeitplans der SmartDrift für die Anzeige (auch im Betrieb „App“, zum Vorbereiten)."""
        pump = self.cfg.pump
        if not pump or pump.interface != "smartdrift":
            self.dev_status = None
            return None
        ctl = get_controls()
        st = ctl.pump_device
        now = self.local_now()
        if self.dev_override and self.dev_override_until and now >= self.dev_override_until:
            self.dev_override, self.dev_override_until = False, None  # nächster Eintrag erreicht
        entries = st.slots if st is not None else None
        out: dict = {"mode": self.source(), "connected": bool(st and st.connected), "timer": bool(st and st.timer),
                     "readable": entries is not None, "override": self.dev_override,
                     "override_until": self._ms(self.dev_override_until) if self.dev_override else None,
                     "now_min": now.hour * 60 + now.minute}
        if entries is not None:
            cur = smartdrift_plan.entry_at(entries, now.hour * 60 + now.minute)
            nxt = smartdrift_plan.next_change(entries, now)
            out.update({
                "count": len(entries), "slots": [e.view() for e in entries],
                "steps": smartdrift_plan.steps_from_entries(entries),
                "gaps": [[a, b] for a, b in smartdrift_plan.gaps(entries)] if entries else [],
                "empty": not entries, "curve": smartdrift_plan.curve(entries),
                "now": cur.view(), "next": {**nxt[1].view(), "at": self._ms(nxt[0])} if nxt else None,
            })
            self._keep_copy(entries)
        self.dev_status = out
        return out

    def _ms(self, local: datetime | None) -> int | None:
        return int(local.replace(tzinfo=self.tz).timestamp() * 1000) if local else None

    def _keep_copy(self, entries: list) -> None:
        """Kopie des Plans in der Datenbank (für die Sicherung und zum Wiederherstellen, wenn die Pumpe ihn verliert)."""
        k = smartdrift_plan.key(entries)
        if not entries or k == self._copy_key:
            return
        import json

        self._copy_key = k
        try:
            if get_setting(COPY_SETTING) != (text := json.dumps(smartdrift_plan.to_slots(entries))):
                set_setting(COPY_SETTING, text)
        except Exception:  # noqa: BLE001 - die Kopie ist nur ein Extra
            log.warning("Kopie des Pumpen-Zeitplans nicht gespeichert", exc_info=True)

    def saved_copy(self) -> list[dict] | None:
        import json

        try:
            data = json.loads(get_setting(COPY_SETTING) or "null")
        except ValueError:
            return None
        return data if isinstance(data, list) and data else None

    def device_brief(self) -> dict | None:
        """Kurzfassung für Steuerung und Übersicht (nur im Betrieb „Pumpe“)."""
        st = self.dev_status
        if not self.device_mode() or not st:
            return None
        dev = get_controls().pump_device
        out = {k: st.get(k) for k in ("now", "next", "empty", "gaps")}
        # Ein/Aus und Übersteuerung ändern sich zwischen zwei Abgleichen (Schalten von Hand): immer der Stand von jetzt
        out.update(timer=bool(dev and dev.timer), connected=bool(dev and dev.connected), override=self.dev_override,
                   override_until=self._ms(self.dev_override_until) if self.dev_override else None, hold=self.pump_hold())
        return out

    def pump_hold(self) -> str | None:
        """Warum die App die Pumpe gerade nicht nach Plan stellt (Fütterung, Wasserwechsel, Szene, Programm)."""
        from . import modes
        from .scenes import held

        ctl = get_controls()
        if ctl.pump_program():
            return "program"
        if ctl.feed_active or ctl.wc_active or modes.reason("pump"):
            return "mode"
        if "pump" in held():
            return "scene"
        return None

    async def _tick_device(self) -> None:
        """Betrieb „Pumpe“: nach einer Übersteuerung den Zeitplan der Pumpe wieder einschalten."""
        ctl = get_controls()
        status = await asyncio.to_thread(self.compute_device)
        st = ctl.pump_device
        if status is None or st is None or not st.connected:
            return
        if self.pump_hold() or self.dev_override:
            self._timer_seen = None  # Fütterung, Szene, Programm bzw. Übersteuerung erklären einen ausgeschalteten Zeitplan
            return
        if st.timer:
            self._timer_seen = True
            return
        if self._timer_seen and self.cfg.scheduler.external_overrides:
            # eben lief er noch: in der Aqua-Medic-App oder in ioBroker ausgeschaltet
            log.info("Zeitplan der Pumpe von außen ausgeschaltet: übersteuert bis zum nächsten Eintrag")
            self.set_device_override()
            await asyncio.to_thread(self.compute_device)
            return
        if not st.slots:
            return  # leer (bzw. nicht lesbar): eingeschaltet stünde die Pumpe den ganzen Tag
        log.info("Zeitplan der Pumpe wird wieder eingeschaltet")
        try:
            await ctl.resume_schedule(source="zeitplan")
            self._timer_seen = True
        except Exception as e:  # noqa: BLE001 - nächster Durchlauf versucht es erneut
            log.warning("Zeitplan der Pumpe konnte nicht eingeschaltet werden: %s", e)
        await asyncio.to_thread(self.compute_device)

    async def tick_pump(self) -> None:
        if self.device_mode():
            await asyncio.to_thread(self.compute_pump)
            await self._tick_device()
            return
        ctl = get_controls()
        if self.cfg.pump and self.cfg.pump.interface == "smartdrift":
            await asyncio.to_thread(self.compute_device)  # Anzeige des Pumpen-Zeitplans zum Vorbereiten
        want = await asyncio.to_thread(self.compute_pump)
        speed = ctl.pump_speed
        if want is None or self.pump_override or speed is None or abs(speed - want) <= 1:
            return
        if ctl.feed_active or ctl.wc_active:
            return  # während Fütterung/Wasserwechsel nicht eingreifen; danach stellt der Plan die Drehzahl wieder her
        if ctl.pump_program():
            return  # Spülprogramm der SmartDrift läuft: danach stellt der Adapter zurück, dann gilt wieder der Plan
        from .scenes import held

        if "pump" in held():
            return  # eine Szene mit Dauer hält die Pumpe
        log.info("Pumpenplan: %s %% -> %s %%", round(speed), want)
        try:
            await ctl.set_speed(want, source="zeitplan")
        except Exception as e:  # noqa: BLE001 - nächster Durchlauf versucht es erneut
            log.warning("Pumpenplan konnte die Drehzahl nicht setzen: %s", e)

    async def run(self) -> None:
        await asyncio.sleep(3)  # erst den ersten Status von ioBroker abwarten
        from . import modes, scenes

        while True:
            try:
                await modes.tick()  # Wasserwechsel/Fütterung: Geräte aus bzw. zurück, verpasste Wechsel nachholen
            except Exception:  # noqa: BLE001
                log.exception("Abgleich Wasserwechsel/Fütterung fehlgeschlagen")
            try:
                await scenes.tick()  # Szenen beenden bzw. per Zeitplan auslösen
            except Exception:  # noqa: BLE001
                log.exception("Szenen-Abgleich fehlgeschlagen")
            try:
                await self.tick()
                await self.tick_pump()
            except Exception:  # noqa: BLE001
                log.exception("Zeitplan-Abgleich fehlgeschlagen")
            watchdog.beat("scheduler")
            await asyncio.sleep(max(5, self.cfg.scheduler.interval_s))


_scheduler: Scheduler | None = None


def get_scheduler() -> Scheduler:
    global _scheduler
    if _scheduler is None:
        _scheduler = Scheduler()
    return _scheduler
