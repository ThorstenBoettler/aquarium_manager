"""Szenen: anlegen, ändern, sortieren, auslösen und beenden. Ansehen dürfen alle, alles andere User und Admin."""
from __future__ import annotations
from .i18n import _

import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from . import auth, features, scenes
from .db import utcnow as db_utcnow
from .config import get_config
from .controls import get_controls
from .db import Scene, session

router = APIRouter(prefix="/api/scenes", dependencies=[Depends(auth.guard()), Depends(features.require("scenes"))])
TIME = r"^([01]\d|2[0-3]):[0-5]\d$"
MODES = ("fixed", "sunrise", "sunset")
ICONS = ("scene", "wrench", "moon", "sun", "palm", "camera", "fish", "drop", "pause", "leaf", "bolt", "sparkle")


class TimerIn(BaseModel):
    time: str = Field("08:00", pattern=TIME)
    mode: str = "fixed"
    offset: int = Field(0, ge=-300, le=300)
    days: list[int] = Field(min_length=1, max_length=7)
    enabled: bool = True

    @field_validator("mode")
    @classmethod
    def _mode(cls, v: str) -> str:
        if v not in MODES:
            raise ValueError(_("Unbekannter Zeitmodus"))
        return v

    @field_validator("days")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        if any(d < 0 or d > 6 for d in v):
            raise ValueError(_("Wochentage müssen 0 (Mo) bis 6 (So) sein"))
        return sorted(set(v))


class SceneIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    icon: str = "scene"
    actions: list[dict] = Field(default_factory=list)
    duration_min: int | None = Field(None, ge=1, le=scenes.MAX_DURATION_MIN)
    timers: list[TimerIn] = Field(default_factory=list, max_length=scenes.MAX_TIMERS)


class OrderIn(BaseModel):
    ids: list[int]


def _out(sc: Scene, now) -> dict:  # noqa: ANN001
    timers = json.loads(sc.timers or "[]")
    nxt = scenes.next_run(timers, now)
    return {
        "id": sc.id, "name": sc.name, "icon": sc.icon, "sort": sc.sort, "actions": scenes.actions_of(sc),
        "duration_min": sc.duration_min, "timers": timers, "user": sc.user or None,
        "running": {"started": scenes.utc_ms(sc.run_started) if sc.run_started else None, "until": scenes.utc_ms(sc.run_until),
                    "user": sc.run_user or None} if sc.run_until else None,
        "next_run": scenes.to_ms(nxt) if nxt else None,
    }


def _targets() -> dict:
    cfg = get_config()
    heater = cfg.heater_key()
    return {
        "devices": [{"key": k, "name": d.name, "heater": k == heater, "confirm_off": d.confirm_off}
                    for k, d in cfg.devices.items()],
        "pump": {"name": cfg.pump.name, "min": cfg.pump.speed_min, "max": cfg.pump.speed_max, "floor": cfg.pump.floor} if cfg.pump else None,
        "feeding": cfg.feeding is not None,
        "waterchange": cfg.waterchange is not None,
    }


def _check(body: SceneIn) -> tuple[list[dict], list[dict]]:
    try:
        actions = scenes.validate_actions(body.actions)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if body.icon not in ICONS:
        raise HTTPException(400, _("Unbekanntes Symbol"))
    timers = [t.model_dump() for t in body.timers]
    if any(t["mode"] != "fixed" for t in timers) and not get_config().location.set:
        raise HTTPException(400, _("Für Sonnenauf-/untergang fehlt der Standort (Einstellungen > Allgemein)."))
    return actions, timers


def _fill(sc: Scene, body: SceneIn, actions: list[dict], timers: list[dict]) -> None:
    sc.name, sc.icon = body.name.strip(), body.icon
    sc.actions = json.dumps(actions, ensure_ascii=False)
    sc.duration_min = body.duration_min
    sc.timers = json.dumps(timers)


def list_scenes() -> list[dict]:
    now = scenes.local_now()
    with session() as s:
        return [_out(r, now) for r in s.scalars(select(Scene).order_by(Scene.sort, Scene.id))]


@router.get("")
async def overview():
    return {"scenes": await asyncio.to_thread(list_scenes), "targets": _targets(),
            "location_set": get_config().location.set, "icons": list(ICONS)}


@router.post("", status_code=201)
async def create(body: SceneIn, request: Request):
    actions, timers = _check(body)
    user = auth.user_of(request).username

    def run() -> dict:
        with session() as s:
            sc = Scene(user=user or "", sort=(s.scalar(select(func.max(Scene.sort))) or 0) + 1)
            _fill(sc, body, actions, timers)
            s.add(sc)
            s.flush()
            return _out(sc, scenes.local_now())

    return await asyncio.to_thread(run)


@router.put("/{sid}")
async def update(sid: int, body: SceneIn):
    actions, timers = _check(body)

    def run() -> dict:
        with session() as s:
            sc = s.get(Scene, sid)
            if not sc:
                raise HTTPException(404, _("Szene nicht gefunden"))
            _fill(sc, body, actions, timers)
            if sc.run_until and not body.duration_min:
                sc.run_until = db_utcnow()  # Dauer entfernt: beim nächsten Durchlauf zurückstellen
            s.flush()
            return _out(sc, scenes.local_now())

    res = await asyncio.to_thread(run)
    scenes.refresh_cache()
    return res


@router.delete("/{sid}", status_code=204)
async def delete(sid: int, request: Request):
    def exists() -> bool:
        with session() as s:
            return s.get(Scene, sid) is not None

    if not await asyncio.to_thread(exists):
        raise HTTPException(404, _("Szene nicht gefunden"))
    await scenes.stop(sid, auth.user_of(request).username)  # läuft sie noch: vorher zurückstellen

    def run() -> None:
        with session() as s:
            sc = s.get(Scene, sid)
            if sc:
                s.delete(sc)

    await asyncio.to_thread(run)
    scenes.refresh_cache()


@router.post("/order")
async def order(body: OrderIn):
    def run() -> list[dict]:
        with session() as s:
            for i, sid in enumerate(body.ids):
                sc = s.get(Scene, sid)
                if sc:
                    sc.sort = i
        return list_scenes()

    return {"scenes": await asyncio.to_thread(run)}


@router.post("/{sid}/run")
async def run_scene(sid: int, request: Request):
    try:
        res = await scenes.run(sid, auth.user_of(request).username)
    except KeyError:
        raise HTTPException(404, _("Szene nicht gefunden"))
    return {**res, "controls": get_controls().snapshot()}


@router.post("/{sid}/stop")
async def stop_scene(sid: int, request: Request):
    try:
        res = await scenes.stop(sid, auth.user_of(request).username)
    except KeyError:
        raise HTTPException(404, _("Szene nicht gefunden"))
    return {**res, "controls": get_controls().snapshot()}
