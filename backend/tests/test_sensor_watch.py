"""Sensorüberwachung (2.27.0): Ausfall des Temperatursensors erkennen – Direktabfrage am Shelly, Online-Datenpunkt,
Lebenszeichen, Plausibilität; Reaktion von Regelung, Failsafe und Benachrichtigungen; Demo und Einstellungen."""
from __future__ import annotations

import asyncio
import time

import httpx
import pytest
import yaml

T0 = 1_800_000_000.0
SHELLY = "shelly.2.shelly0110dimg3#80b54e32ffdc#1"
SRC = {"fallback_state": f"{SHELLY}.Ext.temperature100C", "shelly_url": "http://192.0.2.50", "shelly_component": 100,
       "online_state": f"{SHELLY}.online", "heartbeat_state": f"{SHELLY}.uptime"}


@pytest.fixture
def watch(make_config, monkeypatch):
    """Sensorüberwachung mit allen Prüfungen; die Antwort des Shellys steuert der Test über `w.answer`."""
    make_config({"temperature_source": SRC})
    from app import sensor_watch

    w = sensor_watch.get_watch()
    w.answer = {"id": 100, "tC": 25.1, "tF": 77.2}  # type: ignore[attr-defined]

    async def fake_fetch(cfg):  # noqa: ANN001, ANN202
        a = w.answer  # type: ignore[attr-defined]
        if isinstance(a, Exception):
            raise a
        return a

    monkeypatch.setattr(sensor_watch, "fetch", fake_fetch)

    def io(t: float, online: bool | None = True, hb_ts: int | None = None, temp: float | None = 25.0) -> None:
        """Polling der Geräte: Online, Lebenszeichen (ts), Wert in ioBroker."""
        w.note_states({"val": online} if online is not None else None,
                      {"val": 1, "ts": hb_ts if hb_ts is not None else int(t * 1000)},
                      {"val": temp, "ts": int(t * 1000)}, now=t)

    def poll(t: float) -> None:
        asyncio.run(w.poll(now=t))

    w.io, w.do_poll = io, poll  # type: ignore[attr-defined]
    return w


# ---------------------------------------------------------------- Bewertung der Shelly-Antwort
def test_antwort_des_shellys():
    from app.sensor_watch import judge

    assert judge({"id": 100, "tC": 25.3, "tF": 77.5}) == (None, 25.3)
    assert judge({"id": 100, "tC": None, "tF": None, "errors": ["read"]}) == ("read", None)
    assert judge({"id": 100, "tC": 85.0}) == ("implausible", 85.0)       # Einschaltwert des DS18B20
    assert judge({"id": 100, "tC": -127}) == ("implausible", -127.0)     # Fühler nicht angeschlossen
    assert judge({"id": 100, "tC": 25.0, "errors": ["out_of_range"]}) == ("implausible", 25.0)
    assert judge({"id": 100}) == ("read", None)


# ---------------------------------------------------------------- Erkennung
def test_alles_in_ordnung_liefert_direkten_wert(watch):
    watch.io(T0)
    watch.do_poll(T0)
    assert watch.fault_cause(T0) is None and watch.link is None
    assert watch.reading(T0) == (int(T0 * 1000), 25.1)
    assert watch.reading(T0 + 80) is None  # älter als FRESH_S: nicht mehr aktuell
    snap = watch.snapshot(T0 + 5)
    assert snap["state"] == "ok" and snap["online"] is True and snap["direct"]["value"] == 25.1


def test_fuehler_defekt_sofort_und_gemeldet_nach_einer_minute(watch):
    watch.io(T0)
    watch.do_poll(T0)
    watch.answer = {"id": 100, "tC": None, "tF": None, "errors": ["read"]}
    watch.do_poll(T0 + 30)
    assert watch.fault_cause(T0 + 30) == "read"         # sofort: Regelung und Failsafe reagieren
    assert watch.fault.confirmed is False               # gemeldet wird erst nach notify_after_min (1)
    assert watch.reading(T0 + 30) is None
    assert watch.last_valid == (int(T0 * 1000), 25.1)
    watch.do_poll(T0 + 90)
    assert watch.fault.confirmed is True and watch.fault.since == T0 + 30


def test_kurzer_aussetzer_bleibt_still_und_endet_nach_zwei_minuten(watch):
    watch.io(T0)
    watch.do_poll(T0)
    watch.answer = {"id": 100, "tC": None, "errors": ["read"]}
    watch.do_poll(T0 + 30)
    watch.answer = {"id": 100, "tC": 25.0}
    watch.do_poll(T0 + 60)                               # nach 30 s wieder da
    assert watch.fault_cause(T0 + 60) == "read"          # Erholung läuft (RECOVER_S)
    watch.do_poll(T0 + 150)
    assert watch.fault is not None and not watch.fault.confirmed  # nie lange genug am Stück: keine Meldung
    watch.do_poll(T0 + 180)
    assert watch.fault_cause(T0 + 180) is None


