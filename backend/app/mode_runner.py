"""Fütterung und Wasserwechsel ohne ioBroker-Skript (`feeding.managed` bzw. `waterchange.managed`).

Ohne diese Option schreibt die App nur den Trigger, und ein ioBroker-Skript setzt Aktiv-Status und Restzeit. Mit ihr
führt die App den Ablauf selbst:

- Der Zustand (läuft seit, Ende der Fütterung) steht in der Datenbank und übersteht einen Neustart. Er gilt auch, wenn
  ioBroker gerade nicht erreichbar ist.
- Die Datenpunkte in ioBroker (Trigger, Aktiv-Status, Restzeit) werden diesem Zustand nachgeführt (als bestätigter
  Wert, ack=true); was nicht geschrieben werden konnte, holt der nächste Durchlauf nach.
- Ändert jemand den Trigger in ioBroker (VIS, Taster, Sprachassistent), startet bzw. beendet die App den Modus. Erkannt
  wird eine Änderung gegenüber dem zuletzt gesehenen oder selbst geschriebenen Wert, nicht der Wert an sich; erneutes
  Auslösen während einer laufenden Fütterung startet die Zeit daher nicht neu.
- Die Fütterung endet nach `feeding.duration_min` Minuten. Der Wasserwechsel endet nie von selbst.
- Wird die Option eingeschaltet, während in ioBroker gerade ein Modus aktiv ist, läuft er in der App weiter.

`sync()` läuft bei jedem Abfragen des Status (controls.refresh), `command()` bei einem Befehl aus der App.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from typing import TYPE_CHECKING, Any, Callable

from .config import get_config

if TYPE_CHECKING:
    from .controls import Controls

log = logging.getLogger("aquarium.mode_runner")
FEEDING = "feeding"
WATERCHANGE = "waterchange"
MODES = (FEEDING, WATERCHANGE)
SETTING = "mode_runs"
REMAINING_EVERY_S = 5  # Restzeit höchstens so oft nach ioBroker schreiben

# runs:  Modus -> {"since": s, "until": s | None, "user": Name | None}  (läuft gerade)
# ended: Modus -> s  (zuletzt beendet)
# seen:  Modus -> zuletzt gesehener bzw. geschriebener Wert des Triggers (fehlt = noch nicht übernommen)
_state: dict = {"runs": {}, "ended": {}, "seen": {}}
_loaded = False
_remaining_written = 0.0


def _empty() -> dict:
    return {"runs": {}, "ended": {}, "seen": {}}


def reset() -> None:
    """Für Tests: alles vergessen."""
    global _state, _loaded, _remaining_written
    _state, _loaded, _remaining_written = _empty(), False, 0.0


def _load() -> None:
    global _state, _loaded
    from .db import get_setting

    try:
        data = json.loads(get_setting(SETTING) or "{}")
    except ValueError:
        data = {}
    _state = {**_empty(), **{k: v for k, v in data.items() if k in ("runs", "ended", "seen") and isinstance(v, dict)}}
    _loaded = True


def _ensure_loaded() -> None:
    if not _loaded:
        _load()


def _save() -> None:
    from .db import set_setting

    try:
        set_setting(SETTING, json.dumps(_state))
    except Exception:  # noqa: BLE001 - im Speicher gilt der Zustand trotzdem
        log.warning("Zustand von Fütterung/Wasserwechsel nicht gespeichert", exc_info=True)


def _cfg(mode: str):  # noqa: ANN202
    cfg = get_config()
    return cfg.feeding if mode == FEEDING else cfg.waterchange


def managed(mode: str) -> bool:
    c = _cfg(mode)
    return bool(c and c.managed)


def run(mode: str) -> dict | None:
    """Laufender Modus (nur wenn die App ihn steuert)."""
    return _state["runs"].get(mode) if managed(mode) else None


def _bool(val: Any) -> bool | None:
    if val is None:
        return None
    if isinstance(val, str):
        return val.strip().lower() in ("true", "1", "on")
    return bool(val)


# ------------------------------------------------------------------ Zustandswechsel
def _start(mode: str, user: str | None, now: float, since: float | None = None) -> None:
    since = now if since is None else since
    until = since + _cfg(mode).duration_min * 60 if mode == FEEDING else None
    _state["runs"][mode] = {"since": since, "until": until, "user": user}
    log.info("%s gestartet%s", "Fütterung" if mode == FEEDING else "Wasserwechsel",
             f" (endet nach {_cfg(mode).duration_min} Minuten)" if until else "")


def _finish(mode: str, now: float) -> None:
    _state["runs"].pop(mode, None)
    _state["ended"][mode] = now
    log.info("%s beendet", "Fütterung" if mode == FEEDING else "Wasserwechsel")


def _expire(ctl: Controls, now: float) -> bool:
    """Fütterung nach Ablauf der Zeit beenden. Gibt zurück, ob sich etwas geändert hat."""
    r = _state["runs"].get(FEEDING)
    if not (managed(FEEDING) and r and r.get("until") and now >= r["until"]):
        return False
    ctl._actions[FEEDING] = (now, "app", False, None, None)  # im Schaltprotokoll: von der App beendet
    _finish(FEEDING, now)
    return True


def _apply(ctl: Controls, now: float) -> None:
    """Zustand der App in die Statuswerte von controls übernehmen (statt der aus ioBroker gelesenen)."""
    if managed(FEEDING):
        r = _state["runs"].get(FEEDING)
        ctl.feed_active = bool(r)
        ctl.feed_remaining = max(0, math.ceil(r["until"] - now)) if r and r.get("until") else 0
    if managed(WATERCHANGE):
        r = _state["runs"].get(WATERCHANGE)
        ctl.wc_active = bool(r)
        ts = r["since"] if r else _state["ended"].get(WATERCHANGE)
        if ts:
            ctl.wc_changed = int(ts * 1000)


def apply_offline(ctl: Controls, now: float | None = None) -> None:
    """ioBroker nicht erreichbar: der Zustand der App gilt trotzdem (die Fütterung endet auch dann pünktlich)."""
    if not (managed(FEEDING) or managed(WATERCHANGE)):
        return
    _ensure_loaded()
    now = time.time() if now is None else now
    if _expire(ctl, now):
        _save()
    _apply(ctl, now)


async def command(mode: str, start: bool, user: str | None, now: float | None = None) -> bool:
    """Befehl aus der App (oder einer Szene). False, wenn nichts zu tun war (läuft bereits / läuft nicht)."""
    _ensure_loaded()
    now = time.time() if now is None else now
    running = mode in _state["runs"]
    if start == running:
        return False
    if start:
        _start(mode, user, now)
    else:
        _finish(mode, now)
    await asyncio.to_thread(_save)
    return True


# ------------------------------------------------------------------ Abgleich mit ioBroker
async def sync(ctl: Controls, get: Callable[[str], dict | None], now: float | None = None) -> None:
    """Bei jedem Statusabruf: Trigger aus ioBroker auswerten, Fütterungsende prüfen, Datenpunkte nachführen.

    `get(name)` liefert den gelesenen Zustand ("feed_trigger", "feed_active", "feed_remaining", "wc_trigger",
    "wc_active") oder None, wenn es den Datenpunkt nicht gibt."""
    global _remaining_written
    _ensure_loaded()
    _forget_unmanaged()
    if not (managed(FEEDING) or managed(WATERCHANGE)):
        return
    now = time.time() if now is None else now
    dirty = False
    for mode in MODES:
        if not managed(mode):
            continue
        p = "feed" if mode == FEEDING else "wc"
        trig_st, act_st = get(f"{p}_trigger"), get(f"{p}_active")
        trig = _bool(trig_st["val"]) if trig_st else None
        seen = _state["seen"]
        if mode not in seen:
            # Gerade eingeschaltet: was in ioBroker läuft, läuft in der App weiter; der Trigger gilt als gesehen
            act = _bool(act_st["val"]) if act_st else None
            if act and mode not in _state["runs"]:
                lc = act_st.get("lc") if act_st else None
                _start(mode, None, now, since=min(now, lc / 1000) if lc else now)
            seen[mode] = trig
            dirty = True
        elif trig is not None and seen[mode] is None:
            seen[mode] = trig  # Trigger war bisher nicht lesbar
            dirty = True
        elif trig is not None and trig != seen[mode]:
            seen[mode] = trig  # von außen geändert (VIS, Taster, Sprachassistent ...)
            dirty = True
            if trig and mode not in _state["runs"]:
                _start(mode, None, now)
            elif not trig and mode in _state["runs"]:
                _finish(mode, now)
    dirty = _expire(ctl, now) or dirty
    if dirty:
        await asyncio.to_thread(_save)
    _apply(ctl, now)

    # Datenpunkte nachführen (nur vorhandene; was scheitert, versucht der nächste Durchlauf erneut)
    cfg = get_config()
    for mode in MODES:
        if not managed(mode):
            continue
        p, c = ("feed", cfg.feeding) if mode == FEEDING else ("wc", cfg.waterchange)
        active = mode in _state["runs"]
        act_st, trig_st = get(f"{p}_active"), get(f"{p}_trigger")
        if act_st is not None and _bool(act_st["val"]) is not active:
            await _write(ctl, c.active_id, active)
        if trig_st is not None and _bool(trig_st["val"]) is not active and await _write(ctl, c.trigger_id, active):
            _state["seen"][mode] = active
            await asyncio.to_thread(_save)
        if mode == FEEDING and (rem_st := get("feed_remaining")) is not None:
            want = ctl.feed_remaining or 0
            try:
                have = int(float(rem_st["val"]))
            except (TypeError, ValueError):
                have = None
            due = want == 0 or have in (None, 0) or now - _remaining_written >= REMAINING_EVERY_S
            if have != want and due and await _write(ctl, c.remaining_id, want):
                _remaining_written = now


async def _write(ctl: Controls, state_id: str, value: Any) -> bool:
    try:
        await ctl.io.set(state_id, value, ack=True)
        return True
    except Exception as e:  # noqa: BLE001 - nächster Durchlauf versucht es erneut
        log.warning("ioBroker: %s nicht geschrieben: %s", state_id, e)
        return False


def _forget_unmanaged() -> None:
    """Option ausgeschaltet: gemerkten Zustand verwerfen, damit ein späteres Einschalten neu übernimmt."""
    changed = False
    for mode in MODES:
        if not managed(mode) and (mode in _state["runs"] or mode in _state["seen"]):
            _state["runs"].pop(mode, None)
            _state["seen"].pop(mode, None)
            changed = True
    if changed:
        _save()
