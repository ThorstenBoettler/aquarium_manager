from __future__ import annotations
from .i18n import _, weekday

import asyncio
import logging
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from . import auth, smartdrift_plan
from .config import get_config
from .controls import Unavailable, get_controls
from .db import PumpProfile, PumpStep, session
from .schedules import get_scheduler

log = logging.getLogger("aquarium.api")
router = APIRouter(prefix="/api/pump/schedules", dependencies=[Depends(auth.guard())])
# Zeitplan der SmartDrift selbst (2.31.0): App oder Pumpe, Plan in die Pumpe schreiben, zurück zum Zeitplan
device = APIRouter(prefix="/api/pump", dependencies=[Depends(auth.guard())])
TIME = r"^([01]\d|2[0-3]):[0-5]\d$"


class StepIn(BaseModel):
    time: str = Field(pattern=TIME)
    percent: int = Field(ge=0, le=100)


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    enabled: bool = True
    days: list[int] = Field(min_length=1, max_length=7)
    steps: list[StepIn] = Field(min_length=1, max_length=24)

    @model_validator(mode="after")
    def _check(self):
        if any(d < 0 or d > 6 for d in self.days):
            raise ValueError(_("Wochentage müssen 0 (Mo) bis 6 (So) sein"))
        times = [s.time for s in self.steps]
        if len(set(times)) != len(times):
            raise ValueError(_("Jede Uhrzeit darf nur einmal vorkommen"))
        return self


def _out(p: PumpProfile) -> dict:
    return {"id": p.id, "name": p.name, "enabled": p.enabled, "days": p.day_list,
            "steps": [{"time": s.time, "percent": s.percent} for s in p.steps]}


def _validate(body: ProfileIn, exclude_id: int | None) -> None:
    pump = get_config().pump
    if not pump:
        raise HTTPException(400, _("Es ist keine Strömungspumpe konfiguriert."))
    bad = [s for s in body.steps if s.percent < pump.speed_min or s.percent > pump.speed_max]
    if bad:
        raise HTTPException(422, _("Die Pumpe ist auf {lo}–{hi} % begrenzt (Einstellungen > Pumpe). Ungültig: {bad}",
                                    lo=pump.speed_min, hi=pump.speed_max, bad=", ".join(f"{s.time} = {s.percent} %" for s in bad)))
    low = [s for s in body.steps if pump.floor and 0 < s.percent < pump.floor]
    if low:
        raise HTTPException(422, _("Die SmartDrift läuft mit mindestens {n} %, 0 % schaltet sie aus. Ungültig: {bad}",
                                    n=pump.floor, bad=", ".join(f"{s.time} = {s.percent} %" for s in low)))
    if body.enabled:
        with session() as s:
            others = [p for p in s.scalars(select(PumpProfile)) if p.enabled and p.id != exclude_id]
        clash = sorted({d for p in others for d in p.day_list} & set(body.days))
        if clash:
            raise HTTPException(422, _("Überschneidung mit einem anderen aktiven Pumpenplan an: {days}. Pro Wochentag darf nur ein Plan aktiv sein.",
                                                       days=", ".join(weekday(d) for d in clash)))


def _fill(row: PumpProfile, body: ProfileIn) -> None:
    row.name, row.enabled = body.name.strip(), body.enabled
    row.days = ",".join(str(d) for d in sorted(set(body.days)))
    row.steps = [PumpStep(time=s.time, percent=s.percent) for s in sorted(body.steps, key=lambda x: x.time)]


@router.get("")
async def list_profiles():
    cfg, sch = get_config(), get_scheduler()
    if not cfg.pump:
        return {"configured": False, "pump": None, "profiles": [], "status": None}
    profiles = await asyncio.to_thread(sch.load_pump)
    await asyncio.to_thread(sch.compute_pump)
    ctl = get_controls()
    smartdrift = cfg.pump.interface == "smartdrift"
    if smartdrift:
        await ctl.ensure_fresh(max_age=cfg.iobroker.poll_interval_s)
        await asyncio.to_thread(sch.compute_device)
    return {
        "configured": True,
        "pump": {"name": cfg.pump.name, "min": cfg.pump.speed_min, "max": cfg.pump.speed_max, "speed": ctl.pump_speed,
                 "floor": cfg.pump.floor, "interface": cfg.pump.interface},
        "profiles": [_out(p) for p in profiles],
        "status": sch.pump_status,
        "source": sch.source(),
        "device": sch.dev_status if smartdrift else None,
        "copy": bool(smartdrift and await asyncio.to_thread(sch.saved_copy)),
    }


