"""Strömungspumpe über den ioBroker-Adapter aquamedic-smartdrift (2.28.0): Einstellungen, Lesen, Schreiben, 30-%-
Untergrenze, Zusammenspiel mit Pumpenplan, Szenen, Wasserwechsel/Fütterung, Push-Alarme und Einstellungsseite."""
from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import smartdrift
from app.config import PumpCfg

from .test_scenes import fast

INST = "aquamedic-smartdrift.0"


def sd(name: str) -> str:
    return f"{INST}.{smartdrift.STATES[name]}"


@pytest.fixture
def ctl(make_config, monkeypatch):  # noqa: ANN001, ANN201
    """Demo mit simuliertem SmartDrift-Adapter (läuft an, 60 %)."""
    make_config({"pump": {"interface": "smartdrift", "smartdrift_instance": INST}})
    fast(monkeypatch)
    from app.controls import get_controls

    return get_controls()


# ------------------------------------------------------------------ Einstellungen
def test_config_ansteuerung():
    assert PumpCfg(speed_id="shelly.0.x.Brightness").interface == "analog"   # bestehende Einstellungen bleiben gültig
    with pytest.raises(ValidationError, match="speed_id"):
        PumpCfg()
    p = PumpCfg(interface="smartdrift")
    assert p.smartdrift_instance == INST and p.floor == 30
    with pytest.raises(ValidationError, match="Adapter-Instanz"):
        PumpCfg(interface="smartdrift", smartdrift_instance="aquamedic-smartdrift")
    with pytest.raises(ValidationError, match="mindestens 30"):
        PumpCfg(interface="smartdrift", feeding_percent=20)
    assert PumpCfg(interface="smartdrift", feeding_percent=0, waterchange_percent=30).feeding_percent == 0
    with pytest.raises(ValidationError):
        PumpCfg(interface="rs485", speed_id="x")


def test_clamp():
    analog = PumpCfg(speed_id="x", speed_max=90)
    assert [analog.clamp(v) for v in (0, 10, 29, 95)] == [0, 10, 29, 90]
    drift = PumpCfg(interface="smartdrift", speed_max=90)
    assert [drift.clamp(v) for v in (0, 0.4, 1, 10, 29, 30, 55.6, 95)] == [0, 0, 30, 30, 30, 30, 56, 90]


# ------------------------------------------------------------------ Status und Befehle
def status(**kw) -> smartdrift.Status:  # noqa: ANN003
    base = {"found": True, "connected": True, "power": True, "flow": 60.0}
    return smartdrift.Status(**{**base, **kw})


def test_status_leistung():
    assert status().speed == 60
    assert status(power=False).speed == 0
    assert status(feed=True).speed == 0                          # Futterpause der Pumpe: steht
    assert status(timer=True, auto_mode=2, auto_flow=45).speed == 45  # eigener Zeitplan gilt
    assert status(timer=True, auto_mode=0, auto_flow=45).speed == 0
    assert status(timer=True, auto_mode=5, auto_flow=45).speed == 0
    assert status(connected=False).speed is None
    st = smartdrift.parse({"connection": {"val": "true"}, "power": {"val": True}, "flow": {"val": "55"},
                           "timer": {"val": False}, "feed": None, "auto_mode": {"val": 0}, "auto_flow": {"val": 0},
                           "faults": {"val": "dryRun, lockedRotor"}, "program": {"val": ""}})
    assert st.found and st.connected and st.speed == 55 and st.faults == ["dryRun", "lockedRotor"]
    assert st.view()["faults"] == ["Trockenlauf", "Rotor blockiert"] and st.view()["program"] is None
    missing = smartdrift.parse({})
    assert not missing.found and missing.speed is None


