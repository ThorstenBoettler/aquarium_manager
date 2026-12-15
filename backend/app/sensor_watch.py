"""Sensorüberwachung (2.27.0): erkennt einen ausgefallenen Temperatursensor.

Warum: Der InfluxDB-Adapter von ioBroker schreibt den letzten Wert regelmäßig neu (changesRelogInterval), auch wenn
der Sensor längst ausgefallen ist. Und der Shelly-Adapter verwirft den Fehlerwert eines defekten Fühlers (`tC: null`),
sodass in ioBroker der alte Wert stehen bleibt; den Zeitstempel des Werts schreibt er nur bei einer Änderung. Die App
prüft deshalb selbst (jede Prüfung einzeln einstellbar, Abschnitt `temperature_source`):

- Direktabfrage am Shelly (RPC `Temperature.GetStatus`, alle POLL_S): Lesefehler des Fühlers, Shelly nicht
  erreichbar. Ist sie eingerichtet, kommt auch der aktuelle Messwert von hier (feiner und schneller als über
  ioBroker und InfluxDB, die nur noch den Verlauf liefert).
- Online-Datenpunkt in ioBroker (beim Shelly-Adapter `<Gerät>.online`): Gerät nicht erreichbar.
- Lebenszeichen: ein Datenpunkt, dessen Zeitstempel sich regelmäßig ändert (beim Shelly-Adapter `<Gerät>.uptime`,
  alle 15 s per HTTP abgefragt). Steht er länger als `heartbeat_timeout_min`, hängt der Adapter oder ioBroker. Gemessen
  wird, wann die App die letzte Änderung gesehen hat; so stört eine falsch gehende Uhr auf dem ioBroker-Rechner nicht.
- Plausibilität: Werte außerhalb PLAUSIBLE (z. B. 85 °C oder −127 °C, typische Fehlerwerte des DS18B20).

Liefert die Direktabfrage gültige Werte, sind Online und Lebenszeichen nur eine Störung der ioBroker-Strecke (`link`):
Regelung und Alarme laufen mit dem direkten Wert weiter. Ein Ausfall (`fault`) beginnt sofort (Regelung und Failsafe
reagieren im nächsten Takt) und endet erst, wenn alles RECOVER_S am Stück in Ordnung war. Gemeldet (Push, Diagramm)
wird er erst, wenn er `notify_after_min` am Stück bestand (`confirmed`); kurze Aussetzer bleiben still.
"""
from __future__ import annotations

import asyncio
import logging
import math
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

from . import watchdog
from .config import TemperatureSourceCfg, get_config, get_secrets

log = logging.getLogger("aquarium.sensor")

POLL_S = 30              # Direktabfrage am Shelly
FAILS = 2                # so viele fehlgeschlagene Abfragen hintereinander = nicht erreichbar
FRESH_S = 2.5 * POLL_S   # so lange gilt der letzte direkte Wert als aktuell
RECOVER_S = 120          # so lange muss wieder alles in Ordnung sein, bis ein Ausfall endet
PLAUSIBLE = (5.0, 40.0)  # °C; außerhalb = Fehlerwert des Fühlers
TIMEOUT_S = 5
DEMO_URL = "http://demo-shelly.local"
CAUSES = ("offline", "unreachable", "read", "implausible", "silent")


@dataclass
class Episode:
    """Ein Ausfall bzw. eine Störung der ioBroker-Strecke. `since` = Beginn (epoch s), `raw_since` = Beginn des
    aktuellen ununterbrochenen Fehlerzustands (für die Meldeverzögerung), `ok_since` = seit wann wieder alles in
    Ordnung ist (Erholung läuft)."""
    cause: str
    since: float
    raw_since: float
    ok_since: float | None = None
    confirmed: bool = False


def plausible(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) \
        and PLAUSIBLE[0] <= value <= PLAUSIBLE[1]


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str) and value.strip().lower() in ("true", "false", "1", "0", "on", "off"):
        return value.strip().lower() in ("true", "1", "on")
    return None


