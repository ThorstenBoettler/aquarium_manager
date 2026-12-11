"""Fütterung und Wasserwechsel ohne ioBroker-Skript (2.24.0): die App setzt Aktiv-Status, Trigger und Restzeit selbst,
beendet die Fütterung nach der eingestellten Dauer und reagiert auf den Trigger aus ioBroker."""
from __future__ import annotations

import asyncio
import time

import pytest

from .test_modes import DEVICES, on
from .test_scenes import fast

FEED = {"trigger_id": "demo.feed.trigger", "active_id": "demo.feed.active", "remaining_id": "demo.feed.remaining",
        "managed": True, "duration_min": 10}
WC = {"trigger_id": "demo.wc.trigger", "active_id": "demo.wc.active", "managed": True}


def _setup(make_config, monkeypatch, feeding=FEED, waterchange=WC):  # noqa: ANN001, ANN202
    make_config({"devices": DEVICES, "pump": {"speed_id": "demo.pump", "feeding_percent": 0},
                 "feeding": feeding, "waterchange": waterchange})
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
        ctl.io.values[f"demo.{key}"] = key not in ("heater", "co2")
    return ctl


@pytest.fixture
def env(make_config, monkeypatch):  # noqa: ANN001, ANN201
    return _setup(make_config, monkeypatch)


def io(ctl, state_id: str):  # noqa: ANN001, ANN201
    return ctl.io.values.get(state_id)


async def settle(ctl) -> None:  # noqa: ANN001
    from app import modes

    await modes.settle()


def last_log(ctl, device: str) -> dict:  # noqa: ANN001
    return [e for e in ctl.store.events if e["device"] == device][-1]


def test_fuetterung_laeuft_und_endet_von_selbst(env):  # noqa: ANN001
    from app import mode_runner

    async def scenario() -> None:
        ctl = env
        await ctl.refresh()
        assert ctl.feed_active is False and io(ctl, "demo.feed.trigger") is False
        assert await ctl.feeding(True, user="pfleger")
        await settle(ctl)
        # Die App setzt die Datenpunkte selbst, wie vorher das Skript
        assert ctl.feed_active is True and io(ctl, "demo.feed.active") is True and io(ctl, "demo.feed.trigger") is True
        assert 595 <= io(ctl, "demo.feed.remaining") <= 600 and 595 <= ctl.snapshot()["feeding"]["remaining_s"] <= 600
        assert on(ctl)["filter"] is False and on(ctl)["pump"] == 0  # Geräte wie in 2.23.0
        assert last_log(ctl, "feeding")["source"] == "app" and last_log(ctl, "feeding")["user"] == "pfleger"
        assert not await ctl.feeding(True)  # läuft bereits

        # Zeit abgelaufen: alles zurück
        mode_runner._state["runs"]["feeding"]["until"] = time.time() - 1
        await ctl.refresh()
        await settle(ctl)
        assert ctl.feed_active is False and ctl.feed_remaining == 0
        assert io(ctl, "demo.feed.active") is False and io(ctl, "demo.feed.trigger") is False
        assert io(ctl, "demo.feed.remaining") == 0
        assert on(ctl)["filter"] is True and on(ctl)["pump"] == 60
        ev = last_log(ctl, "feeding")
        assert ev["on"] is False and ev["source"] == "app" and "user" not in ev

    asyncio.run(scenario())


def test_dauer_aus_den_einstellungen(make_config, monkeypatch):  # noqa: ANN001
    ctl = _setup(make_config, monkeypatch, feeding={**FEED, "duration_min": 3})

    async def scenario() -> None:
        await ctl.feeding(True)
        assert 175 <= ctl.feed_remaining <= 180

    asyncio.run(scenario())


def test_abbrechen_per_knopf(env):  # noqa: ANN001
    async def scenario() -> None:
        ctl = env
        await ctl.feeding(True)
        await settle(ctl)
        assert await ctl.feeding(False, user="pfleger")
        await settle(ctl)
        assert ctl.feed_active is False and io(ctl, "demo.feed.trigger") is False and io(ctl, "demo.feed.remaining") == 0
        assert on(ctl)["pump"] == 60
        assert not await ctl.feeding(False)

    asyncio.run(scenario())


