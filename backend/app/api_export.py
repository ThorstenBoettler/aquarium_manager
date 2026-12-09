"""CSV-Export der gespeicherten Daten. Nur Lesen, daher genügt die Rolle Viewer (wie beim Ansehen der Seiten)."""
from __future__ import annotations
from .i18n import _

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select

from . import auth, costs, features, power, units
from .config import get_config
from .api_control import check_log_device
from .controls import get_controls
from .db import JournalEntry, MaintenanceTask, StockGroup, SupplyItem, SupplyLog, WaterChange, WaterParameter, session
from .export import Table, user_label
from .temperature import PRESETS, get_provider
from .users import deleted_names

log = logging.getLogger("aquarium.export")
router = APIRouter(prefix="/api/export", dependencies=[Depends(auth.guard()), Depends(features.require("export"))])

MAX_TEMP_ROWS = 60_000  # 366 Tage in 10-Minuten-Schritten passen gerade hinein
LOG_RANGES = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30), "90d": timedelta(days=90),
              "1y": timedelta(days=365)}
SOURCES = {"app": "App", "zeitplan": "Zeitplan", "extern": "Extern", "failsafe": "Failsafe", "iobroker": "ioBroker-Log",
           "unbekannt": "Unbekannt", "regelung": "Regelung", "szene": "Szene"}
SUPPLY_KINDS = {"refill": "Nachgefüllt", "use": "Verbraucht", "set": "Bestand gesetzt", "wc": "Wasserwechsel",
                "auto": "Automatisch"}
CATEGORIES = {"food": "Futter", "fertilizer": "Dünger & Zusätze", "salt": "Salze & Wasseraufbereitung", "other": "Sonstiges"}


