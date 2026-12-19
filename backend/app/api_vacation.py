"""Urlaubsmodus: Zeitraum mit täglichem Statusbericht per Push, schnelleren Alarmen, ruhenden Erinnerungen und einer
Zusammenfassung danach. Vorher prüft die App, ob das Futter im Vorrat bis zum Ende reicht.

Bericht und Zusammenfassung gehen an die Geräte der Person, die den Urlaub eingetragen hat (hat sie kein Push-Abo,
an die Admins), nicht an alle. Alarme gehen weiterhin an alle Abos wie sonst auch."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import auth, features, i18n, push, units, whatsapp
from .config import get_config
from .db import SupplyItem, SupplyLog, User, Vacation, session
from .i18n import _

log = logging.getLogger("aquarium.vacation")
router = APIRouter(prefix="/api/vacations", dependencies=[Depends(auth.guard()), Depends(features.require("vacation"))])

MAX_DAYS = 90            # längster Urlaub
FEED_WINDOW_DAYS = 14    # Fütterungen pro Tag aus den letzten 14 Tagen
MAX_ALARMS = 300         # so viele Alarme werden je Urlaub mitgeschrieben
RECENT_DAYS = 14         # so lange zeigt die Steuerung die Zusammenfassung des letzten Urlaubs an
DAY_S = 86400


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _ms(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def _dt(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).replace(tzinfo=None)


def _tz() -> ZoneInfo:
    return ZoneInfo(get_config().app.timezone)


def _local(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc).astimezone(_tz())


def _json(text: str | None) -> list:
    try:
        v = json.loads(text or "[]")
        return v if isinstance(v, list) else []
    except ValueError:
        return []


# ------------------------------------------------------------------ Abfragen
def active(now: datetime | None = None) -> Vacation | None:
    now = now or _now()
    with session() as s:
        return s.scalars(select(Vacation).where(Vacation.start <= now, Vacation.end > now).order_by(Vacation.start)).first()


def is_active(now: datetime | None = None) -> bool:
    return active(now) is not None


def state_of(v: Vacation, now: datetime) -> str:
    return "upcoming" if v.start > now else "active" if v.end > now else "past"


def vacation_out(v: Vacation, now: datetime | None = None) -> dict:
    now = now or _now()
    return {
        "id": v.id, "start": _ms(v.start), "end": _ms(v.end), "note": v.note, "user": v.user or None,
        "state": state_of(v, now), "days": round((v.end - v.start).total_seconds() / DAY_S, 1),
        "alarms": len(_json(v.alarms)), "reports": _json(v.reports), "finished": v.finished,
    }


def record_alarm(title: str, body: str, now: datetime | None = None) -> None:
    """Notifier: ein Alarm wurde gesendet. Während eines Urlaubs für Bericht und Zusammenfassung mitschreiben."""
    now = now or _now()
    with session() as s:
        v = s.scalars(select(Vacation).where(Vacation.start <= now, Vacation.end > now)).first()
        if v is None:
            return
        alarms = _json(v.alarms)
        alarms.append({"t": _ms(now), "title": title, "body": body})
        v.alarms = json.dumps(alarms[-MAX_ALARMS:], ensure_ascii=False)


# ------------------------------------------------------------------ Futter
async def feedings_between(start: datetime, stop: datetime) -> int | None:
    """Gestartete Fütterungen im Zeitraum (UTC ohne Zeitzone); None ohne Fütterung oder wenn das Protokoll fehlt."""
    from .controls import FEEDING, get_controls

    if not get_config().feeding:
        return None
    try:
        evs = await get_controls().store.query(start.replace(tzinfo=timezone.utc), stop.replace(tzinfo=timezone.utc), FEEDING)
    except Exception:  # noqa: BLE001
        log.warning("Fütterungen nicht aus dem Schaltprotokoll lesbar", exc_info=True)
        return None
    return sum(1 for e in evs if e["on"])


def food_check(end: datetime, feedings_per_day: float | None, now: datetime | None = None) -> dict:
    """Reicht das Futter im Vorrat bis zum Ende des Urlaubs? Futter = Kategorie „Futter“ oder Verbrauch je Fütterung.
    Verbrauch pro Tag aus dem Vorrat (Durchschnitt der Buchungen); ohne Verlauf bei „je Fütterung“ aus der Zahl der
    Fütterungen der letzten Tage."""
    from .api_supplies import _round, daily_rate

    now = now or _now()
    if not features.on("supplies"):  # ohne Vorrat kein Futterabgleich
        return {"ok": True, "problems": 0, "items": [], "feedings_per_day": None, "disabled": True}
    days = max(0.0, (end - now).total_seconds() / DAY_S)
    out = []
    with session() as s:
        items = list(s.scalars(select(SupplyItem).where(SupplyItem.enabled)))
        for it in items:
            if it.category != "food" and it.mode != "feeding":
                continue
            rate = daily_rate(it, now)
            if rate is None and it.mode == "feeding" and it.amount and feedings_per_day:
                rate = it.amount * feedings_per_day
            need = rate * days if rate else None
            enough = None if need is None else it.quantity >= need
            expires = it.expires is not None and it.expires < end
            out.append({
                "id": it.id, "name": it.name, "unit": it.unit, "quantity": _round(it.quantity),
                "need": _round(need) if need is not None else None,
                "rate_per_day": _round(rate) if rate else None,
                "lasts_until": _ms(now + timedelta(days=it.quantity / rate)) if rate else None,
                "enough": enough, "expires_before_end": expires, "expires": _ms(it.expires) if it.expires else None,
            })
    out.sort(key=lambda o: (o["enough"] is not False and not o["expires_before_end"], o["name"].lower()))
    problems = [o for o in out if o["enough"] is False or o["expires_before_end"]]
    return {"ok": not problems, "problems": len(problems), "items": out,
            "feedings_per_day": round(feedings_per_day, 1) if feedings_per_day is not None else None}


async def check(end: datetime, now: datetime | None = None) -> dict:
    now = now or _now()
    n = await feedings_between(now - timedelta(days=FEED_WINDOW_DAYS), now)
    return await asyncio.to_thread(food_check, end, n / FEED_WINDOW_DAYS if n is not None else None, now)


# ------------------------------------------------------------------ Tagesbericht
def device_issues() -> list[str]:
    """Was an Pumpe und Geräten auffällig ist (leer = alles normal)."""
    from .controls import get_controls
    from .failsafe import get_failsafe
    from .schedules import get_scheduler

    cfg = get_config()
    ctl = get_controls()
    if not ctl.io_ok:
        return [_("ioBroker nicht erreichbar")]
    out: list[str] = []
    if get_failsafe().snapshot()["tripped"]:
        out.append(_("Sicherheitsabschaltung des Heizstabs"))
    sched = get_scheduler()
    for key, d in cfg.devices.items():
        on = ctl.on.get(key)
        st = sched.status.get(key)
        if on is None:
            out.append(_("{name}: Zustand unbekannt", name=d.name))
        elif st and not st.get("override") and on != st["desired"]:
            out.append(_("{name} weicht vom Zeitplan ab", name=d.name))
        elif d.confirm_off and not on:
            out.append(_("{name} ist aus", name=d.name))
    if cfg.pump:
        ps = sched.pump_status
        if ctl.pump_speed is None:
            out.append(_("{name}: Drehzahl unbekannt", name=cfg.pump.name))
        elif ps and not ps.get("override") and not ctl.feed_active and not ctl.wc_active and abs(ctl.pump_speed - ps["desired"]) > 2:
            out.append(_("{name} weicht vom Pumpenplan ab", name=cfg.pump.name))
        elif sched.device_mode() and ctl.pump_device and not ctl.pump_device.timer and not sched.dev_override \
                and not sched.pump_hold():
            out.append(_("{name}: Zeitplan der Pumpe ist aus", name=cfg.pump.name))
    return out


async def build_report(v: Vacation, now: datetime | None = None) -> dict:
    """Bericht für den laufenden Tag (lokale Zeit): Temperatur, Fütterungen, Geräte, Alarme."""
    from .temperature import get_provider

    now = now or _now()
    local = _local(now)
    day_start = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).replace(tzinfo=None)
    stats = None
    try:
        stats = await asyncio.to_thread(get_provider().stats, day_start.replace(tzinfo=timezone.utc), now.replace(tzinfo=timezone.utc))
    except Exception:  # noqa: BLE001
        log.warning("Temperatur für den Urlaubsbericht nicht lesbar", exc_info=True)
    alarms = [a for a in _json(v.alarms) if a.get("t", 0) >= _ms(day_start)]
    heating_s = None
    try:
        from .heating import on_seconds

        heating_s = await on_seconds(day_start.replace(tzinfo=timezone.utc), now.replace(tzinfo=timezone.utc))
    except Exception:  # noqa: BLE001
        log.warning("Heizzeit für den Urlaubsbericht nicht lesbar", exc_info=True)
    return {
        "date": local.strftime("%Y-%m-%d"),
        "tmin": round(stats["min"], 1) if stats else None, "tmax": round(stats["max"], 1) if stats else None,
        "feedings": await feedings_between(day_start, now),
        "issues": device_issues(),
        "alarms": len(alarms),
        "heating_s": heating_s,
    }


def report_text(r: dict) -> str:
    lines = []
    if r.get("tmin") is not None:
        lines.append(_("Temperatur {lo:.1f}–{hi:.1f} °C", lo=units.t(r["tmin"]), hi=units.t(r["tmax"])))
    else:
        lines.append(_("Temperatur: keine Messwerte"))
    if r.get("feedings") is not None:
        lines.append(_("Fütterung heute nicht gelaufen") if r["feedings"] == 0 else _("Fütterung {n}× gelaufen", n=r["feedings"]))
    if r.get("heating_s") is not None:
        h, m = divmod(round(r["heating_s"] / 60), 60)
        lines.append(_("Heizstab heute {h} h {m} min an", h=h, m=m) if h else _("Heizstab heute {m} min an", m=m))
    lines.append(_("Pumpe und Geräte normal") if not r["issues"] else _("Auffällig: {list}", list=", ".join(r["issues"])))
    lines.append(_("Alarme heute: {n}", n=r["alarms"]))
    return "\n".join(lines)


# ------------------------------------------------------------------ Empfänger
def recipients(v: Vacation) -> list[int]:
    """Konten, an deren Geräte Bericht und Zusammenfassung gehen: wer den Urlaub eingetragen hat, sonst die Admins."""
    with session() as s:
        owner = s.get(User, v.user_id) if v.user_id else None
        owner_ok = owner is not None and owner.active and owner.deleted is None and owner.role in ("user", "admin")
        owner_id = owner.id if owner_ok else None
        admins = list(s.scalars(select(User.id).where(User.role == "admin", User.active, User.deleted.is_(None))))
    if owner_id is not None and push.subscription_count(user_id=owner_id):
        return [owner_id]
    return [a for a in admins if push.subscription_count(user_id=a)]


async def send(v: Vacation, title: push.Text, body: push.Text, tag: str, url: str) -> int:
    ok = 0
    for uid in await asyncio.to_thread(recipients, v):
        ok += await push.send_all(title, body, tag=tag, url=url, user_id=uid)
    if whatsapp.wants("vacation"):  # zusätzlich an den WhatsApp-Empfänger (Sprache des Servers)
        lang = i18n.default_lang()
        ok += whatsapp.enqueue(tag, push.render(title, lang), push.render(body, lang), icon="info")
    return ok


# ------------------------------------------------------------------ Zusammenfassung
def _supplies_used(start: datetime, end: datetime) -> list[dict]:
    from .api_supplies import _round

    used: dict[int, dict] = {}
    with session() as s:
        rows = s.execute(select(SupplyLog, SupplyItem.name, SupplyItem.unit).join(SupplyItem, SupplyItem.id == SupplyLog.item_id)
                         .where(SupplyLog.time >= start, SupplyLog.time < end, SupplyLog.kind.in_(("use", "auto", "wc"))))
        for e, name, unit in rows:
            o = used.setdefault(e.item_id, {"name": name, "unit": unit, "amount": 0.0})
            o["amount"] -= e.amount
    out = [{**o, "amount": _round(o["amount"])} for o in used.values() if o["amount"] > 0]
    out.sort(key=lambda o: o["name"].lower())
    return out


async def summary(vid: int, with_points: bool = True) -> dict:
    """Rückblick auf einen Urlaub (läuft er noch, bis jetzt): Temperaturverlauf, Fütterungen, Alarme, Verbrauch."""
    from . import costs
    from .temperature import get_provider, window_seconds

    now = _now()
    with session() as s:
        v = s.get(Vacation, vid)
        if v is None:
            raise HTTPException(404, _("Urlaub nicht gefunden"))
    if v.start > now:
        raise HTTPException(400, _("Der Urlaub hat noch nicht begonnen."))
    start, end = v.start, min(v.end, now)
    a, b = start.replace(tzinfo=timezone.utc), end.replace(tzinfo=timezone.utc)
    lim = get_config().temperature_limits
    temp: dict = {"stats": None, "points": [], "limits": {"min": lim.min, "max": lim.max, "target": lim.target}}
    try:
        prov = get_provider()
        temp["stats"] = await asyncio.to_thread(prov.stats, a, b)
        if with_points:
            temp["points"] = await asyncio.to_thread(prov.series, a, b, window_seconds(a, b))
    except Exception:  # noqa: BLE001
        log.warning("Temperaturverlauf für die Urlaubsübersicht nicht lesbar", exc_info=True)
    electricity = None
    try:
        if any(d.energy for d in get_config().devices.values()) or (get_config().pump and get_config().pump.energy) or get_config().app.demo:
            r = await costs.range_summary(_local(start).date(), _local(end).date())
            electricity = {"kwh": r["electricity"]["kwh"], "cost": r["electricity"]["cost"], "from": r["from"], "to": r["to"]}
    except Exception:  # noqa: BLE001
        log.warning("Stromverbrauch für die Urlaubsübersicht nicht lesbar", exc_info=True)
    return {
        **vacation_out(v, now),
        "until": _ms(end),
        "temperature": temp,
        "feedings": await feedings_between(start, end),
        "alarm_list": _json(v.alarms),
        "electricity": electricity,
        "supplies": await asyncio.to_thread(_supplies_used, start, end) if features.on("supplies") else [],
    }


def summary_text(sm: dict) -> str:
    parts = [_("{n} Tage", n=max(1, round((sm["until"] - sm["start"]) / 86_400_000)))]
    st = sm["temperature"]["stats"]
    if st:
        parts.append(_("Temperatur {lo:.1f}–{hi:.1f} °C", lo=units.t(st["min"]), hi=units.t(st["max"])))
    if sm["feedings"] is not None:
        parts.append(_("{n} Fütterungen", n=sm["feedings"]))
    parts.append(_("{n} Alarme", n=len(sm["alarm_list"])))
    if sm["electricity"]:
        parts.append(f"{sm['electricity']['kwh']:.1f} kWh")
    return ", ".join(parts)


# ------------------------------------------------------------------ Hintergrund (vom Notifier jede Minute)
async def tick(now: datetime | None = None) -> None:
    """Tagesbericht zur eingestellten Uhrzeit; nach dem Ende Zusammenfassung senden und Erinnerungen nachholen."""
    now = now or _now()
    ncfg = get_config().notifications
    v = active(now)
    if v is not None:
        local = _local(now)
        today = local.strftime("%Y-%m-%d")
        h, m = (int(x) for x in ncfg.vacation_report_time.split(":"))
        due = local.replace(hour=h, minute=m, second=0, microsecond=0).astimezone(timezone.utc).replace(tzinfo=None)
        # erst ab der Berichtszeit und nur, wenn der Urlaub da schon lief (Start am Abend: erster Bericht am nächsten Tag)
        if v.last_report != today and due <= now and v.start <= due:
            r = await build_report(v, now)
            with session() as s:
                row = s.get(Vacation, v.id)
                if row is not None:
                    row.last_report = today
                    row.reports = json.dumps([*_json(row.reports), r][-MAX_DAYS - 1:], ensure_ascii=False)
            day = local.strftime("%d.%m.")
            await send(v, lambda d=day: _("Urlaubsbericht {d}", d=d), lambda r=r: report_text(r),
                       tag=f"vacation:{v.id}:report", url="/steuerung")
    with session() as s:
        done = list(s.scalars(select(Vacation).where(Vacation.end <= now, Vacation.finished.is_(False))))
        for row in done:
            row.finished = True  # vor dem Senden markieren: lieber eine Meldung verpassen als sie jede Minute wiederholen
    for v in done:
        try:
            sm = await summary(v.id, with_points=False)
            await send(v, lambda: _("Willkommen zurück – Urlaubsübersicht"), lambda sm=sm: summary_text(sm), tag=f"vacation:{v.id}:summary",
                       url=f"/urlaub/{v.id}")
        except Exception:  # noqa: BLE001
            log.exception("Urlaubsübersicht konnte nicht gesendet werden")
    if done and not is_active(now):
        await catch_up_reminders()


async def catch_up_reminders() -> None:
    """Während des Urlaubs fällig gewordene Wasserwechsel-, Mess- und Wartungserinnerungen gesammelt melden."""
    from .api_maintenance import mark_notified
    from .api_water import reminders

    to_push, to_wa = get_config().notifications.reminders, whatsapp.wants("reminders")
    if not (to_push or to_wa):
        return
    try:
        items = [i for i in (await reminders())["items"] if i["state"] != "ok"]
    except Exception:  # noqa: BLE001
        log.warning("Erinnerungen nach dem Urlaub nicht lesbar", exc_info=True)
        return
    if features.on("maintenance"):
        await asyncio.to_thread(mark_notified)  # Wartung: nicht zusätzlich einzeln melden
    if not items:
        return
    def text() -> str:
        return ", ".join(f"{i['name']} ({_('überfällig') if i['state'] == 'overdue' else _('bald fällig')})" for i in items)

    url = "/wartung" if all(i["kind"] == "maintenance" for i in items) else "/wasser"
    if to_push:
        await push.send_all(lambda: _("Nach dem Urlaub fällig"), text, tag="reminders", url=url)
    if to_wa:
        with i18n.use(i18n.default_lang()):
            whatsapp.enqueue("reminders", _("Nach dem Urlaub fällig"), text(), icon="info")


# ------------------------------------------------------------------ API
class VacationIn(BaseModel):
    start: int  # ms
    end: int    # ms
    note: str = Field("", max_length=200)


class CheckIn(BaseModel):
    end: int


def _validate(s, start: datetime, end: datetime, now: datetime, own_id: int | None = None) -> None:
    if end <= start:
        raise HTTPException(400, _("Das Ende muss nach dem Beginn liegen."))
    if end <= now:
        raise HTTPException(400, _("Das Ende muss in der Zukunft liegen."))
    if (end - start).total_seconds() > MAX_DAYS * DAY_S:
        raise HTTPException(400, _("Ein Urlaub darf höchstens {n} Tage dauern.", n=MAX_DAYS))
    q = select(Vacation).where(Vacation.start < end, Vacation.end > start)
    if own_id is not None:
        q = q.where(Vacation.id != own_id)
    if s.scalars(q).first() is not None:
        raise HTTPException(400, _("Der Zeitraum überschneidet sich mit einem anderen Urlaub."))


def _get(s, vid: int) -> Vacation:
    v = s.get(Vacation, vid)
    if v is None:
        raise HTTPException(404, _("Urlaub nicht gefunden"))
    return v


@router.get("")
async def overview():
    now = _now()
    with session() as s:
        rows = list(s.scalars(select(Vacation).order_by(Vacation.start)))
    cur = next((v for v in rows if state_of(v, now) == "active"), None)
    past = [v for v in rows if state_of(v, now) == "past"]
    recent = past[-1] if past and (now - past[-1].end).total_seconds() <= RECENT_DAYS * DAY_S else None
    return {
        "active": vacation_out(cur, now) if cur else None,
        "upcoming": [vacation_out(v, now) for v in rows if state_of(v, now) == "upcoming"],
        "recent": vacation_out(recent, now) if recent else None,
        "past": [vacation_out(v, now) for v in reversed(past)][:10],
        "food": await check(cur.end, now) if cur else None,
        "report_time": get_config().notifications.vacation_report_time,
    }


@router.post("/check")
async def check_food(body: CheckIn):
    """Vorab: reicht das Futter bis zum gewählten Ende?"""
    return await check(_dt(body.end))


@router.post("")
async def create(body: VacationIn, request: Request):
    now = _now()
    p = auth.user_of(request)
    start, end = max(_dt(body.start), now), _dt(body.end)
    with session() as s:
        _validate(s, start, end, now)
        v = Vacation(start=start, end=end, note=body.note.strip(), user=p.username or "", user_id=p.user_id, created=now)
        s.add(v)
        s.flush()
        out = vacation_out(v, now)
    return {**out, "food": await check(end, now)}


@router.put("/{vid}")
async def update(vid: int, body: VacationIn):
    now = _now()
    with session() as s:
        v = _get(s, vid)
        if state_of(v, now) == "past":
            raise HTTPException(400, _("Ein vergangener Urlaub kann nicht mehr geändert werden."))
        start = v.start if state_of(v, now) == "active" else max(_dt(body.start), now)
        end = _dt(body.end)
        _validate(s, start, end, now, own_id=v.id)
        v.start, v.end, v.note = start, end, body.note.strip()
        out = vacation_out(v, now)
    return {**out, "food": await check(end, now)}


@router.post("/{vid}/end")
def end_now(vid: int):
    """Urlaub vorzeitig beenden; die Zusammenfassung kommt mit dem nächsten Durchlauf (spätestens nach einer Minute)."""
    now = _now()
    with session() as s:
        v = _get(s, vid)
        if state_of(v, now) != "active":
            raise HTTPException(400, _("Dieser Urlaub läuft gerade nicht."))
        v.end = now
        return vacation_out(v, now)


@router.delete("/{vid}")
def delete(vid: int):
    """Geplanten oder vergangenen Urlaub entfernen. Ein laufender wird erst beendet."""
    now = _now()
    with session() as s:
        v = _get(s, vid)
        if state_of(v, now) == "active":
            raise HTTPException(400, _("Ein laufender Urlaub muss erst beendet werden."))
        s.delete(v)
    return {"ok": True}


@router.get("/{vid}/summary")
async def get_summary(vid: int):
    return await summary(vid)
