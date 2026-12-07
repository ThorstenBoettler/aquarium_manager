"""Tagebuch: Beobachtungen, Medikamentengaben, Nachwuchs ... mit Fotos, Kategorie und Schlagworten.

Ansehen dürfen alle (auch Betrachter), schreiben „Benutzer“ und Admin. Fotos werden beim Hochladen verkleinert
(app/photos.py) und in der Datenbank gespeichert, damit sie in jeder Sicherung enthalten sind.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import undefer

from . import auth, features, photos
from .db import JournalEntry, JournalPhoto, StockEvent, session
from .i18n import _
from .users import deleted_names

router = APIRouter(prefix="/api/journal", dependencies=[Depends(auth.guard()), Depends(features.require("journal"))])

# Feste Kategorien (Schlüssel); eigene Kategorien sind freier Text
CATEGORIES = ("observation", "medication", "offspring", "new_animal", "departure", "loss", "plants", "maintenance", "other")
MAX_PHOTOS = 12
MAX_TAGS = 20


def category_label(key: str) -> str:
    """Anzeigename einer Kategorie (für CSV und Push); eigene Kategorien stehen schon als Text da."""
    labels = {"observation": _("Beobachtung"), "medication": _("Medikament"), "offspring": _("Nachwuchs"),
              "new_animal": _("Neuzugang"), "departure": _("Abgang"), "loss": _("Verlust"), "plants": _("Pflanzen"), "maintenance": _("Pflege"),
              "other": _("Sonstiges")}
    return labels.get(key, key)


def _ms(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def _dt(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).replace(tzinfo=None)


def _now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def tags_of(e: JournalEntry) -> list[str]:
    try:
        v = json.loads(e.tags or "[]")
    except ValueError:
        return []
    return [str(t) for t in v] if isinstance(v, list) else []


def entry_out(e: JournalEntry, gone: set[str] | None = None) -> dict:
    if gone is None:
        gone = deleted_names() if e.user else set()
    return {"id": e.id, "t": _ms(e.time), "title": e.title, "text": e.text, "category": e.category, "tags": tags_of(e),
            "medication": e.medication or None, "dose": e.dose or None, "days": e.days,
            "user": e.user or None, "user_deleted": bool(e.user) and e.user in gone,
            "updated": _ms(e.updated) if e.updated else None,
            "photos": [{"id": p.id, "w": p.width, "h": p.height, "size": p.size} for p in e.photos]}


class EntryIn(BaseModel):
    t: int | None = None  # ms; leer = jetzt
    title: str = Field(min_length=1, max_length=120)
    text: str = Field("", max_length=10_000)
    category: str = Field("observation", min_length=1, max_length=40)
    tags: list[str] = Field(default_factory=list)
    medication: str = Field("", max_length=80)
    dose: str = Field("", max_length=80)
    days: int | None = Field(None, ge=1, le=365)

    @field_validator("title", "category", "medication", "dose")
    @classmethod
    def _strip(cls, v: str) -> str:
        return " ".join(v.split())

    @field_validator("tags")
    @classmethod
    def _tags(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for raw in v:
            tag = " ".join(str(raw).split()).lstrip("#").strip()
            if not tag:
                continue
            if len(tag) > 30:
                raise ValueError(_("Ein Schlagwort darf höchstens 30 Zeichen haben."))
            if tag.casefold() not in {t.casefold() for t in out}:
                out.append(tag)
        if len(out) > MAX_TAGS:
            raise ValueError(_("Höchstens {n} Schlagworte je Eintrag.", n=MAX_TAGS))
        return out


def _get(s, entry_id: int) -> JournalEntry:
    e = s.get(JournalEntry, entry_id)
    if not e:
        raise HTTPException(404, _("Eintrag nicht gefunden"))
    return e


def _apply(e: JournalEntry, body: EntryIn) -> None:
    when = body.t if body.t is not None else _now_ms()
    if when > _now_ms() + 60_000:
        raise HTTPException(400, _("Der Zeitpunkt liegt in der Zukunft."))
    if not body.title:
        raise HTTPException(422, _("Bitte einen Titel eingeben."))
    e.time = _dt(when)
    e.title = body.title
    e.text = body.text.strip()
    e.category = body.category if body.category in CATEGORIES else body.category[:40]
    if not e.category:
        e.category = "observation"
    e.tags = json.dumps(body.tags, ensure_ascii=False)
    # Mittel, Dosis und Dauer gehören nur zur Kategorie Medikament
    med = e.category == "medication"
    e.medication, e.dose, e.days = (body.medication, body.dose, body.days) if med else ("", "", None)


# ------------------------------------------------------------------------------------------- Lesen
@router.get("")
def list_entries(category: str | None = None, tag: str | None = None, q: str | None = None,
                 start: int | None = None, end: int | None = None,
                 limit: int = Query(30, ge=1, le=200), offset: int = Query(0, ge=0)):
    """Einträge, neueste zuerst. Filter: Kategorie, Schlagwort (ohne Groß/klein), Suchtext, Zeitraum (ms)."""
    with session() as s:
        stmt = select(JournalEntry)
        if category:
            stmt = stmt.where(JournalEntry.category == category)
        if start is not None:
            stmt = stmt.where(JournalEntry.time >= _dt(start))
        if end is not None:
            stmt = stmt.where(JournalEntry.time <= _dt(end))
        if q and q.strip():
            like = f"%{q.strip()}%"
            stmt = stmt.where(or_(JournalEntry.title.ilike(like), JournalEntry.text.ilike(like), JournalEntry.tags.ilike(like),
                                  JournalEntry.medication.ilike(like)))
        rows = list(s.scalars(stmt.order_by(JournalEntry.time.desc(), JournalEntry.id.desc())))
        if tag:
            want = tag.strip().lstrip("#").casefold()
            rows = [e for e in rows if want in {t.casefold() for t in tags_of(e)}]
        total = len(rows)
        gone = deleted_names()
        page = [entry_out(e, gone) for e in rows[offset:offset + limit]]
        # Für die Filter: alle verwendeten Kategorien und Schlagworte (über alle Einträge)
        cats = dict(s.execute(select(JournalEntry.category, func.count()).group_by(JournalEntry.category)).all())
        tag_count: dict[str, tuple[str, int]] = {}
        for raw in s.scalars(select(JournalEntry.tags)):
            try:
                tags = json.loads(raw or "[]")
            except ValueError:
                continue
            for t in tags if isinstance(tags, list) else []:
                key = str(t).casefold()
                name, n = tag_count.get(key, (str(t), 0))
                tag_count[key] = (name, n + 1)
    return {"entries": page, "total": total,
            "categories": [{"key": k, "count": n} for k, n in sorted(cats.items(), key=lambda x: (-x[1], x[0]))],
            "tags": [{"tag": name, "count": n} for name, n in sorted(tag_count.values(), key=lambda x: (-x[1], x[0].casefold()))]}


@router.get("/markers")
def markers(start: int, end: int):
    """Leichte Liste für die Markierungen in Temperatur- und Wasserwerte-Diagrammen."""
    if end < start:
        raise HTTPException(400, _("Das Ende darf nicht vor dem Start liegen."))
    with session() as s:
        rows = s.execute(select(JournalEntry.id, JournalEntry.time, JournalEntry.title, JournalEntry.category)
                         .where(JournalEntry.time >= _dt(start), JournalEntry.time <= _dt(end))
                         .order_by(JournalEntry.time).limit(500)).all()
    return {"markers": [{"id": i, "t": _ms(t), "title": title, "category": cat} for i, t, title, cat in rows]}


@router.get("/photos/{photo_id}")
def photo(photo_id: int, thumb: bool = False):
    with session() as s:
        p = s.scalar(select(JournalPhoto).options(undefer(JournalPhoto.thumb if thumb else JournalPhoto.data))
                     .where(JournalPhoto.id == photo_id))
        if not p:
            raise HTTPException(404, _("Foto nicht gefunden"))
        data = p.thumb if thumb else p.data
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/{entry_id}")
def get_entry(entry_id: int):
    with session() as s:
        return entry_out(_get(s, entry_id))


# ---------------------------------------------------------------------------------------- Schreiben
@router.post("")
def create(body: EntryIn, request: Request):
    with session() as s:
        e = JournalEntry(user=auth.user_of(request).username or "")
        _apply(e, body)
        s.add(e)
        s.flush()
        return entry_out(e)


@router.put("/{entry_id}")
def update(entry_id: int, body: EntryIn):
    with session() as s:
        e = _get(s, entry_id)
        _apply(e, body)
        e.updated = datetime.utcnow()
        return entry_out(e)


@router.delete("/{entry_id}")
def delete(entry_id: int):
    with session() as s:
        e = _get(s, entry_id)
        # Veränderungen im Bestand bleiben, verlieren nur den Verweis auf den Eintrag
        for ev in s.scalars(select(StockEvent).where(StockEvent.journal_id == e.id)):
            ev.journal_id = None
        s.delete(e)
    return {"ok": True}


@router.post("/{entry_id}/photos")
async def add_photo(entry_id: int, request: Request):
    """Ein Foto als Rohdaten im Body (Content-Type image/…); wird verkleinert gespeichert."""
    with session() as s:
        e = _get(s, entry_id)
        if len(e.photos) >= MAX_PHOTOS:
            raise HTTPException(422, _("Höchstens {n} Fotos je Eintrag.", n=MAX_PHOTOS))
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > photos.MAX_UPLOAD:
            raise HTTPException(413, _("Das Foto ist zu groß (höchstens {n} MB).", n=photos.MAX_UPLOAD // 2**20))
        chunks.append(chunk)
    try:
        img = await asyncio.to_thread(photos.process, b"".join(chunks))
    except photos.PhotoError as err:
        raise HTTPException(422, str(err)) from None
    with session() as s:
        e = _get(s, entry_id)
        if len(e.photos) >= MAX_PHOTOS:
            raise HTTPException(422, _("Höchstens {n} Fotos je Eintrag.", n=MAX_PHOTOS))
        e.photos.append(JournalPhoto(sort=max((p.sort for p in e.photos), default=-1) + 1, width=img.width, height=img.height,
                                     size=len(img.data), data=img.data, thumb=img.thumb))
        s.flush()
        return entry_out(e)


@router.delete("/{entry_id}/photos/{photo_id}")
def delete_photo(entry_id: int, photo_id: int):
    with session() as s:
        e = _get(s, entry_id)
        p = next((x for x in e.photos if x.id == photo_id), None)
        if not p:
            raise HTTPException(404, _("Foto nicht gefunden"))
        e.photos.remove(p)
        s.flush()
        return entry_out(e)
