"""Temperaturgeführte Heizung (2.9.0): Zweipunktregelung mit Schaltabstand, Mindestzeiten, Sicherheit
(kein Messwert, zu lange Laufzeit mit längerem Limit nach Wasserwechsel), manuelle Pause und Einbindung in
Zeitpläne, Failsafe, Benachrichtigungen und Urlaubsbericht."""
from __future__ import annotations

import ast
import asyncio
import pathlib
import time
from datetime import datetime, timedelta, timezone

import pytest

T0 = 1_800_000_000.0  # feste Uhrzeit (epoch s)


@pytest.fixture
def heat(make_config):
    """Heizstab „heater“ geregelt auf 25,0 ± 0,2 °C; Schalten wird nur aufgezeichnet."""
    make_config({"temperature_limits": {"target": 25.0},
                 "heating": {"device": "heater", "hysteresis_c": 0.2, "min_on_min": 2,
                             "min_off_min": 2, "max_on_min": 120, "waterchange_max_on_min": 480,
                             "waterchange_window_h": 12, "retry_after_min": 60, "manual_pause_min": 30}})
    from app.controls import get_controls
    from app.heating import get_heating

    ctl = get_controls()
    ctl.on["heater"] = False
    ctl.changed["heater"] = int((T0 - 3600) * 1000)
    ctl.wc_active, ctl.wc_changed = False, int((T0 - 3 * 86400) * 1000)
    calls: list[tuple[str, bool, str]] = []

    async def set_device(key, on, source="app", user=None):  # noqa: ANN001, ANN202
        calls.append((key, on, source))
        ctl.on[key] = on
        ctl.changed[key] = int(clock[0] * 1000)

    ctl.set_device = set_device  # type: ignore[method-assign]
    h = get_heating()
    h._wc_db = (T0 + 10**9, None)  # keine Wasserwechsel in der Datenbank
    clock = [T0]

    def step(temp: float | None, minutes: float = 0.5, age_s: float = 30) -> list:
        clock[0] += minutes * 60
        calls.clear()
        last = (int((clock[0] - age_s) * 1000), temp) if temp is not None else None
        asyncio.run(h.regulate(last, clock[0]))
        return list(calls)

    h.step, h.ctl, h.clock = step, ctl, clock  # type: ignore[attr-defined]
    return h


def test_schaltet_mit_schaltabstand(heat):
    assert heat.step(24.9) == []                       # innerhalb des Abstands: nichts
    assert heat.state == "idle"
    assert heat.step(24.75) == [("heater", True, "regelung")]
    assert heat.state == "heating"
    assert heat.step(25.1, minutes=5) == []            # unter Soll + Abstand: bleibt an
    assert heat.step(25.25) == [("heater", False, "regelung")]
    assert heat.state == "idle"


def test_mindestlaufzeit_und_mindestpause(heat):
    assert heat.step(24.5) == [("heater", True, "regelung")]
    assert heat.step(25.5, minutes=1) == []            # erst 1 min an
    assert heat.step(25.5, minutes=1.5) == [("heater", False, "regelung")]
    assert heat.step(24.5, minutes=1) == []            # erst 1 min aus
    assert heat.step(24.5, minutes=1.5) == [("heater", True, "regelung")]


def test_kein_messwert_schaltet_aus(heat):
    heat.step(24.0)
    assert heat.ctl.on["heater"] is True
    assert heat.step(24.0, age_s=11 * 60) == [("heater", False, "regelung")]  # Wert älter als 10 min
    assert heat.state == "no_data"
    assert heat.step(None) == []                       # bleibt aus, kein erneutes Schalten
    snap = heat.snapshot()
    assert snap["state"] == "no_data" and snap["no_data_since"]
    assert heat.step(24.0, minutes=3) == [("heater", True, "regelung")]  # Werte wieder da
    assert heat.no_data_since is None


