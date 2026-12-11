"""Geräte bei Wasserwechsel und Fütterung (2.23.0): markierte Geräte und Pumpe umschalten, halten und danach
zurückstellen, Zusammenspiel mit Zeitplan, Szenen und Heizungsregelung, Neustart, hängende Fütterung, Einstellungen."""
from __future__ import annotations

import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from .test_scenes import fast

DEVICES = {
    "heater": {"name": "Heizstab", "switch_id": "demo.heater", "off_waterchange": True, "off_feeding": True},
    "filter": {"name": "Filter", "switch_id": "demo.filter", "confirm_off": True, "off_waterchange": True, "off_feeding": True},
    "uvc": {"name": "UV-C", "switch_id": "demo.uvc", "off_waterchange": True},
    "light": {"name": "Licht", "switch_id": "demo.light", "schedulable": True, "off_waterchange": True},
    "co2": {"name": "CO2", "switch_id": "demo.co2"},
}


@pytest.fixture
def env(make_config, monkeypatch):  # noqa: ANN001, ANN201
    make_config({"devices": DEVICES, "pump": {"speed_id": "demo.pump", "waterchange_percent": 0}})
    fast(monkeypatch)
    from app import modes
    from app.controls import get_controls
    from app.heating import get_heating
    from app.schedules import get_scheduler

    ctl, sched = get_controls(), get_scheduler()

    def hook(key, on, source, user=None):  # noqa: ANN001, ANN202 - wie in main.py
        sched.note_change(key, on, source)
        modes.note_change(key, on, source, user)
        get_heating().note_change(key, on, source)

    ctl.on_change = hook
    for key in DEVICES:
        ctl.io.values[f"demo.{key}"] = key not in ("heater", "co2")  # alles an außer Heizstab und CO2
    return ctl


def on(ctl) -> dict:  # noqa: ANN001
    return {**{k: ctl.on.get(k) for k in DEVICES}, "pump": ctl.pump_speed}


async def wc(ctl, start: bool, user: str | None = "pfleger") -> None:  # noqa: ANN001
    from app import modes

    await ctl.waterchange(start, user=user)
    await modes.settle()


async def feed(ctl, start: bool) -> None:  # noqa: ANN001
    from app import modes

    await ctl.feeding(start, user="pfleger")
    await modes.settle()


def always_on(device: str) -> None:
    from app.db import Schedule, Slot, session

    with session() as s:
        s.add(Schedule(device_key=device, name="Immer", days="0,1,2,3,4,5,6", slots=[Slot(start="00:00", end="00:00")]))


def test_wasserwechsel_schaltet_aus_und_zurueck(env):  # noqa: ANN001
    from app import modes

    async def scenario() -> None:
        ctl = env
        await ctl.refresh()
        assert on(ctl) == {"heater": False, "filter": True, "uvc": True, "light": True, "co2": False, "pump": 60}
        await wc(ctl, True)
        assert on(ctl) == {"heater": False, "filter": False, "uvc": False, "light": False, "co2": False, "pump": 0}
        assert modes.held() == {"dev:heater", "dev:filter", "dev:uvc", "dev:light", "pump"}
        snap = ctl.snapshot()
        assert {d["key"]: d["hold"] for d in snap["devices"]}["filter"] == "waterchange"
        assert snap["pump"]["hold"] == "waterchange" and snap["pump"]["waterchange_percent"] == 0
        assert {d["key"]: d["off_waterchange"] for d in snap["devices"]} == {
            "heater": True, "filter": True, "uvc": True, "light": True, "co2": False}
        evs = await ctl.store.query(*_today())
        mine = [e for e in evs if e.get("source") == "wasserwechsel"]
        assert {e["device"] for e in mine} == {"filter", "uvc", "light"} and all(e["user"] == "pfleger" for e in mine)

        await wc(ctl, False)
        # vorher Aus bleibt aus (Heizstab), alles andere wieder an, Pumpe auf den alten Wert
        assert on(ctl) == {"heater": False, "filter": True, "uvc": True, "light": True, "co2": False, "pump": 60}
        assert modes.held() == set()

    asyncio.run(scenario())


def _today():  # noqa: ANN202
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    return now - timedelta(hours=1), now + timedelta(minutes=1)


def test_zeitplan_wartet_und_uebernimmt(env):  # noqa: ANN001
    from app.schedules import get_scheduler

    async def scenario() -> None:
        ctl, sched = env, get_scheduler()
        always_on("light")
        await ctl.refresh()
        await sched.tick()
        await wc(ctl, True)
        assert ctl.on["light"] is False
        await sched.tick()                      # der Zeitplan schaltet das gehaltene Licht nicht ein
        assert ctl.on["light"] is False
        await wc(ctl, False)                    # Ende: der Plan stellt den Sollzustand her
        assert ctl.on["light"] is True and "light" not in sched.override

    asyncio.run(scenario())