def test_shelly_nicht_erreichbar_offline_oder_netzwerk(watch):
    watch.io(T0)
    watch.do_poll(T0)
    watch.answer = httpx.ConnectError("weg")
    watch.do_poll(T0 + 30)
    assert watch.fault_cause(T0 + 30) is None            # ein Fehlschlag: abwarten
    watch.do_poll(T0 + 60)
    assert watch.fault_cause(T0 + 60) == "unreachable"   # ioBroker sieht ihn noch: Netzwerk dazwischen
    watch.io(T0 + 65, online=False)
    assert watch.fault_cause(T0 + 65) == "offline"


def test_ohne_online_datenpunkt_heisst_nicht_erreichbar_offline(make_config, monkeypatch):
    make_config({"temperature_source": {"shelly_url": "192.0.2.50"}})
    from app import sensor_watch
    from app.config import get_config

    assert get_config().temperature_source.shelly_url == "http://192.0.2.50"

    async def fail(cfg):  # noqa: ANN001, ANN202
        raise httpx.ConnectTimeout("timeout")

    monkeypatch.setattr(sensor_watch, "fetch", fail)
    w = sensor_watch.get_watch()
    asyncio.run(w.poll(now=T0))
    asyncio.run(w.poll(now=T0 + 30))
    assert w.fault_cause(T0 + 30) == "offline"


def test_ioBroker_strecke_gestoert_aber_wert_direkt_ok(watch):
    watch.io(T0, hb_ts=111)
    watch.do_poll(T0)
    for k in range(1, 11):                                # Lebenszeichen steht still, Shelly antwortet direkt
        watch.io(T0 + 30 * k, hb_ts=111)
        watch.do_poll(T0 + 30 * k)
    t = T0 + 300                                          # Störung ab 3 Min., gemeldet nach 1 weiteren Minute
    assert watch.fault_cause(t) is None and watch.reading(t) is not None
    assert watch.link is not None and watch.link.cause == "silent" and watch.link.confirmed
    watch.io(t + 5, online=False, hb_ts=111)
    assert watch.link.cause == "offline"


def test_lebenszeichen_misst_mit_eigener_uhr(watch):
    """Geht die Uhr des ioBroker-Rechners eine Stunde nach, zählt trotzdem nur, ob sich der Zeitstempel ändert."""
    for k in range(10):
        watch.io(T0 + 30 * k, hb_ts=int((T0 - 3600 + 30 * k) * 1000))
        watch.do_poll(T0 + 30 * k)
    assert watch.link is None and watch.fault_cause(T0 + 270) is None


def test_ohne_direktabfrage_online_lebenszeichen_und_wert(make_config):
    make_config({"temperature_source": {**SRC, "shelly_url": None}})
    from app.sensor_watch import get_watch

    w = get_watch()
    w.note_states({"val": True}, {"ts": 1}, {"val": 25.0}, now=T0)
    assert w.fault_cause(T0) is None
    w.note_states({"val": False}, {"ts": 2}, {"val": 25.0}, now=T0 + 5)
    assert w.fault_cause(T0 + 5) == "offline"
    w.note_states({"val": True}, {"ts": 3}, {"val": 25.0}, now=T0 + 10)
    w.update(T0 + 10 + 121)
    assert w.fault is None
    w.note_states({"val": True}, {"ts": 3}, {"val": 25.0}, now=T0 + 200)
    w.update(T0 + 10 + 121 + 181)
    assert w.fault_cause(T0 + 312) == "silent"            # Lebenszeichen seit über 3 Minuten unverändert
    w2_now = T0 + 1000
    w.note_unreachable(now=w2_now)                        # ioBroker weg: Zustand bleibt, wie er ist
    assert w.fault_cause(w2_now) == "silent"
    w.note_states({"val": True}, {"ts": 4}, {"val": 85.0}, now=w2_now + 5)
    assert w.fault_cause(w2_now + 5) == "implausible"


def test_ohne_ueberwachung_nichts(make_config):
    make_config()
    from app.sensor_watch import get_watch

    w = get_watch()
    w.note_states(None, None, None, now=T0)
    assert w.fault_cause(T0) is None and w.snapshot(T0) is None