# ---------------------------------------------------------------- Demo
_sim: tuple[str, float] | None = None  # Demo: simulierter Ausfall (Ursache, bis epoch s)


def simulate(cause: str | None, minutes: float = 5) -> None:
    """Demo: Ausfall simulieren (offline, read, silent) oder beenden (None). Wirkt sofort, ohne auf die nächste
    Abfrage bzw. das Ablaufen der Lebenszeichen-Frist zu warten."""
    global _sim
    now = time.time()
    _sim = (cause, now + minutes * 60) if cause else None
    w = get_watch()
    if cause == "offline":
        w.d_try, w.d_fails, w.d_error, w.d_detail = now, FAILS, None, "ConnectError: Demo: Shelly offline"
        w.online = False
    elif cause == "read":
        w.d_try, w.d_fails, w.d_error, w.d_value, w.d_detail = now, 0, "read", None, "['read']"
    elif cause == "silent":
        w.hb_seen = now - w.cfg().heartbeat_timeout_min * 60 - 1
    w.update(now)


def demo_sim(now: float | None = None) -> str | None:
    global _sim
    if _sim and (now or time.time()) >= _sim[1]:
        _sim = None
    return _sim[0] if _sim else None


def demo_status(component: int) -> dict:
    """Demo-Shelly: Antwort von Temperature.GetStatus (Wert aus dem Demo-Temperaturverlauf)."""
    sim = demo_sim()
    if sim == "offline":
        raise httpx.ConnectError("Demo: Shelly offline")
    if sim == "read":
        return {"id": component, "tC": None, "tF": None, "errors": ["read"]}
    from .temperature import DemoProvider

    now = time.time()
    v = DemoProvider._value(now, DemoProvider._wc_windows(), DemoProvider._cold_windows())
    return {"id": component, "tC": round(v, 2), "tF": round(v * 9 / 5 + 32, 2)}


# ---------------------------------------------------------------- Abfrage
async def fetch(cfg: TemperatureSourceCfg) -> dict:
    """Temperature.GetStatus am Shelly. Wirft bei Netz-/HTTP-Fehlern."""
    if get_config().app.demo and cfg.shelly_url == DEMO_URL:
        return demo_status(cfg.shelly_component)
    pw = get_secrets().shelly_pass
    auth = httpx.DigestAuth("admin", pw) if pw else None  # Shelly ab Gen2: Benutzer immer „admin“
    async with httpx.AsyncClient(timeout=TIMEOUT_S, auth=auth) as client:
        r = await client.get(f"{cfg.shelly_url}/rpc/Temperature.GetStatus", params={"id": cfg.shelly_component})
        r.raise_for_status()
        data = r.json()
    if not isinstance(data, dict):
        raise ValueError("Antwort ist kein JSON-Objekt")
    return data


def judge(data: dict) -> tuple[str | None, float | None]:
    """Antwort des Shellys bewerten: (Fehler, Wert). Fehler = read (Fühler nicht lesbar) | implausible | None."""
    value = _number(data.get("tC"))
    errors = data.get("errors") or []
    if value is None or errors:
        return ("implausible" if value is not None and "out_of_range" in errors and "read" not in errors else "read"), value
    if not plausible(value):
        return "implausible", value
    return None, value