@router.post("", status_code=201)
async def create(body: ProfileIn):
    await asyncio.to_thread(_validate, body, None)

    def run() -> dict:
        with session() as s:
            row = PumpProfile()
            _fill(row, body)
            s.add(row)
            s.flush()
            return _out(row)

    res = await asyncio.to_thread(run)
    await get_scheduler().tick_pump()
    return res


@router.put("/{pid}")
async def update(pid: int, body: ProfileIn):
    await asyncio.to_thread(_validate, body, pid)

    def run() -> dict:
        with session() as s:
            row = s.get(PumpProfile, pid)
            if not row:
                raise HTTPException(404, _("Pumpenplan nicht gefunden"))
            _fill(row, body)
            s.flush()
            return _out(row)

    res = await asyncio.to_thread(run)
    await get_scheduler().tick_pump()
    return res


@router.delete("/{pid}", status_code=204)
async def delete(pid: int):
    def run() -> None:
        with session() as s:
            row = s.get(PumpProfile, pid)
            if not row:
                raise HTTPException(404, _("Pumpenplan nicht gefunden"))
            s.delete(row)

    await asyncio.to_thread(run)
    await get_scheduler().tick_pump()


# ------------------------------------------------------------ Zeitplan der SmartDrift (2.31.0)
class SourceIn(BaseModel):
    source: Literal["app", "pump"]
    force: bool = False  # trotz Lücken im Plan der Pumpe umschalten (die Pumpe steht dort)


class DeviceStepIn(BaseModel):
    time: str = Field(pattern=TIME)
    mode: Literal["classic", "sine", "random", "constant", "feed", "off"]
    flow: int | None = None
    frequency: int | None = None
    minutes: int | None = None
    wave_form: Literal["pulse", "crossflow"] | None = None


class DeviceScheduleIn(BaseModel):
    steps: list[DeviceStepIn] = Field(max_length=smartdrift_plan.MAX_STEPS)


def _io_error(e: Exception) -> HTTPException:
    log.warning("ioBroker-Befehl fehlgeschlagen: %s", e)
    return HTTPException(502, _("ioBroker ist nicht erreichbar oder hat den Befehl abgelehnt."))


def _smartdrift():  # noqa: ANN202
    pump = get_config().pump
    if not pump:
        raise HTTPException(400, _("Es ist keine Strömungspumpe konfiguriert."))
    if pump.interface != "smartdrift":
        raise HTTPException(400, _("Den Zeitplan der Pumpe gibt es nur bei der Ansteuerung über den SmartDrift-Adapter."))
    return get_controls()


def _gap_text(gaps: list[tuple[int, int]]) -> str:
    return ", ".join(f"{smartdrift_plan.hhmm(a)}–{smartdrift_plan.hhmm(b)}" for a, b in gaps)


async def _entries():  # noqa: ANN202
    """Plan der Pumpe, wenn sie verbunden ist und er lesbar ist."""
    ctl = _smartdrift()
    try:
        await ctl.refresh()  # vor dem Entscheiden den Stand der Pumpe von jetzt
    except httpx.HTTPError as e:
        raise _io_error(e)
    try:
        st = ctl._smartdrift()
    except Unavailable as e:
        raise HTTPException(409, str(e))
    if st.slots is None:
        raise HTTPException(409, _("Der Zeitplan der Pumpe ist nicht lesbar. Der SmartDrift-Adapter braucht mindestens Version 1.0.0."))
    return ctl, st.slots


@device.put("/schedule-source")
async def set_source(body: SourceIn, request: Request):
    """Zeitplan der Strömungspumpe: App-Pumpenplan (nur Strömung) oder eigener Zeitplan der SmartDrift."""
    sch = get_scheduler()
    user = auth.user_of(request).username
    if body.source == "pump":
        ctl, entries = await _entries()
        if not entries:
            raise HTTPException(422, _("Im Zeitplan der Pumpe steht nichts. Eingeschaltet stünde die Pumpe den ganzen Tag. Bitte zuerst einen Zeitplan anlegen."))
        gaps = smartdrift_plan.gaps(entries)
        if gaps and not body.force:
            raise HTTPException(422, _("Die Pumpe steht {gaps}, weil dort kein Eintrag ist.", gaps=_gap_text(gaps)))
        await asyncio.to_thread(sch.set_source, "pump")
        log.info("Zeitplan der Strömungspumpe: Pumpe (%s)", user or "Gast")
    else:
        ctl = _smartdrift()
        was = sch.device_mode()
        await asyncio.to_thread(sch.set_source, "app")
        log.info("Zeitplan der Strömungspumpe: App (%s)", user or "Gast")
        await ctl.ensure_fresh()
        st = ctl.pump_device
        if was and st and st.connected and st.timer and not ctl.pump_program():
            try:
                await ctl.release_schedule(user=user)
            except Unavailable:
                pass  # Programm läuft gerade: danach übernimmt der App-Pumpenplan
            except httpx.HTTPError as e:
                raise _io_error(e)
    try:
        await sch.tick_pump()
    except Exception:  # noqa: BLE001 - der nächste Durchlauf holt es nach
        log.exception("Pumpe nach dem Umschalten nicht abgeglichen")
    return await list_profiles()


