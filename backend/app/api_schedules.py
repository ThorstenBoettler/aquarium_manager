from __future__ import annotations
from .i18n import _

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator

from . import auth
from .config import get_config
from .controls import get_controls
from .db import Schedule, Slot, session
from .schedules import get_scheduler, sun_times

router = APIRouter(prefix="/api/schedules", dependencies=[Depends(auth.guard())])
TIME = r"^([01]\d|2[0-3]):[0-5]\d$"


MODES = ("fixed", "sunrise", "sunset")


class SlotIn(BaseModel):
    start: str = Field("00:00", pattern=TIME)
    end: str = Field("00:00", pattern=TIME)
    start_mode: str = "fixed"
    start_offset: int = Field(0, ge=-300, le=300)
    end_mode: str = "fixed"
    end_offset: int = Field(0, ge=-300, le=300)
    # Intervall: im Zeitfenster alle interval_every Minuten für interval_on Minuten an (beide leer = durchgehend an)
    interval_on: int | None = Field(None, ge=1, le=1439)
    interval_every: int | None = Field(None, ge=5, le=1440)

    @model_validator(mode="after")
    def _check(self):
        if self.start_mode not in MODES or self.end_mode not in MODES:
            raise ValueError(_("Unbekannter Zeitmodus"))
        interval = self.interval_on is not None or self.interval_every is not None
        if interval:
            if self.interval_on is None or self.interval_every is None:
                raise ValueError(_("Für ein Intervall braucht es Einschaltdauer und Abstand"))
            if self.interval_on >= self.interval_every:
                raise ValueError(_("Die Einschaltdauer muss kürzer als der Abstand sein"))
        # Gleiche Zeiten heißen bei Intervall „ganzer Tag“, sonst wäre das Fenster leer
        elif self.start_mode == "fixed" and self.end_mode == "fixed" and self.start == self.end:
            raise ValueError(_("Start und Ende dürfen nicht gleich sein"))
        return self


class ScheduleIn(BaseModel):
    device: str
    name: str = Field(min_length=1, max_length=80)
    enabled: bool = True
    days: list[int] = Field(min_length=1, max_length=7)
    slots: list[SlotIn] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def _days(self):
        if any(d < 0 or d > 6 for d in self.days):
            raise ValueError(_("Wochentage müssen 0 (Mo) bis 6 (So) sein"))
        return self


def _out(s: Schedule) -> dict:
    return {"id": s.id, "device": s.device_key, "name": s.name, "enabled": s.enabled,
            "days": s.day_list, "slots": [{"start": x.start, "end": x.end, "start_mode": x.start_mode, "start_offset": x.start_offset,
                       "end_mode": x.end_mode, "end_offset": x.end_offset,
                       "interval_on": x.interval_on, "interval_every": x.interval_every} for x in s.slots]}


def _check_device(key: str) -> None:
    dev = get_config().devices.get(key)
    if not dev or not dev.schedulable:
        raise HTTPException(400, _("Für dieses Gerät sind keine Zeitpläne vorgesehen (schedulable: true in der config.yaml)."))
    if key == get_config().heater_key():
        raise HTTPException(400, _("Der Heizstab wird nach Temperatur geregelt und hat keine Zeitpläne."))


def _fill(s: Schedule, body: ScheduleIn) -> None:
    s.device_key, s.name, s.enabled = body.device, body.name.strip(), body.enabled
    s.days = ",".join(str(d) for d in sorted(set(body.days)))
    if not get_config().location.set and any(x.start_mode != "fixed" or x.end_mode != "fixed" for x in body.slots):
        raise HTTPException(400, _("Für Sonnenauf-/untergang fehlt der Standort (Einstellungen > Allgemein)."))
    s.slots = [Slot(start=x.start, end=x.end, start_mode=x.start_mode, start_offset=x.start_offset,
                    end_mode=x.end_mode, end_offset=x.end_offset,
                    interval_on=x.interval_on, interval_every=x.interval_every) for x in body.slots]


@router.get("")
async def list_schedules():
    sch = get_scheduler()
    by_dev = await asyncio.to_thread(sch.load)
    await asyncio.to_thread(sch.compute_status)
    ctl = get_controls()
    out = []
    for key, dev in get_config().devices.items():
        if not dev.schedulable or key == get_config().heater_key():
            continue
        st = sch.status.get(key)
        out.append({
            "key": key, "name": dev.name, "on": ctl.on.get(key),
            "has_active": st is not None,
            "override": bool(st and st["override"]),
            "next_change": st["next_change"] if st else None,
            "next_state": st["next_state"] if st else None,
            "today": st["today"] if st else [],
            "now_min": st["now_min"] if st else sch.local_now().hour * 60 + sch.local_now().minute,
            "schedules": [_out(s) for s in by_dev.get(key, [])],
        })
    st = sun_times(sch.local_now().date())
    sun = {"sunrise": st[0].strftime("%H:%M"), "sunset": st[1].strftime("%H:%M")} if st else None
    return {"devices": out, "location_set": get_config().location.set, "sun": sun}


@router.post("", status_code=201)
async def create(body: ScheduleIn):
    _check_device(body.device)

    def run() -> dict:
        with session() as s:
            row = Schedule()
            _fill(row, body)
            s.add(row)
            s.flush()
            return _out(row)

    res = await asyncio.to_thread(run)
    await get_scheduler().tick()
    return res


@router.put("/{sid}")
async def update(sid: int, body: ScheduleIn):
    _check_device(body.device)

    def run() -> dict:
        with session() as s:
            row = s.get(Schedule, sid)
            if not row:
                raise HTTPException(404, _("Zeitplan nicht gefunden"))
            _fill(row, body)
            s.flush()
            return _out(row)

    res = await asyncio.to_thread(run)
    await get_scheduler().tick()
    return res


@router.delete("/{sid}", status_code=204)
async def delete(sid: int):
    def run() -> None:
        with session() as s:
            row = s.get(Schedule, sid)
            if not row:
                raise HTTPException(404, _("Zeitplan nicht gefunden"))
            s.delete(row)

    await asyncio.to_thread(run)
    await get_scheduler().tick()
