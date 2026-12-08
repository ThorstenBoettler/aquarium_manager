"""Vorrat: Futter, Dünger und Zusätze mit Bestand, Verbrauch (manuell, je Fütterung oder als feste Gabe), Reichweite
und Hinweis, wenn nachgekauft werden muss."""
from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from . import auth, features, watchdog
from .config import get_config
from .db import SupplyItem, SupplyLog, session
from .i18n import _
from .users import deleted_names

log = logging.getLogger("aquarium.supplies")
router = APIRouter(prefix="/api/supplies", dependencies=[Depends(auth.guard()), Depends(features.require("supplies"))])

DAY_MS = 86_400_000
RATE_WINDOW_DAYS = 30   # Durchschnittsverbrauch aus den letzten 30 Tagen
RATE_MIN_DAYS = 2       # vorher ist ein Durchschnitt zu ungenau
EXPIRY_SOON_DAYS = 14   # Mindesthaltbarkeit: so viele Tage vorher „läuft bald ab“
MAX_CATCH_UP = 400      # automatische Gaben, die nach längerer Pause höchstens nachgebucht werden
KEEP_AUTO_DAYS = 400    # automatische Buchungen so lange aufheben (für den Durchschnitt reichen 30 Tage)
LOG_SHOWN = 15
CATEGORIES = ("food", "fertilizer", "salt", "other")
SALT_KEYS = ("salt", "salt2")


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _ms(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def _dt(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).replace(tzinfo=None)


def _round(v: float) -> float:
    return round(v, 4)  # Gleitkomma-Reste (0.30000000000000004) nicht anzeigen


# ------------------------------------------------------------------ Auswertung
def daily_rate(it: SupplyItem, now: datetime) -> float | None:
    """Verbrauch pro Tag: bei fester Gabe aus der Einstellung, sonst Durchschnitt der Buchungen (verbraucht + automatisch)."""
    if it.mode == "dose" and it.amount:
        return it.amount / max(it.interval_days, 1)
    start = max(it.created, now - timedelta(days=RATE_WINDOW_DAYS))
    days = (now - start).total_seconds() / 86400
    if days < RATE_MIN_DAYS:
        return None
    used = -sum(e.amount for e in it.logs if e.kind in ("use", "auto", "wc") and e.time >= start)
    return used / days if used > 0 else None


def evaluate(it: SupplyItem, now: datetime) -> dict:
    """Zustand: state ok | low | empty, expiry None | soon | expired, Reichweite in Tagen."""
    rate = daily_rate(it, now)
    days_left = it.quantity / rate if rate else None
    if it.quantity <= 0:
        state = "empty"
    elif (it.min_quantity is not None and it.quantity <= it.min_quantity) or (
            it.warn_days is not None and days_left is not None and days_left <= it.warn_days):
        state = "low"
    else:
        state = "ok"
    expiry = None
    if it.expires is not None:
        left = (it.expires - now).total_seconds() / 86400
        expiry = "expired" if left < 0 else "soon" if left <= EXPIRY_SOON_DAYS else None
    if not it.enabled:
        state, expiry = "ok", None  # nicht mehr in Gebrauch: keine Hinweise
    return {"rate": rate, "days_left": days_left, "state": state, "expiry": expiry}


def item_out(it: SupplyItem, now: datetime | None = None, gone: set[str] | None = None) -> dict:
    now = now or _now()
    ev = evaluate(it, now)
    shown = [e for e in it.logs if e.kind != "auto"][:LOG_SHOWN]
    if gone is None:
        gone = deleted_names() if any(e.user for e in shown) else set()
    last_refill = next((e for e in it.logs if e.kind == "refill"), None)
    return {
        "id": it.id, "name": it.name, "category": it.category, "unit": it.unit, "quantity": _round(it.quantity),
        "pack_size": it.pack_size, "min_quantity": it.min_quantity, "warn_days": it.warn_days,
        "mode": it.mode, "amount": it.amount, "interval_days": it.interval_days, "salt_link": it.salt_link,
        "next_dose": _ms(it.next_dose) if it.next_dose and it.mode == "dose" and it.enabled else None,
        "expires": _ms(it.expires) if it.expires else None, "note": it.note, "enabled": it.enabled,
        "rate_per_day": _round(ev["rate"]) if ev["rate"] else None,
        "days_left": round(ev["days_left"], 1) if ev["days_left"] is not None else None,
        "state": ev["state"], "expiry": ev["expiry"],
        "last_refill": _ms(last_refill.time) if last_refill else None,
        "log": [{"id": e.id, "t": _ms(e.time), "kind": e.kind, "amount": _round(e.amount), "note": e.note,
                 "user": e.user or None, "user_deleted": bool(e.user) and e.user in gone} for e in shown],
    }


def needs_attention(o: dict) -> bool:
    return o["state"] != "ok" or o["expiry"] is not None


def attention_items() -> list[dict]:
    """Was nachgekauft werden muss (oder abläuft) – für Übersicht, Navigation und Push."""
    now = _now()
    with session() as s:
        items = list(s.scalars(select(SupplyItem).where(SupplyItem.enabled)))
        out = [item_out(it, now, set()) for it in items]
    order = {"empty": 0, "low": 1, "ok": 2}
    out = [{k: o[k] for k in ("id", "name", "unit", "quantity", "days_left", "state", "expiry", "category")}
           for o in out if needs_attention(o)]
    out.sort(key=lambda o: (order[o["state"]], o["days_left"] if o["days_left"] is not None else math.inf, o["name"].lower()))
    return out


# ------------------------------------------------------------------ Automatischer Verbrauch
def _book(it: SupplyItem, kind: str, delta: float, when: datetime, note: str = "", user: str = "",
          water_change_id: int | None = None) -> None:
    before = it.quantity
    it.quantity = _round(max(0.0, it.quantity + delta))
    delta = it.quantity - before  # tatsächliche Änderung (nicht unter 0), damit Rückgängig genau zurücksetzt
    it.logs.append(SupplyLog(time=when, kind=kind, amount=_round(delta), note=note, user=user, water_change_id=water_change_id))
    it.logs.sort(key=lambda e: e.time, reverse=True)


def book_doses(now: datetime | None = None) -> int:
    """Fällige feste Gaben (z. B. täglich 5 ml Dünger) abbuchen, auch nachträglich nach einer Pause. Gibt die Anzahl zurück."""
    now = now or _now()
    booked = 0
    with session() as s:
        items = s.scalars(select(SupplyItem).where(SupplyItem.enabled, SupplyItem.mode == "dose"))
        for it in items:
            if not it.amount or it.next_dose is None:
                continue
            step = timedelta(days=max(it.interval_days, 1))
            n = 0
            while it.next_dose <= now and n < MAX_CATCH_UP:
                _book(it, "auto", -it.amount, it.next_dose)
                it.next_dose += step
                n += 1
            if it.next_dose <= now:  # sehr lange Pause: Rest nicht mehr nachbuchen
                missed = math.ceil((now - it.next_dose) / step)
                it.next_dose += step * missed
            booked += n
        cutoff = now - timedelta(days=KEEP_AUTO_DAYS)
        for e in s.scalars(select(SupplyLog).where(SupplyLog.kind == "auto", SupplyLog.time < cutoff)):
            s.delete(e)
    return booked


def book_feeding(when: datetime | None = None) -> int:
    """Eine Fütterung hat begonnen (aus der App oder von außen): Futter mit Verbrauch „pro Fütterung“ abbuchen."""
    when = when or _now()
    with session() as s:
        items = list(s.scalars(select(SupplyItem).where(SupplyItem.enabled, SupplyItem.mode == "feeding")))
        for it in items:
            if it.amount:
                _book(it, "auto", -it.amount, when)
    return len(items)


def note_change(key: str, on: bool, _source: str | None = None) -> None:
    """Hook für Statuswechsel (controls.on_change)."""
    from .controls import FEEDING

    if key == FEEDING and on and features.on("supplies"):
        try:
            book_feeding()
        except Exception:  # noqa: BLE001
            log.exception("Futterverbrauch konnte nicht gebucht werden")


async def run() -> None:
    while True:
        try:
            if features.on("supplies"):
                await asyncio.to_thread(book_doses)
        except Exception:  # noqa: BLE001
            log.exception("Automatischer Verbrauch konnte nicht gebucht werden")
        watchdog.beat("supplies")
        await asyncio.sleep(60)


# ------------------------------------------------------------------ Wasserwechsel
def salt_options() -> list[dict]:
    """Salze aus dem Salzrechner, die sich mit einem Vorratsartikel verknüpfen lassen."""
    cfg = get_config()
    return [{"key": k, "name": getattr(cfg, k).name} for k in SALT_KEYS if getattr(cfg, k).grams]


def water_change_default(liters: float | None) -> list[tuple[int, float]]:
    """Ohne Angabe aus der Oberfläche: Artikel „je Liter Wechselwasser“ (Salz aus dem Salzrechner nur über die Oberfläche,
    weil die Menge von den gewählten Zielwerten abhängt)."""
    if not liters:
        return []
    with session() as s:
        items = s.scalars(select(SupplyItem).where(SupplyItem.enabled, SupplyItem.mode == "waterchange",
                                                   SupplyItem.salt_link.is_(None)))
        return [(it.id, _round(it.amount * liters)) for it in items if it.amount]


def book_water_change(s, change_id: int, when: datetime, bookings: list[tuple[int, float]], user: str) -> None:
    """Verbrauch eines Wasserwechsels abbuchen (in derselben Sitzung wie der Wasserwechsel)."""
    for item_id, amount in bookings:
        it = s.get(SupplyItem, item_id)
        if it is None:
            raise HTTPException(404, _("Artikel nicht gefunden"))
        if amount > 0:
            _book(it, "wc", -amount, when, _("Wasserwechsel"), user, change_id)


def revert_water_change(s, change_id: int) -> None:
    """Wasserwechsel gelöscht: seine Buchungen zurücknehmen."""
    for e in list(s.scalars(select(SupplyLog).where(SupplyLog.water_change_id == change_id))):
        it = s.get(SupplyItem, e.item_id)
        it.quantity = _round(max(0.0, it.quantity - e.amount))
        it.logs.remove(e)


def water_change_bookings(change_ids: list[int]) -> dict[int, list[dict]]:
    """Ausgebuchte Artikel je Wasserwechsel, für den Verlauf."""
    if not change_ids:
        return {}
    out: dict[int, list[dict]] = {}
    with session() as s:
        rows = s.execute(select(SupplyLog, SupplyItem.name, SupplyItem.unit).join(SupplyItem, SupplyItem.id == SupplyLog.item_id)
                         .where(SupplyLog.water_change_id.in_(change_ids)))
        for e, name, unit in rows:
            out.setdefault(e.water_change_id, []).append({"name": name, "amount": _round(-e.amount), "unit": unit})
    return out


# ------------------------------------------------------------------ Push
def mark_notified() -> list[dict]:
    """Artikel, deren Hinweis sich seit der letzten Meldung verschärft oder geändert hat. Merkt sich den Stand."""
    now = _now()
    out: list[dict] = []
    with session() as s:
        for it in s.scalars(select(SupplyItem)):
            o = item_out(it, now, set())
            key = f"{o['state']}|{o['expiry'] or ''}" if needs_attention(o) else None
            if key != it.notified:
                it.notified = key
                if key:
                    out.append(o)
    return out


def describe(o: dict) -> str:
    """Kurzer Text für Push und Übersicht, z. B. „noch 40 g, reicht etwa 5 Tage“."""
    parts = []
    if o["state"] == "empty":
        parts.append(_("aufgebraucht"))
    elif o["state"] == "low":
        q = f"{o['quantity']:g} {o['unit']}".strip()
        if o["days_left"] is not None:
            parts.append(_("noch {q}, reicht etwa {n} Tage", q=q, n=max(1, math.floor(o["days_left"]))))
        else:
            parts.append(_("noch {q}", q=q))
    if o["expiry"] == "expired":
        parts.append(_("Haltbarkeit abgelaufen"))
    elif o["expiry"] == "soon":
        parts.append(_("läuft bald ab"))
    return ", ".join(parts)


# ------------------------------------------------------------------ API
Mode = Literal["manual", "dose", "feeding", "waterchange"]
Category = Literal["food", "fertilizer", "salt", "other"]
Amount = Field(gt=0, le=1_000_000)


class ItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    category: Category = "food"
    unit: str = Field("g", max_length=20)
    pack_size: float | None = Field(None, gt=0, le=1_000_000)
    min_quantity: float | None = Field(None, ge=0, le=1_000_000)
    warn_days: int | None = Field(None, ge=1, le=365)
    mode: Mode = "manual"
    amount: float | None = Field(None, gt=0, le=1_000_000)
    salt_link: Literal["salt", "salt2"] | None = None  # nur beim Wasserwechsel: Menge aus dem Salzrechner
    interval_days: int = Field(1, ge=1, le=365)
    next_dose: int | None = None  # ms; feste Gabe: wann die nächste fällig ist (leer = jetzt + Intervall)
    expires: int | None = None    # ms
    note: str = Field("", max_length=200)
    enabled: bool = True
    quantity: float | None = Field(None, ge=0, le=1_000_000)  # nur beim Anlegen: Anfangsbestand

    @model_validator(mode="after")
    def _amount(self) -> ItemIn:
        if self.mode != "waterchange":
            self.salt_link = None
        if self.mode != "manual" and not self.amount and not self.salt_link:
            raise ValueError(_("Für automatischen Verbrauch fehlt die Menge."))
        return self


class AmountIn(BaseModel):
    amount: float = Amount
    note: str = Field("", max_length=200)
    expires: int | None = None  # nur beim Nachfüllen: Haltbarkeit der neuen Packung


class SetIn(BaseModel):
    quantity: float = Field(ge=0, le=1_000_000)
    note: str = Field("", max_length=200)


def _get(s, item_id: int) -> SupplyItem:
    it = s.get(SupplyItem, item_id)
    if not it:
        raise HTTPException(404, _("Artikel nicht gefunden"))
    return it


def _apply(it: SupplyItem, body: ItemIn, now: datetime) -> None:
    if body.mode == "feeding" and not get_config().feeding and it.mode != "feeding":
        raise HTTPException(400, _("Es ist keine Fütterung konfiguriert."))
    dose_changed = (it.mode, it.interval_days) != (body.mode, body.interval_days)
    it.name, it.category, it.unit, it.note = body.name.strip(), body.category, body.unit.strip(), body.note.strip()
    it.pack_size, it.min_quantity, it.warn_days = body.pack_size, body.min_quantity, body.warn_days
    it.mode, it.amount, it.interval_days, it.enabled = body.mode, body.amount, body.interval_days, body.enabled
    it.salt_link = body.salt_link
    it.expires = _dt(body.expires) if body.expires else None
    if it.mode != "dose":
        it.next_dose = None
    elif body.next_dose:
        it.next_dose = _dt(body.next_dose)
    elif it.next_dose is None or dose_changed:
        it.next_dose = now + timedelta(days=it.interval_days)


@router.get("")
def list_items():
    book_doses()
    now = _now()
    gone = deleted_names()
    with session() as s:
        out = [item_out(it, now, gone) for it in s.scalars(select(SupplyItem))]
    order = {"empty": 0, "low": 1, "ok": 2}
    out.sort(key=lambda o: (not o["enabled"], CATEGORIES.index(o["category"]), not needs_attention(o),
                            order[o["state"]], o["name"].lower()))
    return {"items": out, "feeding_available": get_config().feeding is not None, "salts": salt_options()}


@router.post("")
def create(body: ItemIn, request: Request):
    now = _now()
    with session() as s:
        it = SupplyItem(created=now, quantity=0.0)
        _apply(it, body, now)
        if body.quantity:
            _book(it, "set", body.quantity, now, _("Anfangsbestand"), auth.user_of(request).username or "")
        s.add(it)
        s.flush()
        return item_out(it, now)


@router.put("/{item_id}")
def update(item_id: int, body: ItemIn):
    now = _now()
    with session() as s:
        it = _get(s, item_id)
        _apply(it, body, now)
        return item_out(it, now)


@router.delete("/{item_id}")
def delete(item_id: int):
    with session() as s:
        s.delete(_get(s, item_id))
    return {"ok": True}


@router.post("/{item_id}/refill")
def refill(item_id: int, body: AmountIn, request: Request):
    now = _now()
    with session() as s:
        it = _get(s, item_id)
        _book(it, "refill", body.amount, now, body.note.strip(), auth.user_of(request).username or "")
        if body.expires:
            it.expires = _dt(body.expires)
        return item_out(it, now)


@router.post("/{item_id}/use")
def use(item_id: int, body: AmountIn, request: Request):
    now = _now()
    with session() as s:
        it = _get(s, item_id)
        _book(it, "use", -min(body.amount, it.quantity), now, body.note.strip(), auth.user_of(request).username or "")
        return item_out(it, now)


@router.post("/{item_id}/set")
def set_quantity(item_id: int, body: SetIn, request: Request):
    """Bestand korrigieren (z. B. nach dem Nachwiegen). Zählt nicht als Verbrauch."""
    now = _now()
    with session() as s:
        it = _get(s, item_id)
        _book(it, "set", body.quantity - it.quantity, now, body.note.strip(), auth.user_of(request).username or "")
        return item_out(it, now)


@router.delete("/{item_id}/log/{log_id}")
def undo(item_id: int, log_id: int):
    """Buchung zurücknehmen: der Bestand wird um ihre Änderung zurückgesetzt."""
    now = _now()
    with session() as s:
        it = _get(s, item_id)
        e = next((x for x in it.logs if x.id == log_id), None)
        if not e:
            raise HTTPException(404, _("Eintrag nicht gefunden"))
        it.quantity = _round(max(0.0, it.quantity - e.amount))
        it.logs.remove(e)
        s.flush()
        return item_out(it, now)
