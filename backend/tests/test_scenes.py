"""Szenen (2.13.0): mehrere Geräte auf einmal schalten, mit Dauer und Zurücksetzen, per Zeitplan, Vorrang von
Sicherheitsabschaltung und Heizungsregelung, Protokoll mit Szene und Benutzer, Rechte."""
from __future__ import annotations

import asyncio
import json
import time
import types
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from app.db import utcnow


_sleep = asyncio.sleep


async def _no_wait(delay: float, *a, **k) -> None:
    await _sleep(0 if delay < 1 else delay, *a, **k)  # nur die kurze Wartezeit nach Schaltbefehlen entfällt


def fast(monkeypatch) -> None:
    """Ohne die Wartezeit nach jedem Schaltbefehl (Shelly-Rückmeldung) laufen die Tests schneller."""
    from app import controls

    proxy = types.SimpleNamespace(**{k: getattr(asyncio, k) for k in dir(asyncio) if not k.startswith("__")})
    proxy.sleep = _no_wait
    monkeypatch.setattr(controls, "asyncio", proxy)


@pytest.fixture
def client(make_config, monkeypatch):
    """Benutzerkonten, Heizstab „heater“ mit Temperaturregelung, Licht mit Zeitplan (Demo)."""
    make_config({"auth": {"mode": "users"}, "temperature_limits": {"target": 25.0}, "heating": {"device": "heater"}},
                AQUARIUM_SECRET_KEY="test-schluessel")
    fast(monkeypatch)
    from app.db import Scene, session
    from app.main import app

    from .test_users import PASSWORT, login, login_ready, make_user

    with TestClient(app) as c:
        admin = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=admin).status_code == 200
        make_user(c, admin, "pfleger", "user")
        make_user(c, admin, "gast", "viewer")
        c.h = {"admin": admin, "user": login_ready(c, "pfleger"), "viewer": login_ready(c, "gast")}
        with session() as s:
            s.query(Scene).delete()
        yield c


def scene(c, name="Wartung", actions=None, duration=None, timers=None, role="user", icon="wrench"):
    body = {"name": name, "icon": icon, "duration_min": duration, "timers": timers or [],
            "actions": actions if actions is not None else [
                {"type": "device", "key": "filter", "on": False}, {"type": "device", "key": "uvc", "on": False},
                {"type": "pump", "percent": 0}]}
    return c.post("/api/scenes", json=body, headers=c.h[role])


def state():
    from app.controls import get_controls

    ctl = get_controls()
    return {**ctl.on, "pump": ctl.pump_speed, "wc": ctl.wc_active}


def test_anlegen_pruefen_rechte(client):
    c = client
    assert scene(c, role="viewer").status_code == 403
    assert scene(c, actions=[]).status_code == 400
    assert scene(c, actions=[{"type": "device", "key": "gibtsnicht", "on": True}]).status_code == 400
    assert scene(c, actions=[{"type": "device", "key": "uvc", "on": True}, {"type": "device", "key": "uvc", "on": False}]).status_code == 400
    r = scene(c, actions=[{"type": "device", "key": "heater", "on": True}])
    assert r.status_code == 400 and "nur ausschalten" in r.json()["detail"]
    assert scene(c, actions=[{"type": "pump", "percent": 120}]).status_code == 400
    assert scene(c, icon="einhorn").status_code == 400
    r = scene(c, duration=30)
    assert r.status_code == 201, r.text
    sc = r.json()
    assert sc["user"] == "pfleger" and sc["duration_min"] == 30 and sc["running"] is None and len(sc["actions"]) == 3

    o = c.get("/api/scenes", headers=c.h["viewer"]).json()   # ansehen darf jeder
    assert [s["name"] for s in o["scenes"]] == ["Wartung"]
    assert {d["key"]: d["heater"] for d in o["targets"]["devices"]}["heater"] is True
    assert o["targets"]["pump"] and o["targets"]["feeding"] and o["targets"]["waterchange"]
    assert c.post(f"/api/scenes/{sc['id']}/run", headers=c.h["viewer"]).status_code == 403

    r = c.put(f"/api/scenes/{sc['id']}", json={"name": "Wartung kurz", "icon": "wrench", "duration_min": 10, "timers": [],
                                               "actions": [{"type": "device", "key": "uvc", "on": False}]}, headers=c.h["user"])
    assert r.status_code == 200 and r.json()["name"] == "Wartung kurz"
    two = scene(c, "Nacht", icon="moon").json()
    assert [s["id"] for s in c.post("/api/scenes/order", json={"ids": [two["id"], sc["id"]]}, headers=c.h["user"]).json()["scenes"]] == [two["id"], sc["id"]]
    assert c.delete(f"/api/scenes/{sc['id']}", headers=c.h["user"]).status_code == 204
    assert c.post(f"/api/scenes/{sc['id']}/run", headers=c.h["user"]).status_code == 404


