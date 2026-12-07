"""Wartungsintervalle: wiederkehrende Aufgaben (UV-Röhre tauschen, pH-Sonde kalibrieren, ...) mit Fälligkeit und Verlauf."""
from __future__ import annotations

import math
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import auth, features
from .db import MaintenanceLog, MaintenanceTask, session
from .i18n import _
from .users import deleted_names
from .water import reminder

router = APIRouter(prefix="/api/maintenance", dependencies=[Depends(auth.guard()), Depends(features.require("maintenance"))])


def _ms(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def _dt(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).replace(tzinfo=None)


def last_done(t: MaintenanceTask) -> int | None:
    return _ms(t.logs[0].time) if t.logs else None


def task_out(t: MaintenanceTask, now_ms: int | None = None, gone: set[str] | None = None) -> dict:
    last = last_done(t)
    if gone is None:
        gone = deleted_names() if any(e.user for e in t.logs[:10]) else set()
    r = reminder(last, t.interval_days, now_ms) if t.enabled else None
    if r and r["due"] is not None and t.pre_alert_days is not None:
        # Mit Voralarm gilt: "bald fällig" ab so vielen Tagen vor der Fälligkeit (statt der Standardregel)
        now = now_ms or int(datetime.now(timezone.utc).timestamp() * 1000)
        r["state"] = "overdue" if r["due"] < now else "soon" if r["due"] - now <= t.pre_alert_days * 86_400_000 else "ok"
    return {"id": t.id, "name": t.name, "interval_days": t.interval_days, "note": t.note, "enabled": t.enabled,
            "pre_alert_days": t.pre_alert_days,
            "last": last, "due": r["due"] if r else None, "state": r["state"] if r else "ok", "never": r["never"] if r else False,
            "log": [{"id": e.id, "t": _ms(e.time), "note": e.note, "user": e.user or None,
                     "user_deleted": bool(e.user) and e.user in gone}
                    for e in t.logs[:10]]}


def reminder_items() -> list[dict]:
    """Fälligkeiten für Übersicht und Push (gleiche Form wie die Messwert-Erinnerungen)."""
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    with session() as s:
        tasks = list(s.scalars(select(MaintenanceTask).where(MaintenanceTask.enabled)))
    out = []
    for t in tasks:
        o = task_out(t, now_ms)
        out.append({"kind": "maintenance", "key": f"mt{t.id}", "name": t.name, "last": o["last"], "interval_days": t.interval_days,
                    "due": o["due"], "state": o["state"], "never": o["never"]})
    return out


class TaskIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    interval_days: int = Field(ge=1, le=3650)
    note: str = Field("", max_length=200)
    enabled: bool = True
    pre_alert_days: int | None = Field(None, ge=1, le=3650)
    last_done: int | None = None  # ms; beim Anlegen: wann zuletzt erledigt (leer = noch nie)


class DoneIn(BaseModel):
    t: int | None = None
    note: str = Field("", max_length=200)


def _get(s, task_id: int) -> MaintenanceTask:
    t = s.get(MaintenanceTask, task_id)
    if not t:
        raise HTTPException(404, _("Wartungsaufgabe nicht gefunden"))
    return t


@router.get("")
def list_tasks():
    with session() as s:
        tasks = list(s.scalars(select(MaintenanceTask).order_by(MaintenanceTask.name)))
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    gone = deleted_names()
    out = [task_out(t, now_ms, gone) for t in tasks]
    order = {"overdue": 0, "soon": 1, "ok": 2}
    out.sort(key=lambda o: (not o["enabled"], order[o["state"]], o["due"] if o["due"] is not None else -1))
    return {"tasks": out}


@router.post("")
def create(body: TaskIn, request: Request):
    with session() as s:
        t = MaintenanceTask(name=body.name.strip(), interval_days=body.interval_days, note=body.note.strip(), enabled=body.enabled,
                            pre_alert_days=body.pre_alert_days)
        if body.last_done:
            t.logs.append(MaintenanceLog(time=_dt(body.last_done), user=auth.user_of(request).username or ""))
        s.add(t)
        s.flush()
        return task_out(t)


@router.put("/{task_id}")
def update(task_id: int, body: TaskIn):
    with session() as s:
        t = _get(s, task_id)
        t.name, t.interval_days, t.note, t.enabled = body.name.strip(), body.interval_days, body.note.strip(), body.enabled
        t.pre_alert_days = body.pre_alert_days
        t.notified_due = t.notified_pre = None
        return task_out(t)


@router.delete("/{task_id}")
def delete(task_id: int):
    with session() as s:
        s.delete(_get(s, task_id))
    return {"ok": True}


@router.post("/{task_id}/done")
def done(task_id: int, body: DoneIn, request: Request):
    when = body.t or int(datetime.now(timezone.utc).timestamp() * 1000)
    if when > int(datetime.now(timezone.utc).timestamp() * 1000) + 60_000:
        raise HTTPException(400, _("Der Zeitpunkt liegt in der Zukunft."))
    with session() as s:
        t = _get(s, task_id)
        t.logs.append(MaintenanceLog(time=_dt(when), note=body.note.strip(), user=auth.user_of(request).username or ""))
        t.logs.sort(key=lambda e: e.time, reverse=True)
        t.notified_due = t.notified_pre = None
        s.flush()
        return task_out(t)


@router.delete("/{task_id}/log/{log_id}")
def delete_log(task_id: int, log_id: int):
    with session() as s:
        t = _get(s, task_id)
        e = next((x for x in t.logs if x.id == log_id), None)
        if not e:
            raise HTTPException(404, _("Eintrag nicht gefunden"))
        t.logs.remove(e)
        t.notified_due = t.notified_pre = None
        s.flush()
        return task_out(t)


def mark_notified() -> list[tuple[str, str, int]]:
    """Meldungen, die jetzt fällig sind: ("due" | "pre", Name, Tage bis Fälligkeit). Merkt sich, was gemeldet wurde."""
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    out: list[tuple[str, str, int]] = []
    with session() as s:
        for t in s.scalars(select(MaintenanceTask).where(MaintenanceTask.enabled)):
            o = task_out(t, now_ms)
            if o["due"] is None:
                continue
            days = math.ceil((o["due"] - now_ms) / 86_400_000)
            if o["state"] == "overdue" and t.notified_due != o["due"]:
                t.notified_due = t.notified_pre = o["due"]  # Voralarm erübrigt sich
                out.append(("due", t.name, days))
            elif o["state"] == "soon" and t.pre_alert_days is not None and t.notified_pre != o["due"]:
                t.notified_pre = o["due"]
                out.append(("pre", t.name, days))
    return out