def test_befehle():
    c = smartdrift.commands
    assert c(status(), 60) == []
    assert c(status(), 75) == [("control.flow", 75)]
    assert c(status(), 0) == [("control.power", False)]
    assert c(status(power=False), 0) == []
    assert c(status(power=False), 50) == [("control.power", True), ("control.flow", 50)]
    assert c(status(power=False), 60) == [("control.power", True)]   # Leistung stimmt schon
    assert c(status(feed=True), 60) == [("control.feed", False)]
    # Eigener Zeitplan: ausschalten und die Leistung immer schreiben (die Pumpe behält sonst die des Zeitplans)
    assert c(status(timer=True, auto_flow=60), 60) == [("control.timer", False), ("control.flow", 60)]
    # … und Modus/Frequenz so, wie sie gerade aus dem Zeitplan kamen (2.31.0, sonst springen sie auf die manuellen)
    st = status(timer=True, auto_mode=3, auto_flow=70, auto_frequency=50, mode=1, frequency=40)
    assert c(st, 50) == [("control.timer", False), ("control.flow", 50), ("control.mode", 2), ("control.frequency", 50)]
    smartdrift.assume(st, 50)
    assert (st.timer, st.flow, st.mode, st.frequency) == (False, 50.0, 2, 50.0)
    assert c(status(timer=True, power=True), 0) == [("control.timer", False), ("control.power", False)]
    assert c(status(power=None, flow=None), 40) == [("control.power", True), ("control.flow", 40)]


# ------------------------------------------------------------------ Steuerung (Demo-Adapter)
def test_lesen_und_schalten(ctl):  # noqa: ANN001
    async def scenario() -> None:
        await ctl.refresh()
        assert ctl.pump_speed == 60
        snap = ctl.snapshot()["pump"]
        assert snap["interface"] == "smartdrift" and snap["floor"] == 30
        assert snap["device"]["connected"] is True and snap["device"]["faults"] == [] and snap["device"]["instance"] == INST

        assert await ctl.set_speed(20) == 30                       # unter 30 %: läuft mit 30 %
        await ctl.refresh()
        assert ctl.pump_speed == 30 and ctl.io.values[sd("flow")] == 30

        await ctl.set_speed(0)                                     # 0 %: Pumpe aus, Leistung bleibt gespeichert
        await ctl.refresh()
        assert ctl.pump_speed == 0 and ctl.io.values[sd("power")] is False and ctl.io.values[sd("flow")] == 30

        await ctl.set_speed(80)
        await ctl.refresh()
        assert ctl.pump_speed == 80 and ctl.io.values[sd("power")] is True

        # Zeitplan der Pumpe läuft: die App zeigt dessen Leistung und schaltet ihn beim Setzen aus
        ctl.io.values.update({sd("timer"): True, sd("auto_mode"): 1, sd("auto_flow"): 45})
        await ctl.refresh()
        assert ctl.pump_speed == 45 and ctl.snapshot()["pump"]["device"]["timer"] is True
        await ctl.set_speed(70)
        await ctl.refresh()
        assert ctl.pump_speed == 70 and ctl.io.values[sd("timer")] is False

        # Futterpause der Pumpe (stoppt sie): die App beendet sie beim Einschalten
        ctl.io.values[sd("feed")] = True
        await ctl.refresh()
        assert ctl.pump_speed == 0
        await ctl.set_speed(50)
        await ctl.refresh()
        assert ctl.pump_speed == 50 and ctl.io.values[sd("feed")] is False

    asyncio.run(scenario())


def test_nicht_verbunden(ctl):  # noqa: ANN001
    from app.controls import Unavailable

    async def scenario() -> None:
        ctl.io.values[sd("connection")] = False
        await ctl.refresh()
        assert ctl.pump_speed is None and ctl.snapshot()["pump"]["device"]["connected"] is False
        with pytest.raises(Unavailable, match="nicht verbunden"):
            await ctl.set_speed(50)
        assert ctl.io.values[sd("flow")] == 60                     # nichts geschrieben

    asyncio.run(scenario())


