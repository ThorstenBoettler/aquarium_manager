from __future__ import annotations

import logging
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException

from . import auth, costs

log = logging.getLogger("aquarium.costs")
router = APIRouter(prefix="/api/costs", dependencies=[Depends(auth.require_auth)])


@router.get("/overview")
async def overview():
    try:
        return await costs.overview()
    except Exception:  # noqa: BLE001
        log.exception("Kostenübersicht fehlgeschlagen")
        raise HTTPException(502, "Die Verbrauchsdaten konnten nicht aus der InfluxDB gelesen werden. Bucket, Measurement und Token prüfen.")


@router.get("/range")
async def range_(start: date, end: date):
    t = costs.today()
    if end < start:
        raise HTTPException(400, "Das Ende darf nicht vor dem Start liegen.")
    if end > t:
        end = t
    if start < t - timedelta(days=costs.HISTORY_DAYS - 1):
        raise HTTPException(400, f"Es sind höchstens {costs.HISTORY_DAYS - 1} Tage rückwirkend möglich.")
    try:
        return await costs.range_summary(start, end)
    except Exception:  # noqa: BLE001
        log.exception("Kostenberechnung fehlgeschlagen")
        raise HTTPException(502, "Die Verbrauchsdaten konnten nicht aus der InfluxDB gelesen werden.")
