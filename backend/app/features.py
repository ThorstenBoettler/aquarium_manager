"""Funktionsschalter: einzelne Bereiche der App lassen sich unter Einstellungen → Funktionen abschalten.

Ausgeschaltet heißt: Menüpunkt, Kacheln und Knöpfe verschwinden, die Schnittstellen antworten mit 404 und
Hintergrundaufgaben ruhen. Die Daten bleiben unverändert in der Datenbank (und in jeder Sicherung); nach dem
Wiedereinschalten ist alles wie vorher da.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from fastapi import HTTPException

from .config import FeaturesCfg, get_config
from .i18n import _

log = logging.getLogger("aquarium.features")
NAMES: tuple[str, ...] = tuple(FeaturesCfg.model_fields)


def on(name: str) -> bool:
    return bool(getattr(get_config().features, name))


def as_dict(cfg: FeaturesCfg | None = None) -> dict[str, bool]:
    return (cfg or get_config().features).model_dump()


def require(*names: str):
    """Abhängigkeit für Router/Routen: 404, solange eine der Funktionen ausgeschaltet ist."""
    def dep() -> None:
        if not all(on(n) for n in names):
            raise HTTPException(404, _("Diese Funktion ist ausgeschaltet."))
    return dep


# ------------------------------------------------------------------ Umschalten
async def changed(old: dict[str, bool], new: dict[str, bool]) -> None:
    """Nach dem Speichern der Schalter: laufende Szenen/Urlaube sauber beenden, Vorrat nicht nachbuchen."""
    off = {n for n in NAMES if old.get(n, True) and not new.get(n, True)}
    back = {n for n in NAMES if not old.get(n, True) and new.get(n, True)}
    if "scenes" in off:
        await stop_scenes()
    if "vacation" in off:
        await asyncio.to_thread(end_vacations)
    if "vacation" in back:
        await asyncio.to_thread(end_vacations, False)
    if "supplies" in back:
        await asyncio.to_thread(skip_missed_doses)


async def stop_scenes() -> int:
    """Alle laufenden Szenen beenden (vorherige Zustände werden wie beim normalen Ende wiederhergestellt)."""
    from . import scenes

    ids = [r["id"] for r in scenes.running()]
    for sid in ids:
        try:
            await scenes.stop(sid)
        except Exception:  # noqa: BLE001
            log.exception("Szene %s konnte nicht beendet werden", sid)
    return len(ids)


def end_vacations(stop_active: bool = True) -> int:
    """Urlaub ausgeschaltet: einen laufenden Urlaub jetzt beenden. Ohne Bericht und ohne Zusammenfassung, auch für
    Urlaube, die in der ausgeschalteten Zeit zu Ende gingen (sonst kämen alte Meldungen beim Wiedereinschalten)."""
    from sqlalchemy import select

    from .db import Vacation, session

    now = datetime.utcnow()
    n = 0
    with session() as s:
        for v in s.scalars(select(Vacation).where(Vacation.finished.is_(False), Vacation.start <= now)):
            if v.end > now and not stop_active:
                continue
            v.end = min(v.end, now)
            v.finished = True
            n += 1
    if n:
        log.info("Urlaubsmodus: %d Urlaub(e) ohne Zusammenfassung abgeschlossen", n)
    return n


def skip_missed_doses() -> int:
    """Vorrat wieder eingeschaltet: feste Gaben aus der ausgeschalteten Zeit nicht nachträglich abbuchen."""
    from sqlalchemy import select

    from .db import SupplyItem, session

    now = datetime.utcnow()
    n = 0
    with session() as s:
        for it in s.scalars(select(SupplyItem).where(SupplyItem.mode == "dose", SupplyItem.next_dose.is_not(None))):
            step = timedelta(days=max(it.interval_days, 1))
            if it.next_dose <= now:
                missed = (now - it.next_dose) // step + 1
                it.next_dose += step * missed
                n += 1
    return n
