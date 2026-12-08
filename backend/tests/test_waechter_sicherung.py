"""Wächter, Sicherung, Ersatz-Temperatur (2.17.0): Gesundheitscheck und Lebenszeichen, tägliche Sicherung mit
Aufbewahrung und NAS-Kopie, Wasserwerte in der App-Datenbank (mit Kopie in der InfluxDB), Temperatur aus ioBroker,
Sperre/Pause der Heizungsregelung über einen Neustart."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def file_db(make_config, tmp_path: Path):
    """Demo-Konfiguration mit Datenbank-Datei (Sicherungen brauchen eine Datei)."""

    def _make(extra: dict | None = None) -> Path:
        path = tmp_path / "data" / "aquarium.db"
        extra = dict(extra or {})
        make_config({**extra, "app": {"db_path": str(path), **extra.get("app", {})}})
        from app.db import init_db

        init_db()
        return path

    return _make


# ------------------------------------------------------------------ Nr. 4: Gesundheitscheck und Lebenszeichen
def test_health_meldet_haengende_aufgabe(make_config, monkeypatch):
    make_config()
    from app import watchdog
    from app.main import app

    with TestClient(app) as c:
        assert c.get("/api/health").status_code == 200  # direkt nach dem Start: Anlaufzeit
        watchdog.beat("polling")
        monkeypatch.setitem(watchdog._beats, "polling", time.monotonic() - 3600)  # seit einer Stunde kein Durchlauf
        r = c.get("/api/health")
        assert r.status_code == 503
        assert r.json()["ok"] is False and r.json()["tasks"]["polling"] is False
    assert watchdog.stuck() == ["polling"]


def test_aufgabe_ohne_durchlauf_haengt_nach_der_anlaufzeit(make_config, monkeypatch):
    make_config()
    from app import watchdog

    for name in watchdog._limits():
        watchdog.beat(name)
    del watchdog._beats["heating"]
    assert watchdog.status()["ok"] is True  # noch in der Anlaufzeit
    monkeypatch.setattr(watchdog, "_started", time.monotonic() - 3600)
    assert watchdog.stuck() == ["heating"]


def test_lebenszeichen_adresse_und_iobroker(make_config, monkeypatch):
    make_config({"heartbeat": {"url": "https://hc-ping.com/abc", "iobroker_state": "0_userdata.0.aquarium.alive"}})
    import httpx

    from app import watchdog
    from app.controls import get_controls

    calls = []

    async def get(self, url, **kw):
        calls.append(url)
        return httpx.Response(200, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    asyncio.run(watchdog.ping())
    assert calls == ["https://hc-ping.com/abc"]
    assert watchdog.last_ping["ok"] is True
    assert abs(get_controls().io.values["0_userdata.0.aquarium.alive"] - time.time() * 1000) < 5000


def test_lebenszeichen_fehler_wird_gemerkt(make_config, monkeypatch):
    make_config({"heartbeat": {"url": "https://hc-ping.com/abc"}})
    import httpx

    from app import watchdog

    async def get(self, url, **kw):
        raise httpx.ConnectError("kein Netz")

    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    asyncio.run(watchdog.ping())
    assert watchdog.last_ping["ok"] is False and "kein Netz" in watchdog.last_ping["error"]


@pytest.mark.parametrize("data", [{"url": "ftp://x"}, {"interval_s": 5}])
def test_lebenszeichen_einstellungen_werden_geprueft(make_config, data):
    from pydantic import ValidationError

    from app.config import HeartbeatCfg

    with pytest.raises(ValidationError):
        HeartbeatCfg(**data)


def test_notifier_meldet_haengende_aufgabe_und_fehlgeschlagene_sicherung(file_db, monkeypatch):
    file_db()
    from app import watchdog
    from app.db import set_setting
    from app.notifier import Notifier

    monkeypatch.setattr(watchdog, "stuck", lambda: ["heating"])
    set_setting("backup_auto_status", json.dumps({"time": 1, "name": None, "error": "Platte voll"}))
    alerts, _ = asyncio.run(Notifier().gather())
    assert "Heizungsregelung" in alerts["system:tasks"].body
    assert alerts["system:backup"].body == "Platte voll"
    assert alerts["system:tasks"].category == "system"
    assert Notifier().all_clear("system:tasks")


# ------------------------------------------------------------------ Nr. 5: tägliche Sicherung
def _touch(folder: Path, when: datetime) -> Path:
    p = folder / f"aquarium-automatisch-{when:%Y%m%d-%H%M%S}.db"
    p.write_bytes(b"x")
    return p


def test_aufbewahrung_tage_und_wochen(tmp_path: Path):
    from app.backup import prune_auto

    start = datetime(2026, 12, 8, 3, 30)
    files = [_touch(tmp_path, start - timedelta(days=d)) for d in range(60)]
    _touch(tmp_path, start - timedelta(hours=2))  # zweite Sicherung am Vortag-Abend: ältere desselben Tages fällt weg
    other = tmp_path / "aquarium-manuell-20261001-120000.db"
    other.write_bytes(b"x")
    prune_auto(tmp_path, "aquarium", keep_days=7, keep_weeks=4)
    left = sorted(p.name for p in tmp_path.glob("aquarium-automatisch-*.db"))
    days = {n.split("-")[2] for n in left}
    assert {f"{start - timedelta(days=d):%Y%m%d}" for d in range(7)} <= days  # die letzten 7 Tage
    weeks = {datetime.strptime(n.split("-")[2], "%Y%m%d").isocalendar()[:2] for n in left}
    assert len(weeks) == 4  # vier Kalenderwochen abgedeckt (die letzten Tage liegen in den neuesten Wochen)
    assert len(left) <= 7 + 4
    assert other.exists()  # andere Arten bleiben unberührt
    assert not files[-1].exists()


def test_taegliche_sicherung_mit_kopie(file_db, tmp_path: Path):
    nas = tmp_path / "nas"
    nas.mkdir()
    db = file_db({"backup": {"time": "00:00", "copy_to": str(nas)}})
    from app import backup

    assert asyncio.run(backup.tick()) is True
    st = backup.auto_status()
    assert st["error"] is None and st["copied_to"] == str(nas)
    local = db.parent / "backups" / st["name"]
    assert local.is_file() and (nas / st["name"]).is_file()
    con = sqlite3.connect(nas / st["name"])
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "delete"  # eigenständige Datei
    con.close()
    assert [b["kind"] for b in backup.list_backups()] == ["automatisch"]
    assert asyncio.run(backup.tick()) is False  # heute schon gesichert


def test_sicherung_ohne_erreichbare_nas(file_db, tmp_path: Path):
    db = file_db({"backup": {"time": "00:00", "copy_to": str(tmp_path / "nicht-eingehaengt")}})
    from app import backup

    now = time.time()
    assert asyncio.run(backup.tick(now)) is True
    st = backup.auto_status()
    assert "nicht erreichbar" in st["error"] and st["name"]
    assert (db.parent / "backups" / st["name"]).is_file()  # die Sicherung selbst liegt vor
    assert asyncio.run(backup.tick(now + 60)) is False      # nicht jede Minute neu
    assert asyncio.run(backup.tick(now + backup.RETRY_S + 1)) is True


def test_sicherung_erst_ab_uhrzeit_und_nicht_im_demo(file_db, make_config):
    file_db({"backup": {"time": "23:59"}})
    from app import backup

    late = datetime.now().replace(hour=12, minute=0).timestamp()
    assert asyncio.run(backup.tick(late)) is False
    make_config()  # Demo mit :memory:
    assert asyncio.run(backup.tick()) is False


@pytest.mark.parametrize("value", ["nas/aquarium", "03:30x"])
def test_sicherung_einstellungen_werden_geprueft(value):
    from pydantic import ValidationError

    from app.config import BackupCfg

    with pytest.raises(ValidationError):
        BackupCfg(copy_to=value) if "/" in value else BackupCfg(time=value)


# ------------------------------------------------------------------ Nr. 5: Wasserwerte in der App-Datenbank
class FakeInflux:
    def __init__(self, points=(), fail: bool = False):
        self.points, self.fail, self.calls = list(points), fail, []

    def all_points(self):
        if self.fail:
            raise ConnectionError("InfluxDB weg")
        return self.points

    def write(self, values, when):
        self.calls.append(("write", values, int(when.timestamp() * 1000)))
        if self.fail:
            raise ConnectionError("InfluxDB weg")

    def delete(self, key, t_ms):
        self.calls.append(("delete", key, t_ms))
        if self.fail:
            raise ConnectionError("InfluxDB weg")

    def latest(self):
        return {"alt": (1, 1.0)}


def test_wasserwerte_uebernehmen_und_spiegeln(file_db, monkeypatch):
    file_db({"app": {"demo": False}})
    from app import water

    t1, t2 = 1_700_000_000_000, 1_700_086_400_000
    fake = FakeInflux([("ph", t1, 8.1), ("ph", t2, 8.3), ("kh", t2, 9.0)])
    monkeypatch.setattr(water, "_influx_store", lambda: fake)
    water._mirrored_store.cache_clear()

    assert water.get_store() is fake  # vor der Übernahme: wie bisher direkt in der InfluxDB
    assert water.import_from_influx() == 3
    assert water.import_from_influx() == 0  # doppelte werden nicht noch einmal angelegt
    store = water.get_store()
    assert isinstance(store, water.MirroredWaterStore)
    assert store.latest() == {"ph": (t2, 8.3), "kh": (t2, 9.0)}
    assert store.series("ph", datetime.fromtimestamp(0, timezone.utc), datetime.now(timezone.utc)) == [(t1, 8.1), (t2, 8.3)]

    when = datetime.fromtimestamp(t2 / 1000 + 3600, timezone.utc)
    store.write({"no3": 15.0}, when)
    store.write({"no3": 20.0}, when)  # gleicher Zeitpunkt: ersetzt
    assert store.entries(1, "no3") == [{"key": "no3", "t": int(when.timestamp() * 1000), "value": 20.0}]
    store.delete("ph", t1)
    assert [e["t"] for e in store.entries(10, "ph")] == [t2]
    assert [c[0] for c in fake.calls] == ["write", "write", "delete"]  # alles auch in der InfluxDB


def test_wasserwert_gilt_auch_ohne_influxdb(file_db, monkeypatch):
    file_db({"app": {"demo": False}})
    from app import water

    fake = FakeInflux(fail=True)
    store = water.MirroredWaterStore(water.SqlWaterStore(), fake)
    store.write({"ph": 8.0}, datetime.now(timezone.utc))
    assert store.latest()["ph"][1] == 8.0
    assert fake.calls and fake.calls[0][0] == "write"


def test_uebernahme_wartet_auf_influxdb(file_db, monkeypatch):
    file_db({"app": {"demo": False}})
    from app import water

    monkeypatch.setattr(water, "_influx_store", lambda: FakeInflux(fail=True))
    monkeypatch.setattr(water, "IMPORT_RETRY_S", 0.01)
    attempts = []

    real = water.import_from_influx

    def flaky() -> int:
        attempts.append(1)
        if len(attempts) < 3:
            return real()  # wirft, InfluxDB weg
        monkeypatch.setattr(water, "_influx_store", lambda: FakeInflux([("ph", 1, 7.0)]))
        return real()

    monkeypatch.setattr(water, "import_from_influx", flaky)
    asyncio.run(asyncio.wait_for(water.import_loop(), 5))
    assert len(attempts) == 3 and water.imported()


def test_wasserwerte_sind_in_der_sicherung(file_db, monkeypatch):
    file_db({"app": {"demo": False}})
    from app import backup, water

    water.SqlWaterStore().write({"ph": 8.2}, datetime.now(timezone.utc))
    info = backup.create()
    con = sqlite3.connect(Path(backup.folder()) / info["name"])
    assert con.execute("SELECT parameter, value FROM water_values").fetchall() == [("ph", 8.2)]
    con.close()


# ------------------------------------------------------------------ Nr. 6: Ersatz-Temperatur und Neustart
class BrokenProvider:
    def last(self):
        raise ConnectionError("InfluxDB weg")


class OldProvider:
    def last(self):
        return (int((time.time() - 3600) * 1000), 24.0)


def _real_config(make_config, tmp_path: Path, fallback: str | None = "hm.0.sensor.TEMPERATURE"):
    make_config({"app": {"demo": False, "db_path": str(tmp_path / "a.db")},
                 "temperature_source": {"fallback_state": fallback}})
    from app.controls import get_controls

    ctl = get_controls()

    class FakeIo:
        values = {"hm.0.sensor.TEMPERATURE": {"val": 25.4, "ts": int(time.time() * 1000) - 20_000}}

        async def get_many(self, ids):
            return {i: self.values.get(i) for i in ids}, True

    ctl.io = FakeIo()
    return ctl


@pytest.mark.parametrize("provider", [BrokenProvider(), OldProvider()])
def test_temperatur_aus_iobroker_wenn_influxdb_nichts_liefert(make_config, tmp_path, monkeypatch, provider):
    _real_config(make_config, tmp_path)
    from app import temperature

    monkeypatch.setattr(temperature, "get_provider", lambda: provider)
    r = asyncio.run(temperature.current())
    assert r.source == "iobroker" and r.point[1] == 25.4
    assert (r.influx_error is not None) == isinstance(provider, BrokenProvider)


def test_ohne_ersatzquelle_bleibt_es_beim_fehler(make_config, tmp_path, monkeypatch):
    _real_config(make_config, tmp_path, fallback=None)
    from app import temperature

    monkeypatch.setattr(temperature, "get_provider", lambda: BrokenProvider())
    r = asyncio.run(temperature.current())
    assert r.point is None and r.influx_error is not None


def test_ersatzwert_ohne_zahl_wird_ignoriert(make_config, tmp_path, monkeypatch):
    ctl = _real_config(make_config, tmp_path)
    from app import temperature

    ctl.io.values["hm.0.sensor.TEMPERATURE"] = {"val": "kaputt", "ts": 1}
    monkeypatch.setattr(temperature, "get_provider", lambda: BrokenProvider())
    assert asyncio.run(temperature.current()).point is None


def test_heizung_regelt_mit_ersatzwert(make_config, tmp_path, monkeypatch):
    make_config({"heating": {"device": "heater"}, "temperature_limits": {"target": 25.5},
                 "temperature_source": {"fallback_state": "x.temp"}})
    from app import heating, temperature
    from app.temperature import Reading

    async def current() -> Reading:
        return Reading((int(time.time() * 1000), 24.0), "iobroker", ConnectionError("weg"))

    monkeypatch.setattr(temperature, "current", current)
    h = heating.Heating()
    from app.controls import get_controls

    asyncio.run(get_controls().refresh())
    asyncio.run(h.tick())
    assert h.state in ("heating", "idle") and h.snapshot()["source"] == "iobroker"


def test_sperre_und_pause_ueberstehen_neustart(file_db):
    file_db({"heating": {"device": "heater"}, "temperature_limits": {"target": 25.5}})
    from app.heating import Heating

    h = Heating()
    h.lock = {"since": time.time() - 60, "run_min": 130, "limit_min": 120}
    h.pause_until, h.pause_scene = time.time() + 600, "Fütterung"
    h.save_state()
    h2 = Heating()
    h2.load_state()
    assert h2.lock == h.lock and h2.pause_scene == "Fütterung" and h2.pause_until == pytest.approx(h.pause_until)

    h.pause_until = time.time() - 1  # abgelaufen: bleibt weg
    h.save_state()
    h3 = Heating()
    h3.load_state()
    assert h3.pause_until is None and h3.lock


def test_uebersicht_zeigt_ersatzwert(make_config, monkeypatch):
    make_config()
    from app import main
    from app.temperature import Reading

    async def current() -> Reading:
        return Reading((int(time.time() * 1000), 25.1), "iobroker", ConnectionError("weg"))

    monkeypatch.setattr(main, "current", current)
    with TestClient(main.app) as c:
        body = c.get("/api/dashboard").json()
    assert body["temperature"]["value"] == 25.1 and body["temperature"]["source"] == "iobroker"
    assert body["history_24h"] == []
    assert any("direkt aus ioBroker" in a["text"] for a in body["alerts"])