def test_api_meldet_fehlende_verbindung(make_config, monkeypatch):  # noqa: ANN001
    make_config({"auth": {"mode": "users"}, "pump": {"interface": "smartdrift"}}, AQUARIUM_SECRET_KEY="test-schluessel")
    fast(monkeypatch)
    from app.controls import get_controls
    from app.main import app

    from .test_users import PASSWORT, login

    with TestClient(app) as c:
        h = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=h).status_code == 200
        r = c.post("/api/pump/speed", json={"percent": 10}, headers=h)
        assert r.status_code == 200 and r.json()["pump"]["speed"] == 30
        get_controls().io.values[sd("connection")] = False
        asyncio.run(get_controls().refresh())
        r = c.post("/api/pump/speed", json={"percent": 50}, headers=h)
        assert r.status_code == 409 and "nicht verbunden" in r.json()["detail"]

        # Einstellungen: Adapter prüfen und umschalten (Neustart nötig)
        assert c.post("/api/settings/test-smartdrift", json={"instance": INST}, headers=h).json() == {"ok": True, "demo": True}
        assert c.post("/api/settings/test-smartdrift", json={"instance": "falsch"}, headers=h).json()["ok"] is False
        pump = c.get("/api/settings", headers=h).json()["sections"]["pump"]
        assert pump["interface"] == "smartdrift" and pump["smartdrift_instance"] == INST
        r = c.put("/api/settings/pump", json={"value": {**pump, "interface": "analog", "speed_id": ""}}, headers=h)
        assert r.status_code == 422
        r = c.put("/api/settings/pump", json={"value": {**pump, "interface": "analog", "speed_id": "shelly.0.x.Brightness"}}, headers=h)
        assert r.status_code == 200 and r.json()["restart_required"] is True


def test_adapter_test_liest_instanz(make_config):  # noqa: ANN001
    """Ohne Demo: die Einstellungsseite liest die Datenpunkte der Instanz über ioBroker."""
    make_config({"app": {"demo": False}, "auth": {"mode": "users"}}, AQUARIUM_SECRET_KEY="test-schluessel")
    from app import api_settings

    states = {sd("connection"): {"val": True}, sd("power"): {"val": True}, sd("flow"): {"val": 40},
              sd("faults"): {"val": "dryRun"}}

    async def get_many(ids):  # noqa: ANN001, ANN202
        return {i: states.get(i) for i in ids}, True

    io = SimpleNamespace(get_many=get_many)
    api_settings.get_controls = lambda: SimpleNamespace(io=io)  # type: ignore[assignment]
    try:
        r = asyncio.run(api_settings.test_smartdrift(api_settings.SmartDriftTest(instance=INST)))
        assert r["ok"] is True and r["speed"] == 40 and r["faults"] == ["Trockenlauf"]
        states[sd("connection")] = {"val": False}
        r = asyncio.run(api_settings.test_smartdrift(api_settings.SmartDriftTest(instance=INST)))
        assert r["ok"] is False and "nicht mit der Pumpe verbunden" in r["error"]
        states.clear()
        r = asyncio.run(api_settings.test_smartdrift(api_settings.SmartDriftTest(instance=INST)))
        assert r["ok"] is False and "nicht gefunden" in r["error"]
    finally:
        from app import controls

        api_settings.get_controls = controls.get_controls  # type: ignore[assignment]


# ------------------------------------------------------------------ Pumpenplan, Szenen, Wasserwechsel/Fütterung
def test_pumpenplan_unter_30_prozent(ctl):  # noqa: ANN001
    """Ein Plan mit 20 % (z. B. aus der Zeit mit 0–10 V) setzt die Pumpe einmal auf 30 % und schreibt danach nicht
    bei jedem Durchlauf erneut."""
    from app.db import PumpProfile, PumpStep, session
    from app.schedules import get_scheduler

    with session() as s:
        s.add(PumpProfile(name="Nacht", enabled=True, days="0,1,2,3,4,5,6", steps=[PumpStep(time="00:00", percent=20)]))
    sched = get_scheduler()
    writes: list[tuple[str, object]] = []
    orig = ctl.io.set

    async def spy(state_id, value, ack=False):  # noqa: ANN001, ANN202
        writes.append((state_id, value))
        await orig(state_id, value, ack)

    ctl.io.set = spy

    async def scenario() -> None:
        await ctl.refresh()
        await sched.tick_pump()
        await ctl.refresh()
        assert ctl.pump_speed == 30 and sched.pump_status["desired"] == 30
        assert writes == [(sd("flow"), 30)]
        await sched.tick_pump()
        await ctl.refresh()
        await sched.tick_pump()
        assert writes == [(sd("flow"), 30)] and not sched.pump_override

    asyncio.run(scenario())


