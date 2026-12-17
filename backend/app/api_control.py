from __future__ import annotations
from .i18n import _

import logging
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from . import auth, modes
from .controls import Blocked, Unavailable, get_controls
from .temperature import PRESETS

log = logging.getLogger("aquarium.api")
router = APIRouter(prefix="/api", dependencies=[Depends(auth.guard())])

LOG_RANGES = {k: v for k, v in PRESETS.items() if k in ("24h", "7d", "30d")}


class DeviceBody(BaseModel):
    on: bool


class PumpBody(BaseModel):
    percent: float = Field(ge=0, le=100)


class WaveBody(BaseModel):
    mode: int | None = Field(None, ge=0, le=3)       # 0 Classic, 1 Sine, 2 Random, 3 Constant
    frequency: float | None = Field(None, ge=0, le=100)


class RinseBody(BaseModel):
    start: bool


class FeedBody(BaseModel):
    start: bool


class WaterchangeBody(BaseModel):
    start: bool


def _io_error(e: Exception) -> HTTPException:
    log.warning("ioBroker-Befehl fehlgeschlagen: %s", e)
    return HTTPException(502, _("ioBroker ist nicht erreichbar oder hat den Befehl abgelehnt."))


@router.get("/controls")
async def controls():
    c = get_controls()
    await c.ensure_fresh(max_age=c.cfg.iobroker.poll_interval_s)
    return c.snapshot()


@router.post("/devices/{key}/state")
async def set_device(key: str, body: DeviceBody, request: Request):
    c = get_controls()
    if key not in c.cfg.devices:
        raise HTTPException(404, _("Unbekanntes Gerät"))
    try:
        await c.set_device(key, body.on, user=auth.user_of(request).username)
    except Blocked as e:
        raise HTTPException(409, str(e))
    except httpx.HTTPError as e:
        raise _io_error(e)
    return c.snapshot()


@router.post("/pump/speed")
async def set_speed(body: PumpBody):
    c = get_controls()
    if not c.cfg.pump:
        raise HTTPException(404, _("Keine Pumpe konfiguriert"))
    try:
        await c.set_speed(body.percent)
    except Unavailable as e:
        raise HTTPException(409, str(e))
    except httpx.HTTPError as e:
        raise _io_error(e)
    return c.snapshot()


def _smartdrift_or_404():  # noqa: ANN202
    c = get_controls()
    if not c.cfg.pump:
        raise HTTPException(404, _("Keine Pumpe konfiguriert"))
    if c.cfg.pump.interface != "smartdrift":
        raise HTTPException(400, _("Modus, Frequenz und Spülen gibt es nur bei der Ansteuerung über den SmartDrift-Adapter."))
    return c


@router.post("/pump/wave")
async def set_wave(body: WaveBody):
    """SmartDrift: Strömungsmodus und/oder Frequenz."""
    c = _smartdrift_or_404()
    if body.mode is None and body.frequency is None:
        raise HTTPException(422, _("Modus oder Frequenz angeben."))
    try:
        await c.set_wave(body.mode, body.frequency)
    except Unavailable as e:
        raise HTTPException(409, str(e))
    except httpx.HTTPError as e:
        raise _io_error(e)
    return c.snapshot()


@router.post("/pump/rinse")
async def rinse(body: RinseBody, request: Request):
    """SmartDrift: Spülprogramm des Adapters starten bzw. vorzeitig beenden."""
    c = _smartdrift_or_404()
    try:
        await c.rinse(body.start, user=auth.user_of(request).username)
    except Unavailable as e:
        raise HTTPException(409, str(e))
    except httpx.HTTPError as e:
        raise _io_error(e)
    return c.snapshot()


@router.post("/feeding")
async def feeding(body: FeedBody, request: Request):
    c = get_controls()
    if not c.cfg.feeding:
        raise HTTPException(404, _("Keine Fütterung konfiguriert"))
    try:
        await c.feeding(body.start, user=auth.user_of(request).username)
    except httpx.HTTPError as e:
        raise _io_error(e)
    await modes.settle()  # markierte Geräte sind schon umgeschaltet, wenn die Antwort kommt
    return c.snapshot()


@router.post("/waterchange")
async def waterchange(body: WaterchangeBody, request: Request):
    c = get_controls()
    if not c.cfg.waterchange:
        raise HTTPException(404, _("Kein Wasserwechsel-Modus konfiguriert"))
    try:
        await c.waterchange(body.start, user=auth.user_of(request).username)
    except httpx.HTTPError as e:
        raise _io_error(e)
    await modes.settle()
    return c.snapshot()


def _range(key: str) -> tuple[datetime, datetime]:
    if key not in LOG_RANGES:
        raise HTTPException(400, _("Unbekannter Bereich. Erlaubt: {r}", r=", ".join(LOG_RANGES)))
    now = datetime.now(timezone.utc)
    return now - LOG_RANGES[key], now


@router.get("/log/timeline")
async def log_timeline(range: str = "24h"):
    start, stop = _range(range)
    try:
        return await get_controls().timeline(start, stop)
    except Exception:  # noqa: BLE001
        log.exception("Zeitleiste fehlgeschlagen")
        raise HTTPException(502, _("Das Schaltprotokoll konnte nicht aus der InfluxDB gelesen werden."))


def check_log_device(device: str | None) -> str | None:
    """Gerätefilter des Schaltprotokolls: nur bekannte Schlüssel (Geräte, Fütterung, Wasserwechsel)."""
    if device and device not in get_controls().names():
        raise HTTPException(404, _("Unbekanntes Gerät"))
    return device or None


@router.get("/log/events")
async def log_events(range: str = "7d", device: str | None = None, limit: int = Query(200, ge=1, le=1000)):
    start, stop = _range(range)
    device = check_log_device(device)
    try:
        return await get_controls().events(start, stop, device, limit)
    except Exception:  # noqa: BLE001
        log.exception("Ereignisliste fehlgeschlagen")
        raise HTTPException(502, _("Das Schaltprotokoll konnte nicht aus der InfluxDB gelesen werden."))
