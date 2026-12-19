"""Gerätesteuerung, Statusabfrage (Polling) und Schaltprotokoll."""
from __future__ import annotations
from .i18n import _

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from . import mode_runner, smartdrift, watchdog
from .config import get_config
from .events import (
    EventStore, InfluxEventStore, MemoryEventStore, build_intervals, range_days, split_by_day,
)
from .iobroker import Backend, DemoIoBroker, IoBroker

log = logging.getLogger("aquarium.controls")
FEEDING = "feeding"
WATERCHANGE = "waterchange"
RINSE = "rinse"  # Spülprogramm der SmartDrift (Schaltprotokoll wie Fütterung)
TIMER = "pump_timer"  # eigener Zeitplan der SmartDrift an/aus (Schaltprotokoll, ab 2.31.0)
RINSE_READ_S = 600  # Einstellungen des Spülprogramms (Instanz-Objekt) so oft neu lesen
PROGRAM_END_WAIT_S = 15  # so lange auf das Zurückstellen nach einem beendeten Programm warten


class Blocked(Exception):
    """Befehl wurde durch die Sicherheitsabschaltung abgelehnt."""


class Unavailable(Exception):
    """Befehl nicht möglich, weil das Gerät gerade nicht erreichbar ist (z. B. SmartDrift-Pumpe nicht verbunden)."""

ACTION_WINDOW_S = 30  # Statuswechsel bis 30 s nach einem App-Befehl gelten als "App"


def _bool(val: Any) -> bool | None:
    if val is None:
        return None
    if isinstance(val, str):
        return val.strip().lower() in ("true", "1", "on")
    return bool(val)