# ---------------------------------------------------------------- Messwert für Regelung und Alarme
def test_aktueller_wert_kommt_vom_shelly(watch, monkeypatch):
    from app import temperature

    class Old:
        def last(self):  # noqa: ANN202 - InfluxDB mit älterem (wiederholtem) Wert
            return (int((time.time() - 300) * 1000), 24.0)

    monkeypatch.setattr(temperature, "get_provider", lambda: Old())
    now = time.time()
    watch.io(now)
    watch.do_poll(now)
    r = asyncio.run(temperature.current())
    assert r.source == "shelly" and r.point[1] == 25.1 and r.fault is None
    watch.answer = {"id": 100, "tC": None, "errors": ["read"]}
    watch.do_poll(now + 1)
    r = asyncio.run(temperature.current())
    assert r.fault == "read" and r.point == watch.last_valid  # letzter gültiger Wert nur zur Anzeige


# ---------------------------------------------------------------- Regelung
@pytest.fixture
def heat(make_config):
    def _make(on_fault: str = "thermostat"):
        make_config({"temperature_limits": {"target": 25.0},
                     "temperature_source": {**SRC, "on_fault": on_fault},
                     "heating": {"device": "heater", "hysteresis_c": 0.2, "min_on_min": 2, "min_off_min": 2,
                                 "max_on_min": 120, "retry_after_min": 60, "manual_pause_min": 30}})
        from app.controls import get_controls
        from app.heating import get_heating

        ctl = get_controls()
        ctl.on["heater"] = False
        ctl.changed["heater"] = int((T0 - 3600) * 1000)
        ctl.wc_active, ctl.wc_changed = False, int((T0 - 3 * 86400) * 1000)
        calls: list = []
        clock = [T0]

        async def set_device(key, on, source="app", user=None):  # noqa: ANN001, ANN202
            calls.append((key, on, source))
            ctl.on[key] = on
            ctl.changed[key] = int(clock[0] * 1000)

        ctl.set_device = set_device  # type: ignore[method-assign]
        h = get_heating()
        h._wc_db = (T0 + 10**9, None)

        def step(temp, minutes=0.5, fault=None):  # noqa: ANN001, ANN202
            clock[0] += minutes * 60
            calls.clear()
            asyncio.run(h.regulate((int(clock[0] * 1000), temp), clock[0], fault))
            return list(calls)

        h.step, h.ctl = step, ctl  # type: ignore[attr-defined]
        return h
    return _make


def test_sensorausfall_heizstab_bleibt_an_ohne_laufzeitlimit(heat):
    h = heat("thermostat")
    assert h.step(25.5) == []                                    # über Soll: aus
    assert h.step(25.5, fault="offline") == [("heater", True, "regelung")]  # eingebauter Regler übernimmt
    assert h.state == "sensor" and h.snapshot()["sensor"] == "offline"
    assert h.step(25.5, minutes=300, fault="offline") == []      # 5 h am Stück: kein Laufzeitlimit
    assert h.lock is None
    assert h.step(25.5, fault=None) == [("heater", False, "regelung")]  # Sensor wieder da: Regelung übernimmt
    assert h.step(24.5, minutes=3) == [("heater", True, "regelung")]
    assert h.step(24.5, minutes=60) == [] and h.lock is None     # Laufzeit zählt ab Ende des Ausfalls, nicht ab 5 h


def test_sensorausfall_heizstab_aus(heat):
    h = heat("off")
    assert h.step(24.5) == [("heater", True, "regelung")]
    assert h.step(24.5, fault="read") == [("heater", False, "regelung")]
    assert h.state == "sensor"


def test_sensorausfall_pause_und_wasserwechsel_gehen_vor(heat):
    h = heat("thermostat")
    h.ctl.wc_active = True
    assert h.step(25.5, fault="offline") == [] and h.state == "waterchange"
    h.ctl.wc_active = False
    h.pause_until = T0 + 10**6
    assert h.step(25.5, fault="offline") == [] and h.state == "pause"


