"""Alarm-Historie für die Diagramme (2.26.0): Abschnitte mit Start und Ende, lesbar für alle Rollen."""
from __future__ import annotations
from .i18n import _

import asyncio
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException

from . import alarm_log, auth

router = APIRouter(prefix="/api/alarms", dependencies=[Depends(auth.guard())])


@router.get("/markers")
async def markers(start: int, end: int):
    """Alarme, die den Zeitraum [start, end] (ms) berühren: je Abschnitt Schlüssel, Art (temp = Temperatur, sonst
    Störung: sensor/connection/heating), Stufe, Richtung, Start/Ende (ms, laufende bis jetzt), Extremwert (°C)."""
    if end < start:
        raise HTTPException(400, _("Das Ende darf nicht vor dem Start liegen."))
    a, b = (datetime.fromtimestamp(x / 1000, timezone.utc) for x in (start, end))
    return {"alarms": await asyncio.to_thread(alarm_log.periods, a, b)}
