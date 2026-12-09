"""Paket D (2.19.0): Sprache je Benutzer, Härtung, erstes Passwort, InfluxDB-Abfragen und die Anbindungen
(ioBroker, InfluxDB, Push, Sicherheitsabschaltung) mit simulierten Antworten."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.test_users import PASSWORT, login, login_ready, make_user


@pytest.fixture
def client(make_config, tmp_path: Path):
    """Demo mit Datenbank-Datei und angemeldetem Admin."""
    path = tmp_path / "data" / "aquarium.db"
    make_config({"app": {"db_path": str(path)}, "auth": {"mode": "users"}}, AQUARIUM_SECRET_KEY="test-schluessel")
    from app.main import app

    with TestClient(app) as c:
        h = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=h).status_code == 200
        c.admin = h
        yield c


# ------------------------------------------------------------------ Sprache je Benutzer (Nr. 14)
def _add_sub(user_id: int | None, n: int) -> None:
    from app.db import PushSubscription, session

    with session() as s:
        s.add(PushSubscription(endpoint=f"https://fcm.googleapis.com/fcm/send/{n}", p256dh="k", auth="a", user_id=user_id))


def test_sprache_je_benutzer_und_push_je_empfaenger(client, monkeypatch):
    from app import i18n, push
    from app.db import User, session
    from app.i18n import _

    make_user(client, client.admin, "anna", "user")
    h = login_ready(client, "anna")
    # Anna nutzt die App auf Englisch, der Admin auf Deutsch
    assert client.get("/api/controls", headers={**h, "X-Lang": "en"}).status_code == 200
    assert client.get("/api/controls", headers={**client.admin, "X-Lang": "de"}).status_code == 200
    with session() as s:
        langs = {u.username: u.language for u in s.query(User)}
        anna, admin = (next(u.id for u in s.query(User) if u.username == n) for n in ("anna", "admin"))
    assert langs == {"admin": "de", "anna": "en"}
    assert i18n.default_lang() == "de"  # die Sprache eines Users ändert nicht die des Servers

    _add_sub(anna, 1)
    _add_sub(admin, 2)
    _add_sub(None, 3)  # Gerät ohne Konto: Sprache des Servers
    sent: list[tuple[str, dict]] = []
    monkeypatch.setattr(push, "_send_one", lambda sub, payload, urgency="normal": sent.append((sub["endpoint"][-1], json.loads(payload))))
    assert push.recipient_languages() == {"de", "en"}
    n = asyncio.run(push.send_all(lambda: _("Wartung fällig"), lambda: _("Hintergrundaufgabe hängt"), tag="t"))
    assert n == 3
    by = {e: p["title"] for e, p in sent}
    assert by["1"] == "Maintenance due" and by["2"] == "Wartung fällig" and by["3"] == "Wartung fällig"


def test_admin_bestimmt_sprache_des_servers(client):
    from app import i18n
    from app.db import get_setting

    client.get("/api/controls", headers={**client.admin, "X-Lang": "en"})
    assert i18n.default_lang() == "en" and get_setting("language") == "en"
    # Die Antwort selbst ist in der Sprache der Anfrage, unabhängig von der des Servers
    de = client.post("/api/auth/login", json={"username": "admin", "password": "falsch"}, headers={"X-Lang": "de"})
    en = client.post("/api/auth/login", json={"username": "admin", "password": "falsch"}, headers={"X-Lang": "en"})
    assert de.status_code == en.status_code == 401 and de.json()["detail"] != en.json()["detail"]


def test_anfragesprache_gilt_nur_fuer_die_anfrage(client):
    from app import i18n

    r = client.get("/api/nicht-da-xyz", headers={"X-Lang": "en"})
    assert r.status_code == 404
    assert i18n.get_lang() == "de"  # nach der Anfrage wieder die Sprache des Servers


def test_benachrichtigung_in_sprache_des_empfaengers(client, monkeypatch):
    """Notifier: Alarmtext wird für jede Empfängersprache gebaut, die Entscheidung (senden/merken) fällt einmal."""
    from app import notifier, push
    from app.db import User, session

    with session() as s:
        admin = next(u for u in s.query(User) if u.username == "admin")
        admin.language = "en"
        admin_id = admin.id
    _add_sub(admin_id, 1)
    _add_sub(None, 2)
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(push, "_send_one", lambda sub, payload, urgency="normal": sent.append((sub["endpoint"][-1], json.loads(payload)["title"])))
    n = notifier.Notifier()

    async def gather():  # noqa: ANN202
        from app.i18n import _

        return {"wc:long": notifier.Alert("waterchange_mode", _("Wasserwechsel-Modus noch aktiv"), "x")}, set()

    monkeypatch.setattr(n, "gather", gather)
    monkeypatch.setattr(n, "maintenance_due", lambda: asyncio.sleep(0))
    monkeypatch.setattr(n, "supplies_low", lambda: asyncio.sleep(0))
    monkeypatch.setattr(n, "digest", lambda: asyncio.sleep(0))
    asyncio.run(n.tick())
    assert dict(sent) == {"1": "Water change mode still active", "2": "Wasserwechsel-Modus noch aktiv"}
    assert "wc:long" in n.sent


# ------------------------------------------------------------------ Härtung (Nr. 17)
def test_sicherheits_header(client):
    r = client.get("/api/health")
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
    assert r.headers["Referrer-Policy"] == "same-origin"


def test_api_doku_nur_wenn_eingeschaltet(make_config):
    make_config()
    from app.main import app

    with TestClient(app) as c:
        assert c.get("/api/docs").status_code == 404
        assert c.get("/api/openapi.json").status_code == 404
    make_config({"app": {"api_docs": True}})
    with TestClient(app) as c:
        assert c.get("/api/docs").status_code == 200
        assert "/api/health" in c.get("/api/openapi.json").json()["paths"]


def test_erstes_passwort_zufaellig(make_config, tmp_path):
    """Neue Installation (nicht Demo): zufälliges Passwort in einer Datei neben der Datenbank, nach dem Ändern weg."""
    db_file = tmp_path / "daten" / "aquarium.db"
    make_config({"app": {"demo": False, "db_path": str(db_file)}, "auth": {"mode": "users"}},
                AQUARIUM_SECRET_KEY="test-schluessel")
    from app import db

    db.init_db()
    pw_file = db_file.parent / "initial_password"
    password = pw_file.read_text().strip()
    assert len(password) >= 12 and password != "aquarium"
    assert pw_file.stat().st_mode & 0o077 == 0  # nur für den Dienst lesbar
    from app import auth, users

    with db.session() as s:
        admin = s.query(db.User).one()
        assert admin.must_change_password and auth.verify_password(password, admin.password_hash)
        uid = admin.id
    users.change_own_password(uid, password, "ein-neues-passwort", None)
    assert not pw_file.exists()


def test_erstes_passwort_von_install_sh_wird_uebernommen(make_config, tmp_path):
    db_file = tmp_path / "aquarium.db"
    make_config({"app": {"demo": False, "db_path": str(db_file)}}, AQUARIUM_SECRET_KEY="test-schluessel")
    from app import auth, db

    path, password = db.create_initial_password(db_file)  # wie install.sh
    assert db.create_initial_password(db_file) == (path, password)  # zweiter Aufruf: dasselbe Passwort
    db.init_db()
    with db.session() as s:
        assert auth.verify_password(password, s.query(db.User).one().password_hash)


def test_dienstdatei_gehaertet():
    unit = (Path(__file__).parents[2] / "deploy" / "aquarium.service").read_text()
    for opt in ("NoNewPrivileges=true", "ProtectSystem=full", "ProtectKernelTunables=true", "RestrictSUIDSGID=true",
                "CapabilityBoundingSet=", "--host ${AQUARIUM_HOST}"):
        assert opt in unit
    assert "ProtectSystem=strict" not in unit  # sonst wäre eine NAS-Freigabe unter /mnt nicht beschreibbar


def test_paketversionen_festgeschrieben():
    root = Path(__file__).parents[1]
    lock = (root / "requirements.lock").read_text()
    pins = {line.split("==")[0].lower() for line in lock.splitlines() if "==" in line and not line.startswith("#")}
    wanted = {line.split(">")[0].split("[")[0].strip().lower() for line in (root / "requirements.txt").read_text().splitlines()
              if line.strip() and not line.startswith("#")}
    assert wanted <= pins, wanted - pins
    assert "requirements.lock" in (root.parent / "Dockerfile").read_text()
    assert "requirements.lock" in (root.parent / "deploy" / "install.sh").read_text()


# ------------------------------------------------------------------ InfluxDB (Nr. 13)
class FakeRecord:
    def __init__(self, t: datetime, v):  # noqa: ANN001
        self.t, self.v = t, v

    def get_time(self) -> datetime:
        return self.t

    def get_value(self):  # noqa: ANN201
        return self.v


class FakeQueryApi:
    def __init__(self, tables: list[list[FakeRecord]]) -> None:
        self.tables = tables
        self.queries: list[str] = []

    def query(self, flux: str):  # noqa: ANN201
        self.queries.append(flux)
        return [SimpleNamespace(records=recs) for recs in self.tables]


def _influx_provider(make_config, tables, filter_tags=None):  # noqa: ANN001, ANN202
    make_config({"app": {"demo": False}, "influx": {"temperature": {"bucket": 'iob"roker', "measurement": "temp",
                                                                    "filter_tags": filter_tags or {}}}})
    from app import temperature

    prov = temperature.InfluxProvider.__new__(temperature.InfluxProvider)
    prov.cfg = temperature.get_config().influx.temperature
    prov.query_api = FakeQueryApi(tables)
    prov._last = None
    return prov


def test_letzter_wert_ohne_sortieren_und_zwischengespeichert(make_config, monkeypatch):
    t1 = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 12, 9, 10, 5, tzinfo=timezone.utc)
    prov = _influx_provider(make_config, [[FakeRecord(t1, 25.0)], [FakeRecord(t2, "25.4")], [FakeRecord(t2, "kaputt")]],
                            {"room": "aqua"})
    assert prov.last() == (int(t2.timestamp() * 1000), 25.4)  # neueste Reihe gewinnt, Text-Zahl wird umgewandelt
    flux = prov.query_api.queries[0]
    assert "sort(" not in flux and "group()" not in flux and flux.rstrip().endswith("|> last()")
    assert 'bucket: "iob\\"roker"' in flux and 'r["room"] == "aqua"' in flux
    prov.last()
    assert len(prov.query_api.queries) == 1  # innerhalb von 10 s aus dem Zwischenspeicher
    from app import temperature

    monkeypatch.setattr(temperature, "LAST_CACHE_S", 0)
    prov.last()
    assert len(prov.query_api.queries) == 2


def test_letzter_wert_leer(make_config):
    prov = _influx_provider(make_config, [])
    assert prov.last() is None


def test_uebersicht_fragt_influxdb_nur_alle_30_s(make_config, monkeypatch):
    from app import main, temperature

    prov = _influx_provider(make_config, [[FakeRecord(datetime.now(timezone.utc), 25.0)]])
    now = datetime.now(timezone.utc)
    main._overview(prov, now)
    n = len(prov.query_api.queries)
    assert n == 6  # 2× Mittel (Trend), Minimum, Maximum, Mittel (24 h), Verlauf
    main._overview(prov, now)
    assert len(prov.query_api.queries) == n
    monkeypatch.setattr(main, "OVERVIEW_CACHE_S", 0)
    main._overview(prov, now)
    assert len(prov.query_api.queries) == 2 * n
    # Demo/Test-Anbieter werden nie zwischengespeichert
    demo = temperature.DemoProvider()
    assert main._overview(demo, now) is not main._overview(demo, now)


def test_schaltprotokoll_abfrage_maskiert(make_config):
    make_config({"influx": {"app_bucket": 'aq"x'}})
    from app import events

    store = events.InfluxEventStore.__new__(events.InfluxEventStore)
    store.cfg = events.get_config().influx
    flux = store.query_flux("-1d", "now()", 'x") |> drop(')
    assert 'bucket: "aq\\"x"' in flux and 'r.device == "x\\") |> drop("' in flux


# ------------------------------------------------------------------ ioBroker (Nr. 15)
def _iobroker(make_config, handler):  # noqa: ANN001, ANN202
    make_config({"app": {"demo": False}, "iobroker": {"url": "http://iob.test:8093/"}})
    from app.iobroker import IoBroker

    io = IoBroker()
    io.client = httpx.AsyncClient(base_url="http://iob.test:8093", transport=httpx.MockTransport(handler))
    return io


def test_iobroker_lesen(make_config):
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.url.raw_path.decode())
        if "fehlt" in req.url.path:
            return httpx.Response(404)
        if "kaputt" in req.url.path:
            return httpx.Response(200, text="kein json")
        if "fehler" in req.url.path:
            return httpx.Response(500)
        return httpx.Response(200, json={"val": True, "ts": 1, "lc": 1})

    io = _iobroker(make_config, handler)
    out, ok = asyncio.run(io.get_many(["shelly.0.SHPLG#1.Relay0.Switch", "x.fehlt", "x.kaputt", "x.fehler"]))
    assert ok is True
    assert out["shelly.0.SHPLG#1.Relay0.Switch"]["val"] is True
    assert out["x.fehlt"] is None and out["x.kaputt"] is None and out["x.fehler"] is None
    assert "/v1/state/shelly.0.SHPLG%231.Relay0.Switch" in seen  # # wird kodiert, sonst schneidet httpx ab


def test_iobroker_nicht_erreichbar(make_config):
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("weg", request=req)

    io = _iobroker(make_config, handler)
    out, ok = asyncio.run(io.get_many(["a", "b"]))
    assert ok is False and out == {"a": None, "b": None}


def test_iobroker_schalten_mit_rueckfall(make_config):
    calls: list[tuple[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, str(req.url)))
        if req.method == "PATCH":
            return httpx.Response(405)
        return httpx.Response(200, json={})

    io = _iobroker(make_config, handler)
    asyncio.run(io.set("a.b", True))
    assert calls[0][0] == "PATCH" and calls[1] == ("GET", "http://iob.test:8093/v1/state/a.b?value=true")

    def handler_err(req: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    io = _iobroker(make_config, handler_err)
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(io.set("a.b", False))


# ------------------------------------------------------------------ Push (Nr. 15)
def test_push_fehler_je_abo(client, monkeypatch):
    from pywebpush import WebPushException

    from app import push
    from app.db import PushSubscription, session

    for n in (1, 2, 3):
        _add_sub(None, n)

    def webpush(subscription_info, **kw):  # noqa: ANN001, ANN003, ANN202
        n = subscription_info["endpoint"][-1]
        assert kw["timeout"] == push.SEND_TIMEOUT_S and kw["headers"]["Urgency"] == "high"
        if n == "1":
            raise WebPushException("weg", response=SimpleNamespace(status_code=410))
        if n == "2":
            raise ConnectionError("Netz")
        return None

    monkeypatch.setattr("pywebpush.webpush", webpush)
    assert asyncio.run(push.send_all("T", "B", urgency="high")) == 1
    with session() as s:
        left = sorted(x.endpoint[-1] for x in s.query(PushSubscription))
    assert left == ["2", "3"]  # 410 = Abo ungültig, gelöscht; Netzfehler bleibt


def test_push_nur_bekannte_dienste():
    from app import push

    assert push.endpoint_allowed("https://fcm.googleapis.com/fcm/send/abc")
    assert push.endpoint_allowed("https://web.push.apple.com/abc")
    assert not push.endpoint_allowed("http://fcm.googleapis.com/fcm/send/abc")
    assert not push.endpoint_allowed("https://192.168.1.10/push")
    assert not push.endpoint_allowed("https://fcm.googleapis.com.evil.example/x")


# ------------------------------------------------------------------ Sicherheitsabschaltung (Nr. 15)
class FakeControls:
    def __init__(self, on: bool) -> None:
        self.on = {"heater": on}
        self.switched: list[tuple[str, bool, str]] = []

    async def set_device(self, key: str, on: bool, source: str = "app") -> None:
        self.switched.append((key, on, source))
        self.on[key] = on


def _failsafe(make_config, monkeypatch, on=True, **cfg):  # noqa: ANN001, ANN202
    make_config({"failsafe": {"enabled": True, "device": "heater", "max_temp": 28.0, "release_temp": 27.0,
                              "off_if_no_data_min": 30, **cfg}})
    from app import failsafe

    ctl = FakeControls(on)
    monkeypatch.setattr(failsafe, "get_controls", lambda: ctl)
    return failsafe.Failsafe(), ctl


def _pt(value: float, age_min: float = 0) -> tuple[int, float]:
    import time

    return int((time.time() - age_min * 60) * 1000), value


def test_failsafe_uebertemperatur_und_freigabe(make_config, monkeypatch):
    fs, ctl = _failsafe(make_config, monkeypatch)
    asyncio.run(fs.tick(_pt(27.5)))
    assert not fs.tripped and ctl.switched == []
    asyncio.run(fs.tick(_pt(28.0)))
    assert fs.tripped and fs.reason == "overtemp" and ctl.switched == [("heater", False, "failsafe")]
    assert fs.blocks("heater") and not fs.blocks("light")
    asyncio.run(fs.tick(_pt(27.4)))  # zwischen Freigabe und Grenze: bleibt gesperrt
    assert fs.tripped
    asyncio.run(fs.tick(_pt(27.0)))
    assert not fs.tripped and fs.reason is None and fs.since is None


def test_failsafe_ohne_messwerte(make_config, monkeypatch):
    fs, ctl = _failsafe(make_config, monkeypatch)
    asyncio.run(fs.tick(_pt(25.0, age_min=45)))  # zu alt
    assert fs.tripped and fs.reason == "no_data"
    asyncio.run(fs.tick(_pt(25.0, age_min=40)))
    assert fs.tripped  # weiterhin keine frischen Werte
    asyncio.run(fs.tick(_pt(25.0)))
    assert not fs.tripped
    asyncio.run(fs.tick(None))
    assert fs.tripped and fs.reason == "no_data"


def test_failsafe_schaltet_nur_wenn_an_und_versucht_es_erneut(make_config, monkeypatch):
    fs, ctl = _failsafe(make_config, monkeypatch, on=False)
    asyncio.run(fs.tick(_pt(29.0)))
    assert fs.tripped and ctl.switched == []  # war schon aus

    async def broken(key, on, source="app"):  # noqa: ANN001, ANN202
        raise RuntimeError("ioBroker weg")

    ctl.on["heater"] = True
    ctl.set_device = broken
    asyncio.run(fs.tick(_pt(29.0)))  # Fehler wird abgefangen, nächster Durchlauf versucht es wieder
    assert fs.tripped


def test_failsafe_ohne_wertegrenze_fuer_fehlende_daten(make_config, monkeypatch):
    fs, _ = _failsafe(make_config, monkeypatch, off_if_no_data_min=0)
    asyncio.run(fs.tick(None))
    assert not fs.tripped