# ---------------------------------------------------------------- Failsafe
def test_failsafe_bei_sensorausfall(make_config):
    def run(on_fault, last, fault, tripped_before=False):  # noqa: ANN001, ANN202
        make_config({"failsafe": {"enabled": True, "device": "heater", "max_temp": 28, "release_temp": 27.5,
                                  "off_if_no_data_min": 5},
                     "temperature_source": {**SRC, "on_fault": on_fault}})
        from app.controls import get_controls
        from app.failsafe import get_failsafe

        ctl = get_controls()
        ctl.on["heater"] = True
        calls = []

        async def set_device(key, on, source="app", user=None):  # noqa: ANN001, ANN202
            calls.append((key, on, source))
            ctl.on[key] = on

        ctl.set_device = set_device  # type: ignore[method-assign]
        fs = get_failsafe()
        if tripped_before:
            fs._trip("overtemp")
        asyncio.run(fs.tick(last, fault))
        return fs, calls

    old = (int((time.time() - 3600) * 1000), 25.0)  # eine Stunde alt: ohne Sensorüberwachung „kein Messwert“
    fs, calls = run("thermostat", old, "offline")
    assert not fs.tripped and calls == []            # Heizstab regelt selbst, auch wenn off_if_no_data_min greifen würde
    fs, calls = run("off", old, "offline")
    assert fs.tripped and fs.reason == "sensor" and calls == [("heater", False, "failsafe")]
    fs, calls = run("thermostat", old, "read", tripped_before=True)
    assert fs.tripped and fs.reason == "overtemp" and calls == [("heater", False, "failsafe")]  # bleibt gesperrt


# ---------------------------------------------------------------- Benachrichtigungen
def test_push_texte_und_unterdrueckte_meldungen(watch, monkeypatch):
    from app import temperature
    from app.config import get_config
    from app.notifier import get_notifier

    get_config().heating.device = "heater"
    get_config().pump.speed_id = f"{SHELLY}.Light0.Brightness"  # Pumpe hängt am selben Shelly

    class Stale:
        def last(self):  # noqa: ANN202 - InfluxDB-Wert eine Stunde alt
            return (int((time.time() - 3600) * 1000), 25.0)

    monkeypatch.setattr(temperature, "get_provider", lambda: Stale())
    now = time.time()
    watch.io(now - 150)
    watch.do_poll(now - 150)
    watch.answer = httpx.ConnectError("weg")
    watch.do_poll(now - 80)
    watch.do_poll(now - 70)
    watch.io(now - 65, online=False)
    n = get_notifier()
    active, unknown = asyncio.run(n.gather())
    a = active["temp:sensor"]
    assert a.title == "Temperatursensor offline" and a.level == 2 and a.dir == "offline"
    assert "Der Heizstab bleibt an" in a.body and "Strömungspumpe" in a.body
    assert "temp:stale" not in active and {"temp", "temp:stale"} <= unknown

    # Entwarnung, sobald der Sensor zwei Minuten lang wieder in Ordnung ist
    watch.answer = {"id": 100, "tC": 25.2}
    watch.io(now, online=True)
    watch.do_poll(now)
    watch.update(now + 121)
    watch.fault = None
    n.temp_value = 25.2
    title, text, _ = n.all_clear("temp:sensor")
    assert title == "Temperatursensor wieder in Ordnung" and "25.2" in text and "Heizungsregelung" in text


def test_noch_nicht_bestaetigt_ist_unbekannt(watch):
    from app.notifier import get_notifier

    now = time.time()
    watch.io(now)
    watch.do_poll(now)
    watch.answer = {"id": 100, "tC": None, "errors": ["read"]}
    watch.do_poll(now)
    active, unknown = asyncio.run(get_notifier().gather())
    assert "temp:sensor" not in active and "temp:sensor" in unknown


def test_texte_je_ursache_und_englisch(make_config):
    make_config({"temperature_source": {**SRC, "on_fault": "off"}, "heating": {"device": "heater"}})
    from app import i18n
    from app.notifier import link_text, sensor_text

    t, b = sensor_text("read")
    assert t == "Temperaturfühler defekt" and b.endswith("Der Heizstab ist aus.")
    assert "85.0 °C ist kein gültiger" in sensor_text("implausible", 85.0)[1]
    assert "shelly.2" in sensor_text("silent", minutes=4)[1] and "Seit 4 Minuten" in sensor_text("silent", minutes=4)[1]
    assert "Netzwerk" in sensor_text("unreachable")[1]
    assert "direkt vom Shelly" in link_text("silent")[1]
    with i18n.use("en"):
        assert sensor_text("offline")[0] == "Temperature sensor offline"


# ---------------------------------------------------------------- Alarm-Historie
def test_ausfall_im_diagramm(make_config):
    make_config()
    from datetime import datetime, timedelta, timezone

    from app import alarm_log
    from app.db import init_db

    init_db()
    now = time.time()
    alarm_log.record({"temp:sensor": alarm_log.Seen(2, "read", None, now - 120)}, set(), now)
    alarm_log.record({}, set(), now + 60)
    p = [x for x in alarm_log.periods(datetime.now(timezone.utc) - timedelta(hours=1),
                                      datetime.now(timezone.utc) + timedelta(hours=1)) if x["key"] == "temp:sensor"]
    assert p and p[0]["kind"] == "sensor" and p[0]["dir"] == "read" and p[0]["ended"] == "clear"