class Controls:
    def __init__(self) -> None:
        self.cfg = get_config()
        demo = self.cfg.app.demo
        self.io: Backend = DemoIoBroker() if demo else IoBroker()
        self.store: EventStore = MemoryEventStore() if demo else InfluxEventStore()
        self.on: dict[str, bool | None] = {}
        self.changed: dict[str, int | None] = {}
        self.pump_speed: float | None = None
        self.pump_device: smartdrift.Status | None = None  # Ansteuerung über den SmartDrift-Adapter
        self._pump_prev: float | None = None
        self._pump_action: tuple[float, str, int] | None = None
        self._program_seen: float = 0.0  # zuletzt ein Programm des SmartDrift-Adapters laufen gesehen
        self.rinse_settings: dict | None = None  # Leistung und Dauer des Spülprogramms (aus der Instanz)
        self._rinse_read: float = 0.0
        self._rinse_ends: int | None = None  # Ende des laufenden Spülens (ms), solange es läuft
        self._rinse_src: str | None = None   # Quelle des Starts, falls aus der App (für das Ende nach Ablauf)
        self.on_pump_change = None  # Hook (percent, source), vom Zeitplan gesetzt
        self.feed_active: bool | None = None
        self.feed_remaining: int | None = None
        self.wc_active: bool | None = None
        self.wc_changed: int | None = None
        self.wc_last_active: float | None = None  # zuletzt als aktiv gesehen (übersteht kurze ioBroker-Aussetzer)
        self.io_ok = False
        self.log_error: str | None = None
        self.updated = 0.0
        self._prev: dict[str, bool] = {}
        self._seeded = False
        self._actions: dict[str, tuple[float, str, bool, str | None, str | None]] = {}
        self._lock = asyncio.Lock()
        self.on_change = None  # Hook (key, on, source, user), in main.py gesetzt

    # ------------------------------------------------------------ Lesen
    def _ids(self) -> dict[str, str]:
        ids = {f"dev:{k}": d.switch_id for k, d in self.cfg.devices.items()}
        if self.cfg.pump and self.cfg.pump.interface == "smartdrift":
            for name, sid in smartdrift.ids(self.cfg.pump.smartdrift_instance).items():
                ids["pump:" + name] = sid
        elif self.cfg.pump:
            ids["pump"] = self.cfg.pump.speed_id
        if self.cfg.feeding:
            ids["feed_active"] = self.cfg.feeding.active_id
            ids["feed_remaining"] = self.cfg.feeding.remaining_id
            if self.cfg.feeding.managed:
                ids["feed_trigger"] = self.cfg.feeding.trigger_id
        if self.cfg.waterchange:
            ids["wc_active"] = self.cfg.waterchange.active_id
            if self.cfg.waterchange.managed:
                ids["wc_trigger"] = self.cfg.waterchange.trigger_id
        from .prices import KINDS, get_prices

        for kind in KINDS:
            if (pid := get_prices().source_id(kind)):
                ids["price:" + kind] = pid
        ts = self.cfg.temperature_source  # Sensorüberwachung: Online, Lebenszeichen, Wert (sensor_watch)
        if ts.monitored():
            for name, sid in (("online", ts.online_state), ("heartbeat", ts.heartbeat_state), ("temp", ts.fallback_state)):
                if sid:
                    ids["sensor:" + name] = sid
        return ids

    async def refresh(self) -> None:
        async with self._lock:
            ids = self._ids()
            if not ids:
                return
            states, reachable = await self.io.get_many(list(ids.values()))
            self.io_ok = reachable
            self.updated = time.time()
            from .sensor_watch import get_watch

            if not reachable:
                get_watch().note_unreachable()
                self._mark_unknown()
                mode_runner.apply_offline(self)  # steuert die App Fütterung/Wasserwechsel, gilt ihr Zustand weiter
                return
            get = lambda name: states.get(ids.get(name, ""))  # noqa: E731
            if self.cfg.temperature_source.monitored():
                get_watch().note_states(get("sensor:online"), get("sensor:heartbeat"), get("sensor:temp"))

            known: dict[str, bool] = {}
            for key in self.cfg.devices:
                st = get(f"dev:{key}")
                self.on[key] = _bool(st["val"]) if st else None
                self.changed[key] = st.get("lc") if st else None
                if self.on[key] is not None:
                    known[key] = self.on[key]  # type: ignore[assignment]
            if self.cfg.pump and self.cfg.pump.interface == "smartdrift":
                self.pump_device = smartdrift.parse({name: get("pump:" + name) for name in smartdrift.STATES})
                if self.pump_device.program:
                    self._program_seen = time.time()
                self.pump_speed = self.pump_device.speed
                self._detect_pump_change(self.pump_speed)
                if self.pump_device.found:
                    known[RINSE] = self.pump_device.program == smartdrift.RINSE
                    self._note_rinse(known[RINSE])
                if self.pump_device.found and self.pump_device.connected:
                    known[TIMER] = self.pump_device.timer
                    if TIMER not in self._actions and time.time() - self._program_seen < ACTION_WINDOW_S:
                        # Programm des Adapters schaltet den Zeitplan aus und danach wieder ein
                        self._actions[TIMER] = (time.time(), "programm", known[TIMER], None, None)
                await self._read_rinse_settings()
            elif (st := get("pump")) is not None:
                try:
                    self.pump_speed = float(st["val"])
                except (TypeError, ValueError):
                    self.pump_speed = None
                self._detect_pump_change(self.pump_speed)
            if self.cfg.feeding:
                a, r = get("feed_active"), get("feed_remaining")
                self.feed_active = _bool(a["val"]) if a else None
                try:
                    self.feed_remaining = int(float(r["val"])) if r else None
                except (TypeError, ValueError):
                    self.feed_remaining = None
            if self.cfg.waterchange:
                w = get("wc_active")
                self.wc_active = _bool(w["val"]) if w else None
                self.wc_changed = w.get("lc") if w else None
            await mode_runner.sync(self, get)  # steuert die App den Ablauf selbst, gilt ihr Zustand
            if self.cfg.feeding and self.feed_active is not None:
                known[FEEDING] = self.feed_active
            if self.cfg.waterchange:
                if self.wc_active:
                    self.wc_last_active = time.time()
                if self.wc_active is not None:
                    known[WATERCHANGE] = self.wc_active
            from .prices import KINDS, get_prices

            for kind in KINDS:
                st = get("price:" + kind)
                if st is not None:
                    await get_prices().update(kind, st.get("val"))
            await self._detect_changes(known)

    def _note_rinse(self, running: bool) -> None:
        """Endet das Spülen nach Ablauf der Zeit, steht im Schaltprotokoll dieselbe Quelle wie beim Start (die App bzw.
        „extern“), nicht „von außen beendet“."""
        if running:
            self._rinse_ends = self.pump_device.ends_at if self.pump_device else None
            return
        if self._rinse_ends is not None and RINSE not in self._actions and time.time() * 1000 >= self._rinse_ends - 10_000:
            self._actions[RINSE] = (time.time(), self._rinse_src or "extern", False, None, None)
        self._rinse_ends, self._rinse_src = None, None

    async def _read_rinse_settings(self) -> None:
        """Leistung und Dauer des Spülprogramms aus dem Objekt der Instanz (alle 10 Minuten)."""
        if time.time() - self._rinse_read < RINSE_READ_S:
            return
        self._rinse_read = time.time()
        assert self.cfg.pump
        try:
            obj = await self.io.get_object(smartdrift.adapter_object(self.cfg.pump.smartdrift_instance))
        except Exception as e:  # noqa: BLE001 - ohne die Werte zeigt die Steuerung nur „wie im Adapter eingestellt“
            log.info("Einstellungen des Spülprogramms nicht lesbar: %s", e)
            return
        self.rinse_settings = smartdrift.rinse_settings(obj)

    def _mark_unknown(self) -> None:
        """ioBroker nicht erreichbar: Zustände sind unbekannt. Die alten Werte stehen zu lassen hieße, dass Regelung,
        Zeitpläne und Anzeige mit veralteten Zuständen weiterarbeiten (z. B. „Heizstab läuft seit Stunden“)."""
        for key in self.cfg.devices:
            self.on[key] = None
        self.pump_speed = None
        self.pump_device = None
        self._pump_prev = None
        self.feed_active, self.feed_remaining = None, None
        self.wc_active = None

    async def _detect_changes(self, known: dict[str, bool]) -> None:
        if not self._seeded:
            self._seeded = True
            try:
                last = await self.store.states_before(datetime.now(timezone.utc) + timedelta(minutes=1))
            except Exception as e:  # noqa: BLE001
                self._log_failed(e)
                last = dict(known)
            from .statelog import has_state

            for key, on in known.items():
                self._prev[key] = on
                if key in (RINSE, TIMER) and last.get(key) is None and not on:
                    continue  # noch nie gespült bzw. Zeitplan nie an (z. B. erster Start nach dem Update): nichts protokollieren
                # Geräte mit ioBroker-Log trägt der Abgleich (statelog.backfill) mit dem echten Zeitpunkt nach
                if last.get(key) != on and not has_state(key):
                    await self._log(key, on, "unbekannt")
            return
        for key, on in known.items():
            if self._prev.get(key) != on:
                self._prev[key] = on
                source, user, scene = self._pop_action(key, on) or ("extern", None, None)
                await self._log(key, on, source, user, scene)
                if self.on_change:
                    self.on_change(key, on, source, user)

    def _pop_action(self, key: str, on: bool) -> tuple[str, str | None, str | None] | None:
        """(Quelle, Benutzer, Szene) des eigenen Befehls, der zu diesem Zustandswechsel passt."""
        act = self._actions.get(key)
        if act and time.time() - act[0] < ACTION_WINDOW_S and act[2] == on:
            del self._actions[key]
            return act[1], act[3], act[4]
        return None

    def _log_failed(self, e: Exception) -> None:
        log.warning("Schaltprotokoll nicht erreichbar: %s", e)
        self.log_error = (
            _("Das Schaltprotokoll kann nicht gespeichert werden (Bucket „{bucket}“ fehlt oder der Influx-Token hat keine Schreibrechte).",
              bucket=self.cfg.influx.app_bucket)
        )

    async def _log(self, key: str, on: bool, source: str, user: str | None = None, scene: str | None = None) -> None:
        ev = {"t": int(time.time() * 1000), "device": key, "on": on, "source": source}
        if user:
            ev["user"] = user
        if scene:
            ev["scene"] = scene
        try:
            await self.store.write(ev)
            self.log_error = None
        except Exception as e:  # noqa: BLE001
            self._log_failed(e)

    async def ensure_fresh(self, max_age: float = 3.0) -> None:
        if time.time() - self.updated > max_age:
            try:
                await self.refresh()
            except Exception:  # noqa: BLE001
                log.exception("Status konnte nicht gelesen werden")
                self.io_ok = False

    async def poll_loop(self) -> None:
        while True:
            try:
                await self.refresh()
            except Exception:  # noqa: BLE001
                log.exception("Polling fehlgeschlagen")
                self.io_ok = False
            watchdog.beat("polling")
            await asyncio.sleep(max(2, self.cfg.iobroker.poll_interval_s))

    # --------------------------------------------------------- Schreiben
    async def set_device(self, key: str, on: bool, source: str = "app", user: str | None = None,
                         scene: str | None = None) -> None:
        dev = self.cfg.devices[key]
        from .failsafe import get_failsafe

        if on and source != "failsafe" and get_failsafe().blocks(key):
            if get_failsafe().reason == "sensor":
                raise Blocked(_("Gesperrt durch die Sicherheitsabschaltung (Sensorausfall). Der Heizstab ist wieder freigegeben, sobald der Temperatursensor wieder Werte liefert."))
            raise Blocked(_("Gesperrt durch die Sicherheitsabschaltung (Übertemperatur). Erst wenn die Temperatur wieder im sicheren Bereich ist, kann der Heizstab eingeschaltet werden."))
        self._actions[key] = (time.time(), source, on, user, scene)
        await self.io.set(dev.switch_id, on)
        await asyncio.sleep(0.8)  # Shelly meldet den neuen Zustand meist < 1 s zurück
        await self.refresh()

    def _detect_pump_change(self, new: float | None) -> None:
        """Drehzahl wurde von außen (Shelly-App, ioBroker) verändert: dem Pumpenplan melden."""
        prev, self._pump_prev = self._pump_prev, new
        if new is None or prev is None or abs(new - prev) <= 1.0:
            return
        act = self._pump_action
        if act and time.time() - act[0] < ACTION_WINDOW_S and abs(act[2] - new) <= 1:
            self._pump_action = None
            return  # eigener Befehl (App oder Plan), schon behandelt
        if self.feed_active or self.wc_active:
            return  # Fütterung/Wasserwechsel stellen die Pumpe selbst um: kein Eingriff in den Plan
        if time.time() - self._program_seen < ACTION_WINDOW_S:
            return  # Programm des Adapters (Spülen) läuft bzw. hat gerade zurückgestellt: kein Eingriff von Hand
        if self.on_pump_change:
            self.on_pump_change(new, "extern")

    def _smartdrift(self) -> smartdrift.Status:
        """Status der SmartDrift, wenn sie Befehle annimmt; sonst Unavailable."""
        pump = self.cfg.pump
        assert pump
        st = self.pump_device
        if st is None or not st.connected:
            raise Unavailable(_("Die Strömungspumpe ist nicht verbunden (SmartDrift-Adapter, Instanz {inst}).",
                                inst=pump.smartdrift_instance) if st is None or st.found else
                              _("Die Adapter-Instanz {inst} wurde in ioBroker nicht gefunden.", inst=pump.smartdrift_instance))
        return st

    def pump_program(self) -> str | None:
        """Laufendes Programm des SmartDrift-Adapters („rinse“, „feed“), sonst None. Solange es läuft, schreibt die App
        keine Werte: Pumpenplan, Fütterung/Wasserwechsel und Szenen warten bzw. beenden es zuerst."""
        st = self.pump_device
        return st.program or None if st is not None and st.connected else None

    def _check_program(self) -> None:
        if (prog := self.pump_program()):
            raise Unavailable(_("Spülen läuft. Modus, Strömung und Frequenz lassen sich erst danach wieder ändern.")
                              if prog == smartdrift.RINSE else
                              _("Ein Programm des SmartDrift-Adapters läuft ({p}). Modus, Strömung und Frequenz lassen sich erst danach wieder ändern.",
                                p=smartdrift.program_name(prog)))

    async def set_speed(self, percent: float, source: str = "app") -> int:
        pump = self.cfg.pump
        assert pump
        value = pump.clamp(percent)
        if pump.interface == "smartdrift":
            st = self._smartdrift()
            self._check_program()
            self._pump_action = (time.time(), source, value)
            if st.timer:  # der eigene Zeitplan der Pumpe geht aus: im Protokoll mit derselben Quelle
                self._actions[TIMER] = (time.time(), source, False, None, None)
            for sid, val in smartdrift.commands(st, value):
                await self.io.set(f"{pump.smartdrift_instance}.{sid}", val)
            smartdrift.assume(st, value)
        else:
            self._pump_action = (time.time(), source, value)
            await self.io.set(pump.speed_id, value)
        self.pump_speed = value
        self._pump_prev = value
        if source == "app" and self.on_pump_change:
            self.on_pump_change(value, "app")
        return value

    async def set_wave(self, mode: int | None = None, frequency: float | None = None) -> None:
        """SmartDrift: Strömungsmodus (0–3) und/oder Frequenz (5–100 %) setzen."""
        pump = self.cfg.pump
        assert pump and pump.interface == "smartdrift"
        st = self._smartdrift()
        self._check_program()
        freq = None if frequency is None else smartdrift.clamp_frequency(frequency)
        cmds = smartdrift.wave_commands(st, mode, freq)
        flow = next((v for sid, v in cmds if sid == "control.flow"), None)
        if flow is not None:  # Zeitplan der Pumpe aus: deren Leistung bleibt, das ist kein Eingriff von außen
            self._pump_action = (time.time(), "app", flow)
        timer_off = any(sid == "control.timer" for sid, _v in cmds)
        if timer_off:
            self._actions[TIMER] = (time.time(), "app", False, None, None)
        for sid, val in cmds:
            await self.io.set(f"{pump.smartdrift_instance}.{sid}", val)
        smartdrift.assume_wave(st, mode, freq)
        self.pump_speed = st.speed
        self._pump_prev = self.pump_speed
        if timer_off and self.on_pump_change:  # übersteuert den Zeitplan der Pumpe (Betrieb „Pumpe“)
            self.on_pump_change(self.pump_speed or 0, "wave")

    async def resume_schedule(self, source: str = "zeitplan", user: str | None = None) -> bool:
        """SmartDrift: eigenen Zeitplan der Pumpe wieder einschalten (Betrieb „Pumpe“). False, wenn er schon lief."""
        pump = self.cfg.pump
        assert pump and pump.interface == "smartdrift"
        st = self._smartdrift()
        self._check_program()
        cmds = smartdrift.resume_commands(st)
        if not cmds:
            return False
        if not st.timer:
            self._actions[TIMER] = (time.time(), source, True, user, None)
        for sid, val in cmds:
            await self.io.set(f"{pump.smartdrift_instance}.{sid}", val)
        smartdrift.assume_resume(st)
        self.pump_speed = st.speed
        self._pump_prev = self.pump_speed
        await asyncio.sleep(0.5)
        await self.refresh()  # Schaltprotokoll gleich nachziehen
        return True

    async def release_schedule(self, user: str | None = None) -> None:
        """SmartDrift: eigenen Zeitplan der Pumpe ausschalten, die Werte von eben bleiben (Wechsel zum Betrieb „App“)."""
        pump = self.cfg.pump
        assert pump and pump.interface == "smartdrift"
        st = self._smartdrift()
        self._check_program()
        cmds = smartdrift.release_commands(st, pump.floor or 0)
        if not cmds:
            return
        self._actions[TIMER] = (time.time(), "app", False, user, None)
        flow = next((v for sid, v in cmds if sid == "control.flow"), None)
        if flow is not None:
            self._pump_action = (time.time(), "app", flow)
        for sid, val in cmds:
            await self.io.set(f"{pump.smartdrift_instance}.{sid}", val)
        smartdrift.assume_release(st, cmds)
        self.pump_speed = st.speed
        self._pump_prev = self.pump_speed
        await asyncio.sleep(0.5)
        await self.refresh()

    async def write_slots(self, slots: list[dict], timeout: float = 10.0) -> list | None:
        """SmartDrift: Zeitplan in die Pumpe schreiben und warten, bis der Adapter ihn bestätigt. Gibt die Einträge
        zurück, wie die Pumpe sie meldet (None = nicht bestätigt)."""
        import json

        from . import smartdrift_plan

        pump = self.cfg.pump
        assert pump and pump.interface == "smartdrift"
        self._smartdrift()
        want = smartdrift_plan.key(smartdrift_plan.parse_slots(slots))
        await self.io.set(f"{pump.smartdrift_instance}.schedule.slots", json.dumps(slots))
        deadline = time.time() + timeout
        while True:
            await asyncio.sleep(0.5)
            await self.refresh()
            st = self.pump_device
            if st is not None and smartdrift_plan.key(st.slots) == want:
                return st.slots
            if time.time() > deadline:
                return None

    async def rinse(self, start: bool, user: str | None = None, source: str = "app") -> bool:
        """Spülprogramm des SmartDrift-Adapters starten bzw. vorzeitig beenden. False, wenn nichts zu tun war."""
        pump = self.cfg.pump
        assert pump and pump.interface == "smartdrift"
        st = self._smartdrift()
        if start:
            if st.program == smartdrift.RINSE:
                return False
            if self.feed_active or self.wc_active:
                raise Unavailable(_("Während der Fütterung kann die Pumpe nicht spülen.") if self.feed_active else
                                  _("Während des Wasserwechsels kann die Pumpe nicht spülen."))
        elif st.program != smartdrift.RINSE:
            return False
        self._actions[RINSE] = (time.time(), source, start, user, None)
        self._program_seen = time.time()
        if start:
            self._rinse_src = source
        await self.io.set(f"{pump.smartdrift_instance}.programs.{smartdrift.RINSE}", start)
        if start:
            await asyncio.sleep(0.8)
            await self.refresh()
        else:
            await self._wait_program_end()
        return True

    async def end_program(self) -> bool:
        """Laufendes Programm des Adapters beenden und warten, bis die Werte von vorher zurück sind (z. B. bevor
        Fütterung, Wasserwechsel oder eine Szene die Pumpe umstellen). False, wenn keins lief."""
        prog = self.pump_program()
        if not prog:
            return False
        assert self.cfg.pump
        log.info("Programm %s des SmartDrift-Adapters wird beendet", prog)
        if prog == smartdrift.RINSE:
            self._actions[RINSE] = (time.time(), "app", False, None, None)
        self._program_seen = time.time()
        await self.io.set(f"{self.cfg.pump.smartdrift_instance}.programs.{prog}", False)
        await self._wait_program_end()
        return True

    async def _wait_program_end(self) -> None:
        """Der Adapter stellt nach dem Programm Wert für Wert zurück und meldet erst danach programs.active leer."""
        deadline = time.time() + PROGRAM_END_WAIT_S
        while True:
            await asyncio.sleep(0.5)
            await self.refresh()
            if not self.pump_program() or time.time() > deadline:
                break
        self._program_seen = time.time()

    async def feeding(self, start: bool, user: str | None = None, source: str = "app", scene: str | None = None) -> bool:
        """Gibt False zurück, wenn nichts zu tun war (läuft bereits / läuft nicht)."""
        fd = self.cfg.feeding
        assert fd
        if fd.managed:
            return await self._managed(FEEDING, start, user, source, scene)
        await self.refresh()
        if self.feed_active is not None and self.feed_active == start:
            return False
        self._actions[FEEDING] = (time.time(), source, start, user, scene)
        await self.io.set(fd.trigger_id, start)
        await asyncio.sleep(0.8)
        await self.refresh()
        return True

    async def waterchange(self, start: bool, user: str | None = None, source: str = "app", scene: str | None = None) -> bool:
        """Wasserwechsel-Modus starten/beenden. False, wenn nichts zu tun war."""
        wc = self.cfg.waterchange
        assert wc
        if wc.managed:
            return await self._managed(WATERCHANGE, start, user, source, scene)
        await self.refresh()
        if self.wc_active is not None and self.wc_active == start:
            return False
        self._actions[WATERCHANGE] = (time.time(), source, start, user, scene)
        await self.io.set(wc.trigger_id, start)
        await asyncio.sleep(0.8)
        await self.refresh()
        return True

    async def _managed(self, mode: str, start: bool, user: str | None, source: str, scene: str | None) -> bool:
        """Die App steuert den Ablauf selbst: Zustand setzen, refresh() schreibt die Datenpunkte und protokolliert."""
        await self.ensure_fresh()  # erst eine Änderung von außen übernehmen (z. B. gerade in ioBroker beendet)
        self._actions[mode] = (time.time(), source, start, user, scene)
        if not await mode_runner.command(mode, start, user):
            self._actions.pop(mode, None)
            return False
        await self.refresh()
        return True

    # ----------------------------------------------------------- Ansicht
    def snapshot(self) -> dict:
        from . import modes
        from .heating import get_heating

        cfg = self.cfg
        heater = cfg.heater_key()
        return {
            "devices": [
                {"key": k, "name": d.name, "on": self.on.get(k), "confirm_off": d.confirm_off,
                 "schedulable": d.schedulable and k != heater, "heater": k == heater,
                 "changed": self.changed.get(k), "schedule": self._sched(k),
                 "off_waterchange": d.off_waterchange, "off_feeding": d.off_feeding, "hold": modes.reason(f"dev:{k}")}
                for k, d in cfg.devices.items()
            ],
            "pump": {"name": cfg.pump.name, "speed": self.pump_speed, "min": cfg.pump.speed_min, "max": cfg.pump.speed_max,
                     "waterchange_percent": cfg.pump.waterchange_percent, "feeding_percent": cfg.pump.feeding_percent,
                     "hold": modes.reason("pump"), "interface": cfg.pump.interface, "floor": cfg.pump.floor,
                     "device": self._pump_view()}
            if cfg.pump else None,
            "pump_schedule": self._pump_sched(),
            "pump_device_schedule": self._device_sched(),
            "feeding": {"active": self.feed_active, "remaining_s": self.feed_remaining} if cfg.feeding else None,
            "waterchange": {"active": self.wc_active, "since": self.wc_changed} if cfg.waterchange else None,
            "failsafe": self._failsafe(),
            "heating": get_heating().snapshot(),
            "scenes": self._scenes(),
            "iobroker_ok": self.io_ok,
            "log_error": self.log_error,
            "demo": cfg.app.demo,
            "server_time": int(time.time() * 1000),
        }

    def _pump_view(self) -> dict | None:
        """SmartDrift: Verbindung, Fehler, eigener Zeitplan/Futterpause der Pumpe, Programm des Adapters."""
        if not self.cfg.pump or self.cfg.pump.interface != "smartdrift":
            return None
        view = (self.pump_device or smartdrift.Status()).view()
        return {**view, "instance": self.cfg.pump.smartdrift_instance, "known": self.pump_device is not None,
                "rinse": self.rinse_settings}

    @staticmethod
    def _pump_sched() -> dict | None:
        from .schedules import get_scheduler

        st = get_scheduler().pump_status
        return {"override": st["override"], "next_change": st["next_change"], "next_percent": st["next_percent"]} if st else None

    @staticmethod
    def _device_sched() -> dict | None:
        """Zeitplan der SmartDrift im Betrieb „Pumpe“ (kurz, für Steuerung und Übersicht)."""
        from .schedules import get_scheduler

        return get_scheduler().device_brief()

    @staticmethod
    def _scenes() -> list[dict]:
        from .scenes import running

        return running()

    @staticmethod
    def _failsafe() -> dict:
        from .failsafe import get_failsafe

        return get_failsafe().snapshot()

    @staticmethod
    def _sched(key: str) -> dict | None:
        from .schedules import get_scheduler

        st = get_scheduler().status.get(key)
        return {"override": st["override"], "next_change": st["next_change"], "next_state": st["next_state"]} if st else None

    def names(self) -> dict[str, str]:
        n = {k: d.name for k, d in self.cfg.devices.items()}
        if self.cfg.feeding:
            n[FEEDING] = _("Fütterung")
        if self.cfg.waterchange:
            n[WATERCHANGE] = _("Wasserwechsel")
        if self.cfg.pump and self.cfg.pump.interface == "smartdrift":
            n[RINSE] = _("Spülen")
            n[TIMER] = _("Zeitplan der Pumpe")
        return n

    async def events(self, start: datetime, stop: datetime, device: str | None, limit: int) -> list[dict]:
        evs = await self.store.query(start, stop, device)
        names = self.names()
        from .users import mark_deleted

        out = [{**e, "user": e.get("user") or None, "scene": e.get("scene") or None, "name": names.get(e["device"], e["device"])}
               for e in reversed(evs)]
        return mark_deleted(out[:limit])

    async def timeline(self, start: datetime, stop: datetime) -> dict:
        tz = ZoneInfo(self.cfg.app.timezone)
        now = datetime.now(timezone.utc)
        stop = min(stop, now)
        before = await self.store.states_before(start)
        evs = await self.store.query(start, stop)
        s_ms, e_ms = int(start.timestamp() * 1000), int(stop.timestamp() * 1000)
        days = range_days(start, stop)
        rows = []
        from . import statelog

        for key, name in self.names().items():
            mine = [e for e in evs if e["device"] == key]
            on_before = before.get(key, False)
            if statelog.has_state(key):  # lückenlos aus dem ioBroker-Log, falls erreichbar
                try:
                    b, trans = await statelog.transitions(key, start, stop)
                    mine, on_before = [{"t": t, "on": on} for t, on in trans], bool(b)
                except Exception as e:  # noqa: BLE001
                    log.warning("ioBroker-Log für %s nicht lesbar, nutze Protokoll der App: %s", key, e)
            ivs = build_intervals(mine, on_before, s_ms, e_ms)
            rows.append({
                "key": key, "name": name,
                "intervals": [[max(a, s_ms), b] for a, b in ivs],
                "on_s": int(sum(b - max(a, s_ms) for a, b in ivs) / 1000),
                "cycles": sum(1 for e in mine if e["on"]),
                "daily": split_by_day(ivs, tz, days, now) if 3 <= days <= 31 else [],
            })
        return {"start": s_ms, "end": e_ms, "devices": rows}


_controls: Controls | None = None


def get_controls() -> Controls:
    global _controls
    if _controls is None:
        _controls = Controls()
    return _controls