def test_pumpenplan_api_lehnt_unter_30_ab(make_config, monkeypatch):  # noqa: ANN001
    make_config({"auth": {"mode": "users"}, "pump": {"interface": "smartdrift"}}, AQUARIUM_SECRET_KEY="test-schluessel")
    fast(monkeypatch)
    from app.main import app

    from .test_users import PASSWORT, login

    with TestClient(app) as c:
        h = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=h).status_code == 200
        body = {"name": "Tag", "enabled": True, "days": [0, 1, 2, 3, 4, 5, 6],
                "steps": [{"time": "08:00", "percent": 60}, {"time": "22:00", "percent": 20}]}
        r = c.post("/api/pump/schedules", json=body, headers=h)
        assert r.status_code == 422 and "22:00 = 20 %" in r.json()["detail"]
        body["steps"][1]["percent"] = 0
        assert c.post("/api/pump/schedules", json=body, headers=h).status_code == 201
        assert c.get("/api/pump/schedules", headers=h).json()["pump"]["floor"] == 30
        assert c.get("/api/scenes", headers=h).json()["targets"]["pump"]["floor"] == 30


def test_szene_mit_dauer(ctl):  # noqa: ANN001
    """Szene setzt 20 % (gespeichert als 30 %), am Ende kommt der vorherige Wert zurück."""
    from app import scenes
    from app.db import Scene, session

    acts = scenes.validate_actions([{"type": "pump", "percent": 20}])
    assert acts == [{"type": "pump", "percent": 30}]
    with session() as s:
        sc = Scene(name="Ruhe", icon="scene", actions=json.dumps(acts), duration_min=5)
        s.add(sc)
        s.flush()
        sid = sc.id

    async def scenario() -> None:
        await ctl.refresh()
        assert (await scenes.run(sid, user="admin"))["errors"] == []
        await ctl.refresh()
        assert ctl.pump_speed == 30 and "pump" in scenes.held()
        await scenes.stop(sid, user="admin")
        await ctl.refresh()
        assert ctl.pump_speed == 60

    asyncio.run(scenario())


def test_szene_meldet_fehlende_verbindung(ctl):  # noqa: ANN001
    from app import scenes

    async def scenario() -> None:
        ctl.io.values[sd("connection")] = False
        await ctl.refresh()
        errors = await scenes._apply([{"type": "pump", "percent": 50}], "admin", "Test")
        assert errors and "nicht verbunden" in errors[0]["error"]

    asyncio.run(scenario())


def test_fuetterung_schaltet_pumpe_aus_und_zurueck(make_config, monkeypatch):  # noqa: ANN001
    make_config({"pump": {"interface": "smartdrift", "feeding_percent": 0, "waterchange_percent": 30}})
    fast(monkeypatch)
    from app import modes
    from app.controls import get_controls

    async def scenario() -> None:
        ctl = get_controls()
        ctl.on_change = lambda k, o, s, u=None: modes.note_change(k, o, s, u)
        await ctl.refresh()
        await ctl.feeding(True, user="pfleger")
        await modes.settle()
        await ctl.refresh()
        assert ctl.pump_speed == 0 and ctl.io.values[sd("power")] is False and modes.reason("pump") == "feeding"
        await ctl.feeding(False, user="pfleger")
        await modes.settle()
        await ctl.refresh()
        assert ctl.pump_speed == 60 and ctl.io.values[sd("power")] is True and modes.reason("pump") is None

        await ctl.waterchange(True, user="pfleger")
        await modes.settle()
        await ctl.refresh()
        assert ctl.pump_speed == 30
        await ctl.waterchange(False, user="pfleger")
        await modes.settle()
        await ctl.refresh()
        assert ctl.pump_speed == 60

    asyncio.run(scenario())


def test_modus_wartet_auf_verbindung(make_config, monkeypatch):  # noqa: ANN001
    """Ist die Pumpe beim Start der Fütterung nicht verbunden, holt der Takt das Ausschalten nach."""
    make_config({"pump": {"interface": "smartdrift", "feeding_percent": 0}})
    fast(monkeypatch)
    from app import modes
    from app.controls import get_controls

    async def scenario() -> None:
        ctl = get_controls()
        ctl.on_change = lambda k, o, s, u=None: modes.note_change(k, o, s, u)
        ctl.io.values[sd("connection")] = False
        await ctl.refresh()
        await ctl.feeding(True, user="pfleger")
        await modes.settle()
        assert ctl.io.values[sd("power")] is True                  # noch nicht geschaltet
        ctl.io.values[sd("connection")] = True
        await ctl.refresh()
        await modes.tick()
        await ctl.refresh()
        assert ctl.pump_speed == 0

    asyncio.run(scenario())


