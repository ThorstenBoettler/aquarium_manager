"""Eigener Zeitplan der SmartDrift (Datenpunkt `schedule.slots` des Adapters aquamedic-smartdrift), ab 2.31.0.

Reine Logik ohne I/O, Zeiten lokal als Minuten seit Mitternacht.

Die Pumpe speichert bis zu 48 Einträge (Start, Ende, Modus, Strömung, Frequenz, Wellenform bzw. Dauer der Futterpause)
und fährt sie jeden Tag gleich, solange `control.timer` an ist. Verhalten laut README des Adapters (an einer
SmartDrift 7.1 getestet):
- Zu Zeiten ohne Eintrag steht die Pumpe. Ein leerer Plan heißt also: steht den ganzen Tag.
- Ein Eintrag „Futterpause“ stoppt sie bis zum Ende des Eintrags, auch wenn `feedTime` kürzer ist.
- Einträge dürfen sich nicht überschneiden und nicht über Mitternacht gehen; der letzte endet spätestens 23:59, außer
  ein einziger Eintrag 00:00–24:00.

In der App bearbeitet man den Plan als Schritte „ab Uhrzeit gilt …“ (wie den App-Pumpenplan). `entries_from_steps`
baut daraus lückenlose Einträge: der letzte Schritt läuft über Mitternacht bis zum ersten weiter, nach einer
Futterpause läuft weiter, was davor galt. `steps_from_entries` macht aus einem Plan der Pumpe (z. B. aus der
Aqua-Medic-App) wieder Schritte; Lücken werden dabei zu Schritten „Aus“, weil die Pumpe dort ohnehin steht.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from typing import Any

from .i18n import _

DAY = 24 * 60
LAST_END = DAY - 1  # 23:59: später kann ein Eintrag nicht enden (außer ganztags 00:00–24:00)
SLOTS = 48          # Plätze in der Pumpe
MAX_STEPS = 24
WAVE_MODES = ("classic", "sine", "random", "constant")
MODES = (*WAVE_MODES, "feed", "off")
WAVE_FORMS = ("pulse", "crossflow")
FLOW_MIN, FREQ_MIN, FEED_MAX = 30, 5, 60
GAP = "gap"  # Lücke: kein Eintrag, die Pumpe steht


class PlanError(ValueError):
    """Plan ungültig; die Meldung ist übersetzt und für die Oberfläche gedacht."""


@dataclass(frozen=True)
class Entry:
    """Ein Eintrag im Zeitplan der Pumpe (bzw. ein Abschnitt des Tages, `mode` = GAP für eine Lücke)."""
    start: int
    end: int
    mode: str
    flow: int | None = None
    frequency: int | None = None
    wave_form: str | None = None

    @property
    def minutes(self) -> int:
        return self.end - self.start

    def same(self, other: "Entry") -> bool:
        """Gleiche Wirkung (Zeiten egal): darf zusammengefasst werden. Lücke und „Aus“ gelten nicht als gleich."""
        if self.mode != other.mode:
            return False
        if self.mode in WAVE_MODES:
            return (self.flow, self.frequency, self.wave_form or "pulse") == (other.flow, other.frequency, other.wave_form or "pulse")
        return True

    @property
    def stops(self) -> bool:
        """Pumpe steht (Aus, Futterpause, Lücke)."""
        return self.mode not in WAVE_MODES

    def view(self) -> dict:
        out: dict[str, Any] = {"start": hhmm(self.start), "end": hhmm(self.end), "mode": self.mode}
        if self.mode in WAVE_MODES:
            out.update(flow=self.flow, frequency=self.frequency, wave_form=self.wave_form or "pulse")
        elif self.mode == "feed":
            out["minutes"] = self.minutes
        return out


def hhmm(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def _minute(value: Any, allow_24: bool = False) -> int | None:
    if not isinstance(value, str) or len(value.strip()) not in (4, 5) or ":" not in value:
        return None
    h, _sep, m = value.strip().partition(":")
    if not (h.isdigit() and m.isdigit() and len(m) == 2):
        return None
    total = int(h) * 60 + int(m)
    if int(m) > 59 or total > DAY or (total == DAY and not allow_24):
        return None
    return total


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ Lesen
def parse_slots(raw: Any) -> list[Entry] | None:
    """Einträge aus `schedule.slots` (JSON-Text oder Liste), nach Start sortiert; None = nicht lesbar."""
    data = raw
    if isinstance(raw, str):
        if not raw.strip():
            return None
        try:
            data = json.loads(raw)
        except ValueError:
            return None
    if not isinstance(data, list):
        return None
    out: list[Entry] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        start, end = _minute(item.get("start")), _minute(item.get("end"), allow_24=True)
        if start is None or end is None:
            continue
        if end == 0 and start == 0:
            end = DAY
        if end <= start:
            continue
        mode = item.get("mode")
        mode = mode if mode in MODES else "off"  # unbekannter Modus (gibt es laut Adapter nicht): Pumpe steht vermutlich
        if mode in WAVE_MODES:
            flow, freq = _int(item.get("flow")), _int(item.get("frequency"))
            wf = item.get("waveForm") if item.get("waveForm") in WAVE_FORMS else "pulse"
            out.append(Entry(start, end, mode, max(FLOW_MIN, min(100, flow or FLOW_MIN)),
                             max(FREQ_MIN, min(100, 100 if freq is None else freq)), wf))
        else:
            out.append(Entry(start, end, mode))
    return sorted(out, key=lambda e: (e.start, e.end))


def gaps(entries: list[Entry]) -> list[tuple[int, int]]:
    """Zeiten ohne Eintrag (die Pumpe steht dann). Die Minute 23:59–24:00 zählt nicht, sie kann kein Eintrag abdecken."""
    out: list[tuple[int, int]] = []
    covered = 0
    for e in sorted(entries, key=lambda x: x.start):
        if e.start > covered:
            out.append((covered, e.start))
        covered = max(covered, e.end)
    if covered < LAST_END:
        out.append((covered, LAST_END))
    return out


def timeline(entries: list[Entry]) -> list[Entry]:
    """Der ganze Tag 0–24 Uhr in Abschnitten; Lücken als GAP. Ein Eintrag bis 23:59 gilt bis Mitternacht."""
    out: list[Entry] = []
    covered = 0
    for e in sorted(entries, key=lambda x: x.start):
        start = max(e.start, covered)  # überschneidende Einträge (nicht vom Adapter geschrieben): der frühere gilt
        if e.end <= start:
            continue
        if start > covered:
            out.append(Entry(covered, start, GAP))
        out.append(replace(e, start=start))
        covered = e.end
    if covered >= LAST_END and out:
        out[-1] = replace(out[-1], end=DAY)
    elif covered < DAY:
        out.append(Entry(covered, DAY, GAP))
    return out


def _merged(segs: list[Entry]) -> list[Entry]:
    out: list[Entry] = []
    for s in segs:
        if out and out[-1].end == s.start and out[-1].same(s):
            out[-1] = replace(out[-1], end=s.end)
        else:
            out.append(s)
    return out


def entry_at(entries: list[Entry], minute: int) -> Entry:
    """Abschnitt, der zu dieser Minute gilt (GAP = kein Eintrag)."""
    for s in timeline(entries):
        if s.start <= minute < s.end:
            return s
    return Entry(0, DAY, GAP)


def changes(entries: list[Entry]) -> list[Entry]:
    """Abschnitte des Tages, an deren Beginn sich etwas ändert (gleiche Nachbarn zusammengefasst, auch über
    Mitternacht: ein Abschnitt ab 0 Uhr, der den letzten des Vortags fortsetzt, ist keine Änderung)."""
    segs = _merged(timeline(entries))
    if len(segs) > 2 and segs[0].same(segs[-1]):  # der letzte läuft über Mitternacht weiter (Ende dann > 24 Uhr)
        segs = segs[1:-1] + [replace(segs[-1], end=DAY + segs[0].end)]
    return segs


def next_change(entries: list[Entry], now: datetime) -> tuple[datetime, Entry] | None:
    """Nächster Zeitpunkt, an dem der Plan etwas anderes macht, und was dann gilt. None, wenn er ganztags gleich ist."""
    segs = changes(entries)
    if len(segs) < 2:
        return None
    minute = now.hour * 60 + now.minute
    for day in (0, 1):
        for s in segs:
            if day or s.start > minute:
                return datetime.combine(now.date() + timedelta(days=day), time(0)) + timedelta(minutes=s.start), s
    return None


# ------------------------------------------------------------------ Schritte <-> Einträge
def steps_from_entries(entries: list[Entry]) -> list[dict]:
    """Schritte für den Editor aus dem Plan der Pumpe. Leerer Plan = keine Schritte."""
    if not entries:
        return []
    segs = changes(entries)
    n = len(segs)
    steps: list[dict] = []
    absorbed: set[int] = set()
    for i, s in enumerate(segs):
        if i in absorbed:
            continue
        if s.mode == "feed":
            prev, nxt = segs[(i - 1) % n], segs[(i + 1) % n]
            steps.append({"time": hhmm(s.start), "mode": "feed", "minutes": min(FEED_MAX, s.minutes)})
            if s.minutes > FEED_MAX:  # stoppt bis zum Ende des Eintrags: der Rest steht wie „Aus“
                steps.append({"time": hhmm((s.start + FEED_MAX) % DAY), "mode": "off"})
            elif n >= 3 and nxt.mode != "feed" and prev.same(nxt):
                absorbed.add((i + 1) % n)  # danach weiter wie vorher: kein eigener Schritt
                if (i + 1) % n < i:
                    steps = [st for st in steps if st["time"] != hhmm(nxt.start)]
            continue
        step: dict[str, Any] = {"time": hhmm(s.start), "mode": "off" if s.mode == GAP else s.mode}
        if s.mode == GAP:
            step["gap"] = True
        if s.mode in WAVE_MODES:
            step.update(flow=s.flow, frequency=s.frequency, wave_form=s.wave_form or "pulse")
        steps.append(step)
    return sorted(steps, key=lambda st: st["time"])


def _check_step(raw: dict) -> dict:
    t = _minute(raw.get("time"))
    if t is None:
        raise PlanError(_("Ungültige Uhrzeit: {t}", t=raw.get("time")))
    mode = raw.get("mode")
    if mode not in MODES:
        raise PlanError(_("Unbekannter Modus um {t}", t=hhmm(t)))
    step: dict[str, Any] = {"t": t, "mode": mode}
    if mode in WAVE_MODES:
        flow = _int(raw.get("flow"))
        freq = _int(raw.get("frequency"))
        freq = 100 if freq is None else freq
        if flow is None or not FLOW_MIN <= flow <= 100:
            raise PlanError(_("Strömung um {t}: {lo}–100 % (die SmartDrift kann nicht weniger)", t=hhmm(t), lo=FLOW_MIN))
        if not FREQ_MIN <= freq <= 100:
            raise PlanError(_("Frequenz um {t}: {lo}–100 %", t=hhmm(t), lo=FREQ_MIN))
        wf = raw.get("wave_form") or "pulse"
        if wf not in WAVE_FORMS:
            raise PlanError(_("Unbekannte Wellenform um {t}", t=hhmm(t)))
        step.update(flow=flow, frequency=freq, wave_form=wf)
    elif mode == "feed":
        minutes = _int(raw.get("minutes"))
        if minutes is None or not 1 <= minutes <= FEED_MAX:
            raise PlanError(_("Futterpause um {t}: 1–{n} Minuten", t=hhmm(t), n=FEED_MAX))
        step["minutes"] = minutes
    return step


def entries_from_steps(raw_steps: list[dict]) -> list[Entry]:
    """Lückenlose Einträge für die Pumpe aus Schritten; PlanError mit verständlicher Meldung, wenn das nicht geht."""
    if not raw_steps:
        raise PlanError(_("Der Zeitplan braucht mindestens einen Schritt."))
    if len(raw_steps) > MAX_STEPS:
        raise PlanError(_("Höchstens {n} Schritte.", n=MAX_STEPS))
    steps = sorted((_check_step(s) for s in raw_steps), key=lambda s: s["t"])
    times = [s["t"] for s in steps]
    if len(set(times)) != len(times):
        raise PlanError(_("Jede Uhrzeit darf nur einmal vorkommen"))
    if all(s["mode"] == "feed" for s in steps):
        raise PlanError(_("Mindestens ein Schritt braucht einen anderen Modus als Futterpause."))

    def entry(start: int, end: int, s: dict) -> Entry:
        if s["mode"] in WAVE_MODES:
            return Entry(start, end, s["mode"], s["flow"], s["frequency"], s["wave_form"])
        return Entry(start, end, s["mode"])

    n = len(steps)
    segs: list[Entry] = []  # auf einem Kreis ab dem ersten Schritt (Minuten bis < erster + 24 h)
    for i, s in enumerate(steps):
        start = s["t"]
        end = steps[i + 1]["t"] if i + 1 < n else steps[0]["t"] + DAY
        if s["mode"] == "feed":
            feed_end = start + s["minutes"]
            if feed_end > end:
                raise PlanError(_("Die Futterpause um {t} reicht in den nächsten Schritt um {n}.",
                                  t=hhmm(start), n=hhmm(end % DAY)))
            segs.append(Entry(start, feed_end, "feed"))
            if feed_end < end:  # danach weiter wie vor der Futterpause
                base = next(steps[(i - k) % n] for k in range(1, n + 1) if steps[(i - k) % n]["mode"] != "feed")
                segs.append(entry(feed_end, end, base))
        else:
            segs.append(entry(start, end, s))
    day: list[Entry] = []
    for s in segs:  # auf 0–24 Uhr abbilden, über Mitternacht teilen
        if s.start >= DAY:
            day.append(replace(s, start=s.start - DAY, end=s.end - DAY))
        elif s.end > DAY:
            day += [replace(s, end=DAY), replace(s, start=0, end=s.end - DAY)]
        else:
            day.append(s)
    day = _merged(sorted(day, key=lambda e: e.start))
    if len(day) == 1:
        return [replace(day[0], start=0, end=DAY)]  # ganztags: 00:00–24:00
    out = []
    for e in day:
        if e.end == DAY:
            e = replace(e, end=LAST_END)
        if e.end > e.start:
            out.append(e)
    if len(out) > SLOTS:
        raise PlanError(_("Daraus werden {n} Einträge, die Pumpe speichert höchstens {max}. Bitte Schritte zusammenfassen.",
                          n=len(out), max=SLOTS))
    return out


def to_slots(entries: list[Entry]) -> list[dict]:
    """Einträge im Format von `schedule.slots` (der Adapter vergibt die Plätze selbst)."""
    out = []
    for e in entries:
        slot: dict[str, Any] = {"start": hhmm(e.start), "end": "24:00" if e.end == DAY else hhmm(e.end), "mode": e.mode}
        if e.mode in WAVE_MODES:
            slot.update(flow=e.flow, frequency=e.frequency, waveForm=e.wave_form or "pulse")
        elif e.mode == "feed":
            slot["feedTime"] = max(1, min(FEED_MAX, e.minutes))
        out.append(slot)
    return out


def key(entries: list[Entry] | None) -> tuple | None:
    """Vergleichswert (z. B. ob die Pumpe einen geschriebenen Plan übernommen hat)."""
    if entries is None:
        return None
    return tuple((e.start, e.end, e.mode, e.flow, e.frequency, (e.wave_form or "pulse") if e.mode in WAVE_MODES else None)
                 for e in entries)


def curve(entries: list[Entry]) -> list[list]:
    """Tagesverlauf für das Diagramm: [Startminute, Endminute, Modus, Strömung] (Strömung 0, wenn die Pumpe steht)."""
    return [[s.start, s.end, s.mode, 0 if s.stops else s.flow] for s in _merged(timeline(entries))]
