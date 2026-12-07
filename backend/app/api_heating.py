"""Heizungsregelung: Status, Heizphasen fürs Diagramm und Fortsetzen nach Pause oder Sperre.
Einstellungen (Heizstab wählen, Soll, Grenzen) laufen über /api/settings/heating und sind nur für Admins."""
from __future__ import annotations
from .i18n import _

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException

from . import auth
from .controls import get_controls
from .heating import get_heating, periods
from .temperature import PRESETS

router = APIRouter(prefix="/api/heating", dependencies=[Depends(auth.guard())])
MAX_DAYS = 31


@router.get("")
async def status():
    return {"heating": get_heating().snapshot()}


@router.get("/periods")
async def heating_periods(range: str = "24h", start: datetime | None = None, end: datetime | None = None):
    """Heizphasen [[an_ms, aus_ms], ...] für den Temperaturverlauf (höchstens 31 Tage)."""
    now = datetime.now(timezone.utc)
    if start:
        stop = end or now
        start = start if start.tzinfo else start.replace(tzinfo=timezone.utc)
        stop = stop if stop.tzinfo else stop.replace(tzinfo=timezone.utc)
    else:
        if range not in PRESETS:
            raise HTTPException(400, _("Unbekannter Bereich. Erlaubt: {r}", r=", ".join(PRESETS)))
        stop, start = now, now - PRESETS[range]
    if stop <= start or stop - start > timedelta(days=MAX_DAYS):
        return {"periods": [], "available": False}
    try:
        return {"periods": await periods(start, stop), "available": True}
    except Exception:  # noqa: BLE001 - Diagramm kommt auch ohne Heizphasen aus
        return {"periods": [], "available": False}


@router.post("/resume")
async def resume():
    """Regelung sofort fortsetzen: beendet die Pause nach manuellem Schalten und hebt eine Laufzeit-Sperre auf."""
    h = get_heating()
    if h.snapshot() is None:
        raise HTTPException(404, _("Kein Heizstab für die Temperaturregelung eingestellt."))
    h.resume()
    await h.tick()
    return get_controls().snapshot()
