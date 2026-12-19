"""Zeitplan der Strömungspumpe wahlweise von der SmartDrift (2.31.0): Umschalten, Übersteuern bis zum nächsten
Eintrag, „Zurück zum Zeitplan“, Fütterung/Wasserwechsel/Szenen, Zeitplan von außen aus, Plan schreiben, Protokoll."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from .test_scenes import fast
from .test_smartdrift import INST, sd

NOW = datetime(2026, 12, 19, 11, 17)  # im Demo-Plan: Sine 60 %, ab 12:00 Futterpause


@pytest.fixture
def pump(make_config, monkeypatch):  # noqa: ANN001, ANN201
    """Demo mit simulierter SmartDrift (Zeitplan wie in DemoIoBroker.SCHEDULE), Zeit fest auf 11:17."""
    make_config({"pump": {"interface": "smartdrift", "smartdrift_instance": INST, "feeding_percent": 0}})
    fast(monkeypatch)
    from app import modes
    from app.controls import get_controls
    from app.schedules import get_scheduler

    ctl, sched = get_controls(), get_scheduler()
    sched.local_now = lambda: NOW  # type: ignore[method-assign]
    ctl.io.pump_clock = lambda: sched.local_now()  # die simulierte Pumpe geht nach derselben Uhr
    ctl.on_change = lambda k, o, s, u=None: modes.note_change(k, o, s, u)
    ctl.on_pump_change = sched.note_pump_change
    return ctl, sched


def timer_events(ctl) -> list[tuple[bool, str]]:  # noqa: ANN001
    return [(e["on"], e["source"]) for e in ctl.store.events if e["device"] == "pump_timer"]


def test_standard_ist_app_und_aendert_nichts(pump):  # noqa: ANN001
    ctl, sched = pump

    async def scenario() -> None:
        await ctl.refresh()
        await sched.tick_pump()
        assert sched.source() == "app" and not sched.device_mode()
        assert ctl.io.values[sd("timer")] is False
        st = sched.dev_status  # Anzeige zum Vorbereiten gibt es trotzdem
        assert st["mode"] == "app" and st["count"] == 7 and st["gaps"] == [] and st["now"]["mode"] == "sine"
        assert st["next"]["mode"] == "feed" and st["next"]["minutes"] == 10
        assert ctl.snapshot()["pump_device_schedule"] is None

    asyncio.run(scenario())


def test_pumpe_fahert_zeitplan_und_uebersteuern_bis_zum_naechsten_eintrag(pump):  # noqa: ANN001
    ctl, sched = pump

    async def scenario() -> None:
        await ctl.refresh()
        sched.set_source("pump")
        await sched.tick_pump()
        await ctl.refresh()
        assert ctl.io.values[sd("timer")] is True and ctl.pump_device.timer
        assert timer_events(ctl) == [(True, "zeitplan")]
        brief = ctl.snapshot()["pump_device_schedule"]
        assert brief["timer"] is True and brief["override"] is False and brief["now"]["flow"] == 60

        await ctl.set_speed(80)                         # von Hand: Zeitplan aus, übersteuert bis 12:00
        await ctl.refresh()
        assert ctl.io.values[sd("timer")] is False and ctl.pump_speed == 80
        assert sched.dev_override and sched.dev_override_until == datetime(2026, 12, 19, 12, 0)
        await sched.tick_pump()
        await ctl.refresh()
        assert ctl.io.values[sd("timer")] is False      # bleibt bis zum nächsten Eintrag
        assert ctl.snapshot()["pump_device_schedule"]["override"] is True

        sched.local_now = lambda: datetime(2026, 12, 19, 12, 0)  # nächster Eintrag erreicht
        await sched.tick_pump()
        await ctl.refresh()
        assert ctl.io.values[sd("timer")] is True and not sched.dev_override
        assert timer_events(ctl) == [(True, "zeitplan"), (False, "app"), (True, "zeitplan")]

        sched.local_now = lambda: NOW
        await ctl.set_wave(mode=2)                      # Modus verstellen übersteuert genauso
        await ctl.refresh()
        assert ctl.io.values[sd("timer")] is False and sched.dev_override

    asyncio.run(scenario())


def test_fuetterung_und_szene_schalten_den_zeitplan_danach_wieder_ein(pump):  # noqa: ANN001
    ctl, sched = pump
    from app import modes, scenes
    from app.db import Scene, session

    with session() as s:
        sc = Scene(name="Ruhe", icon="scene", actions=json.dumps([{"type": "pump", "percent": 40}]), duration_min=5)
        s.add(sc)
        s.flush()
        sid = sc.id

    async def scenario() -> None:
        await ctl.refresh()
        sched.set_source("pump")
        await sched.tick_pump()
        await ctl.refresh()

        await ctl.feeding(True, user="pfleger")         # Fütterung mit 0 %: Pumpe aus
        await modes.settle()
        await ctl.refresh()
        assert ctl.pump_speed == 0 and ctl.io.values[sd("timer")] is False
        await sched.tick_pump()
        await ctl.refresh()
        assert ctl.io.values[sd("timer")] is False      # während der Fütterung greift der Zeitplan nicht ein
        await ctl.feeding(False, user="pfleger")
        await modes.settle()
        await ctl.refresh()
        assert ctl.io.values[sd("timer")] is True and ctl.io.values[sd("power")] is True and ctl.pump_speed == 60
        assert (False, "fuetterung") in timer_events(ctl)

        assert (await scenes.run(sid, user="admin"))["errors"] == []
        await ctl.refresh()
        assert ctl.pump_speed == 40 and ctl.io.values[sd("timer")] is False
        await sched.tick_pump()
        assert ctl.io.values[sd("timer")] is False      # die Szene hält die Pumpe
        await scenes.stop(sid, user="admin")
        await ctl.refresh()
        assert ctl.io.values[sd("timer")] is True and ctl.pump_speed == 60

    asyncio.run(scenario())


@pytest.mark.parametrize("external", [True, False])
def test_zeitplan_von_aussen_ausgeschaltet(make_config, monkeypatch, external):  # noqa: ANN001
    make_config({"pump": {"interface": "smartdrift", "smartdrift_instance": INST},
                 "scheduler": {"external_overrides": external}})
    fast(monkeypatch)
    from app.controls import get_controls
    from app.schedules import get_scheduler

    ctl, sched = get_controls(), get_scheduler()
    sched.local_now = lambda: NOW
    ctl.io.pump_clock = lambda: NOW
    ctl.on_pump_change = sched.note_pump_change

    async def scenario() -> None:
        await ctl.refresh()
        sched.set_source("pump")
        await sched.tick_pump()
        await ctl.refresh()
        await sched.tick_pump()
        ctl.io.values[sd("timer")] = False             # z. B. in der Aqua-Medic-App ausgeschaltet
        await ctl.refresh()
        await sched.tick_pump()
        await ctl.refresh()
        if external:
            assert ctl.io.values[sd("timer")] is False and sched.dev_override
            assert sched.dev_override_until == datetime(2026, 12, 19, 12, 0)
            assert timer_events(ctl)[-1] == (False, "extern")
        else:
            assert ctl.io.values[sd("timer")] is True and not sched.dev_override

    asyncio.run(scenario())


def test_leerer_plan_wird_nicht_eingeschaltet(pump):  # noqa: ANN001
    ctl, sched = pump

    async def scenario() -> None:
        ctl.io.values[sd("slots")] = "[]"
        await ctl.refresh()
        sched.set_source("pump")
        await sched.tick_pump()
        await ctl.refresh()
        assert ctl.io.values[sd("timer")] is False and sched.dev_status["empty"] is True

    asyncio.run(scenario())


@pytest.fixture
def api(make_config, monkeypatch):  # noqa: ANN001, ANN201
    make_config({"auth": {"mode": "users"}, "pump": {"interface": "smartdrift", "smartdrift_instance": INST}},
                AQUARIUM_SECRET_KEY="test-schluessel")
    fast(monkeypatch)
    from app.main import app
    from app.schedules import get_scheduler

    from .test_users import PASSWORT, login

    from app.controls import get_controls

    get_scheduler().local_now = lambda: NOW
    with TestClient(app) as c:
        get_controls().io.pump_clock = lambda: NOW  # simulierte Pumpe: 11:17
        h = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=h).status_code == 200
        c.headers.update(h)
        yield c


def test_api_umschalten_schreiben_zurueck(api):  # noqa: ANN001
    from app.controls import get_controls

    c, ctl = api, get_controls()
    d = c.get("/api/pump/schedules").json()
    assert d["source"] == "app" and d["pump"]["interface"] == "smartdrift"
    assert d["device"]["count"] == 7 and len(d["device"]["steps"]) == 5 and d["copy"] is True

    # Plan mit Lücke: nur mit Bestätigung
    ctl.io.values[sd("slots")] = json.dumps([{"start": "08:00", "end": "20:00", "mode": "constant", "flow": 50}])
    r = c.put("/api/pump/schedule-source", json={"source": "pump"})
    assert r.status_code == 422 and "00:00–08:00, 20:00–23:59" in r.json()["detail"]

    # Schritte prüfen und schreiben
    steps = [{"time": "08:00", "mode": "sine", "flow": 60, "frequency": 40}, {"time": "12:00", "mode": "feed", "minutes": 15},
             {"time": "21:00", "mode": "constant", "flow": 30}]
    chk = c.post("/api/pump/device-schedule/check", json={"steps": steps}).json()
    assert chk["count"] == 5 and chk["max"] == 48
    bad = c.post("/api/pump/device-schedule/check", json={"steps": [{"time": "08:00", "mode": "sine", "flow": 10}]})
    assert bad.status_code == 422 and "30–100 %" in bad.json()["detail"]
    d = c.put("/api/pump/device-schedule", json={"steps": steps}).json()
    assert d["device"]["count"] == 5 and d["device"]["gaps"] == []
    assert json.loads(ctl.io.values[sd("slots")])[2] == {"slot": 2, "start": "12:00", "end": "12:15", "mode": "feed", "feedTime": 15}

    d = c.put("/api/pump/schedule-source", json={"source": "pump"}).json()
    assert d["source"] == "pump" and d["status"] is None and ctl.io.values[sd("timer")] is True
    assert c.get("/api/controls").json()["pump_device_schedule"]["timer"] is True

    c.post("/api/pump/speed", json={"percent": 90})
    snap = c.get("/api/controls").json()["pump_device_schedule"]
    assert snap["override"] is True and snap["timer"] is False and snap["override_until"]
    snap = c.post("/api/pump/device-schedule/resume").json()
    assert snap["pump_device_schedule"]["override"] is False and ctl.io.values[sd("timer")] is True

    # Pumpe verliert ihren Plan: Kopie aus der App zurückschreiben
    ctl.io.values[sd("slots")] = "[]"
    assert c.post("/api/pump/device-schedule/resume").status_code == 422
    d = c.post("/api/pump/device-schedule/restore").json()
    assert d["device"]["count"] == 5

    # zurück zur App: Zeitplan der Pumpe aus, Strömung bleibt, wie sie eben war (Sine 60 % um 11:17)
    d = c.put("/api/pump/schedule-source", json={"source": "app"}).json()
    assert d["source"] == "app" and ctl.io.values[sd("timer")] is False
    assert ctl.io.values[sd("flow")] == 60 and ctl.io.values[sd("mode")] == 1

    events = c.get("/api/log/events", params={"range": "24h", "device": "pump_timer"}).json()
    assert events[0]["name"] == "Zeitplan der Pumpe" and events[0]["on"] is False and events[0]["user"] == "admin"


def test_api_leerer_plan(api):  # noqa: ANN001
    from app.controls import get_controls

    get_controls().io.values[sd("slots")] = "[]"
    r = api.put("/api/pump/schedule-source", json={"source": "pump"})
    assert r.status_code == 422 and "steht nichts" in r.json()["detail"]
    r = api.post("/api/pump/device-schedule/resume")
    assert r.status_code == 409 and "nicht gewählt" in r.json()["detail"]


def test_api_ohne_smartdrift(make_config):  # noqa: ANN001
    make_config()
    from app.main import app

    with TestClient(app) as c:
        d = c.get("/api/pump/schedules").json()
        assert d["source"] == "app" and d["device"] is None and d["pump"]["interface"] == "analog"


def test_urlaubsbericht_meldet_ausgeschalteten_zeitplan(pump):  # noqa: ANN001
    ctl, sched = pump
    from app import api_vacation

    async def scenario() -> None:
        await ctl.refresh()
        sched.set_source("pump")
        await sched.tick_pump()
        await ctl.refresh()
        assert not any("Zeitplan der Pumpe" in p for p in api_vacation.device_issues())
        ctl.io.values[sd("timer")] = False
        await ctl.refresh()
        assert any("Zeitplan der Pumpe ist aus" in p for p in api_vacation.device_issues())

    asyncio.run(scenario())


def test_override_ende_ohne_naechsten_wechsel(pump):  # noqa: ANN001
    """Ein Plan, der ganztags gleich ist: von Hand übersteuert bis Mitternacht."""
    ctl, sched = pump

    async def scenario() -> None:
        ctl.io.values[sd("slots")] = json.dumps([{"start": "00:00", "end": "24:00", "mode": "constant", "flow": 50}])
        await ctl.refresh()
        sched.set_source("pump")
        await sched.tick_pump()
        await ctl.set_speed(70)
        assert sched.dev_override_until == datetime.combine(NOW.date() + timedelta(days=1), datetime.min.time())

    asyncio.run(scenario())
