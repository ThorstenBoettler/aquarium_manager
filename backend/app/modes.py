"""Geräte bei Wasserwechsel und Fütterung.

Markierte Geräte (`devices.<key>.off_waterchange` bzw. `off_feeding`) gehen aus, solange der Modus läuft, die Pumpe
optional auf einen festen Wert (`pump.waterchange_percent` bzw. `feeding_percent`). Danach kommt der vorherige Zustand
zurück.

- Start: egal ob aus der App, per Szene oder direkt in ioBroker (erkannt über `controls.on_change` und den Abgleich in
  `tick()`, der auch einen Start während eines Neustarts nachholt). Vorher wird der Zustand gemerkt (Datenbank, übersteht
  einen Neustart). Scheitert das Schalten, versucht `tick()` es erneut, solange der Modus läuft.
- Während des Modus halten sich Zeitpläne, Intervalle, automatisch ausgelöste Szenen und das Zurückstellen am Ende einer
  Szene heraus (`held()`). Von Hand (auch per Szene) darf jeder schalten; das Ziel bleibt dann am Ende, wie es ist.
- Halten beide Modi dasselbe Ziel, kommt es erst nach dem Ende beider zurück, und zwar in den Zustand vor dem ersten.
- Ende: Heizstab der Regelung → die Regelung übernimmt; Gerät mit Zeitplan bzw. Pumpe mit Pumpenplan → der Plan stellt
  den Sollzustand her; sonst der vorherige Zustand. Was vorher schon aus war, bleibt aus.
- Läuft das Spülprogramm der SmartDrift (Programm des Adapters), beendet der Start es zuerst und wartet, bis der Adapter
  die Werte von vorher zurückgestellt hat.
- Meldet ioBroker die Fütterung länger als `FEED_MAX_S` als aktiv (Skript hängt), gibt die App die Ziele trotzdem frei
  und der Notifier meldet es (`feed:long`). Steuert die App die Fütterung selbst (`feeding.managed`, siehe
  mode_runner.py), entfällt das: sie beendet sie nach der eingestellten Dauer.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time

from .config import get_config
from .controls import FEEDING, WATERCHANGE, Blocked, get_controls

log = logging.getLogger("aquarium.modes")
MODES = (WATERCHANGE, FEEDING)
SOURCES = {WATERCHANGE: "wasserwechsel", FEEDING: "fuetterung"}  # Quelle im Schaltprotokoll
FEED_MAX_S = 60 * 60           # Fütterung länger aktiv: hängt vermutlich, Ziele trotzdem freigeben
RESTORE_GIVE_UP_S = 30 * 60    # Zurückschalten scheitert (ioBroker weg): so lange erneut versuchen
SETTING = "modes_state"

_lock = asyncio.Lock()
_tasks: set[asyncio.Task] = set()  # laufende Moduswechsel (settle() wartet auf sie)
# active:    Modus -> {"since": s, "user": Name|None, "expired": bool}
# holds:     Ziel ("dev:<key>" | "pump") -> {"prev", "value", "modes": [...], "done": geschaltet, "manual": von Hand}
# releasing: Ziel -> {"prev", "value", "mode", "user", "since"}: Zurückschalten steht noch aus
_state: dict = {"active": {}, "holds": {}, "releasing": {}}
_loaded = False


# ------------------------------------------------------------------ Zustand
def _empty() -> dict:
    return {"active": {}, "holds": {}, "releasing": {}}


def load() -> None:
    """Gespeicherten Zustand übernehmen (beim Start bzw. vor dem ersten Durchlauf)."""
    global _state, _loaded
    from .db import get_setting

    try:
        data = json.loads(get_setting(SETTING) or "{}")
    except ValueError:
        data = {}
    _state = {**_empty(), **{k: v for k, v in data.items() if k in ("active", "holds", "releasing")}}
    _loaded = True
    if _state["holds"] or _state["releasing"]:
        log.info("Wasserwechsel/Fütterung: gemerkte Gerätezustände vom letzten Lauf übernommen")


def _save() -> None:
    from .db import set_setting

    try:
        set_setting(SETTING, json.dumps(_state))
    except Exception:  # noqa: BLE001 - im Speicher gilt der Zustand trotzdem
        log.warning("Zustand von Wasserwechsel/Fütterung nicht gespeichert", exc_info=True)


def reset() -> None:
    """Für Tests: alles vergessen."""
    global _state, _loaded, _lock
    _state, _loaded, _lock = _empty(), False, asyncio.Lock()
    _tasks.clear()


def configured(mode: str) -> bool:
    cfg = get_config()
    return bool(cfg.waterchange if mode == WATERCHANGE else cfg.feeding)


def targets_for(mode: str) -> dict[str, bool | int]:
    """Ziele eines Modus mit ihrem Wert (Geräte immer aus, Pumpe auf den eingestellten Wert)."""
    cfg = get_config()
    out: dict[str, bool | int] = {}
    for key, dev in cfg.devices.items():
        if (dev.off_waterchange if mode == WATERCHANGE else dev.off_feeding):
            out[f"dev:{key}"] = False
    pump = cfg.pump
    pct = (pump.waterchange_percent if mode == WATERCHANGE else pump.feeding_percent) if pump else None
    if pump and pct is not None:
        out["pump"] = pump.clamp(pct)
    return out


def held() -> set[str]:
    """Ziele, die gerade ein Modus hält: Zeitpläne, automatische Szenen und Szenenende lassen sie in Ruhe."""
    return {t for t, h in _state["holds"].items() if h["modes"]}


def reason(target: str) -> str | None:
    """Welcher Modus ein Ziel hält (Wasserwechsel vor Fütterung), sonst None."""
    h = _state["holds"].get(target)
    if not h or not h["modes"]:
        return None
    return WATERCHANGE if WATERCHANGE in h["modes"] else h["modes"][0]


def held_off_names(mode: str) -> list[str]:
    """Namen der Geräte, die dieser Modus gerade ausgeschaltet hält (für Erinnerungen)."""
    cfg, ctl = get_config(), get_controls()
    out = []
    for t, h in _state["holds"].items():
        if mode in h["modes"] and t.startswith("dev:") and t[4:] in cfg.devices and ctl.on.get(t[4:]) is False:
            out.append(cfg.devices[t[4:]].name)
    return out


def feeding_stuck() -> bool:
    a = _state["active"].get(FEEDING)
    return bool(a and a.get("expired"))


def _current(t: str):  # noqa: ANN202
    from .scenes import current

    return current(t)


def _same(t: str, a, b) -> bool:  # noqa: ANN001
    if a is None or b is None:
        return False
    if t == "pump":
        return abs(float(a) - float(b)) <= 1
    return bool(a) == bool(b)


# ------------------------------------------------------------------ Schalten
async def _switch(t: str, value, mode: str, user: str | None) -> bool:  # noqa: ANN001
    """True = erledigt (auch wenn nichts zu tun war oder die Sicherheitsabschaltung ablehnt), False = später erneut."""
    ctl = get_controls()
    try:
        if t.startswith("dev:"):
            key = t[4:]
            if key not in get_config().devices:
                return True
            if ctl.on.get(key) == value:
                return True
            await ctl.set_device(key, bool(value), source=SOURCES[mode], user=user)
        elif t == "pump":
            if not get_config().pump:
                return True
            if ctl.pump_speed is None:
                return False  # Drehzahl unbekannt (ioBroker weg, SmartDrift nicht verbunden): später erneut
            if ctl.pump_program():
                return False  # Programm des SmartDrift-Adapters läuft (z. B. in ioBroker gestartet): danach
            if _same(t, ctl.pump_speed, value):
                return True
            await ctl.set_speed(float(value), source=SOURCES[mode])
        return True
    except Blocked:
        return True  # Sicherheitsabschaltung: Heizstab bleibt aus
    except Exception as e:  # noqa: BLE001 - nächster Durchlauf versucht es erneut
        log.warning("%s: %s konnte nicht geschaltet werden: %s", SOURCES[mode], t, e)
        return False


async def _apply_pending() -> bool:
    """Gehaltene Ziele, die noch nicht im Sollzustand sind, schalten. Gibt zurück, ob sich etwas geändert hat."""
    changed = False
    for t, h in list(_state["holds"].items()):
        if h["done"] or h["manual"] or not h["modes"]:
            continue
        if h["prev"] is None:  # beim Start unbekannt (ioBroker weg): jetzt nachholen
            h["prev"] = _current(t)
            if h["prev"] is None:
                continue
            changed = True
        mode = reason(t) or h["modes"][0]
        if await _switch(t, h["value"], mode, (_state["active"].get(mode) or {}).get("user")):
            h["done"] = True
            changed = True
    return changed


async def _release_pending() -> bool:
    """Freigegebene Ziele zurückschalten (vorheriger Zustand, Plan oder Regelung)."""
    if not _state["releasing"]:
        return False
    from .schedules import get_scheduler

    cfg, sched, now = get_config(), get_scheduler(), time.time()
    heater = cfg.heater_key()
    plan = False
    for t, r in list(_state["releasing"].items()):
        cur = _current(t)
        if now - r["since"] > RESTORE_GIVE_UP_S:
            log.warning("%s: %s nach %d Minuten nicht zurückgeschaltet, gebe auf", SOURCES[r["mode"]], t, RESTORE_GIVE_UP_S // 60)
            del _state["releasing"][t]
            continue
        if cur is None:
            continue  # unbekannt (ioBroker weg): später erneut
        if not _same(t, cur, r["value"]):
            del _state["releasing"][t]  # zwischendurch anders geschaltet: so lassen
            continue
        if t.startswith("dev:"):
            key = t[4:]
            if key not in cfg.devices or key == heater:
                del _state["releasing"][t]  # Heizstab der Regelung: sie entscheidet ab jetzt selbst
                continue
            if key in sched.last_desired:
                sched.override.discard(key)  # der Zeitplan stellt gleich den Sollzustand her
                del _state["releasing"][t]
                plan = True
                continue
            if not r["prev"]:
                del _state["releasing"][t]  # war vorher schon aus
                continue
        elif t == "pump":
            if sched.pump_planned():  # App-Pumpenplan bzw. Zeitplan der SmartDrift stellt die Pumpe wieder her
                sched.release_pump()
                del _state["releasing"][t]
                plan = True
                continue
            if r["prev"] is None:
                del _state["releasing"][t]
                continue
        if await _switch(t, r["prev"], r["mode"], r.get("user")):
            del _state["releasing"][t]
    if plan:
        try:
            await sched.tick()
            await sched.tick_pump()
        except Exception:  # noqa: BLE001 - der nächste Durchlauf holt es nach
            log.exception("Zeitplan nach Wasserwechsel/Fütterung nicht abgeglichen")
    return True


def _drop_mode(mode: str, user: str | None) -> None:
    """Ziele dieses Modus freigeben; Ziele ohne weiteren Modus kommen in `releasing`."""
    now = time.time()
    for t, h in list(_state["holds"].items()):
        if mode not in h["modes"]:
            continue
        h["modes"].remove(mode)
        if h["modes"]:
            continue  # der andere Modus hält das Ziel weiter
        del _state["holds"][t]
        if h["manual"] or not h["done"]:
            continue  # von Hand geschaltet bzw. nie ausgeschaltet: nichts zurückzustellen
        _state["releasing"][t] = {"prev": h["prev"], "value": h["value"], "mode": mode, "user": user, "since": now}


async def _start(mode: str, user: str | None) -> None:
    if mode in _state["active"]:
        return
    _state["active"][mode] = {"since": time.time(), "user": user, "expired": False}
    try:  # Spülen der SmartDrift endet zuerst; gemerkt wird dann der Zustand von davor
        await get_controls().end_program()
    except Exception:  # noqa: BLE001 - der Takt versucht das Umschalten der Pumpe erneut
        log.warning("%s: Programm der SmartDrift konnte nicht beendet werden", SOURCES[mode], exc_info=True)
    targets = targets_for(mode)
    if targets:
        log.info("%s gestartet: %s", SOURCES[mode], ", ".join(sorted(targets)))
    for t, value in targets.items():
        h = _state["holds"].get(t)
        if h:  # hält schon der andere Modus
            if mode not in h["modes"]:
                h["modes"].append(mode)
            if t == "pump" and value < h["value"]:
                h["value"], h["done"] = value, False
            continue
        rel = _state["releasing"].pop(t, None)  # Zurückschalten stand noch aus: dessen Ausgangszustand gilt
        _state["holds"][t] = {"prev": rel["prev"] if rel else _current(t), "value": value, "modes": [mode],
                              "done": False, "manual": False}
    await asyncio.to_thread(_save)
    if await _apply_pending():
        await asyncio.to_thread(_save)


async def _end(mode: str) -> None:
    info = _state["active"].pop(mode, None)
    if info is None:
        return
    _drop_mode(mode, info.get("user"))
    await asyncio.to_thread(_save)
    if await _release_pending():
        await asyncio.to_thread(_save)


# ------------------------------------------------------------------ Hooks und Takt
def note_change(key: str, on: bool, source: str, user: str | None = None) -> None:
    """Vom Schaltprotokoll (controls.on_change). Moduswechsel werden sofort verarbeitet; ein gehaltenes Gerät, das
    jemand anders schaltet, bleibt am Ende des Modus so, wie es dann ist."""
    if key in MODES:
        try:
            task = asyncio.get_running_loop().create_task(_on_mode(key, on, user))
        except RuntimeError:  # keine laufende Schleife: tick() gleicht ab
            return
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
        return
    if source in SOURCES.values():
        return
    t = f"dev:{key}"
    h = _state["holds"].get(t)
    dirty = False
    if h and h["modes"] and bool(on) != bool(h["value"]) and not h["manual"]:
        log.info("%s während %s von Hand geschaltet (%s): bleibt danach so", key, SOURCES[reason(t) or h["modes"][0]], source)
        h["manual"], h["done"], dirty = True, True, True
    if t in _state["releasing"]:
        del _state["releasing"][t]
        dirty = True
    if dirty:
        _save()


async def settle() -> None:
    """Warten, bis gerade erkannte Moduswechsel ihre Geräte geschaltet haben (z. B. vor der Antwort an die App)."""
    while _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)


async def _on_mode(mode: str, on: bool, user: str | None) -> None:
    async with _lock:
        if not _loaded:
            await asyncio.to_thread(load)
        if on and configured(mode):
            await _start(mode, user)
        elif not on:
            await _end(mode)


async def tick(now: float | None = None) -> None:
    """Abgleich (vom Zeitplan-Takt): verpasste Starts/Enden nachholen, Schalten erneut versuchen, hängende Fütterung."""
    async with _lock:
        if not _loaded:
            await asyncio.to_thread(load)
        ctl = get_controls()
        now = time.time() if now is None else now
        for mode in MODES:
            active = (ctl.wc_active if mode == WATERCHANGE else ctl.feed_active) if configured(mode) else False
            if active is True and mode not in _state["active"]:
                await _start(mode, None)
            elif active is False and mode in _state["active"]:
                await _end(mode)
        feed = _state["active"].get(FEEDING)
        script = not (get_config().feeding and get_config().feeding.managed)  # steuert die App, endet sie pünktlich
        if feed and script and not feed.get("expired") and now - feed["since"] > FEED_MAX_S:
            log.warning("Fütterung seit über %d Minuten aktiv: Geräte werden zurückgeschaltet", FEED_MAX_S // 60)
            feed["expired"] = True
            _drop_mode(FEEDING, feed.get("user"))
            await asyncio.to_thread(_save)
        changed = await _apply_pending()
        changed = await _release_pending() or changed
        if changed:
            await asyncio.to_thread(_save)
