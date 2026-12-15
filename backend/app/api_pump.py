from __future__ import annotations
from .i18n import _, weekday

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from . import auth
from .config import get_config
from .controls import get_controls
from .db import PumpProfile, PumpStep, session
from .schedules import get_scheduler

router = APIRouter(prefix="/api/pump/schedules", dependencies=[Depends(auth.guard())])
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
    return {
        "configured": True,
        "pump": {"name": cfg.pump.name, "min": cfg.pump.speed_min, "max": cfg.pump.speed_max, "speed": ctl.pump_speed,
                 "floor": cfg.pump.floor},
        "profiles": [_out(p) for p in profiles],
        "status": sch.pump_status,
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