# ------------------------------------------------------------------ Push-Alarme
@pytest.fixture
def alarms(make_config, monkeypatch):  # noqa: ANN001, ANN201
    make_config({"notifications": {"connection_after_min": 10}, "pump": {"interface": "smartdrift", "name": "Drift"}})
    from app import api_water, notifier, push, temperature

    clock = [1_000_000.0]
    prov = SimpleNamespace(last=lambda: (int(clock[0] * 1000), 25.5))
    dev = status()
    ctl = SimpleNamespace(io_ok=True, updated=clock[0], wc_active=False, wc_changed=None, pump_device=dev)
    sent: list[tuple[str, str, str]] = []

    async def send_all(title, body, tag="aquarium", url="/", **_):  # noqa: ANN001, ANN202
        sent.append((tag, *(x() if callable(x) else x for x in (title, body))))
        return 1

    async def reminders():  # noqa: ANN202
        return {"alerts": [], "items": []}

    async def nothing() -> None:
        return None

    monkeypatch.setattr(temperature, "get_provider", lambda: prov)
    monkeypatch.setattr(notifier, "get_controls", lambda: ctl)
    monkeypatch.setattr(push, "subscription_count", lambda *a, **k: 1)
    monkeypatch.setattr(push, "send_all", send_all)
    monkeypatch.setattr(api_water, "reminders", reminders)
    monkeypatch.setattr(notifier.time, "time", lambda: clock[0])
    n = notifier.Notifier()
    n.maintenance_due = nothing  # type: ignore[method-assign]
    n.digest = nothing  # type: ignore[method-assign]

    def run(advance_s: float = 60) -> list[tuple[str, str, str]]:
        clock[0] += advance_s
        before = len(sent)
        asyncio.run(n.tick())
        return sent[before:]

    return SimpleNamespace(run=run, ctl=ctl, dev=dev)


def test_alarm_bei_fehler_und_entwarnung(alarms):  # noqa: ANN001
    assert alarms.run() == []
    alarms.dev.faults = ["dryRun"]
    msgs = alarms.run()
    assert msgs == [("pump:fault", "Strömungspumpe meldet Fehler", "Drift meldet: Trockenlauf. Bitte die Pumpe prüfen.")]
    assert alarms.run() == []
    alarms.dev.connected = False                                    # ohne Verbindung: Fehlerzustand unbekannt
    assert alarms.run() == []
    alarms.dev.connected, alarms.dev.faults = True, []
    assert [m[:2] for m in alarms.run()] == [("pump:fault", "Strömungspumpe wieder in Ordnung")]


def test_alarm_ohne_verbindung(alarms):  # noqa: ANN001
    alarms.dev.connected = False
    assert alarms.run() == []
    assert alarms.run(9 * 60) == []                                 # erst nach connection_after_min
    msgs = alarms.run(2 * 60)
    assert [m[:2] for m in msgs] == [("pump:offline", "Strömungspumpe nicht verbunden")] and INST in msgs[0][2]
    alarms.ctl.io_ok = False                                        # ioBroker weg: keine falsche Entwarnung
    assert [m[0] for m in alarms.run()] == []
    alarms.ctl.io_ok, alarms.dev.connected = True, True
    assert [m[:2] for m in alarms.run()] == [("pump:offline", "Strömungspumpe wieder verbunden")]
    alarms.dev.found, alarms.dev.connected = False, False
    alarms.run()
    msgs = alarms.run(11 * 60)
    assert "nicht gefunden" in msgs[0][2]


# ------------------------------------------------------------------ 2.30.0: Modus, Frequenz, Spülen
def rinse_events(ctl) -> list[tuple[bool, str, str | None]]:  # noqa: ANN001
    return [(e["on"], e["source"], e.get("user")) for e in ctl.store.events if e["device"] == "rinse"]