def _utc(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _ms(d: datetime) -> int:
    return int(_utc(d).timestamp() * 1000)


def export_step(start: datetime, stop: datetime) -> int:
    """Mittelungsfenster für den Export: so fein wie möglich (ab 1 Minute), aber höchstens MAX_TEMP_ROWS Zeilen."""
    span = (stop - start).total_seconds()
    for nice in (60, 120, 300, 600, 900, 1800, 3600):
        if span / nice <= MAX_TEMP_ROWS:
            return nice
    return 3600


# ------------------------------------------------------------ Temperatur
@router.get("/temperature")
async def temperature(range: str = "24h", start: datetime | None = None, end: datetime | None = None):
    now = datetime.now(timezone.utc)
    if start:
        start, stop = _utc(start), _utc(end) if end else now
        if stop <= start:
            raise HTTPException(400, _("Ende muss nach dem Start liegen"))
        if stop - start > timedelta(days=366):
            raise HTTPException(400, _("Zeitraum darf höchstens 366 Tage umfassen"))
    else:
        if range not in PRESETS:
            raise HTTPException(400, _("Unbekannter Bereich. Erlaubt: {r}", r=", ".join(PRESETS)))
        stop, start = now, now - PRESETS[range]
    every = export_step(start, stop)
    try:
        points = await asyncio.to_thread(get_provider().series, start, stop, every)
    except Exception:  # noqa: BLE001
        log.exception("Temperatur-Export fehlgeschlagen")
        raise HTTPException(502, _("InfluxDB nicht erreichbar"))
    t = Table([_("Zeit"), _("Temperatur (°C)")])
    for ms, v in points:
        t.add(t.time(ms), t.num(units.t(v), 2))
    return t.response(_("temperatur"))


# ------------------------------------------------------------ Wasserwerte
@router.get("/water-values")
async def water_values(days: int = Query(1095, ge=1, le=1095)):
    """Alle Messungen, eine Zeile je Messzeitpunkt, eine Spalte je Parameter."""
    from .water import get_store

    with session() as s:
        params = list(s.scalars(select(WaterParameter).order_by(WaterParameter.sort, WaterParameter.id)))
    now = datetime.now(timezone.utc)
    try:
        series = await asyncio.to_thread(get_store().series_all, now - timedelta(days=days), now)
    except Exception:  # noqa: BLE001
        log.exception("Wasserwerte-Export fehlgeschlagen")
        raise HTTPException(502, _("Die Wasserwerte konnten nicht aus der InfluxDB gelesen/geschrieben werden (Bucket, Token mit Schreibrecht prüfen)."))
    known = {p.key for p in params}
    cols = [(p.key, f"{p.name} ({p.unit})" if p.unit else p.name, p.decimals) for p in params]
    cols += [(k, k, None) for k in sorted(series) if k not in known]  # Werte eines gelöschten Parameters
    by_time: dict[int, dict[str, float]] = {}
    for key, pts in series.items():
        for ms, v in pts:
            by_time.setdefault(ms, {})[key] = v
    t = Table([_("Zeit")] + [c[1] for c in cols])
    for ms in sorted(by_time, reverse=True):
        row = by_time[ms]
        t.add(t.time(ms), *(t.num(row.get(k)) for k, _n, _d in cols))  # Werte wie eingegeben, ungerundet
    return t.response(_("wasserwerte"))


# ------------------------------------------------------------ Wasserwechsel
@router.get("/water-changes")
def water_changes():
    from .api_supplies import water_change_bookings

    with session() as s:
        rows = list(s.scalars(select(WaterChange).order_by(WaterChange.time.desc())))
    vol = get_config().tank.volume_l
    lookup, gone = costs.water_price_lookup(), deleted_names()
    with_supplies = features.on("supplies")
    booked = water_change_bookings([c.id for c in rows]) if with_supplies else {}
    head = [_("Zeit"), _("Liter"), _("Prozent"), _("Kosten (€)"), _("Ausgebucht aus dem Vorrat"), _("Notiz"), _("Benutzer")]
    t = Table(head if with_supplies else [h for i, h in enumerate(head) if i != 4])
    for c in rows:
        liters = c.liters or (vol * c.percent / 100 if c.percent and vol else None)
        per_m3 = lookup(_ms(c.time))
        cost = liters / 1000 * per_m3 if liters and per_m3 is not None else None
        used = ", ".join(f"{b['name']} {t.num(b['amount'])} {b['unit']}".strip() for b in booked.get(c.id, []))
        row = [t.time(c.time), t.num(c.liters), t.num(c.percent), t.num(cost, 2), used, c.note, user_label(c.user, gone)]
        t.add(*(row if with_supplies else row[:4] + row[5:]))
    return t.response(_("wasserwechsel"))


# ------------------------------------------------------------ Schaltprotokoll
@router.get("/log")
async def switch_log(range: str = "30d", device: str | None = None):
    if range not in LOG_RANGES:
        raise HTTPException(400, _("Unbekannter Bereich. Erlaubt: {r}", r=", ".join(LOG_RANGES)))
    device = check_log_device(device)
    now = datetime.now(timezone.utc)
    ctl = get_controls()
    try:
        evs = await ctl.store.query(now - LOG_RANGES[range], now, device)
    except Exception:  # noqa: BLE001
        log.exception("Export des Schaltprotokolls fehlgeschlagen")
        raise HTTPException(502, _("Das Schaltprotokoll konnte nicht aus der InfluxDB gelesen werden."))
    names, gone = ctl.names(), deleted_names()
    t = Table([_("Zeit"), _("Gerät"), _("Zustand"), _("Quelle"), _("Szene"), _("Benutzer")])
    for e in sorted(evs, key=lambda e: e["t"], reverse=True):
        src = SOURCES.get(e["source"])
        t.add(t.time(e["t"]), names.get(e["device"], e["device"]), _("an") if e["on"] else _("aus"),
              _(src) if src else e["source"], e.get("scene") or "", user_label(e.get("user"), gone))
    return t.response(_("schaltprotokoll"))


# ------------------------------------------------------------ Wartung
@router.get("/maintenance", dependencies=[Depends(features.require("maintenance"))])
def maintenance():
    with session() as s:
        tasks = list(s.scalars(select(MaintenanceTask)))
        entries = [(e.time, task.name, task.interval_days, e.note, e.user) for task in tasks for e in task.logs]
    gone = deleted_names()
    t = Table([_("Zeit"), _("Aufgabe"), _("Intervall (Tage)"), _("Notiz"), _("Benutzer")])
    for when, name, interval, note, user in sorted(entries, key=lambda x: x[0], reverse=True):
        t.add(t.time(when), name, t.num(interval), note, user_label(user, gone))
    return t.response(_("wartung"))


@router.get("/journal", dependencies=[Depends(features.require("journal"))])
def journal():
    """Tagebuch ohne Fotos (nur deren Anzahl)."""
    from .api_journal import category_label, tags_of

    with session() as s:
        rows = [(e.time, category_label(e.category), e.title, e.text, ", ".join(tags_of(e)), e.medication, e.dose, e.days,
                 len(e.photos), e.user) for e in s.scalars(select(JournalEntry).order_by(JournalEntry.time.desc()))]
    gone = deleted_names()
    t = Table([_("Zeit"), _("Kategorie"), _("Titel"), _("Text"), _("Schlagworte"), _("Mittel"), _("Dosis"), _("Dauer (Tage)"),
               _("Fotos"), _("Benutzer")])
    for when, cat, title, text, tags, med, dose, days, n, user in rows:
        t.add(t.time(when), cat, title, text, tags, med, dose, t.num(days), t.num(n), user_label(user, gone))
    return t.response(_("tagebuch"))


@router.get("/stock", dependencies=[Depends(features.require("stock"))])
def stock():
    """Bestand: je Gruppe eine Zeile mit Preis, Wert und Steckbrief, darunter ihre Einzeltiere (ohne Fotos)."""
    from .api_stock import extra_of, kind_label, origin_label, sex_label, value_of

    t = Table([_("Typ"), _("Name"), _("Wissenschaftlicher Name"), _("Einzeltier"), _("Anzahl"), _("Einsatzdatum"),
               _("Geschlecht"), _("Herkunft"), _("Kaufpreis"), _("Preis pro Stück"), _("Wert"), _("Status"), _("Abgang"),
               _("Schlagwort"), _("Notizen"), _("Herkunft (Lebensraum)"), _("Fortpflanzung"), _("Temperatur von (°C)"),
               _("Temperatur bis (°C)"), _("pH von"), _("pH bis"), _("Wasserwerte"), _("Verhalten"), _("Haltung"),
               _("Endgröße"), _("Aquariengröße"), _("Ernährung"), _("Eigene Felder")])

    def day(d: datetime | None) -> str:
        return t.day(_utc(d).astimezone(t.tz).date()) if d else ""

    def money(v: float | None) -> str:
        return t.num(v, 2) if v is not None else ""

    def temp(c: float | None) -> str:
        return t.num(round(units.t(c), 1)) if c is not None else ""

    with session() as s:
        groups = list(s.scalars(select(StockGroup).order_by(StockGroup.archived.is_not(None), StockGroup.kind, StockGroup.name)))
        for g in groups:
            extra = " | ".join(f"{f['label']}: {f['text']}" for f in extra_of(g))
            t.add(kind_label(g.kind), g.name, g.scientific, "", t.num(g.count), day(g.introduced), "", "", "", money(g.price),
                  money(value_of(g)[0]), _("Archiv") if g.archived else _("aktiv"), day(g.archived), g.tag, g.notes,
                  g.habitat, g.breeding, temp(g.temp_min), temp(g.temp_max), t.num(g.ph_min), t.num(g.ph_max), g.water,
                  g.behavior, g.keeping, g.size, g.tank, g.diet, extra)
            for a in g.animals:
                status = "" if a.gone is None else _("abgegeben") if a.gone_kind == "remove" else _("verstorben")
                t.add(kind_label(g.kind), g.name, g.scientific, a.name, "", day(a.introduced), sex_label(a.sex),
                      origin_label(a.origin), money(a.price), "", "", status or _("aktiv"), day(a.gone), "", a.notes)
    return t.response(_("bestand"))


@router.get("/stock-events", dependencies=[Depends(features.require("stock"))])
def stock_events():
    """Veränderungen im Bestand (Zugang, Nachwuchs, Abgang, Verlust, Zählung) mit Anzahl danach."""
    from .api_stock import event_label

    with session() as s:
        rows = [(e.time, g.name, event_label(e.kind), e.amount, e.count_after,
                 next((a.name for a in g.animals if a.id == e.animal_id), "") if e.animal_id else "", e.note, e.user)
                for g in s.scalars(select(StockGroup)) for e in g.events]
    gone = deleted_names()
    t = Table([_("Zeit"), _("Name"), _("Veränderung"), _("Menge"), _("Anzahl danach"), _("Einzeltier"), _("Notiz"),
               _("Benutzer")])
    for when, name, kind, amount, after, animal, note, user in sorted(rows, key=lambda x: x[0], reverse=True):
        t.add(t.time(when), name, kind, t.num(amount), t.num(after), animal, note, user_label(user, gone))
    return t.response(_("bestand-veraenderungen"))


# ------------------------------------------------------------ Strom & Kosten
@router.get("/costs")
async def costs_daily(start: date | None = None, end: date | None = None):
    """Verbrauch und Kosten je Tag: Strom je Gerät, Wasser aus den Wasserwechseln."""
    today = costs.today()
    end = min(end or today, today)
    start = start or end - timedelta(days=364)
    if end < start:
        raise HTTPException(400, _("Das Ende darf nicht vor dem Start liegen."))
    if start < today - timedelta(days=costs.HISTORY_DAYS - 1):
        raise HTTPException(400, _("Es sind höchstens {n} Tage rückwirkend möglich.", n=costs.HISTORY_DAYS - 1))
    try:
        ed = await asyncio.to_thread(costs.electricity_data) if power.consumers() else {"kwh": {}, "cost": {}, "names": {}}
        water, _unknown = await asyncio.to_thread(costs.water_daily)
    except Exception:  # noqa: BLE001
        log.exception("Kosten-Export fehlgeschlagen")
        raise HTTPException(502, _("Die Verbrauchsdaten konnten nicht aus der InfluxDB gelesen werden."))
    names: dict[str, str] = ed["names"]
    has_water_price = costs.water_price_per_m3() is not None
    header = [_("Datum")]
    header += [_("{name} (kWh)", name=n) for n in names.values()]
    header += [_("Strom gesamt (kWh)"), _("Strom (€)"), _("Wasser (Liter)"), _("Wasser (€)"), _("Gesamt (€)")]
    t = Table(header)
    d = end
    while d >= start:
        iso = d.isoformat()
        kwh, cost = ed["kwh"].get(iso, {}), ed["cost"].get(iso, {})
        liters, _n, wcost = water.get(iso, (0.0, 0, 0.0))
        ecost = sum(cost.values())
        wcost_v = wcost if has_water_price else None
        t.add(t.day(d), *(t.num(kwh.get(k, 0.0), 3) for k in names), t.num(sum(kwh.values()), 3), t.num(ecost, 2),
              t.num(liters, 1), t.num(wcost_v, 2), t.num(ecost + (wcost_v or 0.0), 2))
        d -= timedelta(days=1)
    return t.response(_("kosten"))


# ------------------------------------------------------------ Vorrat
@router.get("/supplies", dependencies=[Depends(features.require("supplies"))])
def supplies():
    """Alle Buchungen (Nachfüllen, Verbrauch, automatische Gaben, Wasserwechsel)."""
    with session() as s:
        rows = list(s.execute(select(SupplyLog, SupplyItem.name, SupplyItem.category, SupplyItem.unit)
                              .join(SupplyItem, SupplyItem.id == SupplyLog.item_id).order_by(SupplyLog.time.desc())))
    gone = deleted_names()
    t = Table([_("Zeit"), _("Artikel"), _("Kategorie"), _("Buchung"), _("Menge"), _("Einheit"), _("Notiz"), _("Benutzer")])
    for e, name, cat, unit in rows:
        kind = SUPPLY_KINDS.get(e.kind)
        catn = CATEGORIES.get(cat)
        t.add(t.time(e.time), name, _(catn) if catn else cat, _(kind) if kind else e.kind, t.num(e.amount), unit, e.note,
              user_label(e.user, gone))
    return t.response(_("vorrat-buchungen"))


@router.get("/supplies/stock", dependencies=[Depends(features.require("supplies"))])
def supplies_stock():
    """Aktueller Bestand mit Reichweite und Mindesthaltbarkeit."""
    from .api_supplies import evaluate

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with session() as s:
        items = list(s.scalars(select(SupplyItem).order_by(SupplyItem.category, SupplyItem.name)))
        rows = [(it, evaluate(it, now)) for it in items]
    t = Table([_("Artikel"), _("Kategorie"), _("Bestand"), _("Einheit"), _("Mindestbestand"), _("Verbrauch je Tag"),
               _("Reichweite (Tage)"), _("Haltbar bis"), _("Aktiv"), _("Notiz")])
    for it, ev in rows:
        catn = CATEGORIES.get(it.category)
        t.add(it.name, _(catn) if catn else it.category, t.num(it.quantity), it.unit, t.num(it.min_quantity), t.num(ev["rate"], 3) if ev["rate"] else "",
              t.num(ev["days_left"], 1) if ev["days_left"] is not None else "", t.day(it.expires.date()) if it.expires else "",
              _("ja") if it.enabled else _("nein"), it.note)
    return t.response(_("vorrat-bestand"))
