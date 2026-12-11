"""API im Demo-Modus: startet die App komplett (inkl. Hintergrundaufgaben) ohne InfluxDB und ioBroker."""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client_factory(make_config):
    clients = []

    def _client(data=None, **env):
        make_config(data, **env)
        from app.main import app

        c = TestClient(app)
        c.__enter__()
        clients.append(c)
        return c

    yield _client
    for c in clients:
        c.__exit__(None, None, None)


def test_health(client_factory):
    c = client_factory()
    r = c.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and set(body["tasks"]) >= {"polling", "scheduler", "heating", "notifier", "backup"}


def test_gastzugang_bei_auth_none(client_factory):
    c = client_factory()
    status = c.get("/api/auth/status").json()
    assert status["guest_access"] is True and status["authenticated"] is True and status["user"] is None
    assert status["role"] == "viewer"
    r = c.get("/api/dashboard")
    assert r.status_code == 200
    body = r.json()
    assert body["demo"] is True
    assert body["temperature"]["value"] > 0
    assert body["history_24h"]


def _users_client(client_factory, **auth_cfg):
    return client_factory({"auth": {"mode": "users", **auth_cfg}}, AQUARIUM_SECRET_KEY="test-schluessel")


def _login(c, username="admin", password="aquarium", ua="testclient"):
    r = c.post("/api/auth/login", json={"username": username, "password": password}, headers={"User-Agent": ua})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _admin(c, ua="testclient"):
    """Anmelden als Standard-Admin und das Standardpasswort ändern (sonst ist alles andere gesperrt)."""
    h = _login(c, ua=ua)
    if c.get("/api/auth/me", headers=h).json()["must_change_password"]:
        r = c.post("/api/auth/password", json={"current": "aquarium", "new": "neues-passwort"}, headers=h)
        assert r.status_code == 200, r.text
    return h


def test_anmeldung(client_factory):
    c = _users_client(client_factory, max_attempts=3)
    assert c.get("/api/dashboard").status_code == 401
    assert c.get("/api/auth/status").json()["authenticated"] is False
    assert c.post("/api/auth/login", json={"username": "admin", "password": "falsch!!"}).status_code == 401
    assert c.post("/api/auth/login", json={"username": "niemand", "password": "aquarium"}).status_code == 401

    r = c.post("/api/auth/login", json={"username": " Admin ", "password": "aquarium"})  # Groß/klein egal
    assert r.status_code == 200
    assert r.json()["user"] == {"id": 1, "username": "admin", "role": "admin", "must_change_password": True}
    headers = {"Authorization": f"Bearer {r.json()['token']}"}
    status = c.get("/api/auth/status", headers=headers).json()
    assert status["authenticated"] is True and status["user"]["username"] == "admin"
    assert c.get("/api/dashboard", headers={"Authorization": "Bearer falsch.token"}).status_code == 401


def test_standardpasswort_muss_geaendert_werden(client_factory):
    c = _users_client(client_factory)
    h = _login(c)
    r = c.get("/api/dashboard", headers=h)
    assert r.status_code == 403 and r.headers["x-auth-reason"] == "password_change_required"
    assert c.get("/api/users", headers=h).status_code == 403
    assert c.get("/api/auth/me", headers=h).json()["must_change_password"] is True
    bad = c.post("/api/auth/password", json={"current": "aquarium", "new": "kurz"}, headers=h)
    assert bad.status_code == 422 and "8" in bad.json()["detail"]
    assert c.post("/api/auth/password", json={"current": "aquarium", "new": "aquarium"}, headers=h).status_code == 422
    assert c.post("/api/auth/password", json={"current": "falsch", "new": "neues-passwort"}, headers=h).status_code == 400
    assert c.post("/api/auth/password", json={"current": "aquarium", "new": "neues-passwort"}, headers=h).status_code == 200
    assert c.get("/api/dashboard", headers=h).status_code == 200  # dieses Gerät bleibt angemeldet
    assert c.post("/api/auth/login", json={"username": "admin", "password": "aquarium"}).status_code == 401
    _login(c, password="neues-passwort")


def test_abmelden_widerruft_token(client_factory):
    c = _users_client(client_factory)
    h1 = _admin(c, ua="Handy")
    h2 = _login(c, password="neues-passwort", ua="PC")
    assert c.post("/api/auth/logout", headers=h1).json() == {"ok": True}
    assert c.get("/api/dashboard", headers=h1).status_code == 401
    assert c.get("/api/dashboard", headers=h2).status_code == 200
    assert c.post("/api/auth/logout").status_code == 200  # ohne Token: kein Fehler