def test_status_modus_frequenz_und_programm():
    st = smartdrift.parse({"connection": {"val": True}, "power": {"val": True}, "flow": {"val": 60},
                           "mode": {"val": "2"}, "frequency": {"val": 35}, "program": {"val": "rinse"},
                           "ends_at": {"val": 1_700_000_000_000},
                           "saved": {"val": json.dumps({"program": "rinse", "endsAt": 1, "saved": {
                               "power": True, "mode": 1, "flow": 55, "frequency": 20, "timer": False}})}})
    v = st.view()
    assert v["mode"] == "random" and v["frequency"] == 35 and v["program_key"] == "rinse" and v["program"] == "Spülen"
    assert v["ends_at"] == 1_700_000_000_000
    assert v["restore"] == {"power": True, "mode": "sine", "flow": 55, "frequency": 20}
    # eigener Zeitplan der Pumpe: dessen Modus (schedule.mode zählt ab 1) und Frequenz
    assert status(mode=0, frequency=40, timer=True, auto_mode=4, auto_frequency=10).view()["mode"] == "constant"
    assert status(mode=0, frequency=40, timer=True, auto_mode=4, auto_frequency=10).view()["frequency"] == 10
    assert status(mode=0, timer=True, auto_mode=0).view()["mode"] == "classic"     # Zeitplan hält sie an
    assert status(mode=7).view()["mode"] is None
    idle = status(mode=0, frequency=40, ends_at=0)
    assert idle.view()["program_key"] is None and idle.view()["ends_at"] is None and idle.view()["restore"] is None
    assert smartdrift.parse({"saved": {"val": "kaputt"}, "connection": {"val": True}}).saved is None


def test_befehle_modus_und_frequenz():
    w = smartdrift.wave_commands
    assert w(status(mode=0, frequency=40), 1) == [("control.mode", 1)]
    assert w(status(mode=1, frequency=40), 1, 40) == []
    assert w(status(mode=1, frequency=40), None, 20) == [("control.frequency", 20)]
    # eigener Zeitplan: aus, danach alles so, wie es angezeigt war (mit der neuen Einstellung)
    st = status(mode=0, frequency=40, timer=True, auto_mode=3, auto_flow=45, auto_frequency=25)
    assert w(st, None, 60) == [("control.timer", False), ("control.flow", 45), ("control.mode", 2), ("control.frequency", 60)]
    stopped = status(mode=0, frequency=40, timer=True, auto_mode=0, auto_flow=0, auto_frequency=3)
    assert w(stopped, 3) == [("control.timer", False), ("control.power", False), ("control.mode", 3), ("control.frequency", 5)]
    smartdrift.assume_wave(st, None, 60)
    assert (st.timer, st.mode, st.frequency, st.flow, st.speed) == (False, 2, 60, 45, 45)
    assert [smartdrift.clamp_frequency(v) for v in (0, 4.6, 5, 33.4, 120)] == [5, 5, 5, 33, 100]


def test_spuel_einstellungen_aus_der_instanz():
    rs = smartdrift.rinse_settings
    assert rs({"native": {"rinseFlow": 80, "rinseMinutes": 20}}) == {"flow": 80, "minutes": 20}
    assert rs({"native": {"rinseFlow": "x", "rinseMinutes": 999}}) == {"flow": 75, "minutes": 15}   # wie der Adapter
    assert rs({"native": {"rinseFlow": 10, "rinseMinutes": 1}}) == {"flow": 30, "minutes": 1}       # Pumpe hebt auf 30 %
    assert rs({"native": None}) is None and rs(None) is None
    assert smartdrift.adapter_object(INST) == "system.adapter." + INST


def test_modus_und_frequenz_setzen(ctl):  # noqa: ANN001
    async def scenario() -> None:
        await ctl.refresh()
        d = ctl.snapshot()["pump"]["device"]
        assert (d["mode"], d["frequency"], d["rinse"]) == ("classic", 40, {"flow": 75, "minutes": 15})
        await ctl.set_wave(mode=1)
        await ctl.set_wave(frequency=2)                       # unter 5 %: läuft mit 5 %
        await ctl.refresh()
        assert ctl.io.values[sd("mode")] == 1 and ctl.io.values[sd("frequency")] == 5 and ctl.pump_speed == 60
        # eigener Zeitplan der Pumpe läuft: wird ausgeschaltet, Leistung und Frequenz bleiben wie angezeigt
        ctl.io.values.update({sd("timer"): True, sd("auto_mode"): 4, sd("auto_flow"): 45, sd("auto_frequency"): 25})
        await ctl.refresh()
        assert ctl.snapshot()["pump"]["device"]["mode"] == "constant" and ctl.pump_speed == 45
        await ctl.set_wave(mode=2)
        await ctl.refresh()
        assert ctl.io.values[sd("timer")] is False and ctl.pump_speed == 45
        assert (ctl.io.values[sd("mode")], ctl.io.values[sd("frequency")]) == (2, 25)

    asyncio.run(scenario())


