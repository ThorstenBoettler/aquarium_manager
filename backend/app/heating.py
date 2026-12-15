"""Temperaturgeführte Heizung: schaltet das Gerät mit der Rolle Heizstab nach der Solltemperatur.

Regel (Zweipunktregler mit Schaltabstand): unter Soll − Abstand an, über Soll + Abstand aus, dazwischen bleibt der
Zustand. Mindestlaufzeit und Mindestpause schonen das Relais. Sicherheit geht immer vor:
- kein frischer Messwert (Sensor oder InfluxDB weg): Heizstab aus, Alarm, Regelung wartet auf neue Werte;
- Ausfall laut Sensorüberwachung (sensor_watch.py, ab 2.27.0): je nach temperature_source.on_fault Heizstab an und
  seinem eingebauten Regler/Begrenzer überlassen (Laufzeitlimit ruht) oder aus;
- Heizstab länger als erlaubt am Stück an: aus, Alarm und Sperre (nach einem Wasserwechsel gilt ein höheres Limit);
- die Sicherheitsabschaltung bei Übertemperatur (failsafe.py) läuft im selben Takt mit.
Manuelles Schalten (App oder von außen) pausiert die Regelung für eine einstellbare Zeit. Solange der
Wasserwechsel-Modus läuft, greift die Regelung nicht ein (wie beim Pumpenplan), während der Fütterung nur dann nicht,
wenn der Heizstab dafür markiert ist (modes.py).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timezone

from . import temperature, watchdog
from .config import get_config
from .controls import Blocked, get_controls
from .failsafe import get_failsafe

log = logging.getLogger("aquarium.heating")
SOURCE = "regelung"  # Quelle im Schaltprotokoll


def last_waterchange() -> float | None:
    """Zeitpunkt (epoch s) des zuletzt eingetragenen Wasserwechsels."""
    from sqlalchemy import func, select

    from .db import WaterChange, session

    with session() as s:
        t = s.scalar(select(func.max(WaterChange.time)))
    return t.replace(tzinfo=timezone.utc).timestamp() if t else None


class Heating:
    def __init__(self) -> None:
        self.state = "off"          # off | unknown | no_data | sensor | locked | failsafe | pause | waterchange | feeding | heating | idle
        self.temp: float | None = None
        self.temp_at: int | None = None   # ms
        self.no_data_since: float | None = None
        self.pause_until: float | None = None
        self.pause_scene: str | None = None  # Pause kommt von dieser Szene (statt von Hand)
        self.lock: dict | None = None     # {"since": s, "run_min": n, "limit_min": n}
        self.limit_min: int | None = None
        self.extended = False             # erhöhtes Laufzeitlimit nach Wasserwechsel aktiv
        self.on_since: float | None = None
        self._seen: tuple[str, bool] | None = None
        self._wc_db: tuple[float, float | None] = (0.0, None)  # (abgefragt um, Zeitpunkt)
        self.source = "influx"            # Herkunft des Messwerts: influx | iobroker (Ersatzquelle) | shelly (direkt)
        self.fault: str | None = None     # Sensorausfall (Ursache), solange er besteht
        self.runtime_from: float | None = None  # Laufzeit erst ab hier zählen (Ende eines Sensorausfalls)
        self._saved: dict | None = None   # zuletzt gespeicherte Sperre/Pause

    # ------------------------------------------------------------------ Sperre und Pause überstehen einen Neustart
    def _persisted(self) -> dict:
        return {"lock": self.lock, "pause_until": self.pause_until, "pause_scene": self.pause_scene}

    def load_state(self) -> None:
        from .db import get_setting

        try:
            data = json.loads(get_setting("heating_state") or "{}")
        except ValueError:
            data = {}
        self.lock = data.get("lock") or None
        until = data.get("pause_until")
        if until and until > time.time():
            self.pause_until, self.pause_scene = until, data.get("pause_scene")
        if self.lock or self.pause_until:
            log.info("Heizungsregelung: Sperre/Pause vom letzten Lauf übernommen")
        self._saved = self._persisted()

    def save_state(self) -> None:
        from .db import set_setting

        state = self._persisted()
        set_setting("heating_state", json.dumps(state))
        self._saved = state

    # ------------------------------------------------------------------ Eingriffe von außen
    def note_change(self, key: str, on: bool, source: str, now: float | None = None) -> None:
        """Vom Schaltprotokoll: wer den Heizstab selbst schaltet, pausiert die Regelung."""
        cfg = get_config()
        if key != cfg.heater_key() or source not in ("app", "extern"):
            return
        self.pause_until = (now or time.time()) + cfg.heating.manual_pause_min * 60
        self.pause_scene = None
        log.info("Heizstab manuell %s (%s): Regelung pausiert %s min", "an" if on else "aus", source,
                 cfg.heating.manual_pause_min)

    def resume(self) -> None:
        """Pause beenden und Sperre nach zu langer Laufzeit aufheben."""
        self.pause_until, self.pause_scene = None, None
        if self.lock:
            log.info("Sperre der Heizungsregelung von Hand aufgehoben")
        self.lock = None

    # ------------------------------------------------------------------ Hilfen
    def _since(self, key: str, on: bool, now: float) -> float:
        """Seit wann der Heizstab im aktuellen Zustand ist (ioBroker-Zeitstempel, sonst eigene Beobachtung)."""
        lc = get_controls().changed.get(key)
        if self._seen != (key, on):
            self._seen = (key, on)
            self.on_since = lc / 1000 if lc else now
        elif lc and lc / 1000 > (self.on_since or 0):
            self.on_since = lc / 1000
        return min(self.on_since or now, now)

    async def _wc_time(self, now: float) -> float | None:
        at, value = self._wc_db
        if now - at > 300:  # höchstens alle 5 Minuten in der Datenbank nachsehen
            try:
                value = await asyncio.to_thread(last_waterchange)
            except Exception:  # noqa: BLE001
                log.debug("Wasserwechsel nicht lesbar", exc_info=True)
            self._wc_db = (now, value)
        return value

    def note_waterchange(self) -> None:
        """Neuer Wasserwechsel eingetragen: beim nächsten Durchlauf neu nachsehen."""
        self._wc_db = (0.0, None)

    async def limit(self, now: float) -> tuple[int, bool]:
        """Erlaubte Laufzeit am Stück (Minuten) und ob das erhöhte Limit nach einem Wasserwechsel gilt."""
        hc = get_config().heating
        ctl = get_controls()
        window = hc.waterchange_window_h * 3600
        recent = bool(ctl.wc_active)
        if not recent and window and ctl.wc_active is False and ctl.wc_changed:
            recent = now - ctl.wc_changed / 1000 < window  # Modus kürzlich beendet
        if not recent and window:
            t = await self._wc_time(now)
            recent = t is not None and now - t < window
        if recent and hc.waterchange_max_on_min > hc.max_on_min:
            return hc.waterchange_max_on_min, True
        return hc.max_on_min, False

    async def _switch(self, key: str, on: bool, why: str) -> None:
        log.info("Heizungsregelung: Heizstab %s (%s)", "an" if on else "aus", why)
        try:
            await get_controls().set_device(key, on, source=SOURCE)
        except Blocked:
            pass  # Sicherheitsabschaltung aktiv
        except Exception as e:  # noqa: BLE001 - nächster Durchlauf versucht es erneut
            log.warning("Heizungsregelung konnte den Heizstab nicht schalten: %s", e)

    # ------------------------------------------------------------------ Regelung
    async def regulate(self, last: tuple[int, float] | None, now: float | None = None, fault: str | None = None) -> None:
        now = now or time.time()
        cfg = get_config()
        hc = cfg.heating
        target = cfg.temperature_limits.target
        key = cfg.heater_key()
        if self.fault and not fault:
            self.runtime_from = now  # Während des Ausfalls lief der Heizstab ggf. dauerhaft: Laufzeit neu zählen
        self.fault = fault
        if last:
            self.temp, self.temp_at = round(last[1], 2), last[0]
        if not key or target is None:
            self.state, self.lock, self.pause_until, self.no_data_since = "off", None, None, None
            return
        ctl = get_controls()
        on = ctl.on.get(key)
        self.limit_min, self.extended = await self.limit(now)
        if on is None:
            self.state = "unknown"  # ioBroker nicht erreichbar: nichts schalten
            return
        since = self._since(key, on, now)
        since_run = max(since, self.runtime_from or 0.0)  # für das Laufzeitlimit

        # 0. Sensor ausgefallen (Sensorüberwachung): der Wert gilt nicht
        if fault:
            await self._sensor_fault(key, on, now, cfg.temperature_source.on_fault)
            return

        # 1. Kein frischer Messwert: aus und warten
        fresh = last is not None and (now - last[0] / 1000) / 60 <= hc.no_data_min
        if not fresh:
            if self.no_data_since is None:
                log.warning("Heizungsregelung: kein aktueller Temperaturwert, Heizstab bleibt aus")
            self.no_data_since = self.no_data_since or now
            self.state = "no_data"
            if on:
                await self._switch(key, False, "kein Messwert")
            return
        self.no_data_since = None
        temp = last[1]  # type: ignore[index]

        # 2. Zu lange am Stück an: aus und sperren
        run_min = (now - since_run) / 60 if on else 0.0
        if on and run_min >= self.limit_min:
            if not self.lock:
                log.warning("Heizstab läuft seit %d min (Limit %d min): aus und gesperrt", run_min, self.limit_min)
                self.lock = {"since": now, "run_min": int(run_min), "limit_min": self.limit_min}
            self.pause_until = None
            self.state = "locked"
            await self._switch(key, False, "Laufzeit überschritten")
            return
        paused = self.pause_until is not None and now < self.pause_until
        if not paused:
            self.pause_until = None
        if self.lock:
            retry = hc.retry_after_min and now - self.lock["since"] >= hc.retry_after_min * 60
            if temp >= target or retry:
                log.info("Sperre der Heizungsregelung aufgehoben (%s)", "Soll erreicht" if temp >= target else "neuer Versuch")
                self.lock = None
            elif not paused:
                self.state = "locked"
                if on:
                    await self._switch(key, False, "gesperrt")
                return

        # 3. Sicherheitsabschaltung, Pause, Wasserwechsel: nicht eingreifen
        fs = get_failsafe()
        if fs.blocks(key):
            self.state = "failsafe"
            return
        if paused:
            self.state = "pause"
            return
        if ctl.wc_active:
            self.state = "waterchange"
            return
        from . import modes

        hold = modes.reason(f"dev:{key}")
        if hold:  # Heizstab ist für die Fütterung markiert: die Regelung wartet bis zum Ende
            self.state = hold
            return

        # 4. Zweipunktregelung mit Schaltabstand, Mindestlaufzeit und Mindestpause
        want = on
        if not on and temp < target - hc.hysteresis_c and now - since >= hc.min_off_min * 60:
            want = True
        elif on and temp > target + hc.hysteresis_c and now - since >= hc.min_on_min * 60:
            want = False
        if want != on:
            await self._switch(key, want, f"{temp:.2f} °C, Soll {target:g} °C")
        self.state = "heating" if want else "idle"

    async def _sensor_fault(self, key: str, on: bool, now: float, mode: str) -> None:
        """Sensorausfall: Regelung ruht. thermostat = Heizstab an, sein eingebauter Regler/Begrenzer übernimmt
        (das Laufzeitlimit ruht, eine Sperre bleibt gespeichert); off = Heizstab aus. Sicherheitsabschaltung, Pause
        nach Schalten von Hand und Wasserwechsel/Fütterung gehen vor."""
        self.no_data_since = None
        from . import modes

        hold = modes.reason(f"dev:{key}")
        if get_failsafe().blocks(key):
            self.state = "failsafe"
        elif self.pause_until is not None and now < self.pause_until:
            self.state = "pause"
        elif get_controls().wc_active:
            self.state = "waterchange"
        elif hold:
            self.state = hold
        else:
            self.state = "sensor"
            want = mode == "thermostat"
            if on != want:
                await self._switch(key, want, "Sensorausfall, Heizstab regelt selbst" if want else "Sensorausfall")

    async def tick(self) -> None:
        """Ein Durchlauf: Messwert einmal lesen, dann Sicherheitsabschaltung und Regelung."""
        cfg = get_config()
        reading = await temperature.current()
        if reading.influx_error and reading.point is None:
            log.warning("Temperatur nicht lesbar: %s", reading.influx_error)
        last, self.source = reading.point, reading.source
        if cfg.failsafe.enabled and cfg.failsafe_device() in cfg.devices:
            await get_failsafe().tick(last, reading.fault)
        await self.regulate(last, fault=reading.fault)
        if self._persisted() != self._saved:
            try:
                await asyncio.to_thread(self.save_state)
            except Exception:  # noqa: BLE001 - nächster Durchlauf versucht es erneut
                log.warning("Sperre/Pause der Heizungsregelung nicht gespeichert", exc_info=True)

    async def run(self) -> None:
        try:
            await asyncio.to_thread(self.load_state)
        except Exception:  # noqa: BLE001
            log.warning("Sperre/Pause der Heizungsregelung nicht lesbar", exc_info=True)
        await asyncio.sleep(5)  # erst den ersten Status von ioBroker abwarten
        cfg = get_config()
        if cfg.failsafe.enabled and cfg.failsafe_device() not in cfg.devices:
            log.error("Failsafe: Gerät %s nicht in devices – Failsafe inaktiv", cfg.failsafe_device())
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001
                log.exception("Heizungsregelung: Durchlauf fehlgeschlagen")
            watchdog.beat("heating")
            fs = get_config().failsafe
            await asyncio.sleep(max(5, min(get_config().heating.interval_s, fs.interval_s if fs.enabled else 300)))

    # ------------------------------------------------------------------ Anzeige
    def snapshot(self) -> dict | None:
        cfg = get_config()
        key = cfg.heater_key()
        if not key or cfg.temperature_limits.target is None:
            return None
        hc = cfg.heating
        ctl = get_controls()
        on = ctl.on.get(key)
        now = time.time()
        lock = None
        if self.lock:
            retry_at = self.lock["since"] + hc.retry_after_min * 60 if hc.retry_after_min else None
            lock = {"since": int(self.lock["since"] * 1000), "run_min": self.lock["run_min"],
                    "limit_min": self.lock["limit_min"], "retry_at": int(retry_at * 1000) if retry_at else None}
        return {
            "device": key, "name": cfg.devices[key].name, "on": on, "state": self.state,
            "target": cfg.temperature_limits.target, "hysteresis": hc.hysteresis_c, "pause_min": hc.manual_pause_min,
            "temp": round(self.temp, 1) if self.temp is not None else None, "temp_at": self.temp_at,
            "source": self.source,
            "pause_until": int(self.pause_until * 1000) if self.pause_until and self.pause_until > now else None,
            "pause_scene": self.pause_scene if self.pause_until and self.pause_until > now else None,
            "lock": lock,
            "on_since": int(max(self.on_since, self.runtime_from or 0) * 1000) if on and self.on_since else None,
            "limit_min": self.limit_min or hc.max_on_min, "extended": self.extended,
            "no_data_since": int(self.no_data_since * 1000) if self.no_data_since else None,
            "sensor": self.fault, "on_fault": cfg.temperature_source.on_fault,
        }


async def periods(start: datetime, stop: datetime) -> list[list[int]]:
    """Heizphasen [[an_ms, aus_ms], ...] im Zeitraum (aus dem Schaltprotokoll bzw. ioBroker-Log)."""
    from . import statelog
    from .events import build_intervals

    key = get_config().heater_key()
    if not key:
        return []
    ctl = get_controls()
    stop = min(stop, datetime.now(timezone.utc))
    s_ms, e_ms = int(start.timestamp() * 1000), int(stop.timestamp() * 1000)
    if e_ms <= s_ms:
        return []
    on_before = (await ctl.store.states_before(start)).get(key, False)
    evs = await ctl.store.query(start, stop, key)
    if statelog.has_state(key):
        try:
            b, trans = await statelog.transitions(key, start, stop)
            evs, on_before = [{"t": t, "on": on} for t, on in trans], bool(b)
        except Exception as e:  # noqa: BLE001
            log.warning("ioBroker-Log für den Heizstab nicht lesbar, nutze Protokoll der App: %s", e)
    return [[max(a, s_ms), b] for a, b in build_intervals(evs, on_before, s_ms, e_ms)]


async def on_seconds(start: datetime, stop: datetime) -> int | None:
    """Heizzeit im Zeitraum in Sekunden (None ohne Heizstab)."""
    if not get_config().heater_key():
        return None
    return int(sum(b - a for a, b in await periods(start, stop)) / 1000)


def day_start(now: datetime | None = None) -> datetime:
    from zoneinfo import ZoneInfo

    tz = ZoneInfo(get_config().app.timezone)
    local = (now or datetime.now(timezone.utc)).astimezone(tz)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


_heating: Heating | None = None


def get_heating() -> Heating:
    global _heating
    if _heating is None:
        _heating = Heating()
    return _heating