def test_trigger_aus_iobroker(env):  # noqa: ANN001
    from app import mode_runner

    async def scenario() -> None:
        ctl = env
        await ctl.refresh()
        # In ioBroker gestartet (VIS, Taster ...)
        ctl.io.values["demo.feed.trigger"] = True
        await ctl.refresh()
        await settle(ctl)
        assert ctl.feed_active is True and io(ctl, "demo.feed.active") is True and on(ctl)["pump"] == 0
        assert last_log(ctl, "feeding")["source"] == "extern"
        since = mode_runner._state["runs"]["feeding"]["since"]

        # Erneut auslösen startet die Zeit nicht neu
        await ctl.io.set("demo.feed.trigger", True)
        await ctl.refresh()
        assert mode_runner._state["runs"]["feeding"]["since"] == since

        # In ioBroker abgebrochen
        ctl.io.values["demo.feed.trigger"] = False
        await ctl.refresh()
        await settle(ctl)
        assert ctl.feed_active is False and io(ctl, "demo.feed.active") is False and on(ctl)["pump"] == 60

        # Wasserwechsel genauso
        ctl.io.values["demo.wc.trigger"] = True
        await ctl.refresh()
        await settle(ctl)
        assert ctl.wc_active is True and io(ctl, "demo.wc.active") is True and on(ctl)["uvc"] is False
        ctl.io.values["demo.wc.trigger"] = False
        await ctl.refresh()
        await settle(ctl)
        assert ctl.wc_active is False and io(ctl, "demo.wc.active") is False and on(ctl)["uvc"] is True

    asyncio.run(scenario())


def test_wasserwechsel_endet_nicht_von_selbst(env):  # noqa: ANN001
    from app import mode_runner

    async def scenario() -> None:
        ctl = env
        await ctl.waterchange(True, user="pfleger")
        await settle(ctl)
        run = mode_runner._state["runs"]["waterchange"]
        assert run["until"] is None and ctl.wc_active is True and io(ctl, "demo.wc.active") is True
        assert ctl.wc_changed == int(run["since"] * 1000)
        run["since"] -= 10 * 3600
        await ctl.refresh()
        assert ctl.wc_active is True
        await ctl.waterchange(False)
        await settle(ctl)
        assert ctl.wc_active is False and io(ctl, "demo.wc.trigger") is False
        assert abs(ctl.wc_changed / 1000 - time.time()) < 5  # Ende zählt für Alarmpause und Heizstab-Limit

    asyncio.run(scenario())


def test_neustart_waehrend_fuetterung(env):  # noqa: ANN001
    from app import mode_runner

    async def scenario() -> None:
        ctl = env
        await ctl.feeding(True)
        await settle(ctl)
        until = mode_runner._state["runs"]["feeding"]["until"]
        mode_runner.reset()  # Neustart: Zustand kommt aus der Datenbank
        await ctl.refresh()
        assert ctl.feed_active is True and mode_runner._state["runs"]["feeding"]["until"] == until

        mode_runner._state["runs"]["feeding"]["until"] = time.time() - 60
        mode_runner._save()
        mode_runner.reset()  # während der App-Pause abgelaufen: endet gleich nach dem Start
        await ctl.refresh()
        await settle(ctl)
        assert ctl.feed_active is False and io(ctl, "demo.feed.active") is False and on(ctl)["pump"] == 60

    asyncio.run(scenario())


def test_laufenden_modus_beim_einschalten_uebernehmen(make_config, monkeypatch):  # noqa: ANN001
    ctl = _setup(make_config, monkeypatch, waterchange={**WC, "managed": False})

    async def scenario() -> None:
        from app import mode_runner
        from app.config import get_config

        await ctl.waterchange(True)  # noch das (simulierte) Skript
        await settle(ctl)
        assert ctl.wc_active is True and on(ctl)["uvc"] is False
        get_config().waterchange.managed = True  # Haken gesetzt, Skript gestoppt
        await ctl.refresh()
        assert ctl.wc_active is True and "waterchange" in mode_runner._state["runs"]
        assert io(ctl, "demo.wc.trigger") is True  # nichts wird umgeschaltet
        await ctl.waterchange(False)
        await settle(ctl)
        assert ctl.wc_active is False and io(ctl, "demo.wc.active") is False and on(ctl)["uvc"] is True

        get_config().waterchange.managed = False  # wieder zurück zum Skript: gemerkter Zustand wird verworfen
        await ctl.refresh()
        assert "waterchange" not in mode_runner._state["seen"]

    asyncio.run(scenario())