def test_spuelen_starten_sperren_beenden(ctl):  # noqa: ANN001
    from app.controls import Unavailable

    async def scenario() -> None:
        await ctl.refresh()
        await ctl.set_wave(mode=1, frequency=30)
        await ctl.refresh()
        assert await ctl.rinse(True, user="pfleger") is True
        assert await ctl.rinse(True, user="pfleger") is False       # läuft schon
        d = ctl.snapshot()["pump"]["device"]
        assert d["program_key"] == "rinse" and d["mode"] == "constant" and ctl.pump_speed == 75 and d["ends_at"]
        assert d["restore"] == {"power": True, "mode": "sine", "flow": 60, "frequency": 30}
        assert ctl.pump_program() == "rinse"
        with pytest.raises(Unavailable, match="Spülen läuft"):
            await ctl.set_speed(40)
        with pytest.raises(Unavailable, match="Spülen läuft"):
            await ctl.set_wave(mode=0)
        assert await ctl.rinse(False, user="pfleger") is True
        assert ctl.pump_program() is None and ctl.pump_speed == 60
        assert (ctl.io.values[sd("mode")], ctl.io.values[sd("frequency")]) == (1, 30)
        assert await ctl.rinse(False) is False                       # läuft nicht
        assert rinse_events(ctl) == [(True, "app", "pfleger"), (False, "app", "pfleger")]

        # Ende nach Ablauf: der Adapter stellt zurück, im Protokoll dieselbe Quelle wie beim Start
        await ctl.rinse(True, user="pfleger")
        ctl.io.values[sd("ends_at")] = int(time.time() * 1000) + 5000  # gleich vorbei
        await ctl.refresh()
        ctl.io.values[sd("ends_at")] = 1                               # vorbei
        await ctl.refresh()
        assert ctl.pump_program() is None and ctl.pump_speed == 60
        assert rinse_events(ctl)[-1] == (False, "app", None)
        # in ioBroker gestartet und vorzeitig beendet: „extern“
        await ctl.io.set(sd("program").replace("active", "rinse"), True)
        await ctl.refresh()
        await ctl.io.set(sd("program").replace("active", "rinse"), False)
        await ctl.refresh()
        assert rinse_events(ctl)[-2:] == [(True, "extern", None), (False, "extern", None)]
        assert ctl.names()["rinse"] == "Spülen"

    asyncio.run(scenario())


def test_spuelen_nicht_waehrend_fuetterung(make_config, monkeypatch):  # noqa: ANN001
    make_config({"pump": {"interface": "smartdrift", "feeding_percent": 0}})
    fast(monkeypatch)
    from app import modes
    from app.controls import Unavailable, get_controls

    async def scenario() -> None:
        ctl = get_controls()
        ctl.on_change = lambda k, o, s, u=None: modes.note_change(k, o, s, u)
        await ctl.refresh()
        await ctl.feeding(True, user="pfleger")
        await modes.settle()
        with pytest.raises(Unavailable, match="Fütterung"):
            await ctl.rinse(True)
        await ctl.feeding(False, user="pfleger")
        await modes.settle()

    asyncio.run(scenario())


def test_fuetterung_beendet_spuelen(make_config, monkeypatch):  # noqa: ANN001
    """Fütterung startet während des Spülens: Spülen endet zuerst, gemerkt wird der Zustand von davor."""
    make_config({"pump": {"interface": "smartdrift", "feeding_percent": 0}})
    fast(monkeypatch)
    from app import modes
    from app.controls import get_controls

    async def scenario() -> None:
        ctl = get_controls()
        ctl.on_change = lambda k, o, s, u=None: modes.note_change(k, o, s, u)
        await ctl.refresh()
        await ctl.rinse(True, user="pfleger")
        assert ctl.pump_speed == 75
        await ctl.feeding(True, user="pfleger")
        await modes.settle()
        await ctl.refresh()
        assert ctl.pump_program() is None and ctl.pump_speed == 0
        await ctl.feeding(False, user="pfleger")
        await modes.settle()
        await ctl.refresh()
        assert ctl.pump_speed == 60 and ctl.io.values[sd("mode")] == 0
        assert [e[0] for e in rinse_events(ctl)] == [True, False]

    asyncio.run(scenario())


