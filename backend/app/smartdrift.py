"""Strömungspumpe Aqua Medic SmartDrift/EcoDrift über den ioBroker-Adapter aquamedic-smartdrift (2.28.0).

Der Adapter spricht die Pumpe direkt im Heimnetz an (ohne Cloud und ohne 0–10-V-Kabel). Die App liest über die
REST-API die Datenpunkte einer Instanz und schreibt Befehle mit ack=false; der Adapter setzt ack=true, sobald die Pumpe
den neuen Wert meldet. Die App setzt die Leistung (control.flow) samt Ein/Aus, ab 2.30.0 auch Strömungsmodus
(control.mode) und Frequenz (control.frequency), und startet bzw. beendet das Spülprogramm des Adapters
(programs.rinse). App-Pumpenplan, Szenen und Wasserwechsel/Fütterung setzen nur die Leistung.

Verhalten der Pumpe (README des Adapters):
- Unter 30 % hebt die Pumpe den Wert auf 30 % an; 0 % heißt hier „Pumpe aus“ (control.power = false).
- Läuft der eigene Zeitplan der Pumpe (control.timer), gelten dessen Werte (schedule.*). Setzt die App einen Wert,
  schaltet sie den Zeitplan aus, sonst würde er ihn gleich wieder überschreiben, und schreibt Modus und Frequenz so mit,
  wie sie gerade aus dem Zeitplan kamen.
- Ab 2.31.0 kann der Zeitplan der Pumpe statt des App-Pumpenplans gelten (Seite Zeitpläne, Setting
  pump_schedule_source = "pump", Logik in schedules.Scheduler und smartdrift_plan). Dann schaltet die App ihn nach
  einer Übersteuerung (bis zum nächsten Eintrag), nach Fütterung/Wasserwechsel und Szenen wieder ein und liest bzw.
  schreibt den Plan selbst (schedule.slots).
- Die eigene Futterpause der Pumpe (control.feed) stoppt sie ganz; die App beendet sie, wenn sie die Pumpe einschaltet.
- Ein Programm des Adapters (Spülen bzw. Füttern) merkt sich Modus, Leistung, Frequenz, Ein/Aus und Zeitplan, lässt die
  Pumpe konstant laufen und stellt danach alles zurück, auch wenn die App gerade nicht läuft. Dauer und Leistung stehen in
  den Einstellungen der Instanz (native.rinseMinutes/rinseFlow); die App liest sie nur. Solange ein Programm läuft,
  schreibt die App keine Werte (sie würden am Ende ohnehin überschrieben).
"""
from __future__ import annotations
from .i18n import _

import json
from dataclasses import dataclass, field
from typing import Any

from . import smartdrift_plan

# Name in der App -> Datenpunkt unterhalb der Instanz
STATES = {
    "connection": "info.connection",
    "power": "control.power",
    "flow": "control.flow",
    "mode": "control.mode",
    "frequency": "control.frequency",
    "timer": "control.timer",
    "feed": "control.feed",
    "auto_mode": "schedule.mode",
    "auto_flow": "schedule.flow",
    "auto_frequency": "schedule.frequency",
    "slots": "schedule.slots",
    "faults": "faults.list",
    "program": "programs.active",
    "ends_at": "programs.endsAt",
    "saved": "programs.saved",
}
AUTO_STOPPED = (0, 5)  # Modus des Pumpen-Zeitplans, in dem sie steht: 0 = aus, 5 = Futterpause
MODES = ("classic", "sine", "random", "constant")  # control.mode 0–3 (im Pumpen-Zeitplan schedule.mode 1–4)
CONSTANT = MODES.index("constant")
FREQ_MIN = 5  # kleinere Frequenzen hebt die Pumpe (bzw. der Adapter) selbst auf 5 % an
RINSE = "rinse"
RINSE_DEFAULT = {"flow": 75, "minutes": 15}  # Standard des Adapters, falls die Instanz nicht lesbar ist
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


def clamp_frequency(percent: float) -> int:
    """Frequenz, wie die Pumpe sie annimmt: 5–100 %."""
    return int(round(min(100, max(FREQ_MIN, percent))))


def adapter_object(instance: str) -> str:
    """Objekt der Instanz in ioBroker (enthält unter native die Einstellungen der Programme)."""
    return f"system.adapter.{instance}"


