"""Bestandsbuch: Gruppen (Arten) mit Anzahl, optionalen Einzeltieren und Veränderungen.

- Die Anzahl einer Gruppe ist immer die Gesamtzahl. Sie ändert sich nur über Veränderungen (StockEvent) und wird bei
  jeder Änderung aus allen Veränderungen neu berechnet, auch wenn eine nachträglich mit früherem Datum eingetragen wird.
- Einzeltiere sind Tiere, die genauer erfasst sind. Die Anzahl ist nie kleiner als die Zahl der aktiven Einzeltiere.
- Fällt die Anzahl auf 0, wandert die Gruppe ins Archiv; ein Zugang holt sie zurück.
- Jede Veränderung kann einen Tagebucheintrag mit dem Schlagwort der Gruppe anlegen (Markierung in den Diagrammen).
- Steckbrief: feste Felder (Herkunft, Fortpflanzung, Temperatur, pH, Wasserwerte, Verhalten, Haltung, Endgröße,
  Aquariengröße, Ernährung) und eigene Felder. Temperatur (°C) und pH sind Bereiche, die Oberfläche gleicht sie mit
  den Beckenwerten aus /tank ab.
- Wert des Besatzes: Anzahl × Preis pro Stück; Einzeltiere mit eigenem Kaufpreis zählen mit diesem. Nur aktive Tiere.

Ansehen dürfen alle, ändern „Benutzer“ und Admin (auth.guard: GET = Viewer, sonst User).
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import undefer

from . import auth, features, photos
from .db import JournalEntry, StockAnimal, StockEvent, StockGroup, StockPhoto, session, utcnow
from .i18n import _
from .users import deleted_names

log = logging.getLogger("aquarium.stock")
router = APIRouter(prefix="/api/stock", dependencies=[Depends(auth.guard()), Depends(features.require("stock"))])

KINDS = ("fish", "invertebrate", "plant", "coral", "other")
ANIMAL_KINDS = ("fish", "invertebrate")  # nur hier gibt es Einzeltiere
SEXES = ("male", "female", "unknown")
ORIGINS = ("", "dealer", "bred", "trade")
EVENT_KINDS = ("start", "add", "offspring", "remove", "loss", "count")
UP = ("start", "add", "offspring")
DOWN = ("remove", "loss")
MAX_COUNT = 100_000
MAX_PRICE = 1_000_000
SHORT_FIELDS = ("habitat", "water", "size", "tank")  # Steckbrief: einzeilig, bis SHORT_MAX Zeichen
LONG_FIELDS = ("breeding", "behavior", "keeping", "diet")  # Steckbrief: mehrzeilig, bis LONG_MAX Zeichen
RANGE_FIELDS = ("temp_min", "temp_max", "ph_min", "ph_max")
SHORT_MAX, LONG_MAX = 200, 2_000
EXTRA_MAX, LABEL_MAX = 20, 40  # eigene Felder: Anzahl und Länge der Bezeichnung
# Kategorie des Tagebucheintrags je Veränderung
JOURNAL_CATEGORY = {"start": "new_animal", "add": "new_animal", "offspring": "offspring", "remove": "departure",
                    "loss": "loss", "count": "observation"}


def kind_label(kind: str, n: int | None = None) -> str:
    """Typ einer Gruppe, mit Anzahl in Ein- oder Mehrzahl (für Zusammenfassung und CSV)."""
    one = n == 1
    labels = {"fish": _("Fisch") if one else _("Fische"), "invertebrate": _("Wirbelloses Tier") if one else _("Wirbellose"),
              "plant": _("Pflanze") if one else _("Pflanzen"), "coral": _("Koralle") if one else _("Korallen"),
              "other": _("Sonstiges")}
    return labels.get(kind, kind)


def event_label(kind: str) -> str:
    return {"start": _("Eingesetzt"), "add": _("Zugang"), "offspring": _("Nachwuchs"), "remove": _("Abgang"),
            "loss": _("Verlust"), "count": _("Gezählt")}.get(kind, kind)


def sex_label(sex: str) -> str:
    return {"male": _("männlich"), "female": _("weiblich"), "unknown": _("unbekannt")}.get(sex, sex)


def origin_label(origin: str) -> str:
    return {"dealer": _("Händler"), "bred": _("Nachzucht"), "trade": _("Tausch")}.get(origin, origin)


def _ms(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def _dt(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).replace(tzinfo=None)


def _now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def _when(ms: int | None) -> datetime:
    when = ms if ms is not None else _now_ms()
    if when > _now_ms() + 60_000:
        raise HTTPException(400, _("Das Datum liegt in der Zukunft."))
    return _dt(when)


def _clean(v: str) -> str:
    return " ".join(v.split())


def _tag(v: str) -> str:
    return _clean(v).lstrip("#").strip()[:30]


# ------------------------------------------------------------------------------------------- Ausgabe
def active_animals(g: StockGroup) -> list[StockAnimal]:
    return [a for a in g.animals if a.gone is None]


def animal_out(a: StockAnimal) -> dict:
    return {"id": a.id, "name": a.name, "introduced": _ms(a.introduced) if a.introduced else None, "sex": a.sex,
            "origin": a.origin or None, "price": a.price, "notes": a.notes, "photo": a.photo_id,
            "gone": _ms(a.gone) if a.gone else None, "gone_kind": a.gone_kind or None}


def event_out(e: StockEvent, gone: set[str], animals: dict[int, str]) -> dict:
    return {"id": e.id, "t": _ms(e.time), "kind": e.kind, "amount": e.amount, "count": e.count_after, "note": e.note,
            "animal_id": e.animal_id, "animal": animals.get(e.animal_id) if e.animal_id else None, "journal_id": e.journal_id,
            "user": e.user or None, "user_deleted": bool(e.user) and e.user in gone}


def value_of(g: StockGroup) -> tuple[float | None, int]:
    """Wert einer Art im Becken: aktive Einzeltiere mit eigenem Kaufpreis zählen mit diesem, alle übrigen Tiere mit dem
    Preis pro Stück. Rückgabe: (Wert, Zahl der Tiere ohne Preis). Wert None = gar kein Preis bekannt; Archiv = (None, 0)."""
    if g.archived is not None or g.count <= 0:
        return None, 0
    own = [a.price for a in active_animals(g) if a.price is not None]
    rest = max(0, g.count - len(own))
    if g.price is not None:
        return round(sum(own) + rest * g.price, 2), 0
    return (round(sum(own), 2) if own else None), rest


def extra_of(g: StockGroup) -> list[dict]:
    try:
        rows = json.loads(g.extra or "[]")
    except ValueError:
        return []
    return [{"label": str(r.get("label", "")), "text": str(r.get("text", ""))} for r in rows if isinstance(r, dict)]


def group_out(g: StockGroup) -> dict:
    active = active_animals(g)
    value, unpriced = value_of(g)
    return {"id": g.id, "name": g.name, "scientific": g.scientific, "kind": g.kind, "count": g.count,
            "introduced": _ms(g.introduced), "notes": g.notes, "tag": g.tag, "photo": g.photo_id,
            "archived": _ms(g.archived) if g.archived else None, "animals_active": len(active), "animals_total": len(g.animals),
            "males": sum(a.sex == "male" for a in active), "females": sum(a.sex == "female" for a in active),
            "price": g.price, "value": value, "unpriced": unpriced,
            **{k: getattr(g, k) for k in RANGE_FIELDS}}


def journal_for(s, tag: str, limit: int = 100) -> list[dict]:
    """Tagebucheinträge mit dem Schlagwort der Gruppe (ohne Groß/klein), neueste zuerst."""
    from .api_journal import entry_out, tags_of

    if not tag or not features.on("journal"):
        return []
    want = tag.casefold()
    rows = s.scalars(select(JournalEntry).where(JournalEntry.tags.ilike(f"%{tag}%")).order_by(JournalEntry.time.desc()))
    gone = deleted_names()
    return [entry_out(e, gone) for e in rows if want in {t.casefold() for t in tags_of(e)}][:limit]


def detail_out(s, g: StockGroup) -> dict:
    gone = deleted_names()
    names = {a.id: a.name for a in g.animals}
    out = group_out(g)
    out["profile"] = {k: getattr(g, k) for k in (*SHORT_FIELDS, *LONG_FIELDS)}
    out["extra"] = extra_of(g)
    out["animals"] = [animal_out(a) for a in g.animals]
    events = ordered(g)
    out["events"] = [event_out(e, gone, names) for e in reversed(events)]  # neueste zuerst
    out["history"] = [{"t": _ms(e.time), "count": e.count_after} for e in events]
    out["journal"] = journal_for(s, g.tag)
    out["user"] = g.user or None
    out["user_deleted"] = bool(g.user) and g.user in gone
    return out


# -------------------------------------------------------------------------------------------- Logik
def ordered(g: StockGroup) -> list[StockEvent]:
    """Veränderungen in zeitlicher Folge (der Einsatz zuerst, falls am selben Zeitpunkt)."""
    return sorted(g.events, key=lambda e: (e.time, e.kind != "start", e.id or 1 << 60))


def recompute(g: StockGroup) -> None:
    """Rechnet die Anzahl nach jedem Ereignis neu, prüft sie und setzt Archiv-Status. Wirft HTTP 422 bei Unsinn."""
    count = 0
    events = ordered(g)
    for e in events:
        if e.kind == "count":
            count = e.amount
        elif e.kind in UP:
            count += e.amount
        else:
            count -= e.amount
        if count < 0:
            raise HTTPException(422, _("Die Anzahl wäre am {d} kleiner als 0.", d=e.time.strftime("%d.%m.%Y")))
        if count > MAX_COUNT:
            raise HTTPException(422, _("Die Anzahl ist zu groß."))
        e.count_after = count
    active = len(active_animals(g))
    if count < active:
        raise HTTPException(422, _("Die Anzahl ({n}) darf nicht kleiner sein als die Zahl der aktiven Einzeltiere ({a}). Geht ein Einzeltier, bitte das Tier auswählen.",
                                   n=count, a=active))
    g.count = count
    if count == 0:
        if g.archived is None:
            g.archived = events[-1].time if events else utcnow()
    else:
        g.archived = None


def _journal(s, g: StockGroup, e: StockEvent, user: str, animal: StockAnimal | None = None) -> None:
    """Legt zur Veränderung einen Tagebucheintrag an (mit Schlagwort der Gruppe → Markierung in Diagrammen).
    Ist das Tagebuch ausgeschaltet, entsteht kein Eintrag."""
    if not features.on("journal"):
        return
    n = e.amount
    if animal is not None:
        title = (_("{name} abgegeben: {animal}", name=g.name, animal=animal.name) if e.kind == "remove"
                 else _("{name} verstorben: {animal}", name=g.name, animal=animal.name) if e.kind == "loss"
                 else _("{name} neu: {animal}", name=g.name, animal=animal.name))
    else:
        title = {"start": _("{n} × {name} eingesetzt", n=n, name=g.name),
                 "add": _("+{n} {name} (Zugang)", n=n, name=g.name),
                 "offspring": _("+{n} {name} (Nachwuchs)", n=n, name=g.name),
                 "remove": _("−{n} {name} (Abgang)", n=n, name=g.name),
                 "loss": _("−{n} {name} (Verlust)", n=n, name=g.name),
                 "count": _("{name} gezählt: {n}", n=n, name=g.name)}[e.kind]
    entry = JournalEntry(time=e.time, title=title[:120], text=e.note, category=JOURNAL_CATEGORY[e.kind],
                         tags=json.dumps([g.tag] if g.tag else [], ensure_ascii=False), user=user)
    s.add(entry)
    s.flush()
    e.journal_id = entry.id


def _group(s, group_id: int) -> StockGroup:
    g = s.get(StockGroup, group_id)
    if not g:
        raise HTTPException(404, _("Gruppe nicht gefunden"))
    return g


def _animal(g: StockGroup, animal_id: int) -> StockAnimal:
    a = next((x for x in g.animals if x.id == animal_id), None)
    if not a:
        raise HTTPException(404, _("Einzeltier nicht gefunden"))
    return a


def _drop_photo(s, photo_id: int | None) -> None:
    if photo_id:
        p = s.get(StockPhoto, photo_id)
        if p:
            s.delete(p)


# ------------------------------------------------------------------------------------------- Modelle
class ExtraField(BaseModel):
    label: str = Field("", max_length=LABEL_MAX)
    text: str = Field("", max_length=LONG_MAX)

    @field_validator("label")
    @classmethod
    def _label(cls, v: str) -> str:
        return _clean(v)

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        return v.strip()


class GroupIn(BaseModel):
    """Stammdaten einer Art. Beim Ändern gelten Preis und Steckbrief nur, wenn sie mitgeschickt werden (ein noch nicht
    aktualisiertes Gerät löscht sie so nicht)."""
    name: str = Field(min_length=1, max_length=80)
    scientific: str = Field("", max_length=120)
    kind: str = "fish"
    count: int = Field(1, ge=0, le=MAX_COUNT)  # nur beim Anlegen; danach über Veränderungen
    introduced: int | None = None  # ms; leer = heute
    notes: str = Field("", max_length=10_000)
    tag: str = Field("", max_length=40)  # leer = Name
    journal: bool = True  # beim Anlegen: Tagebucheintrag „eingesetzt“
    price: float | None = Field(None, ge=0, le=MAX_PRICE)  # Preis pro Stück
    habitat: str = Field("", max_length=SHORT_MAX)
    water: str = Field("", max_length=SHORT_MAX)
    size: str = Field("", max_length=SHORT_MAX)
    tank: str = Field("", max_length=SHORT_MAX)
    breeding: str = Field("", max_length=LONG_MAX)
    behavior: str = Field("", max_length=LONG_MAX)
    keeping: str = Field("", max_length=LONG_MAX)
    diet: str = Field("", max_length=LONG_MAX)
    temp_min: float | None = Field(None, ge=0, le=45)  # °C
    temp_max: float | None = Field(None, ge=0, le=45)
    ph_min: float | None = Field(None, ge=0, le=14)
    ph_max: float | None = Field(None, ge=0, le=14)
    extra: list[ExtraField] = Field(default_factory=list, max_length=EXTRA_MAX)

    @field_validator("name", "scientific", *SHORT_FIELDS)
    @classmethod
    def _strip(cls, v: str) -> str:
        return _clean(v)

    @field_validator(*LONG_FIELDS)
    @classmethod
    def _strip_long(cls, v: str) -> str:
        return v.strip()

    @field_validator("temp_min", "temp_max", "ph_min", "ph_max", "price")
    @classmethod
    def _round(cls, v: float | None) -> float | None:
        return None if v is None else round(v, 2)

    @field_validator("extra")
    @classmethod
    def _extra(cls, v: list[ExtraField]) -> list[ExtraField]:
        if any(f.text and not f.label for f in v):
            raise ValueError(_("Bitte jedem eigenen Feld eine Bezeichnung geben."))
        return [f for f in v if f.text]  # leere Felder fallen weg

    @model_validator(mode="after")
    def _ranges(self) -> GroupIn:
        if self.temp_min is not None and self.temp_max is not None and self.temp_min > self.temp_max:
            raise ValueError(_("Die Temperatur „von“ ist größer als „bis“."))
        if self.ph_min is not None and self.ph_max is not None and self.ph_min > self.ph_max:
            raise ValueError(_("Der pH-Wert „von“ ist größer als „bis“."))
        return self

    def apply_profile(self, g: StockGroup, only_sent: bool) -> None:
        """Preis und Steckbrief übernehmen; beim Ändern (only_sent) nur die Felder, die mitgeschickt wurden."""
        for k in ("price", *SHORT_FIELDS, *LONG_FIELDS, *RANGE_FIELDS):
            if not only_sent or k in self.model_fields_set:
                setattr(g, k, getattr(self, k))
        if not only_sent or "extra" in self.model_fields_set:
            g.extra = json.dumps([f.model_dump() for f in self.extra], ensure_ascii=False)

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        if v not in KINDS:
            raise ValueError(_("Unbekannter Typ"))
        return v


class EventIn(BaseModel):
    kind: str
    t: int | None = None
    amount: int = Field(1, ge=0, le=MAX_COUNT)
    animal_id: int | None = None  # nur bei Abgang/Verlust: dieses Einzeltier
    note: str = Field("", max_length=10_000)
    journal: bool = True

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        if v not in EVENT_KINDS or v == "start":
            raise ValueError(_("Unbekannte Veränderung"))
        return v


class AnimalIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    introduced: int | None = None
    sex: str = "unknown"
    origin: str = ""
    price: float | None = Field(None, ge=0, le=MAX_PRICE)
    notes: str = Field("", max_length=10_000)
    added: bool = False  # neu ins Becken gekommen: Anzahl +1 (Zugang)
    journal: bool = True  # nur mit added: Tagebucheintrag

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        return _clean(v)

    @field_validator("sex")
    @classmethod
    def _sex(cls, v: str) -> str:
        if v not in SEXES:
            raise ValueError(_("Unbekanntes Geschlecht"))
        return v

    @field_validator("origin")
    @classmethod
    def _origin(cls, v: str) -> str:
        if v not in ORIGINS:
            raise ValueError(_("Unbekannte Herkunft"))
        return v


# ------------------------------------------------------------------------------------------- Lesen
@router.get("")
def list_groups():
    """Alle Gruppen (aktive und Archiv) und eine Zusammenfassung je Typ über die aktiven Gruppen."""
    with session() as s:
        groups = list(s.scalars(select(StockGroup).order_by(StockGroup.name)))
        rows = [group_out(g) for g in groups]
    summary: dict[str, dict] = {k: {"count": 0, "groups": 0, "value": None, "unpriced": 0} for k in KINDS}
    for g in rows:
        if g["archived"] is None:
            k = summary[g["kind"]]
            k["count"] += g["count"]
            k["groups"] += 1
            if g["value"] is not None:
                k["value"] = round((k["value"] or 0) + g["value"], 2)
            if g["unpriced"]:
                k["unpriced"] += 1  # Arten, bei denen für mindestens ein Tier kein Preis bekannt ist
    return {"groups": rows, "summary": summary}


@router.get("/labels")
def labels():
    """Bezeichnungen der eigenen Felder aller Arten (Vorschläge im Formular), nach Häufigkeit."""
    seen: dict[str, tuple[str, int]] = {}
    with session() as s:
        for g in s.scalars(select(StockGroup).where(StockGroup.extra != "[]")):
            for f in extra_of(g):
                key = f["label"].casefold()
                label, n = seen.get(key, (f["label"], 0))
                seen[key] = (label, n + 1)
    return {"labels": [label for label, _n in sorted(seen.values(), key=lambda x: (-x[1], x[0].casefold()))]}


@router.get("/tank")
async def tank():
    """Aktuelle Beckentemperatur (°C) und letzter gemessener pH-Wert für den Abgleich mit den Steckbriefen.
    Fehlt ein Wert oder ist die Quelle nicht erreichbar: null."""
    from . import water
    from .temperature import current

    temp = ph = None
    try:
        point = (await current()).point
        if point is not None:
            temp = {"t": point[0], "v": round(point[1], 2)}
    except Exception as e:  # noqa: BLE001 - ohne Temperatur fehlt nur der Abgleich
        log.debug("Beckentemperatur für den Bestand nicht lesbar: %s", e)
    try:
        latest = await asyncio.to_thread(lambda: water.get_store().latest())
        if "ph" in latest:
            t, v = latest["ph"]
            ph = {"t": t, "v": v}
    except Exception as e:  # noqa: BLE001
        log.debug("pH-Wert für den Bestand nicht lesbar: %s", e)
    return {"temp": temp, "ph": ph}


@router.get("/photos/{photo_id}")
def photo(photo_id: int, thumb: bool = False):
    with session() as s:
        p = s.scalar(select(StockPhoto).options(undefer(StockPhoto.thumb if thumb else StockPhoto.data))
                     .where(StockPhoto.id == photo_id))
        if not p:
            raise HTTPException(404, _("Foto nicht gefunden"))
        data = p.thumb if thumb else p.data
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/{group_id}")
def get_group(group_id: int):
    with session() as s:
        return detail_out(s, _group(s, group_id))


# ---------------------------------------------------------------------------------------- Gruppen
@router.post("")
def create_group(body: GroupIn, request: Request):
    user = auth.user_of(request).username or ""
    when = _when(body.introduced)
    if body.count < 1:
        raise HTTPException(422, _("Bitte mindestens 1 eintragen."))
    with session() as s:
        g = StockGroup(name=body.name, scientific=body.scientific, kind=body.kind, introduced=when, notes=body.notes.strip(),
                       tag=_tag(body.tag) or _tag(body.name), user=user)
        body.apply_profile(g, only_sent=False)
        s.add(g)
        e = StockEvent(time=when, kind="start", amount=body.count, user=user)
        g.events.append(e)
        recompute(g)
        s.flush()
        if body.journal:
            _journal(s, g, e, user)
        return detail_out(s, g)


@router.put("/{group_id}")
def update_group(group_id: int, body: GroupIn):
    """Stammdaten ändern; die Anzahl ändert sich nur über Veränderungen."""
    with session() as s:
        g = _group(s, group_id)
        if body.kind not in ANIMAL_KINDS and g.animals:
            raise HTTPException(422, _("Einzeltiere gibt es nur bei Fischen und Wirbellosen. Bitte zuerst die Einzeltiere löschen."))
        g.name, g.scientific, g.kind, g.notes = body.name, body.scientific, body.kind, body.notes.strip()
        g.tag = _tag(body.tag) or _tag(body.name)
        body.apply_profile(g, only_sent=True)
        if body.introduced is not None:
            g.introduced = _when(body.introduced)
            for e in g.events:
                if e.kind == "start":
                    e.time = g.introduced
            recompute(g)
        g.updated = utcnow()
        s.flush()
        return detail_out(s, g)


@router.delete("/{group_id}")
def delete_group(group_id: int):
    """Löscht eine Gruppe ganz (für Fehleinträge). Tagebucheinträge bleiben erhalten."""
    with session() as s:
        g = _group(s, group_id)
        photo_ids = [g.photo_id, *[a.photo_id for a in g.animals]]
        s.delete(g)
        s.flush()
        for pid in photo_ids:
            _drop_photo(s, pid)
    return {"ok": True}


async def _upload(request: Request) -> photos.Processed:
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > photos.MAX_UPLOAD:
            raise HTTPException(413, _("Das Foto ist zu groß (höchstens {n} MB).", n=photos.MAX_UPLOAD // 2**20))
        chunks.append(chunk)
    try:
        return await asyncio.to_thread(photos.process, b"".join(chunks))
    except photos.PhotoError as err:
        raise HTTPException(422, str(err)) from None


def _set_photo(s, owner, img: photos.Processed | None) -> None:
    old = owner.photo_id
    if img is None:
        owner.photo_id = None
    else:
        p = StockPhoto(width=img.width, height=img.height, size=len(img.data), data=img.data, thumb=img.thumb)
        s.add(p)
        s.flush()
        owner.photo_id = p.id
    s.flush()
    _drop_photo(s, old)


@router.put("/{group_id}/photo")
async def set_group_photo(group_id: int, request: Request):
    """Foto als Rohdaten im Body (Content-Type image/…); ersetzt ein vorhandenes."""
    with session() as s:
        _group(s, group_id)
    img = await _upload(request)
    with session() as s:
        g = _group(s, group_id)
        _set_photo(s, g, img)
        return detail_out(s, g)


@router.delete("/{group_id}/photo")
def delete_group_photo(group_id: int):
    with session() as s:
        g = _group(s, group_id)
        _set_photo(s, g, None)
        return detail_out(s, g)


# ------------------------------------------------------------------------------------- Veränderungen
@router.post("/{group_id}/events")
def add_event(group_id: int, body: EventIn, request: Request):
    user = auth.user_of(request).username or ""
    when = _when(body.t)
    with session() as s:
        g = _group(s, group_id)
        animal = None
        if body.animal_id is not None:
            if body.kind not in DOWN:
                raise HTTPException(422, _("Ein Einzeltier kann nur bei Abgang oder Verlust gewählt werden."))
            animal = _animal(g, body.animal_id)
            if animal.gone is not None:
                raise HTTPException(422, _("Dieses Einzeltier ist schon im Archiv."))
            animal.gone, animal.gone_kind = when, body.kind
            amount = 1
        else:
            amount = body.amount
            if amount < 1 and body.kind != "count":
                raise HTTPException(422, _("Bitte mindestens 1 eintragen."))
        e = StockEvent(time=when, kind=body.kind, amount=amount, animal_id=animal.id if animal else None,
                       note=body.note.strip(), user=user)
        g.events.append(e)
        recompute(g)
        s.flush()
        if body.journal:
            _journal(s, g, e, user, animal)
        return detail_out(s, g)


@router.delete("/{group_id}/events/{event_id}")
def delete_event(group_id: int, event_id: int):
    """Nimmt eine Veränderung zurück (Anzahl wird neu berechnet). Der dazu angelegte Tagebucheintrag wird mit gelöscht,
    ein betroffenes Einzeltier ist wieder aktiv."""
    with session() as s:
        g = _group(s, group_id)
        e = next((x for x in g.events if x.id == event_id), None)
        if not e:
            raise HTTPException(404, _("Veränderung nicht gefunden"))
        if e.kind == "start":
            raise HTTPException(422, _("Der Einsatz lässt sich nicht entfernen. Bitte stattdessen die Gruppe löschen."))
        if e.animal_id:
            a = next((x for x in g.animals if x.id == e.animal_id), None)
            if a is not None:
                a.gone, a.gone_kind = None, ""
        journal_id = e.journal_id
        g.events.remove(e)
        recompute(g)
        if journal_id:
            j = s.get(JournalEntry, journal_id)
            if j:
                s.delete(j)
        s.flush()
        return detail_out(s, g)


# ------------------------------------------------------------------------------------- Einzeltiere
def _apply_animal(a: StockAnimal, body: AnimalIn) -> None:
    a.name, a.sex, a.origin, a.price, a.notes = body.name, body.sex, body.origin, body.price, body.notes.strip()
    a.introduced = _when(body.introduced) if body.introduced is not None else None


@router.post("/{group_id}/animals")
def add_animal(group_id: int, body: AnimalIn, request: Request):
    user = auth.user_of(request).username or ""
    with session() as s:
        g = _group(s, group_id)
        if g.kind not in ANIMAL_KINDS:
            raise HTTPException(422, _("Einzeltiere gibt es nur bei Fischen und Wirbellosen."))
        a = StockAnimal()
        _apply_animal(a, body)
        g.animals.append(a)
        s.flush()
        e = None
        if body.added:
            e = StockEvent(time=a.introduced or _dt(_now_ms()), kind="add", amount=1, user=user)
            g.events.append(e)
        elif len(active_animals(g)) > g.count:
            raise HTTPException(422, _("Die Gruppe hat nur {n} Tiere. Wähle „Neu ins Becken gekommen“, dann steigt die Anzahl um 1.",
                                       n=g.count))
        recompute(g)
        s.flush()
        if e is not None and body.journal:
            _journal(s, g, e, user, a)
        return detail_out(s, g)


@router.put("/{group_id}/animals/{animal_id}")
def update_animal(group_id: int, animal_id: int, body: AnimalIn):
    with session() as s:
        g = _group(s, group_id)
        _apply_animal(_animal(g, animal_id), body)
        s.flush()
        return detail_out(s, g)


@router.delete("/{group_id}/animals/{animal_id}")
def delete_animal(group_id: int, animal_id: int):
    """Entfernt ein Einzeltier ganz (Fehleintrag); die Anzahl bleibt. Veränderungen bleiben, ohne Bezug zum Tier."""
    with session() as s:
        g = _group(s, group_id)
        a = _animal(g, animal_id)
        for e in g.events:
            if e.animal_id == a.id:
                e.animal_id = None
        pid = a.photo_id
        g.animals.remove(a)
        s.flush()
        _drop_photo(s, pid)
        return detail_out(s, g)


@router.put("/{group_id}/animals/{animal_id}/photo")
async def set_animal_photo(group_id: int, animal_id: int, request: Request):
    with session() as s:
        _animal(_group(s, group_id), animal_id)
    img = await _upload(request)
    with session() as s:
        g = _group(s, group_id)
        _set_photo(s, _animal(g, animal_id), img)
        return detail_out(s, g)


@router.delete("/{group_id}/animals/{animal_id}/photo")
def delete_animal_photo(group_id: int, animal_id: int):
    with session() as s:
        g = _group(s, group_id)
        _set_photo(s, _animal(g, animal_id), None)
        return detail_out(s, g)