def test_szene_beendet_spuelen(ctl):  # noqa: ANN001
    from app import scenes
    from app.db import Scene, session

    with session() as s:
        sc = Scene(name="Ruhe", icon="scene", actions=json.dumps([{"type": "pump", "percent": 40}]), duration_min=5)
        s.add(sc)
        s.flush()
        sid = sc.id

    async def scenario() -> None:
        await ctl.refresh()
        await ctl.rinse(True, user="admin")
        assert (await scenes.run(sid, user="admin"))["errors"] == []
        await ctl.refresh()
        assert ctl.pump_program() is None and ctl.pump_speed == 40
        await scenes.stop(sid, user="admin")
        await ctl.refresh()
        assert ctl.pump_speed == 60                                  # Zustand vor dem Spülen

    asyncio.run(scenario())


def test_pumpenplan_wartet_waehrend_spuelen(ctl):  # noqa: ANN001
    from app.db import PumpProfile, PumpStep, session
    from app.schedules import get_scheduler

    with session() as s:
        s.add(PumpProfile(name="Tag", enabled=True, days="0,1,2,3,4,5,6", steps=[PumpStep(time="00:00", percent=40)]))
    sched = get_scheduler()

    async def scenario() -> None:
        await ctl.refresh()
        await ctl.rinse(True, user="admin")
        await sched.tick_pump()
        await ctl.refresh()
        assert ctl.pump_speed == 75 and not sched.pump_override       # wartet, Wechsel zählt nicht als „von Hand“
        await ctl.rinse(False, user="admin")
        await sched.tick_pump()
        await ctl.refresh()
        assert ctl.pump_speed == 40 and not sched.pump_override

    asyncio.run(scenario())


def test_api_modus_frequenz_spuelen(make_config, monkeypatch):  # noqa: ANN001
    make_config({"auth": {"mode": "users"}, "pump": {"interface": "smartdrift"}}, AQUARIUM_SECRET_KEY="test-schluessel")
    fast(monkeypatch)
    from app.main import app

    from .test_users import PASSWORT, login

    with TestClient(app) as c:
        h = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=h).status_code == 200
        r = c.post("/api/pump/wave", json={"mode": 2, "frequency": 70}, headers=h)
        assert r.status_code == 200
        d = r.json()["pump"]["device"]
        assert (d["mode"], d["frequency"]) == ("random", 70)
        assert c.post("/api/pump/wave", json={}, headers=h).status_code == 422
        assert c.post("/api/pump/wave", json={"mode": 4}, headers=h).status_code == 422
        r = c.post("/api/pump/rinse", json={"start": True}, headers=h)
        assert r.status_code == 200 and r.json()["pump"]["device"]["program_key"] == "rinse"
        r = c.post("/api/pump/speed", json={"percent": 50}, headers=h)
        assert r.status_code == 409 and "Spülen läuft" in r.json()["detail"]
        assert c.post("/api/pump/wave", json={"mode": 0}, headers=h).status_code == 409
        r = c.post("/api/pump/rinse", json={"start": False}, headers=h)
        assert r.status_code == 200 and r.json()["pump"]["device"]["program_key"] is None
        assert r.json()["pump"]["device"]["mode"] == "random"
        events = c.get("/api/log/events", params={"range": "24h", "device": "rinse"}, headers=h).json()
        assert [(e["on"], e["user"], e["name"]) for e in events] == [(False, "admin", "Spülen"), (True, "admin", "Spülen")]


def test_api_ohne_smartdrift(make_config):  # noqa: ANN001
    make_config()
    from app.main import app

    with TestClient(app) as c:
        assert c.post("/api/pump/wave", json={"mode": 1}).status_code in (400, 403)
        assert "rinse" not in __import__("app.controls", fromlist=["get_controls"]).get_controls().names()