def test_von_hand_geschaltet_bleibt(env):  # noqa: ANN001
    async def scenario() -> None:
        ctl = env
        await ctl.refresh()
        await wc(ctl, True)
        await ctl.set_device("filter", True, source="app", user="pfleger")   # von Hand wieder an ...
        await ctl.set_device("filter", False, source="app", user="pfleger")  # ... und wieder aus
        await ctl.set_device("co2", True, source="app")                     # nicht markiert: egal
        await wc(ctl, False)
        assert ctl.on["filter"] is False                                    # bleibt, wie von Hand gestellt
        assert ctl.on["uvc"] is True

    asyncio.run(scenario())


def test_neustart_waehrend_wasserwechsel(env):  # noqa: ANN001
    from app import modes

    async def scenario() -> None:
        ctl = env
        await ctl.refresh()
        await wc(ctl, True)
        modes.reset()                       # App neu gestartet: Zustand kommt aus der Datenbank
        modes.load()
        assert "dev:filter" in modes.held()
        ctl.on_change = None                # Ende verpasst, während die App nicht lief
        await ctl.io.set(ctl.cfg.waterchange.trigger_id, False)
        await ctl.refresh()
        await modes.tick()                  # holt das Zurückschalten nach
        assert ctl.on["filter"] is True and ctl.on["uvc"] is True and ctl.pump_speed == 60

    asyncio.run(scenario())


def test_verpasster_start_wird_nachgeholt(env):  # noqa: ANN001
    from app import modes

    async def scenario() -> None:
        ctl = env
        ctl.on_change = None
        await ctl.io.set(ctl.cfg.waterchange.trigger_id, True)  # z. B. in ioBroker gestartet, als die App weg war
        await ctl.refresh()
        assert ctl.on["filter"] is True
        await modes.tick()
        assert ctl.on["filter"] is False and modes.reason("dev:filter") == "waterchange"

    asyncio.run(scenario())


def test_fuetterung_waehrend_wasserwechsel(env):  # noqa: ANN001
    from app import modes

    async def scenario() -> None:
        ctl = env
        await ctl.refresh()
        await wc(ctl, True)
        await feed(ctl, True)
        assert modes.reason("dev:filter") == "waterchange"
        await feed(ctl, False)
        assert ctl.on["filter"] is False           # Wasserwechsel hält ihn weiter
        await wc(ctl, False)
        assert ctl.on["filter"] is True            # erst nach beidem zurück

    asyncio.run(scenario())


def test_fuetterung_mit_pumpe_und_heizstab_der_regelung(make_config, monkeypatch):  # noqa: ANN001
    make_config({"devices": DEVICES, "pump": {"speed_id": "demo.pump", "feeding_percent": 10},
                 "heating": {"device": "heater"}, "temperature_limits": {"target": 25.0}})
    fast(monkeypatch)
    from app import modes
    from app.controls import get_controls
    from app.heating import get_heating

    async def scenario() -> None:
        ctl, h = get_controls(), get_heating()
        ctl.on_change = lambda k, o, s, u=None: modes.note_change(k, o, s, u)
        ctl.io.values["demo.heater"] = True
        await ctl.refresh()
        await feed(ctl, True)
        assert ctl.on["heater"] is False and ctl.on["filter"] is False and ctl.pump_speed == 10
        assert ctl.on["uvc"] is True               # nur beim Wasserwechsel markiert
        now = time.time() + 600
        await h.regulate((int(now * 1000), 24.0), now)
        assert h.state == "feeding" and ctl.on["heater"] is False   # Regelung wartet
        await feed(ctl, False)
        assert ctl.on["filter"] is True and ctl.pump_speed == 60
        assert ctl.on["heater"] is False           # nicht stumpf zurück: die Regelung entscheidet
        await h.regulate((int((now + 300) * 1000), 24.0), now + 300)
        assert h.state == "heating" and ctl.on["heater"] is True

    asyncio.run(scenario())


def test_haengende_fuetterung_gibt_frei(env):  # noqa: ANN001
    from app import modes

    async def scenario() -> None:
        ctl = env
        await ctl.refresh()
        await feed(ctl, True)
        assert ctl.on["filter"] is False
        await modes.tick(time.time() + 61 * 60)
        assert ctl.on["filter"] is True and modes.feeding_stuck()
        await modes.tick(time.time() + 62 * 60)
        assert ctl.on["filter"] is True            # nicht erneut ausschalten
        await feed(ctl, False)
        assert not modes.feeding_stuck()

    asyncio.run(scenario())