@device.post("/device-schedule/check")
async def check_device_schedule(body: DeviceScheduleIn):
    """Schritte prüfen und zeigen, welche Einträge daraus in der Pumpe würden (schreibt nichts)."""
    _smartdrift()
    try:
        entries = smartdrift_plan.entries_from_steps([s.model_dump() for s in body.steps])
    except smartdrift_plan.PlanError as e:
        raise HTTPException(422, str(e))
    return {"count": len(entries), "slots": [e.view() for e in entries], "max": smartdrift_plan.SLOTS}


async def _write(ctl, slots: list[dict]) -> None:  # noqa: ANN001
    try:
        got = await ctl.write_slots(slots)
    except Unavailable as e:
        raise HTTPException(409, str(e))
    except httpx.HTTPError as e:
        raise _io_error(e)
    if got is None:
        raise HTTPException(502, _("Die Pumpe hat den Zeitplan nicht übernommen. Den Grund nennt das Log des SmartDrift-Adapters in ioBroker."))
    sch = get_scheduler()
    if sch.dev_override:
        sch.set_device_override()  # übersteuert bis zum nächsten Eintrag des neuen Plans
    try:
        await sch.tick_pump()
    except Exception:  # noqa: BLE001
        log.exception("Pumpe nach dem Schreiben des Zeitplans nicht abgeglichen")


@device.put("/device-schedule")
async def write_device_schedule(body: DeviceScheduleIn, request: Request):
    """Schritte in lückenlose Einträge umwandeln und als Zeitplan in die Pumpe schreiben."""
    ctl = _smartdrift()
    try:
        entries = smartdrift_plan.entries_from_steps([s.model_dump() for s in body.steps])
    except smartdrift_plan.PlanError as e:
        raise HTTPException(422, str(e))
    await _entries()
    log.info("Zeitplan der Pumpe wird geschrieben (%d Einträge, %s)", len(entries), auth.user_of(request).username or "Gast")
    await _write(ctl, smartdrift_plan.to_slots(entries))
    return await list_profiles()


@device.post("/device-schedule/restore")
async def restore_device_schedule():
    """Kopie des Plans aus der Datenbank der App wieder in die Pumpe schreiben."""
    ctl = _smartdrift()
    copy = await asyncio.to_thread(get_scheduler().saved_copy)
    if not copy:
        raise HTTPException(404, _("Es gibt keine Kopie des Zeitplans."))
    await _entries()
    await _write(ctl, copy)
    return await list_profiles()


@device.post("/device-schedule/resume")
async def resume_device_schedule(request: Request):
    """Übersteuerung beenden: die Pumpe fährt sofort wieder ihren eigenen Zeitplan."""
    sch = get_scheduler()
    ctl, entries = await _entries()
    if not sch.device_mode():
        raise HTTPException(409, _("Der Zeitplan der Pumpe ist nicht gewählt (Zeitpläne > Strömungspumpe)."))
    hold = sch.pump_hold()
    if hold == "program":
        raise HTTPException(409, _("Spülen läuft. Danach stellt der Adapter den Zeitplan der Pumpe selbst wieder her."))
    if hold == "mode":
        raise HTTPException(409, _("Fütterung bzw. Wasserwechsel läuft. Danach läuft der Zeitplan der Pumpe von selbst wieder."))
    if hold == "scene":
        raise HTTPException(409, _("Eine Szene hält die Pumpe. Nach ihrem Ende läuft der Zeitplan der Pumpe von selbst wieder."))
    if not entries:
        raise HTTPException(422, _("Im Zeitplan der Pumpe steht nichts. Eingeschaltet stünde die Pumpe den ganzen Tag. Bitte zuerst einen Zeitplan anlegen."))
    sch.release_pump()
    try:
        await ctl.resume_schedule(source="app", user=auth.user_of(request).username)
    except Unavailable as e:
        raise HTTPException(409, str(e))
    except httpx.HTTPError as e:
        raise _io_error(e)
    sch._timer_seen = True
    await asyncio.to_thread(sch.compute_device)
    return ctl.snapshot()
