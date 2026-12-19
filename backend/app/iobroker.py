"""Zugriff auf ioBroker über den REST-API-Adapter (Port 8093) – oder Demo-Simulation."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from .config import get_config, get_secrets

log = logging.getLogger("aquarium.iobroker")

State = dict[str, Any]  # {"val": ..., "lc": ms, "ts": ms, "ack": bool}
DEMO_SENSOR = "demo.temp"  # Datenpunkte des Demo-Temperatursensors (Sensorüberwachung)


class Backend(Protocol):
    async def get_many(self, ids: list[str]) -> tuple[dict[str, State | None], bool]: ...
    async def set(self, state_id: str, value: Any, ack: bool = False) -> None: ...
    async def get_object(self, object_id: str) -> dict | None: ...


def _path(state_id: str) -> str:
    # IDs enthalten Zeichen wie "#" (Shelly) – müssen kodiert werden
    return f"/v1/state/{quote(state_id, safe='')}"


class IoBroker:
    def __init__(self) -> None:
        cfg = get_config().iobroker
        sec = get_secrets()
        auth = (sec.iobroker_user, sec.iobroker_pass) if sec.iobroker_user else None
        self.client = httpx.AsyncClient(base_url=cfg.url.rstrip("/"), timeout=cfg.timeout_s, auth=auth)

    async def _get(self, state_id: str) -> State | None:
        r = await self.client.get(_path(state_id))
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    async def get_many(self, ids: list[str]) -> tuple[dict[str, State | None], bool]:
        results = await asyncio.gather(*(self._get(i) for i in ids), return_exceptions=True)
        out: dict[str, State | None] = {}
        reachable = False
        for state_id, res in zip(ids, results, strict=True):
            if isinstance(res, Exception):
                if not isinstance(res, (httpx.HTTPError, ValueError)):  # ValueError: Antwort ist kein JSON
                    raise res
                log.warning("ioBroker: %s nicht lesbar: %s", state_id, res)
                out[state_id] = None
            else:
                reachable = True
                out[state_id] = res
        return out, reachable

    async def get_object(self, object_id: str) -> dict | None:
        """Objekt (Gerät, Kanal, Datenpunkt) mit `type` und `common`; None, wenn es nicht existiert."""
        r = await self.client.get(f"/v1/object/{quote(object_id, safe='')}")
        if r.status_code == 404:
            return None
        r.raise_for_status()
        data = r.json()
        return data if isinstance(data, dict) else None

    async def set(self, state_id: str, value: Any, ack: bool = False) -> None:
        """ack=False: Befehl (ein Adapter/Skript führt ihn aus), ack=True: bestätigter Status."""
        r = await self.client.patch(_path(state_id), json={"val": value, "ack": ack})
        if r.status_code in (404, 405):  # Fallback für ältere Adapter-Versionen
            # Wahrheitswerte klein (true/false); Texte wie JSON (schedule.slots der SmartDrift) unverändert
            params = {"value": str(value).lower() if isinstance(value, bool) else str(value)}
            if ack:
                params["ack"] = "true"
            r = await self.client.get(_path(state_id), params=params)
        r.raise_for_status()


class DemoIoBroker:
    """Simuliert Shellys, Pumpe und Fütterung im Speicher. Steuert die App Fütterung bzw. Wasserwechsel selbst
    (`managed`), sind deren Datenpunkte einfache Werte wie in ioBroker ohne Skript."""

    FEED_SECONDS = 600

    def __init__(self) -> None:
        cfg = get_config()
        now = time.time()
        self.values: dict[str, Any] = {}
        self.changed: dict[str, float] = {}
        hour = time.localtime().tm_hour
        for key, dev in cfg.devices.items():
            on = {"heater": False, "light": 8 <= hour < 21}.get(key, True)
            self.values[dev.switch_id] = on
            self.changed[dev.switch_id] = now - 3 * 3600
        assert cfg.pump and cfg.feeding
        self.pump_id = cfg.pump.speed_id
        self.sd: str | None = None  # Instanz des simulierten SmartDrift-Adapters
        if cfg.pump.interface == "smartdrift":
            self.sd = cfg.pump.smartdrift_instance
            for sid, val in {"info.connection": True, "control.power": True, "control.flow": 60, "control.mode": 0,
                             "control.frequency": 40, "control.timer": False, "control.feed": False,
                             "schedule.mode": 0, "schedule.flow": 50, "schedule.frequency": 30, "faults.list": "",
                             "programs.active": "", "programs.endsAt": 0, "programs.rinse": False,
                             "schedule.slots": json.dumps(self.SCHEDULE)}.items():
                self.values[f"{self.sd}.{sid}"] = val
                self.changed[f"{self.sd}.{sid}"] = now - 3600
            self._sd_entry: tuple | None = None
            self._schedule_tick()
        else:
            self.values[self.pump_id] = 60
            self.changed[self.pump_id] = now - 3600
        self.sd_saved: dict[str, Any] | None = None  # Werte vor dem Spülprogramm (wie programs.saved)
        self.feed = cfg.feeding
        self.wc = cfg.waterchange
        if self.wc:
            self.values[self.wc.active_id] = False
            self.values[self.wc.trigger_id] = False
            self.changed[self.wc.active_id] = now - 7200
        self.values.update({self.feed.trigger_id: False, self.feed.active_id: False, self.feed.remaining_id: 0})
        self.feed_started: float | None = None
        self.boot = now - 3 * 86400        # Demo-Sensor: „läuft seit“ für uptime
        self.uptime_ts: float | None = None  # eingefrorenes Lebenszeichen (simulierter Ausfall)

    @staticmethod
    def _script(section: str) -> bool:
        """Simuliert das ioBroker-Skript (Standard) oder sind es einfache Datenpunkte, die die App selbst setzt?"""
        cfg = getattr(get_config(), section)
        return not (cfg and cfg.managed)

    def _feed_remaining(self) -> int:
        if self.feed_started is None:
            return 0
        return max(0, int(self.FEED_SECONDS - (time.time() - self.feed_started)))

    async def get_many(self, ids: list[str]) -> tuple[dict[str, State | None], bool]:
        out: dict[str, State | None] = {}
        if self.sd and self.sd_saved is not None and time.time() * 1000 >= (self.values.get(f"{self.sd}.programs.endsAt") or 0):
            self._program_end()  # Spülzeit vorbei: der Adapter stellt die Werte von vorher wieder her
        if self.sd:
            self._schedule_tick()
        feed_script, wc_script = self._script("feeding"), self._script("waterchange")
        for i in ids:
            if feed_script and i in (self.feed.active_id, self.feed.trigger_id):
                val: Any = self._feed_remaining() > 0
            elif feed_script and i == self.feed.remaining_id:
                val = self._feed_remaining()
            elif i == "demo.price.electricity":
                from .prices import demo_price

                val = demo_price(int(time.time() * 1000))
            elif wc_script and self.wc and i == self.wc.trigger_id:
                val = self.values.get(self.wc.active_id, False)
            elif i.startswith(DEMO_SENSOR):
                out[i] = self._sensor(i)
                continue
            else:
                val = self.values.get(i)
            out[i] = {"val": val, "lc": int(self.changed.get(i, time.time()) * 1000), "ack": True}
        return out, True

    def _sensor(self, state_id: str) -> State | None:
        """Demo-Temperatursensor in ioBroker (wie der Shelly-Adapter): Wert, online, Lebenszeichen (uptime). Ein
        simulierter Ausfall (sensor_watch.simulate) wirkt sich hier aus wie beim echten Gerät."""
        from .sensor_watch import demo_sim
        from .temperature import DemoProvider

        now = time.time()
        sim = demo_sim(now)
        if state_id == DEMO_SENSOR + ".online":
            return {"val": sim != "offline", "lc": int((now - 86400) * 1000), "ts": int((now - 86400) * 1000), "ack": True}
        if state_id == DEMO_SENSOR + ".uptime":
            if sim in ("offline", "silent"):  # Adapter fragt nicht mehr ab: Zeitstempel bleibt stehen
                frozen = self.uptime_ts or now
                self.uptime_ts = frozen
                return {"val": int(frozen - self.boot), "lc": int(frozen * 1000), "ts": int(frozen * 1000), "ack": True}
            t = now - now % 15  # alle 15 s neu abgefragt
            self.uptime_ts = None
            return {"val": int(t - self.boot), "lc": int(t * 1000), "ts": int(t * 1000), "ack": True}
        if state_id == DEMO_SENSOR:
            v = round(DemoProvider._value(now, DemoProvider._wc_windows(), DemoProvider._cold_windows()), 1)
            return {"val": v, "lc": int((now - 600) * 1000), "ts": int((now - 600) * 1000), "ack": True}
        return None

    async def get_object(self, object_id: str) -> dict | None:
        if self.sd and object_id == f"system.adapter.{self.sd}":
            return {"type": "instance", "common": {"name": "aquamedic-smartdrift"},
                    "native": dict(self.RINSE)}
        return None

    async def set(self, state_id: str, value: Any, ack: bool = False) -> None:
        if state_id == self.feed.trigger_id and self._script("feeding"):
            self.feed_started = time.time() if value else None
            self.changed[self.feed.active_id] = time.time()
            return
        if self.wc and state_id == self.wc.trigger_id and self._script("waterchange"):
            state_id = self.wc.active_id
        if self.sd and state_id.startswith(self.sd + "."):
            self._smartdrift(state_id[len(self.sd) + 1:], value)
            return
        self.values[state_id] = value
        self.changed[state_id] = time.time()

    RINSE = {"rinseFlow": 75, "rinseMinutes": 15}  # Einstellungen des Spülprogramms der simulierten Instanz
    # Zeitplan der simulierten Pumpe (wie aus der Aqua-Medic-App bzw. dem Tab „Zeitplan“ des Adapters)
    SCHEDULE = [
        {"start": "00:00", "end": "07:00", "mode": "constant", "flow": 30, "frequency": 100, "waveForm": "pulse"},
        {"start": "07:00", "end": "12:00", "mode": "sine", "flow": 60, "frequency": 40, "waveForm": "pulse"},
        {"start": "12:00", "end": "12:10", "mode": "feed", "feedTime": 10},
        {"start": "12:10", "end": "13:00", "mode": "sine", "flow": 60, "frequency": 40, "waveForm": "pulse"},
        {"start": "13:00", "end": "20:00", "mode": "random", "flow": 70, "frequency": 50, "waveForm": "pulse"},
        {"start": "20:00", "end": "22:00", "mode": "sine", "flow": 45, "frequency": 20, "waveForm": "pulse"},
        {"start": "22:00", "end": "23:59", "mode": "constant", "flow": 30, "frequency": 100, "waveForm": "pulse"},
    ]
    AUTO = {"off": 0, "classic": 1, "sine": 2, "random": 3, "constant": 4, "feed": 5}  # schedule.mode der Pumpe

    def pump_clock(self):  # noqa: ANN201
        """Uhr der simulierten Pumpe: Ortszeit (Tests setzen sie fest)."""
        from datetime import datetime
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo(get_config().app.timezone))

    def _schedule_tick(self, force: bool = False) -> None:
        """Wie die Pumpe: meldet schedule.* neu, sobald ein anderer Eintrag beginnt (bzw. der Plan geschrieben wurde)."""
        from . import smartdrift_plan

        entries = smartdrift_plan.parse_slots(self.values.get(f"{self.sd}.schedule.slots")) or []
        lt = self.pump_clock()
        cur = smartdrift_plan.entry_at(entries, lt.hour * 60 + lt.minute)
        k = (cur.start, cur.mode, cur.flow, cur.frequency)
        if k == self._sd_entry and not force:
            return
        self._sd_entry = k
        mode = self.AUTO.get(cur.mode, 0)
        self._put("schedule.mode", mode)
        self._put("schedule.flow", 0 if cur.stops else cur.flow)
        self._put("schedule.frequency", cur.frequency or 0)
        self._put("schedule.feedTime", cur.minutes if cur.mode == "feed" else 0)
    SAVED = ("control.power", "control.mode", "control.flow", "control.frequency", "control.timer")

    def _smartdrift(self, sid: str, value: Any) -> None:
        """Verhält sich wie Adapter und Pumpe: unter 30 % hebt die Pumpe an (Frequenz unter 5 %), nach dem Ausschalten
        ihres Zeitplans behält sie dessen Leistung; das Spülprogramm läuft konstant und stellt danach zurück."""
        from .config import SMARTDRIFT_MIN_FLOW

        key = f"{self.sd}.{sid}"
        if sid == "programs.rinse":
            if value and self.values.get(f"{self.sd}.programs.active") != "rinse":
                self._program_start()
            elif not value and self.sd_saved is not None:
                self._program_end()
            return
        if sid == "schedule.slots":
            from . import smartdrift_plan

            try:  # wie der Adapter: prüfen, bei Fehlern bleibt der alte Plan
                data = json.loads(value) if isinstance(value, str) else value
                entries = [] if data == [] else smartdrift_plan.parse_slots(data)
            except (ValueError, TypeError):
                return
            if entries is None or len(entries) > smartdrift_plan.SLOTS:
                return
            self._put("schedule.slots", json.dumps([{"slot": i, **e} for i, e in enumerate(smartdrift_plan.to_slots(entries))]))
            self._schedule_tick(force=True)
            return
        if sid == "control.flow":
            value = max(SMARTDRIFT_MIN_FLOW, int(value))
        elif sid == "control.frequency":
            value = max(5, int(value))
        elif sid == "control.mode":
            value = int(value)
        elif sid == "control.timer" and not value and self.values.get(f"{self.sd}.control.timer"):
            self.values[f"{self.sd}.control.flow"] = max(SMARTDRIFT_MIN_FLOW, int(self.values.get(f"{self.sd}.schedule.flow") or 0))
        self.values[key] = value
        self.changed[key] = time.time()

    def _put(self, sid: str, value: Any) -> None:
        self.values[f"{self.sd}.{sid}"] = value
        self.changed[f"{self.sd}.{sid}"] = time.time()

    def _program_start(self) -> None:
        if self.sd_saved is None:
            self.sd_saved = {sid: self.values.get(f"{self.sd}.{sid}") for sid in self.SAVED}
        for sid, val in (("control.feed", False), ("control.timer", False), ("control.power", True),
                         ("control.mode", 3), ("control.flow", self.RINSE["rinseFlow"])):
            self._put(sid, val)
        self._put("programs.active", "rinse")
        ends = int((time.time() + self.RINSE["rinseMinutes"] * 60) * 1000)
        self._put("programs.saved", json.dumps({"program": "rinse", "endsAt": ends,
                                                "saved": {k.split(".")[1]: v for k, v in self.sd_saved.items()}}))
        self._put("programs.rinse", True)
        self._put("programs.endsAt", ends)

    def _program_end(self) -> None:
        for sid, val in (self.sd_saved or {}).items():
            self._put(sid, val)
        self.sd_saved = None
        self._put("programs.active", "")
        self._put("programs.saved", "")
        self._put("programs.rinse", False)
        self._put("programs.endsAt", 0)