def rinse_settings(obj: dict | None) -> dict | None:
    """Leistung und Dauer des Spülprogramms aus dem Instanz-Objekt; None, wenn nicht lesbar."""
    native = (obj or {}).get("native")
    if not isinstance(native, dict):
        return None
    flow, minutes = _num(native.get("rinseFlow")), _num(native.get("rinseMinutes"))
    # Wie der Adapter: fehlende oder unsinnige Werte -> Standard (Leistung 0–100, Dauer 1–240 Min.)
    flow = RINSE_DEFAULT["flow"] if flow is None or not 0 <= flow <= 100 else flow
    minutes = RINSE_DEFAULT["minutes"] if minutes is None or not 1 <= minutes <= 240 else minutes
    return {"flow": int(round(max(30, flow))), "minutes": int(round(minutes))}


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
    mode: int | None = None        # Strömungsmodus 0–3 (MODES)
    frequency: float | None = None
    timer: bool = False            # eigener Zeitplan der Pumpe läuft
    feed: bool = False             # eigene Futterpause der Pumpe läuft (Pumpe steht)
    auto_mode: int | None = None
    auto_flow: float | None = None
    auto_frequency: float | None = None
    slots: list | None = None      # eigener Zeitplan der Pumpe (smartdrift_plan.Entry), None = nicht lesbar
    faults: list[str] = field(default_factory=list)  # Schlüssel, z. B. ["dryRun"]
    program: str = ""              # Programm des Adapters („feed“, „rinse“)
    ends_at: int | None = None     # Ende des Programms (ms)
    saved: dict | None = None      # Werte, die nach dem Programm zurückkommen (programs.saved)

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

    @property
    def wave_mode(self) -> int | None:
        """Strömungsmodus, mit dem die Pumpe gerade läuft (beim eigenen Zeitplan dessen Modus)."""
        if self.timer and self.auto_mode is not None and 1 <= self.auto_mode <= len(MODES):
            return self.auto_mode - 1
        return self.mode if self.mode is not None and 0 <= self.mode < len(MODES) else None

    @property
    def wave_frequency(self) -> float | None:
        """Frequenz, mit der die Pumpe gerade läuft (beim eigenen Zeitplan dessen Frequenz)."""
        if self.timer and self.auto_frequency is not None:
            return self.auto_frequency
        return self.frequency

    def view(self) -> dict:
        """Für Steuerung und Einstellungen."""
        mode = self.wave_mode
        return {"found": self.found, "connected": self.connected, "power": self.power, "timer": self.timer,
                "feed": self.feed, "faults": [fault_name(f) for f in self.faults],
                "program": program_name(self.program) if self.program else None,
                "program_key": self.program or None, "ends_at": self.ends_at if self.program else None,
                "mode": MODES[mode] if mode is not None else None, "frequency": self.wave_frequency,
                "restore": self._restore_view() if self.program else None}

    def _restore_view(self) -> dict | None:
        s = self.saved or {}
        flow, freq, mode = _num(s.get("flow")), _num(s.get("frequency")), _num(s.get("mode"))
        if flow is None or freq is None or not isinstance(s.get("power"), bool):
            return None
        return {"power": s["power"], "mode": MODES[int(mode)] if mode is not None and 0 <= mode < len(MODES) else None,
                "flow": int(round(flow)), "frequency": int(round(freq))}