def test_geraete_verwalten(client_factory):
    c = _users_client(client_factory)
    assert c.get("/api/auth/sessions").status_code == 401
    me = _admin(c, ua="PC")
    handy, tablet = _login(c, password="neues-passwort", ua="Handy"), _login(c, password="neues-passwort", ua="Tablet")
    sessions = c.get("/api/auth/sessions", headers=me).json()
    assert {s["user_agent"]: s["current"] for s in sessions} == {"PC": True, "Handy": False, "Tablet": False}

    handy_id = next(s["id"] for s in sessions if s["user_agent"] == "Handy")
    assert c.delete(f"/api/auth/sessions/{handy_id}", headers=me).status_code == 200
    assert c.delete(f"/api/auth/sessions/{handy_id}", headers=me).status_code == 404
    assert c.get("/api/dashboard", headers=handy).status_code == 401

    assert c.delete("/api/auth/sessions", headers=me).json() == {"revoked": 1}  # alle außer diesem
    assert c.get("/api/dashboard", headers=tablet).status_code == 401
    assert c.get("/api/dashboard", headers=me).status_code == 200
    assert c.delete("/api/auth/sessions", params={"keep_current": "false"}, headers=me).json() == {"revoked": 1}
    assert c.get("/api/dashboard", headers=me).status_code == 401


def test_geraeteliste_fuer_gast_leer(client_factory):
    c = client_factory()
    assert c.get("/api/auth/sessions").json() == []


def test_login_sperre(client_factory):
    c = _users_client(client_factory, max_attempts=2)
    for _ in range(2):
        assert c.post("/api/auth/login", json={"username": "admin", "password": "falsch!!"}).status_code == 401
    assert c.post("/api/auth/login", json={"username": "admin", "password": "aquarium"}).status_code == 429


def test_temperaturverlauf(client_factory):
    c = client_factory()
    r = c.get("/api/temperature/history", params={"range": "7d"})
    assert r.status_code == 200
    body = r.json()
    assert body["window_s"] == 1800 and body["points"]
    assert c.get("/api/temperature/history", params={"range": "1y"}).status_code == 400
    bad = c.get("/api/temperature/history", params={"start": "2026-06-02T00:00:00Z", "end": "2026-06-01T00:00:00Z"})
    assert bad.status_code == 400


def test_sprache_ueber_header(client_factory):
    c = _users_client(client_factory)
    assert c.get("/api/dashboard", headers={"X-Lang": "de"}).json()["detail"] == "Nicht angemeldet"
    assert c.get("/api/dashboard", headers={"X-Lang": "en"}).json()["detail"] != "Nicht angemeldet"



@pytest.mark.parametrize(("env", "expected"), [
    ({}, False),
    ({"INVOCATION_ID": "abc"}, True),          # systemd
    ({"AQUARIUM_SUPERVISED": "1"}, True),      # Docker-Image
    ({"AQUARIUM_SUPERVISED": "0"}, False),
])
def test_neustart_ueberwacht(monkeypatch, env, expected):
    from app.api_settings import _supervised

    for var in ("INVOCATION_ID", "AQUARIUM_SUPERVISED"):
        monkeypatch.delenv(var, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert _supervised() is expected


def test_wasserwerte_mit_verlauf_und_trend(client_factory):
    c = client_factory()
    params = c.get("/api/water/parameters").json()
    nitrat = next(p for p in params if p["key"] == "nitrat")
    assert nitrat["spark"] and all(len(pt) == 2 for pt in nitrat["spark"])
    assert nitrat["spark"] == sorted(nitrat["spark"])
    assert nitrat["trend"]["direction"] in ("up", "down", "stable")
    assert nitrat["trend"]["rating"] in ("good", "bad", "neutral")
    # Ammonium im Demo nur alle paar Wochen: ohne genug Messungen kein Trend, aber kein Fehler
    assert all("trend" in p and "spark" in p for p in params)


def test_uebersicht_zeigt_alarmpause_beim_wasserwechsel(client_factory):
    import asyncio
    import time

    from app.config import get_config
    from app.controls import get_controls

    c = client_factory()
    ctl, trigger = get_controls(), get_config().waterchange.trigger_id
    assert c.get("/api/dashboard").json()["temperature"]["alarm_pause"] is None
    asyncio.run(ctl.io.set(trigger, True))  # Demo-ioBroker: nur Werte im Speicher
    ctl.updated = 0
    c.get("/api/controls")                   # liest den Zustand in der Schleife der App neu
    assert c.get("/api/dashboard").json()["temperature"]["alarm_pause"] == {"until": None}
    asyncio.run(ctl.io.set(trigger, False))
    ctl.updated = 0
    c.get("/api/controls")
    until = c.get("/api/dashboard").json()["temperature"]["alarm_pause"]["until"]
    assert abs(until / 1000 - (time.time() + 30 * 60)) < 60  # 30 Minuten Nachlaufzeit