# ---------------------------------------------------------------- Demo, Übersicht und Einstellungen
def _demo_with_sensor(make_config, **extra):  # noqa: ANN001, ANN202
    """Demo-Konfiguration ohne Abschnitt temperature_source: dann richtet die Demo die Überwachung selbst ein."""
    path = make_config({"auth": {"mode": "users"}, **extra}, AQUARIUM_SECRET_KEY="test-schluessel")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data.pop("temperature_source")
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    from .conftest import reset_state

    reset_state()


def test_demo_hat_ueberwachung_und_simulation(make_config):
    from fastapi.testclient import TestClient

    _demo_with_sensor(make_config, heating={"device": "heater"})
    from app.config import get_config
    from app.main import app
    from app.sensor_watch import DEMO_URL, get_watch

    from .test_users import PASSWORT, login

    ts = get_config().temperature_source
    assert ts.shelly_url == DEMO_URL and ts.online_state == "demo.temp.online" and ts.monitored()
    with TestClient(app) as c:
        admin = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=admin).status_code == 200
        r = c.post("/api/settings/test-sensor", json={"value": ts.model_dump()}, headers=admin).json()
        assert r["ok"] is True and r["direct"]["ok"] and r["online"]["value"] is True and r["heartbeat"]["ok"]
        r = c.post("/api/settings/simulate-sensor", json={"cause": "read"}, headers=admin)
        assert r.status_code == 200 and r.json()["sensor"]["cause"] == "read"
        d = c.get("/api/dashboard", headers=admin).json()
        assert d["temperature"]["sensor"]["state"] == "fault"
        assert any(a["text"].startswith("Temperaturfühler defekt") for a in d["alerts"])
        assert c.get("/api/controls", headers=admin).json()["heating"]["state"] == "sensor"
        r = c.post("/api/settings/test-sensor", json={"value": ts.model_dump()}, headers=admin).json()
        assert r["ok"] is False and r["direct"]["error"] == "Fühler nicht lesbar"
        r = c.post("/api/settings/simulate-sensor", json={"cause": "offline"}, headers=admin).json()
        assert r["sensor"]["cause"] == "offline"
        assert c.post("/api/settings/simulate-sensor", json={"cause": None}, headers=admin).status_code == 200
        assert get_watch().fault is not None and get_watch().fault.ok_since  # Erholung läuft (2 Minuten)
        assert c.post("/api/settings/simulate-sensor", json={"cause": "kaputt"}, headers=admin).status_code == 422
        get_config().app.demo = False
        assert c.post("/api/settings/simulate-sensor", json={"cause": "read"}, headers=admin).status_code == 404  # nur Demo


def test_vorschlaege_aus_dem_temperatur_datenpunkt(make_config, monkeypatch):
    make_config()
    from app.controls import get_controls
    from app.sensor_watch import suggest

    objects = {SHELLY + ".Ext": {"type": "channel", "common": {}},
               SHELLY: {"type": "device", "common": {"statusStates": {"onlineId": SHELLY + ".online"}}}}
    states = {SHELLY + ".online": {"val": True}, SHELLY + ".uptime": {"val": 2236, "ts": 1},
              SHELLY + ".hostname": {"val": "172.16.1.50"}}
    io = get_controls().io

    async def get_object(oid):  # noqa: ANN001, ANN202
        return objects.get(oid)

    async def get_many(ids):  # noqa: ANN001, ANN202
        return {i: states.get(i) for i in ids}, True

    monkeypatch.setattr(io, "get_object", get_object)
    monkeypatch.setattr(io, "get_many", get_many)
    r = asyncio.run(suggest(SHELLY + ".Ext.temperature100C"))
    assert r == {"online_state": SHELLY + ".online", "heartbeat_state": SHELLY + ".uptime",
                 "shelly_url": "http://172.16.1.50", "shelly_component": 100}
    r = asyncio.run(suggest("hm-rpc.0.ABC123.1.TEMPERATURE"))
    assert r["heartbeat_state"] is None and r["shelly_url"] is None


def test_einstellungen_pruefen_adresse(make_config):
    make_config()
    from pydantic import ValidationError

    from app.config import TemperatureSourceCfg

    assert TemperatureSourceCfg(shelly_url=" 172.16.1.50/ ").shelly_url == "http://172.16.1.50"
    assert TemperatureSourceCfg(shelly_url="").shelly_url is None
    with pytest.raises(ValidationError):
        TemperatureSourceCfg(shelly_url="ftp://x")
    with pytest.raises(ValidationError):
        TemperatureSourceCfg(on_fault="egal")