def test_zu_lange_laufzeit_sperrt(heat):
    heat.step(24.0)
    assert heat.step(24.0, minutes=119) == []
    assert heat.step(24.0, minutes=1.5) == [("heater", False, "regelung")]
    assert heat.state == "locked" and heat.lock["limit_min"] == 120
    assert heat.step(24.0, minutes=10) == []           # gesperrt: bleibt aus
    snap = heat.snapshot()
    assert snap["lock"]["retry_at"] == int((heat.lock["since"] + 3600) * 1000)
    heat.resume()
    assert heat.lock is None
    assert heat.step(24.0) == [("heater", True, "regelung")]


def test_sperre_endet_nach_wartezeit_oder_bei_soll(heat):
    heat.step(24.0)
    heat.step(24.0, minutes=121)
    assert heat.lock
    assert heat.step(24.0, minutes=59) == []
    assert heat.step(24.0, minutes=2) == [("heater", True, "regelung")]  # neuer Versuch nach 60 min
    heat.step(24.0, minutes=121)
    assert heat.lock
    assert heat.step(25.0, minutes=5) == [] and heat.lock is None      # Soll erreicht: Sperre weg


def test_laengeres_limit_nach_wasserwechsel_modus(heat):
    heat.ctl.wc_changed = int((heat.clock[0] - 3600) * 1000)  # Modus vor 1 h beendet
    heat.step(23.0)
    assert heat.extended and heat.limit_min == 480
    assert heat.step(23.0, minutes=300) == []          # 5 h: im erhöhten Limit
    assert heat.ctl.on["heater"] is True
    assert heat.step(23.0, minutes=181) == [("heater", False, "regelung")]
    assert heat.lock["limit_min"] == 480


def test_laengeres_limit_nach_eingetragenem_wasserwechsel(heat):
    from app.db import WaterChange, session

    with session() as s:
        s.add(WaterChange(time=datetime.fromtimestamp(heat.clock[0] - 2 * 3600, timezone.utc).replace(tzinfo=None), liters=100))
    heat.note_waterchange()
    heat.step(23.0)
    assert heat.extended and heat.limit_min == 480
    heat.clock[0] += 13 * 3600
    heat.note_waterchange()
    heat.step(25.0)
    assert not heat.extended and heat.limit_min == 120  # nach 12 h wieder normales Limit


def test_manuelles_schalten_pausiert(heat):
    heat.note_change("heater", True, "app", heat.clock[0])
    heat.ctl.on["heater"] = True
    assert heat.step(26.0, minutes=5) == []            # zu warm, aber pausiert
    assert heat.state == "pause" and heat.snapshot()["pause_until"]
    heat.note_change("heater", True, "regelung", heat.clock[0])       # eigene Schaltungen pausieren nicht
    assert heat.step(26.0, minutes=26) == [("heater", False, "regelung")]  # nach 30 min regelt sie wieder
    heat.note_change("heater", True, "extern", heat.clock[0])
    heat.resume()
    assert heat.pause_until is None


def test_pause_schuetzt_nicht_vor_laufzeitgrenze(heat):
    heat.note_change("heater", True, "app", heat.clock[0])
    heat.step(24.0)                                    # pausiert, Heizstab aus
    heat.ctl.on["heater"] = True
    heat.ctl.changed["heater"] = int(heat.clock[0] * 1000)
    assert heat.step(24.0, minutes=121) == [("heater", False, "regelung")]
    assert heat.state == "locked"


def test_waehrend_wasserwechsel_kein_eingriff(heat):
    heat.ctl.wc_active = True
    assert heat.step(23.0) == []
    assert heat.state == "waterchange" and heat.extended


def test_ohne_heizstab_aus(make_config):
    make_config()
    from app.heating import get_heating

    h = get_heating()
    asyncio.run(h.regulate((int(time.time() * 1000), 20.0)))
    assert h.state == "off" and h.snapshot() is None


def test_failsafe_gilt_dem_heizstab(make_config):
    make_config({"failsafe": {"enabled": True, "device": "filter", "max_temp": 28, "release_temp": 27.5},
                 "heating": {"device": "heater"}})
    from app.config import get_config
    from app.failsafe import get_failsafe

    assert get_config().failsafe_device() == "heater"
    fs = get_failsafe()
    fs.tripped = True
    assert fs.blocks("heater") and not fs.blocks("filter")
    assert fs.snapshot()["device"] == "heater"