def test_ausloesen_ohne_dauer_protokoll_und_zeitplan(client):
    c = client
    from app.schedules import get_scheduler

    sc = scene(c, "Nacht", actions=[{"type": "device", "key": "light", "on": False}, {"type": "device", "key": "uvc", "on": False},
                                     {"type": "pump", "percent": 30}]).json()
    c.post("/api/schedules", json={"device": "light", "name": "Immer", "days": [0, 1, 2, 3, 4, 5, 6],
                                   "slots": [{"start": "00:00", "end": "23:59"}]}, headers=c.h["user"])
    assert state()["light"] is True
    r = c.post(f"/api/scenes/{sc['id']}/run", headers=c.h["user"])
    assert r.status_code == 200 and r.json()["errors"] == [] and r.json()["until"] is None
    st = state()
    assert st["light"] is False and st["uvc"] is False and st["pump"] == 30
    assert "light" in get_scheduler().override           # wie Schalten von Hand: Zeitplan übersteuert
    asyncio.run(get_scheduler().tick())
    assert state()["light"] is False
    assert r.json()["controls"]["scenes"] == []           # ohne Dauer läuft danach nichts weiter

    evs = c.get("/api/log/events?range=24h", headers=c.h["viewer"]).json()
    mine = [e for e in evs if e.get("scene") == "Nacht"]
    assert {e["device"] for e in mine} == {"light", "uvc"}
    assert all(e["source"] == "szene" and e["user"] == "pfleger" for e in mine)


def test_dauer_haelt_und_stellt_zurueck(client):
    c = client
    from app import scenes
    from app.controls import get_controls
    from app.db import Scene, session
    from app.schedules import get_scheduler

    c.post("/api/schedules", json={"device": "light", "name": "Immer", "days": [0, 1, 2, 3, 4, 5, 6],
                                   "slots": [{"start": "00:00", "end": "23:59"}]}, headers=c.h["user"])
    before = state()
    sc = scene(c, actions=[{"type": "device", "key": "filter", "on": False}, {"type": "device", "key": "uvc", "on": False},
                           {"type": "device", "key": "light", "on": False}, {"type": "pump", "percent": 0}], duration=30).json()
    r = c.post(f"/api/scenes/{sc['id']}/run", headers=c.h["user"]).json()
    assert r["until"] and [s["name"] for s in r["controls"]["scenes"]] == ["Wartung"]
    assert state()["filter"] is False and state()["pump"] == 0
    assert "dev:light" in scenes.held() and "pump" in scenes.held()

    sched = get_scheduler()
    sched.override.clear()          # selbst ohne Übersteuerung greift der Zeitplan nicht ein, solange die Szene hält
    asyncio.run(sched.tick())
    assert state()["light"] is False

    asyncio.run(get_controls().set_device("uvc", True))   # zwischendurch von Hand wieder an: bleibt so
    with session() as s:
        s.get(Scene, sc["id"]).run_until = utcnow() - timedelta(seconds=1)
    asyncio.run(scenes.tick())       # Zeit abgelaufen
    after = state()
    assert after["filter"] is True and after["uvc"] is True and after["pump"] == before["pump"]
    assert after["light"] is True    # Zeitplan übernimmt wieder
    assert scenes.held() == set() and c.get("/api/scenes", headers=c.h["user"]).json()["scenes"][0]["running"] is None
    evs = c.get("/api/log/events?range=24h", headers=c.h["viewer"]).json()
    assert any(e.get("scene") == "Wartung (Ende)" and e["device"] == "filter" and e["on"] for e in evs)


def test_vorzeitig_beenden_und_uebergabe(client):
    c = client
    a = scene(c, "Wartung", actions=[{"type": "device", "key": "filter", "on": False}], duration=30).json()
    b = scene(c, "Foto", actions=[{"type": "device", "key": "filter", "on": False}, {"type": "pump", "percent": 10}], duration=60).json()
    pump = state()["pump"]
    c.post(f"/api/scenes/{a['id']}/run", headers=c.h["user"])
    c.post(f"/api/scenes/{b['id']}/run", headers=c.h["user"])   # übernimmt den Filter samt Ausgangszustand
    r = c.post(f"/api/scenes/{a['id']}/stop", headers=c.h["user"]).json()
    assert state()["filter"] is False                              # Foto hält ihn weiter
    assert [s["name"] for s in r["controls"]["scenes"]] == ["Foto"]
    c.post(f"/api/scenes/{b['id']}/stop", headers=c.h["user"])
    assert state()["filter"] is True and state()["pump"] == pump


