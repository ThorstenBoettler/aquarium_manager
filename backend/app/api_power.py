from __future__ import annotations
from .i18n import _

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException

from . import auth, power
from .temperature import PRESETS

log = logging.getLogger("aquarium.power")
router = APIRouter(prefix="/api/power", dependencies=[Depends(auth.require_auth)])
RANGES = {k: v for k, v in PRESETS.items() if k in ("24h", "7d", "30d")}


@router.get("/overview")
async def overview():
    try:
        return await power.overview()
    except Exception:  # noqa: BLE001
        log.exception("Stromübersicht fehlgeschlagen")
        raise HTTPException(502, _("Die Stromdaten konnten nicht aus der InfluxDB gelesen werden. Bucket, Measurement und Token prüfen."))


@router.get("/history")
async def history(range: str = "24h"):
    if range not in RANGES:
        raise HTTPException(400, _("Unbekannter Bereich. Erlaubt: {r}", r=", ".join(RANGES)))
    now = datetime.now(timezone.utc)
    try:
        return await power.history(now - RANGES[range], now)
    except Exception:  # noqa: BLE001
        log.exception("Leistungsverlauf fehlgeschlagen")
        raise HTTPException(502, _("Der Leistungsverlauf konnte nicht aus der InfluxDB gelesen werden."))