def parse(states: dict[str, dict | None]) -> Status:
    """Status aus den gelesenen Datenpunkten (Schlüssel wie in STATES)."""
    val = lambda name: (states.get(name) or {}).get("val")  # noqa: E731
    conn = states.get("connection")
    mode = _num(val("auto_mode"))
    wave = _num(val("mode"))
    ends = _num(val("ends_at"))
    saved = val("saved")
    if isinstance(saved, str):
        try:
            saved = json.loads(saved) if saved.strip() else None
        except ValueError:
            saved = None
    faults = [f.strip() for f in str(val("faults") or "").split(",") if f.strip()]
    return Status(
        found=conn is not None,
        connected=bool(_bool(val("connection"))),
        power=_bool(val("power")),
        flow=_num(val("flow")),
        mode=None if wave is None else int(wave),
        frequency=_num(val("frequency")),
        timer=bool(_bool(val("timer"))),
        feed=bool(_bool(val("feed"))),
        auto_mode=None if mode is None else int(mode),
        auto_flow=_num(val("auto_flow")),
        auto_frequency=_num(val("auto_frequency")),
        slots=smartdrift_plan.parse_slots(val("slots")),
        faults=faults,
        program=str(val("program") or ""),
        ends_at=int(ends) if ends else None,
        # programs.saved enthält den ganzen Datensatz des Programms: {program, endsAt, saved: {power, mode, …}}
        saved=saved.get("saved") if isinstance(saved, dict) and isinstance(saved.get("saved"), dict) else None,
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
    if st.timer:
        # … und auch Modus und Frequenz nicht verlässlich (2.31.0): so weiter, wie sie gerade aus dem Zeitplan kamen
        if st.wave_mode is not None:
            out.append(("control.mode", st.wave_mode))
        if st.wave_frequency is not None:
            out.append(("control.frequency", clamp_frequency(st.wave_frequency)))
    return out


def assume(st: Status, value: int) -> None:
    """Zustand nach den Befehlen annehmen, bis der Adapter ihn bestätigt (nächste Abfrage)."""
    if value > 0 and st.timer:
        mode, freq = st.wave_mode, st.wave_frequency
        if mode is not None:
            st.mode = mode
        if freq is not None:
            st.frequency = float(clamp_frequency(freq))
    st.timer = False
    if value <= 0:
        st.power = False
        return
    st.feed, st.power, st.flow = False, True, float(value)


def resume_commands(st: Status) -> list[tuple[str, Any]]:
    """Befehle, damit die Pumpe wieder ihren eigenen Zeitplan fährt (2.31.0): Futterpause aus, Pumpe ein, Zeitplan an."""
    out: list[tuple[str, Any]] = []
    if st.feed:
        out.append(("control.feed", False))
    if st.power is not True:
        out.append(("control.power", True))
    if not st.timer:
        out.append(("control.timer", True))
    return out


def assume_resume(st: Status) -> None:
    st.feed, st.power, st.timer = False, True, True


def release_commands(st: Status, floor: int) -> list[tuple[str, Any]]:
    """Befehle beim Wechsel vom Zeitplan der Pumpe zurück zur App: Zeitplan aus, Strömung, Modus und Frequenz so,
    wie sie gerade aus dem Zeitplan kamen (danach behält die Pumpe sie nicht verlässlich). Stand die Pumpe laut Plan
    gerade (Aus, Futterpause), läuft sie mit ihrer manuellen Strömung weiter; der App-Pumpenplan übernimmt danach."""
    if not st.timer:
        return []
    out: list[tuple[str, Any]] = [("control.timer", False)]
    flow = st.auto_flow if st.auto_mode not in AUTO_STOPPED and st.auto_flow else st.flow
    if flow is not None:
        out.append(("control.flow", int(round(min(100, max(floor, flow))))))
    if st.wave_mode is not None:
        out.append(("control.mode", st.wave_mode))
    if st.wave_frequency is not None:
        out.append(("control.frequency", clamp_frequency(st.wave_frequency)))
    return out


def assume_release(st: Status, cmds: list[tuple[str, Any]]) -> None:
    values = dict(cmds)
    st.timer = False
    if "control.flow" in values:
        st.flow = float(values["control.flow"])
    if "control.mode" in values:
        st.mode = values["control.mode"]
    if "control.frequency" in values:
        st.frequency = float(values["control.frequency"])


def wave_commands(st: Status, mode: int | None = None, frequency: int | None = None) -> list[tuple[str, Any]]:
    """Befehle, damit die Pumpe mit diesem Modus bzw. dieser Frequenz läuft (None = bleibt).

    Läuft der eigene Zeitplan der Pumpe, wird er ausgeschaltet. Danach behält die Pumpe dessen Werte nicht verlässlich,
    deshalb schreibt die App dann Modus, Leistung und Frequenz so, wie sie gerade angezeigt wurden."""
    out: list[tuple[str, Any]] = []
    if st.timer:
        want_mode = mode if mode is not None else st.wave_mode
        want_freq = frequency if frequency is not None else st.wave_frequency
        out.append(("control.timer", False))
        if st.auto_mode in AUTO_STOPPED:
            out.append(("control.power", False))  # der Zeitplan hatte sie angehalten: bleibt aus
        elif st.auto_flow is not None:
            out.append(("control.flow", int(round(st.auto_flow))))
        if want_mode is not None:
            out.append(("control.mode", want_mode))
        if want_freq is not None:
            out.append(("control.frequency", clamp_frequency(want_freq)))
        return out
    if mode is not None and mode != st.mode:
        out.append(("control.mode", mode))
    if frequency is not None and (st.frequency is None or abs(st.frequency - frequency) >= 0.5):
        out.append(("control.frequency", frequency))
    return out


def assume_wave(st: Status, mode: int | None, frequency: int | None) -> None:
    """Zustand nach wave_commands annehmen, bis der Adapter ihn bestätigt."""
    if st.timer:
        if mode is None:
            mode = st.wave_mode
        if frequency is None and st.wave_frequency is not None:
            frequency = clamp_frequency(st.wave_frequency)
        if st.auto_mode in AUTO_STOPPED:
            st.power = False
        elif st.auto_flow is not None:
            st.flow = float(round(st.auto_flow))
        st.timer = False
    if mode is not None:
        st.mode = mode
    if frequency is not None:
        st.frequency = float(frequency)
