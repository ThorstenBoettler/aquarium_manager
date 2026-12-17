"""Szenen: schalten mehrere Geräte auf einmal (z. B. „Wartung“, „Nacht“).

Eine Szene ist eine Liste von Aktionen (Gerät an/aus, Pumpe auf %, Fütterung starten, Wasserwechsel-Modus starten oder
beenden). Mit Dauer merkt sie sich die vorherigen Zustände und stellt sie danach wieder her; Ziele, die inzwischen
jemand anders umgeschaltet hat, bleiben dabei unangetastet. Solange eine Szene mit Dauer läuft, greifen Zeitpläne und
Pumpenplan bei ihren Geräten nicht ein. Ohne Dauer wirkt sie wie Schalten von Hand (übersteuert den Zeitplan bis zum
nächsten Schaltpunkt). Eine Szene mit Pumpen-Aktion beendet zuerst ein laufendes Spülen der SmartDrift. Was Wasserwechsel oder Fütterung gerade halten (modes.held()), schalten automatisch ausgelöste
Szenen und das Zurückstellen am Szenenende nicht; von Hand ausgelöste Szenen schon.

Sicherheit geht vor: Den Heizstab der Temperaturregelung darf eine Szene nur ausschalten. Die Regelung pausiert dann
(bis zum Ende der Szene bzw. für die Pause nach manuellem Schalten) und übernimmt danach wieder. Die
Sicherheitsabschaltung bleibt immer vorrangig (controls.set_device lehnt Einschalten ab, solange sie aktiv ist).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from . import modes
from .config import get_config
from .controls import Blocked, Unavailable, get_controls
from .db import Scene, session, utcnow
from .i18n import _

log = logging.getLogger("aquarium.scenes")
SOURCE = "szene"  # Quelle im Schaltprotokoll
TYPES = ("device", "pump", "feeding", "waterchange")
MAX_ACTIONS = 30
MAX_TIMERS = 6
MAX_DURATION_MIN = 24 * 60
CATCH_UP = timedelta(minutes=10)  # verpasste Auslösungen (z. B. nach kurzem Hänger) höchstens so weit nachholen

_lock = asyncio.Lock()
_running: list[dict] = []          # Zwischenspeicher für Steuerungs-Snapshot und Zeitpläne
_last_tick: datetime | None = None  # lokale Zeit des letzten Timer-Durchlaufs
_fired: set[tuple[int, int, date]] = set()


# ------------------------------------------------------------------ Aktionen
def target(a: dict) -> str:
    return f"dev:{a['key']}" if a["type"] == "device" else a["type"]


def value(a: dict):  # noqa: ANN201
    if a["type"] == "pump" and (pump := get_config().pump) and a.get("percent") is not None:
        return pump.clamp(a["percent"])  # so, wie die Pumpe ihn annimmt (SmartDrift: mindestens 30 %)
    return {"device": a.get("on"), "pump": a.get("percent"), "feeding": a.get("start"), "waterchange": a.get("start")}[a["type"]]


def validate_actions(raw: list[dict]) -> list[dict]:
    """Prüft und normalisiert Aktionen; ValueError mit verständlicher Meldung bei Fehlern."""
    cfg = get_config()
    heater = cfg.heater_key()
    out: list[dict] = []
    seen: set[str] = set()
    if not raw:
        raise ValueError(_("Eine Szene braucht mindestens eine Aktion."))
    if len(raw) > MAX_ACTIONS:
        raise ValueError(_("Zu viele Aktionen."))
    for a in raw:
        kind = a.get("type")
        if kind == "device":
            key = a.get("key")
            if key not in cfg.devices:
                raise ValueError(_("Unbekanntes Gerät"))
            on = bool(a.get("on"))
            if key == heater and on:
                raise ValueError(_("Den Heizstab der Temperaturregelung kann eine Szene nur ausschalten."))
            item: dict = {"type": "device", "key": key, "on": on}
        elif kind == "pump":
            if not cfg.pump:
                raise ValueError(_("Keine Pumpe konfiguriert"))
            try:
                pct = int(round(float(a.get("percent"))))  # type: ignore[arg-type]
            except (TypeError, ValueError):
                raise ValueError(_("Drehzahl muss zwischen 0 und 100 % liegen.")) from None
            if not 0 <= pct <= 100:
                raise ValueError(_("Drehzahl muss zwischen 0 und 100 % liegen."))
            item = {"type": "pump", "percent": cfg.pump.clamp(pct)}
        elif kind == "feeding":
            if not cfg.feeding:
                raise ValueError(_("Keine Fütterung konfiguriert"))
            item = {"type": "feeding", "start": True}
        elif kind == "waterchange":
            if not cfg.waterchange:
                raise ValueError(_("Kein Wasserwechsel-Modus konfiguriert"))
            item = {"type": "waterchange", "start": bool(a.get("start"))}
        else:
            raise ValueError(_("Unbekannte Aktion"))
        t = target(item)
        if t in seen:
            raise ValueError(_("Jedes Gerät darf in einer Szene nur einmal vorkommen."))
        seen.add(t)
        out.append(item)
    return out


def actions_of(sc: Scene) -> list[dict]:
    """Gespeicherte Aktionen; Geräte, die es nicht mehr gibt, fallen still weg."""
    cfg = get_config()
    out = []
    for a in json.loads(sc.actions or "[]"):
        if a.get("type") == "device" and a.get("key") not in cfg.devices:
            continue
        if (a.get("type") == "pump" and not cfg.pump) or (a.get("type") == "feeding" and not cfg.feeding) or \
           (a.get("type") == "waterchange" and not cfg.waterchange):
            continue
        out.append(a)
    return out


def current(t: str):  # noqa: ANN201
    """Aktueller Zustand eines Ziels (None = unbekannt)."""
    ctl = get_controls()
    if t.startswith("dev:"):
        return ctl.on.get(t[4:])
    if t == "pump":
        return None if ctl.pump_speed is None else int(round(ctl.pump_speed))
    if t == "feeding":
        return ctl.feed_active
    if t == "waterchange":
        return ctl.wc_active
    return None


def _same(t: str, a, b) -> bool:  # noqa: ANN001
    if a is None or b is None:
        return False
    if t == "pump":
        return abs(float(a) - float(b)) <= 1
    return bool(a) == bool(b)


# ------------------------------------------------------------------ Zeitpläne der Szenen
def timer_at(timer: dict, day: date) -> datetime | None:
    """Auslösezeitpunkt (lokal, ohne Zeitzone) an einem Tag oder None (Wochentag passt nicht, kein Standort)."""
    from .schedules import _resolve

    if not timer.get("enabled", True) or day.weekday() not in timer.get("days", []):
        return None
    return _resolve(day, timer.get("mode", "fixed"), timer.get("time", "00:00"), timer.get("offset", 0))


def next_run(timers: list[dict], now: datetime) -> datetime | None:
    best = None
    for d in range(8):
        day = now.date() + timedelta(days=d)
        for tm in timers:
            at = timer_at(tm, day)
            if at and at > now and (best is None or at < best):
                best = at
        if best:
            return best
    return None


def local_now() -> datetime:
    return datetime.now(ZoneInfo(get_config().app.timezone)).replace(tzinfo=None, microsecond=0)


def to_ms(local: datetime) -> int:
    return int(local.replace(tzinfo=ZoneInfo(get_config().app.timezone)).timestamp() * 1000)


def utc_ms(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


# ------------------------------------------------------------------ laufende Szenen
def _load_running() -> list[dict]:
    with session() as s:
        rows = list(s.scalars(select(Scene).where(Scene.run_until.is_not(None)).order_by(Scene.run_until)))
        return [{"id": r.id, "name": r.name, "icon": r.icon, "started": utc_ms(r.run_started) if r.run_started else None,
                 "until": utc_ms(r.run_until), "user": r.run_user or None,  # type: ignore[arg-type]
                 "targets": [target(a) for a in actions_of(r)]} for r in rows]


def refresh_cache() -> None:
    global _running
    _running = _load_running()


def running() -> list[dict]:
    """Laufende Szenen mit Dauer (für die Steuerungsseite)."""
    return [{k: v for k, v in r.items() if k != "targets"} for r in _running]


def held() -> set[str]:
    """Ziele, die gerade eine Szene mit Dauer hält: Zeitpläne und Pumpenplan greifen dort nicht ein."""
    return {t for r in _running for t in r["targets"]}


# ------------------------------------------------------------------ Ausführen
async def _apply(actions: list[dict], user: str | None, name: str) -> list[dict]:
    """Führt die Aktionen aus; gibt Fehler je Aktion zurück (die übrigen laufen trotzdem)."""
    ctl = get_controls()
    errors: list[dict] = []
    for a in actions:
        try:
            if a["type"] == "device":
                if ctl.on.get(a["key"]) != a["on"]:
                    await ctl.set_device(a["key"], a["on"], source=SOURCE, user=user, scene=name)
            elif a["type"] == "pump":
                await ctl.set_speed(a["percent"], source=SOURCE)
            elif a["type"] == "feeding":
                await ctl.feeding(True, user=user, source=SOURCE, scene=name)
                await modes.settle()  # markierte Geräte zuerst, die übrigen Aktionen der Szene danach
            elif a["type"] == "waterchange":
                await ctl.waterchange(a["start"], user=user, source=SOURCE, scene=name)
                await modes.settle()
        except (Blocked, Unavailable) as e:
            errors.append({"target": target(a), "error": str(e)})
        except Exception as e:  # noqa: BLE001 - die übrigen Aktionen trotzdem ausführen
            log.warning("Szene %s: %s fehlgeschlagen: %s", name, target(a), e)
            errors.append({"target": target(a), "error": _("ioBroker ist nicht erreichbar oder hat den Befehl abgelehnt.")})
    return errors


def _take_over(sc: Scene, s, targets: set[str]) -> dict:  # noqa: ANN001
    """Vorherige Zustände für eine neu startende Szene mit Dauer. Hält schon eine andere laufende Szene ein Ziel, wird
    deren gemerkter Zustand übernommen (und dort entfernt), damit am Ende der echte Ausgangszustand zurückkommt."""
    restore: dict = {}
    for other in s.scalars(select(Scene).where(Scene.run_until.is_not(None))):
        r = json.loads(other.run_restore or "{}")
        for t in list(r):
            if t in targets:
                val = r.pop(t)
                if other.id == sc.id or t not in restore:  # läuft die Szene schon, gilt ihr ursprünglicher Zustand
                    restore[t] = val
        other.run_restore = json.dumps(r)
    for t in targets:
        if t not in restore and t != "feeding":  # Fütterung endet von selbst
            v = current(t)
            if v is not None:
                restore[t] = v
    return restore


async def run(scene_id: int, user: str | None = None) -> dict:
    """Szene auslösen. Gibt {"errors": [...], "until": ms|None} zurück; KeyError, wenn es sie nicht gibt."""
    async with _lock:
        return await _run(scene_id, user)


async def _run(scene_id: int, user: str | None) -> dict:
    ctl = get_controls()
    await ctl.ensure_fresh()
    cfg = get_config()

    def load() -> tuple[str, list[dict], int | None]:
        with session() as s:
            sc = s.get(Scene, scene_id)
            if not sc:
                raise KeyError(scene_id)
            return sc.name, actions_of(sc), sc.duration_min

    name, actions, duration = await asyncio.to_thread(load)
    if user is None:  # automatisch ausgelöst: was Wasserwechsel/Fütterung gerade halten, bleibt, wie es ist
        hold = modes.held()
        actions = [a for a in actions if target(a) not in hold]
    targets = {target(a) for a in actions}
    if "pump" in targets:  # Spülen der SmartDrift endet zuerst, gemerkt wird der Zustand von davor
        try:
            await ctl.end_program()
        except Exception:  # noqa: BLE001 - die Pumpen-Aktion meldet dann ihren Fehler
            log.warning("Szene %s: Programm der SmartDrift konnte nicht beendet werden", name, exc_info=True)
    until: datetime | None = None
    if duration:
        until = utcnow().replace(microsecond=0) + timedelta(minutes=duration)

        def remember() -> None:
            with session() as s:
                sc = s.get(Scene, scene_id)
                restore = _take_over(sc, s, targets)  # type: ignore[arg-type]
                sc.run_started, sc.run_until, sc.run_user = utcnow(), until, user or ""  # type: ignore[union-attr]
                sc.run_restore = json.dumps(restore)  # type: ignore[union-attr]

        await asyncio.to_thread(remember)  # vor dem Schalten: Zeitpläne halten sich ab jetzt heraus
        refresh_cache()
    log.info("Szene %s ausgelöst (%s)%s", name, user or "Zeitplan", f", {duration} min" if duration else "")
    errors = await _apply(actions, user, name)

    from .heating import get_heating
    from .schedules import get_scheduler

    sched, heater = get_scheduler(), cfg.heater_key()
    for a in actions:
        if a["type"] == "device":
            if a["key"] == heater:  # Regelung hält sich heraus: bis zum Ende der Szene bzw. wie nach Schalten von Hand
                h = get_heating()
                h.pause_until = (until.replace(tzinfo=timezone.utc).timestamp() if until
                                 else time.time() + cfg.heating.manual_pause_min * 60)
                h.pause_scene = name
            elif a["key"] in sched.last_desired:  # wie Schalten von Hand: übersteuert bis zum nächsten Schaltpunkt
                sched.override.add(a["key"])
                sched.status.setdefault(a["key"], {})["override"] = True
        elif a["type"] == "pump":
            sched.note_pump_change(a["percent"], "app")
    if not duration:
        await asyncio.to_thread(_clear, scene_id)
        refresh_cache()
    return {"errors": errors, "until": utc_ms(until) if until else None}


def _clear(scene_id: int) -> dict:
    with session() as s:
        sc = s.get(Scene, scene_id)
        if not sc:
            return {}
        restore = json.loads(sc.run_restore or "{}") if sc.run_until else {}
        sc.run_started, sc.run_until, sc.run_restore, sc.run_user = None, None, "{}", ""
        return restore


async def stop(scene_id: int, user: str | None = None) -> dict:
    """Laufende Szene beenden und vorherige Zustände wiederherstellen."""
    async with _lock:
        return await _finish(scene_id, user)


async def _finish(scene_id: int, user: str | None) -> dict:
    def load() -> tuple[str, list[dict], dict, bool]:
        with session() as s:
            sc = s.get(Scene, scene_id)
            if not sc:
                raise KeyError(scene_id)
            return sc.name, actions_of(sc), json.loads(sc.run_restore or "{}"), sc.run_until is not None

    name, actions, restore, was_running = await asyncio.to_thread(load)
    if not was_running:
        return {"errors": []}
    await asyncio.to_thread(_clear, scene_id)
    refresh_cache()
    log.info("Szene %s beendet (%s)", name, user or "Zeitablauf")

    from .heating import get_heating
    from .schedules import get_scheduler

    ctl, cfg, sched = get_controls(), get_config(), get_scheduler()
    await ctl.ensure_fresh()
    heater = cfg.heater_key()
    set_by_scene = {target(a): value(a) for a in actions}
    label = _("{name} (Ende)", name=name)
    errors: list[dict] = []
    back: list[dict] = []
    for t, prev in restore.items():
        if t in held() or t in modes.held():
            continue  # inzwischen hält eine andere Szene bzw. Wasserwechsel/Fütterung das Ziel
        if t == f"dev:{heater}":
            get_heating().pause_until, get_heating().pause_scene = None, None  # die Regelung entscheidet wieder selbst
            continue
        if t not in set_by_scene or not _same(t, current(t), set_by_scene[t]):
            continue  # zwischendurch anders geschaltet: so lassen
        if t.startswith("dev:") and t[4:] in sched.last_desired:
            sched.override.discard(t[4:])  # der Zeitplan stellt den Sollzustand gleich wieder her
            continue
        if t == "pump" and sched.pump_status is not None:
            sched.pump_override = False
            sched.pump_status["override"] = False
            continue
        if t.startswith("dev:"):
            back.append({"type": "device", "key": t[4:], "on": bool(prev)})
        elif t == "pump":
            back.append({"type": "pump", "percent": prev})
        elif t == "waterchange":
            back.append({"type": "waterchange", "start": bool(prev)})
    errors = await _apply(back, user, label)
    try:
        await sched.tick()
        await sched.tick_pump()
    except Exception:  # noqa: BLE001 - der nächste Durchlauf holt es nach
        log.exception("Zeitplan nach Szenenende nicht abgeglichen")
    return {"errors": errors}


async def tick() -> None:
    """Abgelaufene Szenen beenden und Szenen mit Zeitplan auslösen (vom Zeitplan-Takt aufgerufen)."""
    global _last_tick
    from . import features

    if not features.on("scenes"):
        _last_tick = None  # beim Wiedereinschalten keine verpassten Zeitpläne nachholen
        if _running:
            await features.stop_scenes()  # z. B. per config.yaml ausgeschaltet
        return
    now_utc = utcnow()

    def due() -> tuple[list[int], list[tuple[int, list[dict]]]]:
        with session() as s:
            rows = list(s.scalars(select(Scene).order_by(Scene.sort, Scene.id)))
            return ([r.id for r in rows if r.run_until and r.run_until <= now_utc],
                    [(r.id, json.loads(r.timers or "[]")) for r in rows])

    expired, timers = await asyncio.to_thread(due)
    for sid in expired:
        try:
            await stop(sid)
        except Exception:  # noqa: BLE001
            log.exception("Szene %s konnte nicht beendet werden", sid)

    now = local_now()
    last, _last_tick = _last_tick, now
    if last is None or now <= last:
        refresh_cache()
        return
    last = max(last, now - CATCH_UP)
    for sid, tms in timers:
        for i, tm in enumerate(tms):
            for day in {last.date(), now.date()}:
                at = timer_at(tm, day)
                if at and last < at <= now and (sid, i, day) not in _fired:
                    _fired.add((sid, i, day))
                    try:
                        await run(sid)
                    except Exception:  # noqa: BLE001
                        log.exception("Szene %s konnte nicht per Zeitplan ausgelöst werden", sid)
    cutoff = now.date() - timedelta(days=2)
    _fired.difference_update({f for f in _fired if f[2] < cutoff})
    refresh_cache()
