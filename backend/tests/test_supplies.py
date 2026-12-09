"""Vorrat: Buchungen, automatischer Verbrauch (feste Gabe, pro Fütterung), Reichweite, Hinweise und Push."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select


@pytest.fixture
def client(make_config):
    """Angemeldet als Benutzer mit Rolle „user“ (darf den Vorrat pflegen)."""
    make_config({"auth": {"mode": "users"}}, AQUARIUM_SECRET_KEY="test-schluessel")
    from app.db import SupplyItem, session
    from app.main import app

    from .test_users import PASSWORT, login, login_ready, make_user

    with TestClient(app) as c:
        admin = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=admin).status_code == 200
        make_user(c, admin, "pfleger", "user")
        c.headers.update(login_ready(c, "pfleger"))
        with session() as s:  # Demo-Artikel entfernen, jeder Test beginnt leer
            s.execute(delete(SupplyItem))
        yield c


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def ms(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def make(c, **kw):
    body = {"name": "Granulat", "category": "food", "unit": "g", "quantity": 100, **kw}
    r = c.post("/api/supplies", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def age(item_id: int, days: float) -> None:
    """Artikel (und seine Buchungen) um `days` Tage in die Vergangenheit verschieben."""
    from app.db import SupplyItem, session

    with session() as s:
        it = s.get(SupplyItem, item_id)
        it.created -= timedelta(days=days)
        for e in it.logs:
            e.time -= timedelta(days=days)


def test_buchungen_und_rueckgaengig(client):
    it = make(client, pack_size=250)
    assert it["quantity"] == 100 and it["state"] == "ok"
    assert [e["kind"] for e in it["log"]] == ["set"]

    it = client.post(f"/api/supplies/{it['id']}/use", json={"amount": 30}).json()
    assert it["quantity"] == 70
    it = client.post(f"/api/supplies/{it['id']}/refill", json={"amount": 250, "note": "Zoohandlung"}).json()
    assert it["quantity"] == 320 and it["last_refill"] is not None
    it = client.post(f"/api/supplies/{it['id']}/set", json={"quantity": 300}).json()
    assert it["quantity"] == 300
    assert [e["kind"] for e in it["log"]] == ["set", "refill", "use", "set"]
    assert it["log"][0]["amount"] == -20

    refill_id = it["log"][1]["id"]
    it = client.delete(f"/api/supplies/{it['id']}/log/{refill_id}").json()
    assert it["quantity"] == 50  # Nachfüllen (250) zurückgenommen

    # Verbrauch über den Bestand hinaus bucht nur bis 0
    it = client.post(f"/api/supplies/{it['id']}/use", json={"amount": 80}).json()
    assert it["quantity"] == 0 and it["state"] == "empty"
    assert client.post(f"/api/supplies/{it['id']}/use", json={"amount": 0}).status_code == 422
    assert client.delete(f"/api/supplies/{it['id']}").status_code == 200
    assert client.get("/api/supplies").json()["items"] == []


def test_automatik_braucht_menge(client):
    r = client.post("/api/supplies", json={"name": "Dünger", "unit": "ml", "mode": "dose"})
    assert r.status_code == 422


def test_feste_gabe_wird_abgebucht_und_nachgeholt(client):
    from app import api_supplies

    start = now() - timedelta(days=2, hours=12)
    it = make(client, name="Spurenelemente", category="fertilizer", unit="ml", quantity=500, mode="dose", amount=5,
              interval_days=1, next_dose=ms(start))
    assert api_supplies.book_doses() == 3  # vor 2,5 / 1,5 / 0,5 Tagen
    assert api_supplies.book_doses() == 0
    it = client.get("/api/supplies").json()["items"][0]
    assert it["quantity"] == 485
    assert it["next_dose"] > ms(now())
    assert it["rate_per_day"] == 5 and it["days_left"] == 97
    assert all(e["kind"] != "auto" for e in it["log"])  # automatische Buchungen stehen nicht im Verlauf

    # alle 7 Tage: Reichweite aus der Einstellung
    body = {k: it[k] for k in ("name", "category", "unit", "mode", "amount")} | {"interval_days": 7}
    it = client.put(f"/api/supplies/{it['id']}", json=body).json()
    assert it["rate_per_day"] == pytest.approx(5 / 7, abs=1e-3)
    assert it["next_dose"] > ms(now() + timedelta(days=6))  # Intervall geändert: nächste Gabe neu geplant


def test_sehr_lange_pause_bucht_hoechstens_400_gaben(client):
    from app import api_supplies

    make(client, quantity=10_000, mode="dose", amount=1, interval_days=1, next_dose=ms(now() - timedelta(days=1000)))
    assert api_supplies.book_doses() == api_supplies.MAX_CATCH_UP
    it = client.get("/api/supplies").json()["items"][0]
    assert it["next_dose"] > ms(now())


def test_verbrauch_pro_fuetterung(client):
    from app import api_supplies

    it = make(client, mode="feeding", amount=1.5)
    other = make(client, name="Frostfutter", mode="manual")
    api_supplies.note_change("feeding", True)
    api_supplies.note_change("feeding", False)
    api_supplies.note_change("light", True)
    items = {i["id"]: i for i in client.get("/api/supplies").json()["items"]}
    assert items[it["id"]]["quantity"] == 98.5
    assert items[other["id"]]["quantity"] == 100


def test_fuetterung_aus_der_app_bucht_ab(client):
    """Ganzer Weg: Fütterung starten -> Statuswechsel beim Polling -> Hook bucht Futter ab."""
    from app.controls import get_controls

    it = make(client, mode="feeding", amount=2)
    ctl = get_controls()
    asyncio.run(ctl.refresh())  # Ausgangszustand einlesen
    assert client.post("/api/feeding", json={"start": True}).status_code == 200
    item = client.get("/api/supplies").json()["items"][0]
    assert item["id"] == it["id"] and item["quantity"] == 98


def test_reichweite_mindestbestand_und_haltbarkeit(client):
    it = make(client, quantity=60, min_quantity=50)
    assert it["state"] == "ok" and it["days_left"] is None
    it = client.post(f"/api/supplies/{it['id']}/use", json={"amount": 10}).json()
    assert it["state"] == "low"  # 50 <= Mindestbestand

    # Reichweite aus dem Durchschnitt der letzten 30 Tage: 40 g in 10 Tagen = 4 g/Tag
    b = make(client, name="Flocken", quantity=100, warn_days=7)
    client.post(f"/api/supplies/{b['id']}/use", json={"amount": 40})
    age(b["id"], 10)
    b = next(i for i in client.get("/api/supplies").json()["items"] if i["id"] == b["id"])
    assert b["rate_per_day"] == pytest.approx(4, rel=0.01)
    assert b["days_left"] == pytest.approx(15, rel=0.01) and b["state"] == "ok"
    client.post(f"/api/supplies/{b['id']}/use", json={"amount": 35})  # 25 g -> reicht ~6 Tage
    b = next(i for i in client.get("/api/supplies").json()["items"] if i["id"] == b["id"])
    assert b["state"] == "low"

    soon = make(client, name="Salz", quantity=10, expires=ms(now() + timedelta(days=5)))
    gone = make(client, name="Alt", quantity=10, expires=ms(now() - timedelta(days=1)))
    assert soon["expiry"] == "soon" and gone["expiry"] == "expired"

    # nicht mehr in Gebrauch: keine Hinweise
    body = {"name": "Alt", "unit": "g", "enabled": False, "expires": gone["expires"]}
    assert client.put(f"/api/supplies/{gone['id']}", json=body).json()["expiry"] is None

    sup = client.get("/api/water/reminders").json()["supplies"]
    assert [s["name"] for s in sup] == ["Flocken", "Granulat", "Salz"]


def test_push_einmal_und_bei_verschaerfung(make_config, monkeypatch):
    make_config()
    from app import api_supplies, notifier, push
    from app.db import SupplyItem, init_db, session

    init_db()
    with session() as s:
        s.execute(delete(SupplyItem))
        s.add(SupplyItem(name="Granulat", unit="g", quantity=40, min_quantity=50, created=now()))
    sent = []

    async def send_all(title, body, **kw):  # noqa: ANN001, ANN003
        title, body = (x() if callable(x) else x for x in (title, body))  # Texte je Empfängersprache
        sent.append((title, body, kw.get("url")))

    monkeypatch.setattr(push, "send_all", send_all)
    n = notifier.Notifier()
    asyncio.run(n.supplies_low())
    assert sent == [("Nachkaufen: Granulat", "Noch 40 g", "/vorrat")]
    asyncio.run(n.supplies_low())
    assert len(sent) == 1  # nicht wiederholen

    with session() as s:
        s.scalars(select(SupplyItem)).one().quantity = 0
    asyncio.run(n.supplies_low())
    assert sent[-1][:2] == ("Nachkaufen: Granulat", "Aufgebraucht")

    with session() as s:  # nachgefüllt: Hinweis zurückgesetzt, nächster Engpass wird wieder gemeldet
        s.scalars(select(SupplyItem)).one().quantity = 500
    asyncio.run(n.supplies_low())
    assert len(sent) == 2
    with session() as s:
        assert s.scalars(select(SupplyItem)).one().notified is None

    from app.config import get_config

    get_config().notifications.supplies = False
    with session() as s:
        s.scalars(select(SupplyItem)).one().quantity = 1
    asyncio.run(n.supplies_low())
    assert len(sent) == 2
    assert api_supplies.attention_items()[0]["state"] == "low"


def test_betrachter_darf_nur_ansehen(client):
    from .test_users import login_ready, make_user

    from .test_users import login

    it = make(client)
    admin = login(client, "admin")
    make_user(client, admin, "zuschauer", "viewer")
    viewer = login_ready(client, "zuschauer")
    assert client.get("/api/supplies", headers=viewer).status_code == 200
    assert client.post(f"/api/supplies/{it['id']}/refill", json={"amount": 5}, headers=viewer).status_code == 403
    assert client.get("/api/supplies").json()["items"][0]["log"][0]["user"] == "pfleger"


def test_demo_artikel(make_config):
    make_config()
    from app.main import app

    with TestClient(app) as c:
        body = c.get("/api/supplies").json()
    assert body["feeding_available"] is True
    names = {i["name"] for i in body["items"]}
    assert {"Granulatfutter", "Spurenelemente"} <= names
    assert any(i["state"] == "low" for i in body["items"])


def test_taegliche_uebersicht_mit_einkaufsliste(make_config, monkeypatch):
    make_config({"notifications": {"reminder_time": "00:00"}})
    from app import api_water, notifier, push
    from app.db import SupplyItem, init_db, session

    init_db()
    with session() as s:
        s.execute(delete(SupplyItem))
        s.add(SupplyItem(name="Granulat", unit="g", quantity=0, created=now()))
    sent = []

    async def send_all(title, body, **kw):  # noqa: ANN001, ANN003
        title, body = (x() if callable(x) else x for x in (title, body))  # Texte je Empfängersprache
        sent.append((title, body, kw.get("url")))

    items: list[dict] = []

    async def reminders():
        return {"items": items, "alerts": []}

    monkeypatch.setattr(push, "send_all", send_all)
    monkeypatch.setattr(api_water, "reminders", reminders)
    n = notifier.Notifier()
    asyncio.run(n.digest())
    assert sent == [("Einkaufsliste", "Nachkaufen: Granulat", "/vorrat")]

    items.append({"kind": "maintenance", "name": "UV-Röhre", "state": "overdue"})
    n.last_digest = None
    asyncio.run(n.digest())
    assert sent[-1] == ("Fällige Aufgaben", "UV-Röhre (überfällig)\nNachkaufen: Granulat", "/wartung")


def test_wasserwechsel_bucht_salz_und_aufbereiter_aus(client):
    aufb = make(client, name="Aufbereiter", category="salt", unit="ml", quantity=500, mode="waterchange", amount=0.1)
    salz = make(client, name="Malawi-Salz", category="salt", unit="kg", quantity=5, mode="waterchange", salt_link="salt")
    assert salz["salt_link"] == "salt" and salz["amount"] is None
    assert client.get("/api/supplies").json()["salts"] == []  # Salzrechner nicht eingerichtet

    # ohne Angabe: nur „je Liter“ (100 l * 0,1 ml)
    r = client.post("/api/water/changes", json={"liters": 100})
    assert r.status_code == 201, r.text
    assert r.json()["supplies"] == [{"name": "Aufbereiter", "amount": 10, "unit": "ml"}]

    # aus der Oberfläche: Mengen wie bestätigt (Salz in kg umgerechnet)
    r = client.post("/api/water/changes", json={"liters": 80, "supplies": [{"id": aufb["id"], "amount": 8}, {"id": salz["id"], "amount": 0.25}]})
    change = r.json()
    items = {i["id"]: i for i in client.get("/api/supplies").json()["items"]}
    assert items[aufb["id"]]["quantity"] == 482 and items[salz["id"]]["quantity"] == 4.75
    assert items[salz["id"]]["log"][0]["kind"] == "wc"
    hist = client.get("/api/water/changes").json()["changes"]
    assert {s["name"] for s in hist[0]["supplies"]} == {"Aufbereiter", "Malawi-Salz"}

    # Wasserwechsel löschen bucht zurück
    assert client.delete(f"/api/water/changes/{change['id']}").status_code == 204
    items = {i["id"]: i for i in client.get("/api/supplies").json()["items"]}
    assert items[aufb["id"]]["quantity"] == 490 and items[salz["id"]]["quantity"] == 5
    assert client.post("/api/water/changes", json={"liters": 10, "supplies": [{"id": 9999, "amount": 1}]}).status_code == 404


def test_wasserwechsel_ohne_menge_nur_mit_salzrechner(client):
    r = client.post("/api/supplies", json={"name": "Aufbereiter", "unit": "ml", "mode": "waterchange"})
    assert r.status_code == 422
    # salt_link nur beim Wasserwechsel
    it = make(client, mode="manual", salt_link="salt")
    assert it["salt_link"] is None


def test_salze_aus_dem_salzrechner(make_config):
    make_config({"salt": {"name": "Malawi-Salz", "grams": 10, "liters": 100, "delta_kh": 1, "delta_gh": 1}})
    from app.main import app

    with TestClient(app) as c:
        assert c.get("/api/supplies").json()["salts"] == [{"key": "salt", "name": "Malawi-Salz"}]
