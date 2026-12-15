"""Strömungspumpe Aqua Medic SmartDrift/EcoDrift über den ioBroker-Adapter aquamedic-smartdrift (2.28.0).

Der Adapter spricht die Pumpe direkt im Heimnetz an (ohne Cloud und ohne 0–10-V-Kabel). Die App liest über die
REST-API die Datenpunkte einer Instanz und schreibt Befehle mit ack=false; der Adapter setzt ack=true, sobald die Pumpe
den neuen Wert meldet. Geregelt wird nur die Leistung (control.flow) samt Ein/Aus; Wellenmodus und Frequenz bleiben,
wie sie an der Pumpe eingestellt sind.

Verhalten der Pumpe (README des Adapters):
- Unter 30 % hebt die Pumpe den Wert auf 30 % an; 0 % heißt hier „Pumpe aus“ (control.power = false).
- Läuft der eigene Zeitplan der Pumpe (control.timer), gelten dessen Werte (schedule.*). Setzt die App einen Wert,
  schaltet sie den Zeitplan aus, sonst würde er ihn gleich wieder überschreiben.
- Die eigene Futterpause der Pumpe (control.feed) stoppt sie ganz; die App beendet sie, wenn sie die Pumpe einschaltet.
"""
from __future__ import annotations
from .i18n import _

from dataclasses import dataclass, field
from typing import Any

# Name in der App -> Datenpunkt unterhalb der Instanz
STATES = {
    "connection": "info.connection",
    "power": "control.power",
    "flow": "control.flow",
    "timer": "control.timer",
    "feed": "control.feed",
    "auto_mode": "schedule.mode",
    "auto_flow": "schedule.flow",
    "faults": "faults.list",
    "program": "programs.active",
}
AUTO_STOPPED = (0, 5)  # Modus des Pumpen-Zeitplans, in dem sie steht: 0 = aus, 5 = Futterpause
FAULTS = ("overcurrent", "overvoltage", "overtemperature", "undervoltage", "lockedRotor", "dryRun", "moduleLink")


def fault_name(key: str) -> str:
    names = {
        "overcurrent": _("Überstrom Motor"), "overvoltage": _("Überspannung"), "overtemperature": _("Übertemperatur"),
        "undervoltage": _("Unterspannung"), "lockedRotor": _("Rotor blockiert"), "dryRun": _("Trockenlauf"),
        "moduleLink": _("Verbindung zum WLAN-Modul"),
    }
    return names.get(key, key)


def program_name(key: str) -> str:
    return {"feed": _("Füttern"), "rinse": _("Spülen")}.get(key, key)


def ids(instance: str) -> dict[str, str]:
    """Name in der App -> vollständige Datenpunkt-ID in ioBroker."""
    return {name: f"{instance}.{sid}" for name, sid in STATES.items()}


def _bool(val: Any) -> bool | None:
    if val is None:
        return None
    if isinstance(val, str):
        return val.strip().lower() in ("true", "1", "on")
    return bool(val)


def _num(val: Any) -> float | None:
    try:
        return None if val is None or isinstance(val, bool) else float(val)
    except (TypeError, ValueError):
        return None


@dataclass
class Status:
    """Zustand der Pumpe, wie ihn der Adapter meldet."""
    found: bool = False            # Instanz gefunden (info.connection existiert)
    connected: bool = False        # Adapter ist mit der Pumpe verbunden
    power: bool | None = None
    flow: float | None = None
    timer: bool = False            # eigener Zeitplan der Pumpe läuft
    feed: bool = False             # eigene Futterpause der Pumpe läuft (Pumpe steht)
    auto_mode: int | None = None
    auto_flow: float | None = None
    faults: list[str] = field(default_factory=list)  # Schlüssel, z. B. ["dryRun"]
    program: str = ""              # Programm des Adapters („feed“, „rinse“)

    @property
    def speed(self) -> float | None:
        """Tatsächliche Leistung in % (0 = steht); None = unbekannt (Instanz fehlt oder Pumpe nicht verbunden)."""
        if not self.connected or self.power is None:
            return None
        if not self.power or self.feed:
            return 0.0
        if self.timer:
            if self.auto_mode in AUTO_STOPPED:
                return 0.0
            return self.auto_flow
        return self.flow

    def view(self) -> dict:
        """Für Steuerung und Einstellungen."""
        return {"found": self.found, "connected": self.connected, "power": self.power, "timer": self.timer,
                "feed": self.feed, "faults": [fault_name(f) for f in self.faults],
                "program": program_name(self.program) if self.program else None}


def parse(states: dict[str, dict | None]) -> Status:
    """Status aus den gelesenen Datenpunkten (Schlüssel wie in STATES)."""
    val = lambda name: (states.get(name) or {}).get("val")  # noqa: E731
    conn = states.get("connection")
    mode = _num(val("auto_mode"))
    faults = [f.strip() for f in str(val("faults") or "").split(",") if f.strip()]
    return Status(
        found=conn is not None,
        connected=bool(_bool(val("connection"))),
        power=_bool(val("power")),
        flow=_num(val("flow")),
        timer=bool(_bool(val("timer"))),
        feed=bool(_bool(val("feed"))),
        auto_mode=None if mode is None else int(mode),
        auto_flow=_num(val("auto_flow")),
        faults=faults,
        program=str(val("program") or ""),
    )


def commands(st: Status, value: int) -> list[tuple[str, Any]]:
    """Befehle (Datenpunkt unterhalb der Instanz, Wert) in dieser Reihenfolge, damit die Pumpe mit `value` % läuft.

    Der Adapter schreibt sie nacheinander und wartet jeweils auf die Bestätigung der Pumpe. Was schon stimmt, wird
    nicht geschrieben."""
    out: list[tuple[str, Any]] = []
    if value <= 0:
        if st.timer:
            out.append(("control.timer", False))
        if st.power is not False or st.timer:
            out.append(("control.power", False))
        return out
    if st.feed:
        out.append(("control.feed", False))
    if st.timer:
        out.append(("control.timer", False))
    if st.power is not True:
        out.append(("control.power", True))
    # Nach dem Ausschalten des Zeitplans behält die Pumpe dessen Leistung: dann immer schreiben
    if st.timer or st.flow is None or abs(st.flow - value) >= 0.5:
        out.append(("control.flow", value))
    return out


def assume(st: Status, value: int) -> None:
    """Zustand nach den Befehlen annehmen, bis der Adapter ihn bestätigt (nächste Abfrage)."""
    st.timer = False
    if value <= 0:
        st.power = False
        return
    st.feed, st.power, st.flow = False, True, float(value)