def test_failsafe_sperrt_regelung(heat):
    from app.failsafe import get_failsafe

    fs = get_failsafe()
    fs.cfg.enabled, fs.tripped = True, True
    assert heat.step(24.0) == []
    assert heat.state == "failsafe"


def test_zeitplaene_ausgenommen(make_config):
    make_config({"devices": {"heater": {"name": "Heizstab", "switch_id": "x.heater", "schedulable": True},
                             "light": {"name": "Licht", "switch_id": "x.light", "schedulable": True}},
                 "heating": {"device": "heater"}})
    from fastapi import HTTPException

    from app.api_schedules import _check_device
    from app.controls import get_controls
    from app.db import Schedule, Slot, session
    from app.schedules import get_scheduler

    with pytest.raises(HTTPException):
        _check_device("heater")
    _check_device("light")
    with session() as s:
        s.add(Schedule(device_key="heater", name="alt", enabled=True, days="0,1,2,3,4,5,6",
                       slots=[Slot(start="00:00", end="23:59")]))
    assert "heater" not in get_scheduler().compute_status()  # alter Zeitplan wirkt nicht mehr
    devs = {d["key"]: d for d in get_controls().snapshot()["devices"]}
    assert devs["heater"]["heater"] and not devs["heater"]["schedulable"]
    assert devs["light"]["schedulable"] and not devs["light"]["heater"]


def test_einstellungen_pruefen(make_config):
    make_config({"failsafe": {"enabled": True, "max_temp": 28, "release_temp": 27.5}})
    from fastapi import HTTPException

    from app.api_settings import _check

    with pytest.raises(HTTPException) as e:
        _check("heating", {"device": "gibtsnicht"})
    assert "gibtsnicht" in str(e.value.detail)
    _check("temperature_limits", {"min": 24, "max": 28, "target": 27.4})  # ohne Heizstab erlaubt
    _check("heating", {"device": "heater"})
    from app.config import write_override

    write_override("heating", {"device": "heater"})
    with pytest.raises(HTTPException) as e:
        _check("temperature_limits", {"min": 24, "max": 28, "target": 27.4})
    assert "Freigabe" in str(e.value.detail)
    with pytest.raises(HTTPException):
        _check("heating", {"device": "heater", "hysteresis_c": 0})
    with pytest.raises(HTTPException) as e2:
        _check("temperature_limits", {"min": 24, "max": 28, "target": None})
    assert "Solltemperatur" in str(e2.value.detail)
    assert _check("heating", {"device": "heater"}).heater_key() == "heater"
    assert _check("heating", {"device": ""}).heater_key() is None


def test_einstellung_sofort_wirksam(make_config):
    make_config()
    from app.api_settings import _apply_hot
    from app.config import get_config, write_override

    assert get_config().heater_key() is None
    write_override("heating", {"device": "heater"})
    assert _apply_hot("heating") is False  # kein Neustart nötig
    assert get_config().heater_key() == "heater"


def test_alte_solltemperatur_wird_uebernommen(make_config):
    """Bis 2.9.1 gab es heating.target_c zusätzlich zum Zielwert; jetzt zählt nur noch ein Wert."""
    make_config({"temperature_limits": {"target": 25.5}, "heating": {"device": "heater", "target_c": 26.0}})
    from app.config import get_config, section_value

    cfg = get_config()
    assert cfg.temperature_limits.target == 26.0
    assert "target_c" not in section_value(cfg, "heating")
    make_config({"temperature_limits": {"target": 25.5}, "heating": {"device": None, "target_c": 26.0}})
    assert get_config().temperature_limits.target == 25.5  # ohne Heizstab bleibt der Zielwert


