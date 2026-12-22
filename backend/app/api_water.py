from __future__ import annotations
from .i18n import _

import asyncio
import logging
import math
import re
import unicodedata
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from . import auth, features, labcom
from .config import get_config
from .db import WaterChange, WaterParameter, get_setting, session, set_setting
from .costs import water_price_per_m3
from .water import get_store, reminder, trend, value_status

log = logging.getLogger("aquarium.water")
router = APIRouter(prefix="/api/water", dependencies=[Depends(auth.guard())])
RANGES = {"30d": timedelta(days=30), "90d": timedelta(days=90), "1y": timedelta(days=365), "all": timedelta(days=1095)}
def _influx_err() -> str:
    return _("Die Wasserwerte konnten nicht aus der InfluxDB gelesen/geschrieben werden (Bucket, Token mit Schreibrecht prüfen).")


def _ms(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def _from_ms(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, timezone.utc)


async def _store(fn, *args):
    try:
        return await asyncio.to_thread(fn, *args)
    except Exception:  # noqa: BLE001
        log.exception("InfluxDB-Zugriff für Wasserwerte fehlgeschlagen")
        raise HTTPException(502, _influx_err())


# ----------------------------------------------------------- Parameter
class ParamIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    unit: str = Field("", max_length=20)
    decimals: int = Field(1, ge=0, le=4)
    target_value: float | None = None
    target_min: float | None = None
    target_max: float | None = None
    interval_days: int | None = Field(None, ge=1, le=365)
    enabled: bool = True

    @field_validator("target_max")
    @classmethod
    def _range(cls, v, info):
        lo = info.data.get("target_min")
        if v is not None and lo is not None and v < lo:
            raise ValueError(_("Maximum darf nicht kleiner als das Minimum sein"))
        return v


def _slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")[:40] or "wert"


SPARK_DAYS = 90  # Verlauf in der Übersicht und Grundlage für den Trend


def _param_out(p: WaterParameter, last: tuple[int, float] | None, hist: list[tuple[int, float]] | None = None) -> dict:
    hist = hist or []
    lim = labcom.limits(p)
    return {
        # target_*: Grenzwerte, die gelten (aus LabCom, wenn dort welche stehen); own: die im Aquarien Manager gepflegten
        "id": p.id, "key": p.key, "name": p.name, "unit": p.unit, "decimals": p.decimals, "target_value": lim.target,
        "target_min": lim.min, "target_max": lim.max, "limits_source": lim.source,
        "own": {"target_value": p.target_value, "target_min": p.target_min, "target_max": p.target_max},
        "labcom": labcom.param_view(p, last[0] if last else None),
        "interval_days": p.interval_days, "enabled": p.enabled,
        "last": {"t": last[0], "value": last[1]} if last else None,
        "status": value_status(last[1], lim.min, lim.max) if last else "none",
        "reminder": reminder(last[0] if last else None, p.interval_days) if p.enabled else None,
        "trend": trend(hist, lim.min, lim.max, lim.target, p.decimals),
        "spark": [[t, v] for t, v in hist],
    }


def _load_params() -> list[WaterParameter]:
    with session() as s:
        return list(s.scalars(select(WaterParameter).order_by(WaterParameter.sort, WaterParameter.id)))


@router.get("/parameters")
async def parameters():
    params = await asyncio.to_thread(_load_params)
    try:
        latest = await asyncio.to_thread(get_store().latest)
    except Exception:  # noqa: BLE001 - Parameter bleiben bearbeitbar, auch wenn die Influx fehlt
        log.exception("Letzte Wasserwerte nicht lesbar")
        latest = {}
    now = datetime.now(timezone.utc)
    try:
        hist = await asyncio.to_thread(get_store().series_all, now - timedelta(days=SPARK_DAYS), now)
    except Exception:  # noqa: BLE001
        log.exception("Verlauf der Wasserwerte nicht lesbar")
        hist = {}
    return [_param_out(p, latest.get(p.key), hist.get(p.key)) for p in params]


@router.post("/parameters", status_code=201)
def create_param(body: ParamIn):
    with session() as s:
        base = key = _slug(body.name)
        n = 2
        while s.scalars(select(WaterParameter).where(WaterParameter.key == key)).first():
            key, n = f"{base}_{n}", n + 1
        count = len(list(s.scalars(select(WaterParameter))))
        p = WaterParameter(key=key, sort=count, **body.model_dump())
        s.add(p)
        s.flush()
        return _param_out(p, None)


@router.put("/parameters/{key}")
def update_param(key: str, body: ParamIn):
    with session() as s:
        p = s.scalars(select(WaterParameter).where(WaterParameter.key == key)).first()
        if not p:
            raise HTTPException(404, _("Parameter nicht gefunden"))
        for k, v in body.model_dump().items():
            setattr(p, k, v)
        return _param_out(p, None)


@router.delete("/parameters/{key}", status_code=204)
def delete_param(key: str):
    """Löscht nur die Definition. Bereits gespeicherte Messwerte bleiben in der InfluxDB erhalten."""
    with session() as s:
        p = s.scalars(select(WaterParameter).where(WaterParameter.key == key)).first()
        if not p:
            raise HTTPException(404, _("Parameter nicht gefunden"))
        s.delete(p)


# --------------------------------------------------------------- Werte
class ValuesIn(BaseModel):
    t: int | None = None  # ms, leer = jetzt
    values: dict[str, float] = Field(min_length=1)


class ValueEdit(BaseModel):
    value: float
    t: int | None = None  # neuer Zeitpunkt, leer = unverändert


def _check_time(t: int | None) -> datetime:
    when = _from_ms(t) if t else datetime.now(timezone.utc)
    if when > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise HTTPException(400, _("Der Zeitpunkt liegt in der Zukunft."))
    return when


def _check_value(v: float) -> float:
    if not math.isfinite(v) or abs(v) > 1_000_000:
        raise HTTPException(400, _("Ungültiger Zahlenwert."))
    return v


@router.post("/values", status_code=201)
async def add_values(body: ValuesIn):
    when = _check_time(body.t)
    known = {p.key for p in await asyncio.to_thread(_load_params)}
    unknown = [k for k in body.values if k not in known]
    if unknown:
        raise HTTPException(400, _("Unbekannter Parameter: {p}", p=", ".join(unknown)))
    await _store(get_store().write, {k: _check_value(v) for k, v in body.values.items()}, when)
    return {"saved": len(body.values), "t": int(when.timestamp() * 1000)}


KEY_RE = re.compile(r"^[a-z0-9_]{1,60}$")  # Form der Parameter-Schlüssel (siehe _slug)


def _check_key(key: str | None) -> str | None:
    """Schlüssel aus der Anfrage, bevor er in eine InfluxDB-Abfrage geht."""
    if key is not None and not KEY_RE.match(key):
        raise HTTPException(404, _("Parameter nicht gefunden"))
    return key


@router.put("/values/{key}/{t}")
async def edit_value(key: str, t: int, body: ValueEdit):
    _check_key(key)
    when = _check_time(body.t or t)
    store = get_store()
    await _store(store.delete, key, t)
    await _store(store.write, {key: _check_value(body.value)}, when)
    return {"ok": True}


@router.delete("/values/{key}/{t}", status_code=204)
async def delete_value(key: str, t: int):
    await _store(get_store().delete, _check_key(key), t)


@router.get("/values/{key}")
async def values(key: str, range: str = "90d"):
    if range not in RANGES:
        raise HTTPException(400, _("Unbekannter Bereich. Erlaubt: {r}", r=", ".join(RANGES)))
    params = {p.key: p for p in await asyncio.to_thread(_load_params)}
    if key not in params:
        raise HTTPException(404, _("Parameter nicht gefunden"))
    now = datetime.now(timezone.utc)
    pts = await _store(get_store().series, key, now - RANGES[range], now)
    vals = [v for _, v in pts]
    p = params[key]
    lim = labcom.limits(p)
    return {
        "key": key, "name": p.name, "unit": p.unit, "decimals": p.decimals, "target_value": lim.target, "target_min": lim.min, "target_max": lim.max,
        "points": [[t, v] for t, v in pts],
        "stats": {"min": min(vals), "max": max(vals), "avg": sum(vals) / len(vals)} if vals else None,
    }


@router.get("/entries")
async def entries(key: str | None = None, limit: int = Query(10, ge=1, le=200)):
    rows = await _store(get_store().entries, limit, _check_key(key or None))
    names = {p.key: p.name for p in await asyncio.to_thread(_load_params)}
    return [{**r, "name": names.get(r["key"], r["key"])} for r in rows]


# ------------------------------------------------------------- LabCom
@router.get("/labcom")
def labcom_status():
    """Wasserwerte aus der LabCom-Cloud: an/aus, letzter Abruf, Fehler."""
    return labcom.status_view()


@router.post("/labcom/refresh")
async def labcom_refresh():
    """Jetzt bei LabCom nach neuen Messwerten sehen (höchstens alle 15 Sekunden)."""
    await labcom.get_syncer().step(force=True)
    return labcom.status_view()


# ------------------------------------------------------- Wasserwechsel
class SupplyUse(BaseModel):
    id: int
    amount: float = Field(ge=0, le=1_000_000)


class ChangeIn(BaseModel):
    t: int | None = None
    liters: float | None = Field(None, gt=0, le=100_000)
    percent: float | None = Field(None, gt=0, le=100)
    note: str = Field("", max_length=200)
    # Aus dem Vorrat ausbuchen: (Artikel, Menge in seiner Einheit). Fehlt die Angabe, gelten die Artikel „je Liter“.
    supplies: list[SupplyUse] | None = None


class SettingsIn(BaseModel):
    water_change_interval_days: int = Field(ge=1, le=365)


def _change_out(c: WaterChange, lookup=None, gone: set[str] | None = None, supplies: list[dict] | None = None) -> dict:
    from .costs import water_price_lookup
    from .users import deleted_names

    lookup = lookup or water_price_lookup()
    vol = get_config().tank.volume_l
    liters = c.liters or (vol * c.percent / 100 if c.percent and vol else None)
    per_m3 = lookup(_ms(c.time))
    gone = deleted_names() if gone is None else gone
    return {"id": c.id, "t": _ms(c.time), "liters": c.liters, "percent": c.percent, "note": c.note, "supplies": supplies or [],
            "user": c.user or None, "user_deleted": bool(c.user) and c.user in gone,
            "cost": round(liters / 1000 * per_m3, 4) if liters and per_m3 is not None else None}


@router.get("/changes")
def changes(limit: int = Query(100, ge=1, le=500)):
    with session() as s:
        rows = list(s.scalars(select(WaterChange).order_by(WaterChange.time.desc()).limit(limit)))
    from .costs import water_price_lookup

    from .users import deleted_names

    from .api_supplies import water_change_bookings

    lookup, gone = water_price_lookup(), deleted_names()
    booked = water_change_bookings([c.id for c in rows]) if features.on("supplies") else {}
    interval = int(get_setting("water_change_interval_days"))
    last = _ms(rows[0].time) if rows else None
    return {
        "volume_l": get_config().tank.volume_l,
        "price_per_m3": water_price_per_m3(),
        "interval_days": interval,
        "reminder": reminder(last, interval),
        "changes": [_change_out(c, lookup, gone, booked.get(c.id)) for c in rows],
    }


@router.post("/changes", status_code=201)
def add_change(body: ChangeIn, request: Request):
    when = _check_time(body.t)
    vol = get_config().tank.volume_l
    liters, percent = body.liters, body.percent
    if vol and liters and not percent:
        percent = round(liters / vol * 100, 1)
    if vol and percent and not liters:
        liters = round(vol * percent / 100, 1)
    from .api_supplies import book_water_change, water_change_bookings, water_change_default

    user = auth.user_of(request).username or ""
    if not features.on("supplies"):
        bookings: list[tuple[int, float]] = []  # Vorrat ausgeschaltet: nichts abbuchen
    else:
        bookings = [(u.id, u.amount) for u in body.supplies] if body.supplies is not None else water_change_default(liters)
    with session() as s:
        row = WaterChange(time=when.replace(tzinfo=None), liters=liters, percent=percent, note=body.note.strip(), user=user)
        s.add(row)
        s.flush()
        book_water_change(s, row.id, row.time, bookings, user)
        cid = row.id
    from .heating import get_heating

    get_heating().note_waterchange()  # erhöhtes Laufzeitlimit des Heizstabs sofort berücksichtigen
    with session() as s:
        return _change_out(s.get(WaterChange, cid), supplies=water_change_bookings([cid]).get(cid))


@router.delete("/changes/{cid}", status_code=204)
def delete_change(cid: int):
    with session() as s:
        row = s.get(WaterChange, cid)
        if not row:
            raise HTTPException(404, _("Eintrag nicht gefunden"))
        from .api_supplies import revert_water_change

        revert_water_change(s, cid)  # ausgebuchten Vorrat zurückbuchen
        s.delete(row)
    from .heating import get_heating

    get_heating().note_waterchange()


# ---------------------------------------------------------- Diagramme
MARKERS_MAX = 500
PERIODS_MAX_DAYS = 400


@router.get("/markers")
async def markers(start: int, end: int, periods: bool = True):
    """Wasserwechsel für die Diagramme: eingetragene Wechsel (`changes`, Linien) und die Zeiträume des
    Wasserwechsel-Modus aus dem Schaltprotokoll (`periods` [[an_ms, aus_ms], ...], Band). `periods=false` lässt die
    Zeiträume weg (Wasserwerte), `mode` sagt, ob es den Wasserwechsel-Modus überhaupt gibt."""
    if end < start:
        raise HTTPException(400, _("Das Ende darf nicht vor dem Start liegen."))
    a, b = _from_ms(start), _from_ms(end)
    with session() as s:
        rows = s.execute(select(WaterChange.id, WaterChange.time, WaterChange.liters, WaterChange.percent, WaterChange.note)
                         .where(WaterChange.time >= a.replace(tzinfo=None), WaterChange.time <= b.replace(tzinfo=None))
                         .order_by(WaterChange.time).limit(MARKERS_MAX)).all()
    has_mode = get_config().waterchange is not None
    return {
        "changes": [{"id": i, "t": _ms(t), "liters": liters, "percent": pct, "note": note} for i, t, liters, pct, note in rows],
        "periods": await mode_periods(a, b) if periods and has_mode else [],
        "mode": has_mode,
    }


async def mode_periods(start: datetime, stop: datetime) -> list[list[int]]:
    """Zeiträume des Wasserwechsel-Modus laut Schaltprotokoll; läuft er noch, endet der letzte jetzt.
    Ohne erreichbares Protokoll (InfluxDB) oder bei sehr langen Zeiträumen: keine (die Linien reichen dann)."""
    from .controls import WATERCHANGE, get_controls
    from .events import build_intervals

    stop = min(stop, datetime.now(timezone.utc))
    if stop <= start or stop - start > timedelta(days=PERIODS_MAX_DAYS):
        return []
    s_ms, e_ms = int(start.timestamp() * 1000), int(stop.timestamp() * 1000)
    store = get_controls().store
    try:
        on_before = (await store.states_before(start)).get(WATERCHANGE, False)
        evs = await store.query(start, stop, WATERCHANGE)
    except Exception as e:  # noqa: BLE001 - Diagramm kommt ohne Band aus
        log.warning("Schaltprotokoll für den Wasserwechsel-Modus nicht lesbar: %s", e)
        return []
    return [[a, b] for a, b in build_intervals(evs, on_before, s_ms, e_ms) if b > a]


@router.put("/settings")
def put_settings(body: SettingsIn):
    set_setting("water_change_interval_days", str(body.water_change_interval_days))
    return {"water_change_interval_days": body.water_change_interval_days}


# ----------------------------------------------------------- Erinnerungen
ORDER = {"overdue": 0, "soon": 1, "ok": 2}


def _fmt(v: float, d: int) -> str:
    return f"{v:.{d}f}".replace(".", ",")


@router.get("/reminders")
async def reminders():
    """Fälligkeiten (Messungen, Wasserwechsel) und Hinweise zu Werten außerhalb des Sollbereichs."""
    params = await asyncio.to_thread(_load_params)
    try:
        latest = await asyncio.to_thread(get_store().latest)
    except Exception:  # noqa: BLE001
        log.exception("Letzte Wasserwerte nicht lesbar")
        latest = {}
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    items: list[dict] = []
    alerts: list[dict] = []

    for p in params:
        if not p.enabled:
            continue
        last = latest.get(p.key)
        r = reminder(last[0] if last else None, p.interval_days, now_ms)
        if r:
            items.append({"kind": "measure", "key": p.key, "name": p.name, "last": last[0] if last else None,
                          "interval_days": p.interval_days, **r})
        if last and now_ms - last[0] <= 14 * 86_400_000:  # nur aktuelle Werte (sonst meldet die Fälligkeit sich)
            lim = labcom.limits(p)
            st = value_status(last[1], lim.min, lim.max)
            if st in ("warn", "alarm"):
                lo, hi, d = lim.min, lim.max, p.decimals
                rng = (f"{_fmt(lo, d)}–{_fmt(hi, d)}" if lo is not None and hi is not None and hi > lo
                       else _("bis {v}", v=_fmt(hi, d)) if hi is not None else _("ab {v}", v=_fmt(lo, d)))  # type: ignore[arg-type]
                alerts.append({"key": f"{p.key}:{last[0]}", "level": st, "text": _("{what} liegt außerhalb des Sollbereichs ({rng}).", what=f"{p.name} {_fmt(last[1], d)} {p.unit}".strip(), rng=rng)})

    with session() as s:
        row = s.scalars(select(WaterChange).order_by(WaterChange.time.desc()).limit(1)).first()
    interval = int(get_setting("water_change_interval_days"))
    r = reminder(_ms(row.time) if row else None, interval, now_ms)
    if r:
        items.append({"kind": "water_change", "key": "water_change", "name": _("Wasserwechsel"),
                      "last": _ms(row.time) if row else None, "interval_days": interval, **r})

    from .api_maintenance import reminder_items

    if features.on("maintenance"):
        items.extend(await asyncio.to_thread(reminder_items))
    items.sort(key=lambda i: (ORDER[i["state"]], i["due"] if i["due"] is not None else -1))
    from .api_supplies import attention_items

    try:
        supplies = await asyncio.to_thread(attention_items) if features.on("supplies") else []
    except Exception:  # noqa: BLE001
        log.exception("Vorrat nicht lesbar")
        supplies = []
    return {"items": items, "alerts": alerts, "supplies": supplies}


# ------------------------------------------------------------ Salzrechner
class SaltIn(BaseModel):
    liters: float = Field(gt=0, le=100_000)
    kh_before: float | None = None
    gh_before: float | None = None
    kh_target: float | None = None
    gh_target: float | None = None


@router.post("/salt-calc")
@auth.min_role("viewer")  # reine Berechnung, ändert nichts
async def salt_calc(body: SaltIn):
    """Mineralsalz für den Wasserwechsel. Fehlende Vorwerte (KH/GH) werden mit der letzten Messung ergänzt."""
    from .salt import salt_plan

    cfg = get_config()
    kh, gh = body.kh_before, body.gh_before
    if kh is None or gh is None:
        try:
            latest = await asyncio.to_thread(get_store().latest)
        except Exception:  # noqa: BLE001
            latest = {}
        kh = latest["kh"][1] if kh is None and "kh" in latest else kh
        gh = latest["gh"][1] if gh is None and "gh" in latest else gh
    try:
        plan = salt_plan(cfg.tank.volume_l, body.liters, cfg.tapwater, cfg.salt, kh, gh, body.kh_target, body.gh_target, salt2=cfg.salt2)
    except ValueError as e:
        raise HTTPException(400, str(e))
    plan["inputs"] = {"kh_before": kh, "gh_before": gh}
    return plan