def test_heizstab_nur_aus_und_failsafe_vorrang(client):
    c = client
    from app.failsafe import get_failsafe
    from app.heating import get_heating

    sc = scene(c, actions=[{"type": "device", "key": "heater", "on": False}], duration=20).json()
    asyncio.run(__import__("app.controls", fromlist=["x"]).get_controls().set_device("heater", True))
    c.post(f"/api/scenes/{sc['id']}/run", headers=c.h["user"])
    h = get_heating()
    assert state()["heater"] is False and h.pause_until and h.pause_until > time.time() + 15 * 60
    assert h.snapshot()["pause_scene"] == "Wartung"
    c.post(f"/api/scenes/{sc['id']}/stop", headers=c.h["user"])
    assert h.pause_until is None and h.pause_scene is None  # Regelung übernimmt wieder (schaltet nicht die Szene ein)

    # Ohne Regelung ist der Heizstab ein normales Gerät; die Sicherheitsabschaltung bleibt vorrangig
    from app.config import get_config

    get_config().heating.device = None
    fs = get_failsafe()
    fs.cfg.enabled, fs.tripped = True, True
    on = scene(c, "Warm", actions=[{"type": "device", "key": "heater", "on": True}, {"type": "device", "key": "uvc", "on": False}]).json()
    r = c.post(f"/api/scenes/{on['id']}/run", headers=c.h["user"]).json()
    assert [e["target"] for e in r["errors"]] == ["dev:heater"] and state()["heater"] is False
    assert state()["uvc"] is False                    # die übrigen Aktionen laufen trotzdem


def test_wasserwechsel_und_fuetterung(client):
    c = client
    sc = scene(c, "WW", actions=[{"type": "waterchange", "start": True}, {"type": "feeding", "start": False}], duration=5).json()
    assert sc["actions"][1] == {"type": "feeding", "start": True}
    c.post(f"/api/scenes/{sc['id']}/run", headers=c.h["user"])
    from app.controls import get_controls

    assert get_controls().wc_active is True and get_controls().feed_active is True
    c.post(f"/api/scenes/{sc['id']}/stop", headers=c.h["user"])
    assert get_controls().wc_active is False


def test_zeitplan_loest_aus(client):
    c = client
    from app import scenes

    now = scenes.local_now()
    at = (now + timedelta(minutes=1)).strftime("%H:%M")
    day = (now + timedelta(minutes=1)).weekday()
    sc = scene(c, "Nacht", actions=[{"type": "device", "key": "uvc", "on": False}],
               timers=[{"time": at, "mode": "fixed", "offset": 0, "days": [day]}]).json()
    assert sc["next_run"] is not None
    assert scene(c, "Sonne", timers=[{"time": "08:00", "mode": "sunset", "offset": 0, "days": [0]}]).status_code == 400  # kein Standort
    scenes._last_tick = now - timedelta(minutes=1)
    asyncio.run(scenes.tick())
    assert state()["uvc"] is True                     # noch nicht dran
    scenes._last_tick = now
    real = scenes.local_now
    scenes.local_now = lambda: now + timedelta(minutes=2)  # type: ignore[assignment]
    try:
        asyncio.run(scenes.tick())
        assert state()["uvc"] is False
        asyncio.run(get_controls_set("uvc", True))
        scenes._last_tick = now
        asyncio.run(scenes.tick())                    # derselbe Zeitpunkt löst nicht zweimal aus
        assert state()["uvc"] is True
    finally:
        scenes.local_now = real  # type: ignore[assignment]


async def get_controls_set(key, on):
    from app.controls import get_controls

    await get_controls().set_device(key, on)


def test_beispielszenen_im_demo(make_config):
    make_config()
    from app.db import Scene, init_db, session

    init_db()
    with session() as s:
        rows = {r.name: r for r in s.query(Scene)}
    assert {"Wartung", "Nacht", "Urlaub"} <= set(rows)
    assert rows["Wartung"].duration_min == 30 and json.loads(rows["Nacht"].timers)[0]["time"] == "22:00"