def test_heizphasen_und_heizzeit(heat):
    from app.heating import on_seconds, periods

    store = heat.ctl.store
    now = datetime.now(timezone.utc)
    t = lambda m: int((now - timedelta(minutes=m)).timestamp() * 1000)  # noqa: E731
    store.events = [e for e in store.events if e["device"] != "heater"] + [
        {"t": t(300), "device": "heater", "on": True, "source": "regelung"},
        {"t": t(240), "device": "heater", "on": False, "source": "regelung"},
        {"t": t(60), "device": "heater", "on": True, "source": "regelung"},
    ]
    store.events.sort(key=lambda e: e["t"])
    ivs = asyncio.run(periods(now - timedelta(hours=6), now))
    assert len(ivs) == 2 and ivs[0] == [t(300), t(240)]
    secs = asyncio.run(on_seconds(now - timedelta(hours=6), now))
    assert 119 * 60 <= secs <= 121 * 60


def test_benachrichtigungen(heat, monkeypatch):
    from app import notifier

    async def no_reminders():  # noqa: ANN202
        return {"alerts": [], "items": []}

    monkeypatch.setattr("app.api_water.reminders", no_reminders)
    n = notifier.get_notifier()
    heat.step(24.0)
    heat.step(24.0, minutes=121)
    active, _ = asyncio.run(n.gather())
    assert "heating:runtime" in active and "120" in active["heating:runtime"].body
    heat.resume()
    heat.step(24.0, age_s=3600)
    active, _ = asyncio.run(n.gather())
    assert "heating:no_data" in active and "heating:runtime" not in active
    assert n.all_clear("heating:no_data")


def test_urlaubsbericht_mit_heizzeit():
    from app.api_vacation import report_text

    base = {"tmin": 24.8, "tmax": 25.3, "feedings": 2, "issues": [], "alarms": 0}
    assert "Heizstab heute 2 h 5 min an" in report_text({**base, "heating_s": 125 * 60})
    assert "Heizstab heute 40 min an" in report_text({**base, "heating_s": 40 * 60})
    assert "Heizstab" not in report_text({**base, "heating_s": None})


def test_api_status_und_fortsetzen(make_config):
    from fastapi.testclient import TestClient

    make_config({"auth": {"mode": "users"}, "heating": {"device": "heater"}}, AQUARIUM_SECRET_KEY="test-schluessel")
    from app.heating import get_heating
    from app.main import app

    from .test_users import PASSWORT, login, login_ready, make_user

    with TestClient(app) as c:
        admin = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=admin).status_code == 200
        make_user(c, admin, "pfleger", "user")
        make_user(c, admin, "gast", "viewer")
        user, viewer = login_ready(c, "pfleger"), login_ready(c, "gast")
        assert c.get("/api/heating", headers=viewer).json()["heating"]["device"] == "heater"
        assert c.get("/api/heating/periods?range=24h", headers=viewer).json()["available"] is True
        assert c.get("/api/heating/periods?range=90d", headers=viewer).json()["available"] is False
        get_heating().lock = {"since": time.time(), "run_min": 121, "limit_min": 120}
        assert c.post("/api/heating/resume", headers=viewer).status_code == 403
        r = c.post("/api/heating/resume", headers=user)
        assert r.status_code == 200 and r.json()["heating"]["lock"] is None
        assert c.put("/api/settings/heating", json={"value": {"device": None}}, headers=user).status_code == 403
        assert c.put("/api/settings/heating", json={"value": {"device": None}}, headers=admin).status_code == 200
        assert c.get("/api/controls", headers=viewer).json()["heating"] is None


def test_alle_backend_texte_uebersetzt():
    """Jeder Text in _("…") im Backend hat eine englische Übersetzung."""
    from app.locales.en import MESSAGES

    missing = []
    for f in (pathlib.Path(__file__).parent.parent / "app").glob("*.py"):
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if (isinstance(n, ast.Call) and getattr(n.func, "id", None) == "_" and n.args
                    and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)
                    and n.args[0].value not in MESSAGES):
                missing.append(f"{f.name}: {n.args[0].value}")
    assert not missing, missing