def test_automatische_szene_laesst_gehaltene_geraete(env):  # noqa: ANN001
    from app import modes, scenes
    from app.db import Scene, session

    with session() as s:
        s.add(Scene(name="Morgen", icon="sun", actions='[{"type": "device", "key": "filter", "on": true}, '
                    '{"type": "device", "key": "co2", "on": true}]', timers="[]", sort=0))
        s.flush()
        sid = s.query(Scene).filter_by(name="Morgen").one().id

    async def scenario() -> None:
        ctl = env
        await ctl.refresh()
        await wc(ctl, True)
        await scenes.run(sid)                       # per Zeitplan (ohne Benutzer)
        assert ctl.on["filter"] is False and ctl.on["co2"] is True
        await scenes.run(sid, user="pfleger")       # von Hand: schaltet, gilt als eigene Entscheidung
        assert ctl.on["filter"] is True and modes._state["holds"]["dev:filter"]["manual"] is True

    asyncio.run(scenario())


def test_ioBroker_weg_beim_start(env):  # noqa: ANN001
    from app import modes

    async def scenario() -> None:
        ctl = env
        await ctl.refresh()
        real_set = ctl.io.set

        async def broken(state_id, value):  # noqa: ANN001, ANN202
            if state_id == "demo.filter":
                raise ConnectionError("Shelly weg")
            await real_set(state_id, value)

        ctl.io.set = broken
        await wc(ctl, True)
        assert ctl.on["filter"] is True and ctl.on["uvc"] is False
        ctl.io.set = real_set
        await modes.tick()                          # nächster Durchlauf versucht es erneut
        assert ctl.on["filter"] is False

    asyncio.run(scenario())


def test_erinnerung_nennt_geraete(env, monkeypatch):  # noqa: ANN001
    from app import api_water, notifier, push

    async def scenario() -> dict:
        ctl = env
        await ctl.refresh()
        await wc(ctl, True)
        ctl.wc_changed = int((time.time() - 3 * 3600) * 1000)

        async def reminders():  # noqa: ANN202
            return {"alerts": [], "items": []}

        monkeypatch.setattr(api_water, "reminders", reminders)
        monkeypatch.setattr(push, "subscription_count", lambda *a, **k: 1)
        out, _ = await notifier.Notifier().gather()
        return out

    out = asyncio.run(scenario())
    assert "Noch aus: Filter, Heizstab, Licht, UV-C." in out["wc:long"].body  # Reihenfolge wie in den Geräten


@pytest.fixture
def admin(make_config, monkeypatch):  # noqa: ANN001, ANN201
    make_config({"auth": {"mode": "users"}, "devices": DEVICES, "pump": {"speed_id": "demo.pump"}},
                AQUARIUM_SECRET_KEY="test-schluessel")
    fast(monkeypatch)
    from app.main import app

    from .test_users import PASSWORT, login

    with TestClient(app) as c:
        h = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=h).status_code == 200
        c.h = h
        yield c


def test_einstellungen_ohne_neustart(admin):  # noqa: ANN001
    from app.config import get_config

    c = admin
    devs = c.get("/api/settings", headers=c.h).json()["sections"]["devices"]
    devs["co2"]["off_feeding"] = True
    r = c.put("/api/settings/devices", json={"value": devs}, headers=c.h)
    assert r.status_code == 200 and r.json()["restart_required"] is False
    assert get_config().devices["co2"].off_feeding is True
    devs["co2"]["name"] = "CO₂"
    assert c.put("/api/settings/devices", json={"value": devs}, headers=c.h).json()["restart_required"] is True

    pump = c.get("/api/settings", headers=c.h).json()["sections"]["pump"]
    r = c.put("/api/settings/pump", json={"value": {**pump, "feeding_percent": 20}}, headers=c.h)
    assert r.json()["restart_required"] is False and get_config().pump.feeding_percent == 20
    assert c.put("/api/settings/pump", json={"value": {**pump, "feeding_percent": 120}}, headers=c.h).status_code == 422
    wc = c.get("/api/settings", headers=c.h).json()["sections"]["waterchange"]
    assert c.put("/api/settings/waterchange", json={"value": wc}, headers=c.h).json()["restart_required"] is False


def test_api_antwortet_mit_geschalteten_geraeten(admin):  # noqa: ANN001
    c = admin
    r = c.post("/api/waterchange", json={"start": True}, headers=c.h)
    assert r.status_code == 200
    devs = {d["key"]: d for d in r.json()["devices"]}
    assert devs["filter"]["on"] is False and devs["filter"]["hold"] == "waterchange"
    r = c.post("/api/waterchange", json={"start": False}, headers=c.h)
    devs = {d["key"]: d for d in r.json()["devices"]}
    assert devs["filter"]["on"] is True and devs["filter"]["hold"] is None
