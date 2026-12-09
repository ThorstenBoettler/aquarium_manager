"""Urlaubsmodus (2.8.0): Zeitraum anlegen, Futterabgleich, Tagesbericht nur an den Anleger, schnellere Alarme,
ruhende Erinnerungen und Zusammenfassung nach dem Urlaub."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def ms(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


@pytest.fixture
def client(make_config):
    """Admin, ein Benutzer „pfleger“ (legt den Urlaub an) und ein Betrachter. Vorrat leer."""
    make_config({"auth": {"mode": "users"}}, AQUARIUM_SECRET_KEY="test-schluessel")
    from app.db import SupplyItem, session
    from app.main import app

    from .test_users import PASSWORT, login, login_ready, make_user

    with TestClient(app) as c:
        admin = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=admin).status_code == 200
        make_user(c, admin, "pfleger", "user")
        make_user(c, admin, "gast", "viewer")
        c.h = {"admin": admin, "user": login_ready(c, "pfleger"), "viewer": login_ready(c, "gast")}
        with session() as s:
            s.execute(delete(SupplyItem))
        yield c


def create(c, start: datetime, end: datetime, note: str = "", role: str = "user"):
    return c.post("/api/vacations", json={"start": ms(start), "end": ms(end), "note": note}, headers=c.h[role])


def test_anlegen_pruefen_beenden_loeschen(client):
    c = client
    t = now()
    assert create(c, t, t + timedelta(days=7), role="viewer").status_code == 403
    assert create(c, t + timedelta(days=2), t + timedelta(days=1)).status_code == 400   # Ende vor Beginn
    assert create(c, t, t + timedelta(days=120)).status_code == 400                     # zu lang
    r = create(c, t - timedelta(hours=1), t + timedelta(days=7), "Nachbar schaut Mi vorbei")
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["state"] == "active" and v["user"] == "pfleger" and v["note"] == "Nachbar schaut Mi vorbei"
    assert v["start"] >= ms(t) - 1000  # Beginn in der Vergangenheit = ab jetzt
    assert create(c, t + timedelta(days=5), t + timedelta(days=9)).status_code == 400   # Überschneidung
    nxt = create(c, t + timedelta(days=20), t + timedelta(days=25)).json()
    assert nxt["state"] == "upcoming"

    o = c.get("/api/vacations", headers=c.h["viewer"]).json()   # Ansehen darf jeder
    assert o["active"]["id"] == v["id"] and [u["id"] for u in o["upcoming"]] == [nxt["id"]]
    assert o["report_time"] == "19:00" and o["food"]["ok"] is True

    assert c.delete(f"/api/vacations/{v['id']}", headers=c.h["user"]).status_code == 400  # läuft noch
    r = c.put(f"/api/vacations/{v['id']}", json={"start": 0, "end": ms(t + timedelta(days=3)), "note": "kürzer"}, headers=c.h["user"])
    assert r.status_code == 200 and r.json()["note"] == "kürzer"
    assert c.post(f"/api/vacations/{v['id']}/end", headers=c.h["user"]).json()["state"] == "past"
    assert c.get("/api/vacations", headers=c.h["user"]).json()["recent"]["id"] == v["id"]
    assert c.delete(f"/api/vacations/{nxt['id']}", headers=c.h["user"]).status_code == 200


def test_futterabgleich(client):
    from app import api_vacation
    from app.db import SupplyItem, SupplyLog, session

    t = now()
    with session() as s:
        knapp = SupplyItem(name="Granulat", category="food", unit="g", quantity=10.0, created=t - timedelta(days=20))
        knapp.logs = [SupplyLog(time=t - timedelta(days=d), kind="use", amount=-2.0) for d in range(1, 20)]  # ~2 g/Tag
        genug = SupplyItem(name="Flocken", category="food", unit="g", quantity=500.0, created=t - timedelta(days=20))
        genug.logs = [SupplyLog(time=t - timedelta(days=d), kind="use", amount=-2.0) for d in range(1, 20)]
        alt = SupplyItem(name="Frost", category="food", unit="Würfel", quantity=50.0, created=t, expires=t + timedelta(days=3))
        neu = SupplyItem(name="Automat", category="other", unit="g", quantity=5.0, created=t, mode="feeding", amount=1.0)
        duenger = SupplyItem(name="Dünger", category="fertilizer", unit="ml", quantity=1.0, created=t, mode="dose", amount=5.0)
        s.add_all([knapp, genug, alt, neu, duenger])

    r = api_vacation.food_check(t + timedelta(days=7), feedings_per_day=2.0, now=t)
    by = {o["name"]: o for o in r["items"]}
    assert "Dünger" not in by                                     # kein Futter
    assert by["Granulat"]["enough"] is False and by["Granulat"]["need"] == pytest.approx(14, rel=0.1)
    assert by["Flocken"]["enough"] is True
    assert by["Frost"]["enough"] is None and by["Frost"]["expires_before_end"] is True  # Verbrauch unbekannt, läuft ab
    assert by["Automat"]["rate_per_day"] == 2.0 and by["Automat"]["enough"] is False   # 1 g × 2 Fütterungen/Tag
    assert r["ok"] is False and r["problems"] == 3
    assert [o["name"] for o in r["items"]][:3] == ["Automat", "Frost", "Granulat"]     # Probleme zuerst

    res = client.post("/api/vacations/check", json={"end": ms(t + timedelta(days=7))}, headers=client.h["user"]).json()
    assert res["ok"] is False and res["feedings_per_day"] is not None  # Demo-Protokoll: täglich eine Fütterung


@pytest.fixture
def pushes(client, monkeypatch):
    """Push-Abos für Admin und Benutzer; gesendete Nachrichten landen in der Liste (user_id None = an alle)."""
    from app import push
    from app.db import PushSubscription, User, session
    from sqlalchemy import select

    with session() as s:
        ids = {u.username: u.id for u in s.scalars(select(User))}
        for name in ("admin", "pfleger"):
            s.add(PushSubscription(endpoint=f"https://push.example/{name}", p256dh="k", auth="a", user_id=ids[name]))
    sent: list[dict] = []

    async def send_all(title, body, tag="aquarium", url="/", endpoint=None, user_id=None):  # noqa: ANN001, ANN202
        title, body = (x() if callable(x) else x for x in (title, body))  # Texte je Empfängersprache
        sent.append({"title": title, "body": body, "tag": tag, "url": url, "user_id": user_id})
        return 1

    monkeypatch.setattr(push, "send_all", send_all)
    return sent, ids


def local(day: datetime, hhmm: str) -> datetime:
    """Lokale Uhrzeit (Europe/Berlin) am Tag von `day` als UTC ohne Zeitzone."""
    tz = ZoneInfo("Europe/Berlin")
    h, m = map(int, hhmm.split(":"))
    d = day.replace(tzinfo=timezone.utc).astimezone(tz).replace(hour=h, minute=m, second=0, microsecond=0)
    return d.astimezone(timezone.utc).replace(tzinfo=None)


def test_tagesbericht_nur_an_anleger_und_zusammenfassung(client, pushes):
    from app import api_vacation
    from app.db import Vacation, session

    sent, ids = pushes
    t = now()
    v = create(client, t, t + timedelta(days=3), "Nachbar").json()
    with session() as s:  # Urlaub begann gestern früh
        row = s.get(Vacation, v["id"])
        row.start = local(t - timedelta(days=1), "07:00")
        start_day = row.start

    run = lambda when: asyncio.run(api_vacation.tick(when))  # noqa: E731
    run(local(start_day, "18:59"))
    assert sent == []
    run(local(start_day, "19:00"))
    assert len(sent) == 1 and sent[0]["user_id"] == ids["pfleger"]   # nur an den Anleger
    msg = sent[0]
    assert msg["title"].startswith("Urlaubsbericht") and "Temperatur" in msg["body"] and "Alarme heute: 0" in msg["body"]
    assert "Fütterung" in msg["body"]
    run(local(start_day, "20:00"))
    assert len(sent) == 1                                            # einmal pro Tag

    api_vacation.record_alarm("Temperatur im Alarmbereich", "28 °C", now=local(start_day, "21:00"))
    run(local(start_day + timedelta(days=1), "19:05"))
    assert len(sent) == 2
    with session() as s:
        assert len(api_vacation._json(s.get(Vacation, v["id"]).reports)) == 2

    # Ende: Zusammenfassung an den Anleger, gesammelte Erinnerungen an alle
    client.post(f"/api/vacations/{v['id']}/end", headers=client.h["user"])
    sent.clear()
    run(now() + timedelta(seconds=1))
    titles = [m["title"] for m in sent]
    assert titles[0] == "Willkommen zurück – Urlaubsübersicht" and sent[0]["user_id"] == ids["pfleger"]
    assert "1 Alarme" in sent[0]["body"] and sent[0]["url"] == f"/urlaub/{v['id']}"
    assert "Nach dem Urlaub fällig" in titles and next(m for m in sent if m["title"] == "Nach dem Urlaub fällig")["user_id"] is None
    sent.clear()
    run(now() + timedelta(seconds=2))
    assert sent == []                                                # nur einmal

    sm = client.get(f"/api/vacations/{v['id']}/summary", headers=client.h["viewer"]).json()
    assert sm["alarm_list"][0]["title"] == "Temperatur im Alarmbereich" and sm["temperature"]["points"]
    assert sm["temperature"]["stats"]["min"] <= sm["temperature"]["stats"]["max"]
    assert sm["feedings"] is not None and len(sm["reports"]) == 2


def test_bericht_ohne_abo_des_anlegers_geht_an_admins(client, pushes):
    from app import api_vacation
    from app.db import PushSubscription, Vacation, session
    from sqlalchemy import delete as sql_delete

    sent, ids = pushes
    with session() as s:
        s.execute(sql_delete(PushSubscription).where(PushSubscription.user_id == ids["pfleger"]))
    t = now()
    v = create(client, t, t + timedelta(days=3)).json()
    with session() as s:
        s.get(Vacation, v["id"]).start = local(t - timedelta(days=1), "07:00")
    asyncio.run(api_vacation.tick(local(t - timedelta(days=1), "19:30")))
    assert [m["user_id"] for m in sent] == [ids["admin"]]


def test_abendlicher_start_erster_bericht_am_folgetag(client, pushes):
    from app import api_vacation
    from app.db import Vacation, session

    sent, _ = pushes
    t = now()
    v = create(client, t, t + timedelta(days=3)).json()
    with session() as s:
        s.get(Vacation, v["id"]).start = local(t - timedelta(days=1), "20:00")
    asyncio.run(api_vacation.tick(local(t - timedelta(days=1), "20:30")))
    assert sent == []


def test_notifier_im_urlaub(client, monkeypatch):
    """Im Urlaub: Wartungserinnerungen ruhen, Verbindungsalarm und Wiederholung kommen früher, Alarme werden mitgeschrieben."""
    from types import SimpleNamespace

    from app import api_maintenance, api_vacation, api_water, notifier, push, temperature
    from app.db import Vacation, session

    from .test_notifier import FakeProvider

    clock = [now().replace(tzinfo=timezone.utc).timestamp()]
    prov = FakeProvider(clock)
    ctl = SimpleNamespace(io_ok=True, updated=clock[0], wc_active=False, wc_changed=None)
    sent: list[str] = []

    async def send_all(title, body, tag="aquarium", url="/", **_):  # noqa: ANN001, ANN202
        title, body = (x() if callable(x) else x for x in (title, body))  # Texte je Empfängersprache
        sent.append(tag)
        return 1

    async def nothing() -> None:
        return None

    async def vac_tick(when=None) -> None:  # noqa: ANN001
        return None

    monkeypatch.setattr(temperature, "get_provider", lambda: prov)
    monkeypatch.setattr(notifier, "get_controls", lambda: ctl)
    monkeypatch.setattr(notifier.time, "time", lambda: clock[0])
    monkeypatch.setattr(push, "subscription_count", lambda *a, **k: 1)
    monkeypatch.setattr(push, "send_all", send_all)
    monkeypatch.setattr(api_vacation, "tick", vac_tick)

    async def reminders():  # noqa: ANN202
        return {"alerts": [], "items": []}

    monkeypatch.setattr(api_water, "reminders", reminders)
    monkeypatch.setattr(api_maintenance, "mark_notified", lambda: [("due", "UV-Röhre", 0)])
    n = notifier.Notifier()
    n.supplies_low = nothing  # type: ignore[method-assign]
    n.digest = nothing  # type: ignore[method-assign]

    def run(advance_s: float = 60) -> list[str]:
        clock[0] += advance_s
        before = len(sent)
        asyncio.run(n.tick())
        return sent[before:]

    assert run() == ["mt:UV-Röhre"]                 # ohne Urlaub: Wartung wird gemeldet
    t = now()
    create(client, t, t + timedelta(days=5))
    assert run() == []                               # im Urlaub stumm
    ctl.io_ok = False
    assert run() == []
    assert run(5 * 60 + 1) == ["down:iobroker"]      # nach 5 statt 10 Minuten
    assert run(60 * 60) == []
    assert run(60 * 60) == ["down:iobroker"]         # Wiederholung nach 2 statt 6 Stunden
    with session() as s:
        v = s.query(Vacation).one()
        assert [a["title"] for a in api_vacation._json(v.alarms)] == ["ioBroker nicht erreichbar"] * 2