# ---------------------------------------------------------------- Überwachung
class SensorWatch:
    def __init__(self) -> None:
        # Direktabfrage
        self.d_try: float | None = None       # letzte Abfrage (epoch s)
        self.d_ok: float | None = None        # letzte gültige Antwort
        self.d_value: float | None = None     # Wert der letzten Antwort
        self.d_error: str | None = None       # read | implausible | None (Fühler) – Netzfehler zählen in d_fails
        self.d_fails = 0
        self.d_detail: str | None = None      # letzte Fehlermeldung (Anzeige)
        self.last_valid: tuple[int, float] | None = None  # letzter gültiger direkter Wert (ms, °C)
        # ioBroker (aus dem Polling der Geräte)
        self.io_known = False                 # ioBroker beim letzten Polling erreichbar
        self.online: bool | None = None
        self.hb_ts: int | None = None         # Zeitstempel des Lebenszeichens (ms, Uhr des ioBroker-Rechners)
        self.hb_seen: float | None = None     # wann die App die letzte Änderung gesehen hat (epoch s, eigene Uhr)
        self.io_value: Any = None             # Wert des Temperatur-Datenpunkts
        self.io_has_value = False
        # Zustand
        self.fault: Episode | None = None
        self.link: Episode | None = None
        self._key: tuple | None = None        # eingestellte Prüfungen (Änderung = neu anfangen)

    @staticmethod
    def cfg() -> TemperatureSourceCfg:
        return get_config().temperature_source

    def _check_cfg(self) -> TemperatureSourceCfg:
        c = self.cfg()
        key = (c.shelly_url, c.shelly_component, c.online_state, c.heartbeat_state, c.fallback_state)
        if key != self._key:
            if self._key is not None:
                log.info("Sensorüberwachung neu eingestellt")
            self.__init__()  # type: ignore[misc]  # alles vergessen, was zu den alten Datenpunkten gehörte
            self._key = key
        return c

    # ------------------------------------------------------------ Eingänge
    def note_states(self, online: dict | None, heartbeat: dict | None, temp: dict | None, now: float | None = None) -> None:
        """Vom Polling der Geräte (controls.refresh): Zustände der eingestellten Datenpunkte (None = nicht lesbar)."""
        now = time.time() if now is None else now
        c = self._check_cfg()
        self.io_known = True
        self.online = _bool(online.get("val")) if online else None
        if heartbeat:
            ts = heartbeat.get("ts") or heartbeat.get("lc")
            if ts != self.hb_ts:
                self.hb_ts = ts
                self.hb_seen = now
        elif c.heartbeat_state:
            self.hb_ts = None  # Datenpunkt (gerade) nicht lesbar: als stehendes Lebenszeichen werten
            self.hb_seen = self.hb_seen or now
        self.io_has_value = temp is not None
        self.io_value = temp.get("val") if temp else None
        self.update(now)

    def note_unreachable(self, now: float | None = None) -> None:
        """ioBroker nicht erreichbar: Online und Lebenszeichen sind unbekannt."""
        self._check_cfg()
        self.io_known = False
        self.update(time.time() if now is None else now)

    async def poll(self, now: float | None = None) -> None:
        """Eine Direktabfrage (ohne eingestellte Adresse: nichts)."""
        c = self._check_cfg()
        if not c.shelly_url:
            return
        try:
            data = await fetch(c)
        except Exception as e:  # noqa: BLE001 - Netz, HTTP, kein JSON: zählt als „nicht erreichbar“
            now = time.time() if now is None else now
            self.d_try = now
            self.d_fails += 1
            self.d_error = None
            self.d_detail = f"{type(e).__name__}: {e}"[:200]
            if self.d_fails == FAILS:
                log.warning("Shelly %s nicht erreichbar: %s", c.shelly_url, self.d_detail)
            self.update(now)
            return
        now = time.time() if now is None else now
        error, value = judge(data)
        self.d_try, self.d_fails, self.d_value = now, 0, value
        if error:
            if error != self.d_error:
                log.warning("Temperaturfühler am Shelly: %s (%s)", error, data)
            self.d_error, self.d_detail = error, str(data.get("errors") or value)[:200]
        else:
            self.d_error, self.d_detail, self.d_ok = None, None, now
            self.last_valid = (int(now * 1000), value)  # type: ignore[arg-type]
        self.update(now)

    # ------------------------------------------------------------ Auswertung
    def _raw(self, now: float) -> tuple[str | None, str | None]:
        """Rohzustand jetzt: (Ausfallursache | "unknown" | None, Ursache der Strecken-Störung | None)."""
        c = self.cfg()
        if not c.monitored():
            return None, None
        online_off = bool(c.online_state) and self.io_known and self.online is False
        silent = (bool(c.heartbeat_state) and self.io_known and self.hb_seen is not None
                  and now - self.hb_seen > c.heartbeat_timeout_min * 60)
        io_bad = "offline" if online_off else "silent" if silent else None
        if c.shelly_url:
            if self.d_try is None or now - self.d_try > 3 * POLL_S:
                return "unknown", None  # noch keine (oder lange keine) Abfrage: wie ohne Direktabfrage
            if self.d_error:
                return self.d_error, None
            if self.d_fails >= FAILS:
                # ioBroker sieht den Shelly, die App nicht: Netzwerk dazwischen
                reach = bool(c.online_state) and self.io_known and self.online is True and not silent
                return ("unreachable" if reach else "offline"), None
            if self.d_ok is None or now - self.d_ok > FRESH_S:
                return "unknown", None  # erster Fehlschlag: abwarten
            return None, io_bad
        if io_bad:
            return io_bad, None
        if not self.io_known:
            return "unknown", None
        if c.fallback_state and self.io_has_value:
            v = _number(self.io_value)
            if v is None:
                return "read", None
            if not plausible(v):
                return "implausible", None
        return None, None

    def _advance(self, ep: Episode | None, cause: str | None, now: float) -> Episode | None:
        if cause == "unknown":
            return ep  # nichts Neues weiß man nicht: Zustand bleibt
        if cause:
            if ep is None:
                return Episode(cause, now, now, confirmed=self.cfg().notify_after_min == 0)
            if ep.ok_since is not None:  # Rückfall während der Erholung
                ep.ok_since, ep.raw_since = None, now
            ep.cause = cause
            if not ep.confirmed and now - ep.raw_since >= self.cfg().notify_after_min * 60:
                ep.confirmed = True
            return ep
        if ep is None:
            return None
        if ep.ok_since is None:
            ep.ok_since = now
        return None if now - ep.ok_since >= RECOVER_S else ep

    def update(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        self._check_cfg()
        fault, link = self._raw(now)
        was = self.fault
        self.fault = self._advance(self.fault, fault, now)
        self.link = self._advance(self.link, link, now) if self.cfg().shelly_url else None
        if self.fault and not was:
            log.warning("Temperatursensor ausgefallen: %s", self.fault.cause)
        elif was and not self.fault:
            log.info("Temperatursensor wieder in Ordnung")

    # ------------------------------------------------------------ Ausgänge
    def fault_cause(self, now: float | None = None) -> str | None:
        """Ursache eines laufenden Ausfalls (sofort, auch vor der Meldung) oder None."""
        self.update(now)
        return self.fault.cause if self.fault else None

    def reading(self, now: float | None = None) -> tuple[int, float] | None:
        """Aktueller Wert direkt vom Shelly (ms, °C), wenn eingerichtet und gültig."""
        now = time.time() if now is None else now
        if not self.cfg().shelly_url or self.d_error or self.d_ok is None or now - self.d_ok > FRESH_S:
            return None
        return self.last_valid

    def device_prefix(self) -> str | None:
        """ioBroker-Geräte-ID des Sensors (z. B. „shelly.2.shelly…#1“), abgeleitet aus Online- bzw. Lebenszeichen-
        Datenpunkt; dient zum Erkennen anderer Geräte am selben Shelly."""
        c = self.cfg()
        for sid in (c.online_state, c.heartbeat_state):
            if sid and sid.count(".") >= 3:
                return sid.rsplit(".", 1)[0]
        return None

    def instance(self) -> str | None:
        """Adapter-Instanz (z. B. „shelly.2“) für Hinweise."""
        c = self.cfg()
        for sid in (c.heartbeat_state, c.online_state, c.fallback_state):
            if sid and sid.count(".") >= 2:
                return ".".join(sid.split(".")[:2])
        return None

    def affected(self) -> list[str]:
        """Namen von Geräten/Pumpe, die über dasselbe Gerät geschaltet werden (fallen mit aus)."""
        prefix = self.device_prefix()
        if not prefix:
            return []
        cfg = get_config()
        names = [d.name for d in cfg.devices.values() if d.switch_id.startswith(prefix + ".")]
        if cfg.pump and cfg.pump.speed_id.startswith(prefix + "."):
            names.append(cfg.pump.name)
        return names

    def snapshot(self, now: float | None = None) -> dict | None:
        """Zustand für Übersicht und Einstellungen; None ohne eingerichtete Überwachung."""
        now = time.time() if now is None else now
        c = self.cfg()
        if not c.monitored():
            return None
        self.update(now)
        f, lk = self.fault, self.link
        ms = lambda s: int(s * 1000) if s else None  # noqa: E731
        return {
            "state": "fault" if f else "ok" if self._raw(now)[0] != "unknown" else "unknown",
            "cause": f.cause if f else None, "since": ms(f.since) if f else None,
            "confirmed": bool(f and f.confirmed), "recovering": bool(f and f.ok_since),
            "link": lk.cause if lk else None, "link_since": ms(lk.since) if lk else None,
            "direct": {"value": self.d_value, "at": ms(self.d_ok), "error": self.d_error,
                       "fails": self.d_fails, "detail": self.d_detail} if c.shelly_url else None,
            "online": self.online if c.online_state and self.io_known else None,
            "heartbeat_age_s": int(now - self.hb_seen) if c.heartbeat_state and self.hb_seen else None,
            "last_valid": list(self.last_valid) if self.last_valid else None,
            "on_fault": c.on_fault,
            "minutes": int((now - f.since) // 60) if f else None,
            "heartbeat_timeout_min": c.heartbeat_timeout_min,
        }

    async def run(self) -> None:
        await asyncio.sleep(3)
        while True:
            try:
                await self.poll()
                self.update()
            except Exception:  # noqa: BLE001
                log.exception("Sensorüberwachung: Durchlauf fehlgeschlagen")
            watchdog.beat("sensor")
            await asyncio.sleep(POLL_S)


# ---------------------------------------------------------------- Vorschläge (Einstellungen)
SHELLY_EXT = re.compile(r"\.Ext\.temperature(\d+)[CF]$")


async def suggest(state_id: str) -> dict:
    """Aus dem Temperatur-Datenpunkt die übrigen Felder vorschlagen: Online-Datenpunkt (statusStates.onlineId des
    Geräteobjekts), beim Shelly-Adapter Lebenszeichen `<Gerät>.uptime`, Adresse aus `<Gerät>.hostname` und die
    Komponente aus dem Namen (Ext.temperature100C → 100)."""
    from .controls import get_controls

    sid = state_id.strip()
    io = get_controls().io
    parts = sid.split(".")
    out: dict[str, Any] = {"online_state": None, "heartbeat_state": None, "shelly_url": None, "shelly_component": None}
    device = None
    for n in range(len(parts) - 1, 2, -1):  # Elternobjekte von innen nach außen, ohne Adapter und Instanz
        oid = ".".join(parts[:n])
        try:
            obj = await io.get_object(oid)
        except Exception:  # noqa: BLE001
            obj = None
        if not obj:
            continue
        common = obj.get("common") or {}
        online = (common.get("statusStates") or {}).get("onlineId")
        if online or obj.get("type") == "device":
            device = oid
            out["online_state"] = online
            break
    shelly = parts[0] == "shelly"
    if device is None and shelly and len(parts) >= 4:
        device = ".".join(parts[:3])
    if device and shelly:
        names = {"online": f"{device}.online", "uptime": f"{device}.uptime", "hostname": f"{device}.hostname"}
        try:
            states, _ = await io.get_many(list(names.values()))
        except Exception:  # noqa: BLE001
            states = {}
        if not out["online_state"] and states.get(names["online"]):
            out["online_state"] = names["online"]
        if states.get(names["uptime"]):
            out["heartbeat_state"] = names["uptime"]
        host = (states.get(names["hostname"]) or {}).get("val")
        if isinstance(host, str) and host.strip():
            out["shelly_url"] = "http://" + host.strip()
        m = SHELLY_EXT.search(sid)
        out["shelly_component"] = int(m.group(1)) if m else None
    return out


_watch: SensorWatch | None = None


def get_watch() -> SensorWatch:
    global _watch
    if _watch is None:
        _watch = SensorWatch()
    return _watch
