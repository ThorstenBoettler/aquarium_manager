"""Funktionsschalter (2.14.0): Szenen, Urlaub, Tagebuch, Bestand, Wartung, Vorrat und CSV-Export abschaltbar.
Aus = Schnittstellen gesperrt, Hintergrundaufgaben ruhen, Daten bleiben erhalten."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from .test_scenes import fast

ALL = {"scenes": True, "vacation": True, "journal": True, "stock": True, "maintenance": True, "supplies": True, "export": True}


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def ms(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


@pytest.fixture
def client(make_config, monkeypatch):
    make_config({"auth": {"mode": "users"}}, AQUARIUM_SECRET_KEY="test-schluessel")
    fast(monkeypatch)
    from app.db import JournalEntry, MaintenanceTask, Scene, StockGroup, SupplyItem, session
    from app.main import app

    from .test_users import PASSWORT, login, login_ready, make_user

    with TestClient(app) as c:
        admin = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=admin).status_code == 200
        make_user(c, admin, "pfleger", "user")
        c.h = {"admin": admin, "user": login_ready(c, "pfleger")}
        with session() as s:  # Demo-Daten entfernen
            for g in s.query(StockGroup).all():
                s.delete(g)
            for t in s.query(MaintenanceTask).all():
                s.delete(t)
            s.execute(delete(JournalEntry))
            s.execute(delete(SupplyItem))
            s.execute(delete(Scene))
        yield c


def switch(c, **flags):
    r = c.put("/api/settings/features", json={"value": {**ALL, **flags}}, headers=c.h["admin"])
    assert r.status_code == 200, r.text
    assert r.json()["restart_required"] is False


def test_standard_alles_an_und_nur_admin(client):
    c = client
    st = c.get("/api/auth/status", headers=c.h["user"]).json()
    assert st["features"] == ALL
    assert c.get("/api/settings", headers=c.h["admin"]).json()["sections"]["features"] == ALL
    assert c.put("/api/settings/features", json={"value": {**ALL, "scenes": False}}, headers=c.h["user"]).status_code == 403
    switch(c, scenes=False, export=False)
    assert c.get("/api/auth/status").json()["features"] == {**ALL, "scenes": False, "export": False}
    assert c.delete("/api/settings/features", headers=c.h["admin"]).status_code == 200  # Standard = alles an
    assert c.get("/api/auth/status").json()["features"] == ALL


@pytest.mark.parametrize("name,path", [
    ("scenes", "/api/scenes"), ("vacation", "/api/vacations"), ("journal", "/api/journal"), ("stock", "/api/stock"),
    ("maintenance", "/api/maintenance"), ("supplies", "/api/supplies"), ("export", "/api/export/log"),
])
def test_schnittstellen_gesperrt_und_wieder_da(client, name, path):
    c = client
    assert c.get(path, headers=c.h["user"]).status_code == 200
    switch(c, **{name: False})
    r = c.get(path, headers=c.h["user"])
    assert r.status_code == 404 and r.json()["detail"] == "Diese Funktion ist ausgeschaltet."
    assert c.get(path).status_code == 401  # ohne Anmeldung bleibt es 401
    switch(c)
    assert c.get(path, headers=c.h["user"]).status_code == 200


def test_daten_bleiben_erhalten(client):
    c = client
    task = c.post("/api/maintenance", json={"name": "Filter reinigen", "interval_days": 14}, headers=c.h["user"])
    assert task.status_code in (200, 201), task.text
    switch(c, maintenance=False)
    assert c.post("/api/maintenance", json={"name": "X", "interval_days": 7}, headers=c.h["user"]).status_code == 404
    switch(c)
    assert [t["name"] for t in c.get("/api/maintenance", headers=c.h["user"]).json()["tasks"]] == ["Filter reinigen"]


def test_export_einzeln_gesperrt(client):
    c = client
    switch(c, maintenance=False, journal=False, stock=False, supplies=False)
    h = c.h["user"]
    for p in ("maintenance", "journal", "stock", "stock-events", "supplies", "supplies/stock"):
        assert c.get(f"/api/export/{p}", headers=h).status_code == 404, p
    assert c.get("/api/export/log", headers=h).status_code == 200
    head = c.get("/api/export/water-changes", headers=h).content.decode("utf-8-sig").splitlines()[0]
    assert "Vorrat" not in head and "Notiz" in head  # ohne Vorrat keine Spalte „Ausgebucht“
    switch(c)
    head = c.get("/api/export/water-changes", headers=h).content.decode("utf-8-sig").splitlines()[0]
    assert "Vorrat" in head


def test_szenen_aus_beendet_laufende_und_zeitplaene_ruhen(client):
    c = client
    from app import scenes
    from app.controls import get_controls
    from app.db import Scene, session

    ctl = get_controls()
    asyncio.run(ctl.refresh())
    assert ctl.on["uvc"] is True
    sc = c.post("/api/scenes", json={"name": "Pause", "icon": "pause", "duration_min": 30, "timers": [],
                                     "actions": [{"type": "device", "key": "uvc", "on": False}]}, headers=c.h["user"]).json()
    assert c.post(f"/api/scenes/{sc['id']}/run", headers=c.h["user"]).status_code == 200
    assert ctl.on["uvc"] is False and scenes.running()
    switch(c, scenes=False)
    assert scenes.running() == [] and ctl.on["uvc"] is True  # sauber beendet und zurückgestellt
    with session() as s:
        assert s.get(Scene, sc["id"]).run_until is None

    # Zeitgesteuerte Szene löst im ausgeschalteten Zustand nicht aus (eingeschaltet schon)
    t = scenes.local_now()
    with session() as s:
        s.get(Scene, sc["id"]).timers = '[{"time": "%s", "days": [0,1,2,3,4,5,6]}]' % (t - timedelta(minutes=1)).strftime("%H:%M")
    scenes._last_tick = t - timedelta(minutes=5)
    asyncio.run(scenes.tick())
    assert scenes._last_tick is None and ctl.on["uvc"] is True
    switch(c)
    scenes._last_tick = t - timedelta(minutes=5)
    asyncio.run(scenes.tick())
    assert ctl.on["uvc"] is False  # Gegenprobe


def test_urlaub_aus_beendet_ohne_meldung(client, monkeypatch):
    c = client
    from app import push
    from app.db import Vacation, session
    from app.notifier import get_notifier

    sent: list[str] = []

    async def send_all(title, body, **_):  # noqa: ANN001, ANN202
        title, body = (x() if callable(x) else x for x in (title, body))  # Texte je Empfängersprache
        sent.append(title)
        return 1

    monkeypatch.setattr(push, "send_all", send_all)
    monkeypatch.setattr(push, "subscription_count", lambda: 1)
    t = now()
    v = c.post("/api/vacations", json={"start": ms(t), "end": ms(t + timedelta(days=5)), "note": ""}, headers=c.h["user"]).json()
    asyncio.run(get_notifier().tick())
    assert get_notifier().on_vacation is True
    switch(c, vacation=False)
    with session() as s:
        row = s.get(Vacation, v["id"])
        assert row.finished is True and row.end <= now()
    asyncio.run(get_notifier().tick())
    assert get_notifier().on_vacation is False
    assert not any("Urlaub" in x or "Willkommen" in x for x in sent)
    switch(c)
    asyncio.run(get_notifier().tick())
    assert not any("Willkommen" in x for x in sent)  # auch nach dem Wiedereinschalten keine nachträgliche Zusammenfassung
    assert c.get("/api/vacations", headers=c.h["user"]).json()["recent"]["id"] == v["id"]


def test_vorrat_aus_bucht_nichts_ab(client):
    c = client
    from app import api_supplies
    from app.controls import get_controls

    h = c.h["user"]
    food = c.post("/api/supplies", json={"name": "Granulat", "category": "food", "unit": "g", "quantity": 100,
                                         "mode": "feeding", "amount": 2}, headers=h).json()
    salt = c.post("/api/supplies", json={"name": "Salz", "category": "other", "unit": "g", "quantity": 1000,
                                         "mode": "waterchange", "amount": 1}, headers=h).json()
    dose = c.post("/api/supplies", json={"name": "Dünger", "category": "fertilizer", "unit": "ml", "quantity": 500,
                                         "mode": "dose", "amount": 5, "interval_days": 1,
                                         "next_dose": ms(now() + timedelta(hours=1))}, headers=h).json()
    switch(c, supplies=False)

    ctl = get_controls()
    asyncio.run(ctl.refresh())
    assert c.post("/api/feeding", json={"start": True}, headers=h).status_code == 200
    r = c.post("/api/water/changes", json={"t": None, "liters": 100, "percent": None, "note": "",
                                           "supplies": [{"id": salt["id"], "amount": 100}]}, headers=h)
    assert r.status_code == 201 and r.json()["supplies"] == []
    assert c.get("/api/water/reminders", headers=h).json()["supplies"] == []
    assert c.post("/api/vacations/check", json={"end": ms(now() + timedelta(days=3))}, headers=h).json()["items"] == []

    # Gabe wäre in der ausgeschalteten Zeit fällig geworden: wird beim Wiedereinschalten nicht nachgebucht
    from app.db import SupplyItem, session

    with session() as s:
        s.get(SupplyItem, dose["id"]).next_dose = now() - timedelta(days=2, hours=1)
    switch(c)
    assert api_supplies.book_doses() == 0
    items = {i["id"]: i for i in c.get("/api/supplies", headers=h).json()["items"]}
    assert items[food["id"]]["quantity"] == 100 and items[salt["id"]]["quantity"] == 1000 and items[dose["id"]]["quantity"] == 500
    assert items[dose["id"]]["next_dose"] > ms(now())


def test_tagebuch_aus_bestand_ohne_eintraege(client):
    c = client
    h = c.h["user"]
    switch(c, journal=False)
    g = c.post("/api/stock", json={"name": "Neonsalmler", "scientific": "", "kind": "fish", "count": 10, "introduced": ms(now())}, headers=h)
    assert g.status_code == 200, g.text
    assert g.json()["journal"] == []
    e = c.post(f"/api/stock/{g.json()['id']}/events", json={"kind": "add", "amount": 2}, headers=h)
    assert e.status_code == 200 and e.json()["events"][0]["journal_id"] is None
    assert c.get("/api/journal/markers", params={"start": 0, "end": ms(now())}, headers=h).status_code == 404
    switch(c)
    assert c.get("/api/journal", headers=h).json()["entries"] == []


def test_wartung_aus_keine_erinnerungen(client, monkeypatch):
    c = client
    from app import push
    from app.notifier import get_notifier

    h = c.h["user"]
    c.post("/api/maintenance", json={"name": "Filter reinigen", "interval_days": 14}, headers=h)
    assert any(i["kind"] == "maintenance" for i in c.get("/api/water/reminders", headers=h).json()["items"])
    switch(c, maintenance=False)
    assert not any(i["kind"] == "maintenance" for i in c.get("/api/water/reminders", headers=h).json()["items"])
    sent: list[str] = []

    async def send_all(title, body, **_):  # noqa: ANN001, ANN202
        title, body = (x() if callable(x) else x for x in (title, body))  # Texte je Empfängersprache
        sent.append(title)
        return 1

    monkeypatch.setattr(push, "send_all", send_all)
    asyncio.run(get_notifier().maintenance_due())
    assert sent == []