class Unreachable:
    async def get_many(self, ids):  # noqa: ANN001, ANN201
        return dict.fromkeys(ids), False

    async def set(self, *_, **__):  # noqa: ANN002, ANN003, ANN201
        raise AssertionError("ohne ioBroker wird nichts geschrieben")


def test_iobroker_weg(env):  # noqa: ANN001
    from app import mode_runner

    async def scenario() -> None:
        ctl = env
        await ctl.feeding(True)
        await settle(ctl)
        real = ctl.io
        ctl.io = Unreachable()
        await ctl.refresh()
        assert not ctl.io_ok and ctl.feed_active is True and ctl.feed_remaining > 0  # Zustand der App gilt weiter
        mode_runner._state["runs"]["feeding"]["until"] = time.time() - 1
        await ctl.refresh()
        assert ctl.feed_active is False  # endet trotzdem pünktlich
        ctl.io = real
        await ctl.refresh()
        await settle(ctl)
        assert io(ctl, "demo.feed.active") is False and io(ctl, "demo.feed.trigger") is False  # nachgeholt
        assert on(ctl)["pump"] == 60

    asyncio.run(scenario())


def test_trigger_nicht_geschrieben_ist_kein_abbruch(env):  # noqa: ANN001
    async def scenario() -> None:
        ctl = env
        await ctl.refresh()
        real_set = ctl.io.set

        async def broken(state_id, value, ack=False):  # noqa: ANN001, ANN202
            if state_id == "demo.feed.trigger":
                raise OSError("weg")
            await real_set(state_id, value, ack)

        ctl.io.set = broken
        await ctl.feeding(True)
        await ctl.refresh()
        assert ctl.feed_active is True and io(ctl, "demo.feed.trigger") is False  # alter Wert gilt nicht als Abbruch
        ctl.io.set = real_set
        await ctl.refresh()
        assert ctl.feed_active is True and io(ctl, "demo.feed.trigger") is True

    asyncio.run(scenario())


def test_keine_haengende_fuetterung_wenn_app_steuert(env):  # noqa: ANN001
    from app import modes

    async def scenario() -> None:
        ctl = env
        await ctl.feeding(True)
        await settle(ctl)
        await modes.tick(now=time.time() + 2 * 3600)
        assert not modes.feeding_stuck()

    asyncio.run(scenario())


def test_skript_modus_unveraendert(make_config, monkeypatch):  # noqa: ANN001
    ctl = _setup(make_config, monkeypatch, feeding={**FEED, "managed": False}, waterchange={**WC, "managed": False})

    async def scenario() -> None:
        from app import mode_runner

        await ctl.feeding(True)
        assert ctl.feed_active is True and ctl.io.feed_started is not None  # das (simulierte) Skript läuft
        assert mode_runner._state == mode_runner._empty()

    asyncio.run(scenario())


def test_einstellungen_ohne_neustart(make_config, monkeypatch):  # noqa: ANN001
    from fastapi.testclient import TestClient

    make_config({"auth": {"mode": "users"}}, AQUARIUM_SECRET_KEY="test-schluessel")
    fast(monkeypatch)
    from app.config import get_config
    from app.main import app

    from .test_users import PASSWORT, login

    with TestClient(app) as c:
        h = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=h).status_code == 200
        sec = c.get("/api/settings", headers=h).json()["sections"]
        assert sec["feeding"]["managed"] is False and sec["feeding"]["duration_min"] == 10
        r = c.put("/api/settings/feeding", json={"value": {**sec["feeding"], "managed": True, "duration_min": 15}}, headers=h)
        assert r.status_code == 200 and r.json()["restart_required"] is False
        assert get_config().feeding.managed is True and get_config().feeding.duration_min == 15
        r = c.put("/api/settings/waterchange", json={"value": {**sec["waterchange"], "managed": True}}, headers=h)
        assert r.json()["restart_required"] is False and get_config().waterchange.managed is True
        bad = {**sec["feeding"], "duration_min": 0}
        assert c.put("/api/settings/feeding", json={"value": bad}, headers=h).status_code == 422

        r = c.post("/api/feeding", json={"start": True}, headers=h)
        assert r.status_code == 200 and r.json()["feeding"]["active"] is True
        assert 895 <= r.json()["feeding"]["remaining_s"] <= 900
