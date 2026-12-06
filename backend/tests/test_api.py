"""API im Demo-Modus: startet die App komplett (inkl. Hintergrundaufgaben) ohne InfluxDB und ioBroker."""
import pytest
from fastapi.testclient import TestClient

from app import auth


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
    assert c.get("/api/health").json() == {"ok": True}


def test_ohne_pin_offen(client_factory):
    c = client_factory()
    status = c.get("/api/auth/status").json()
    assert status["auth_required"] is False and status["authenticated"] is True
    r = c.get("/api/dashboard")
    assert r.status_code == 200
    body = r.json()
    assert body["demo"] is True
    assert body["temperature"]["value"] > 0
    assert body["history_24h"]


def test_pin_anmeldung(client_factory):
    c = client_factory({"auth": {"mode": "pin", "max_attempts": 2}},
                       AQUARIUM_PIN_HASH=auth.hash_pin("2468"), AQUARIUM_SECRET_KEY="test-schluessel")
    assert c.get("/api/dashboard").status_code == 401
    assert c.post("/api/auth/login", json={"pin": "0000"}).status_code == 401

    r = c.post("/api/auth/login", json={"pin": "2468"})
    assert r.status_code == 200
    headers = {"Authorization": f"Bearer {r.json()['token']}"}
    assert c.get("/api/auth/status", headers=headers).json()["authenticated"] is True
    assert c.get("/api/dashboard", headers=headers).status_code == 200
    assert c.get("/api/dashboard", headers={"Authorization": "Bearer falsch.token"}).status_code == 401


def _login(c, pin="2468", ua="testclient"):
    r = c.post("/api/auth/login", json={"pin": pin}, headers={"User-Agent": ua})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_abmelden_widerruft_token(client_factory):
    c = client_factory({"auth": {"mode": "pin"}}, AQUARIUM_PIN_HASH=auth.hash_pin("2468"), AQUARIUM_SECRET_KEY="k")
    h1, h2 = _login(c, ua="Handy"), _login(c, ua="PC")
    assert c.post("/api/auth/logout", headers=h1).json() == {"ok": True}
    assert c.get("/api/dashboard", headers=h1).status_code == 401
    assert c.get("/api/dashboard", headers=h2).status_code == 200
    assert c.post("/api/auth/logout").status_code == 200  # ohne Token: kein Fehler


def test_geraete_verwalten(client_factory):
    c = client_factory({"auth": {"mode": "pin"}}, AQUARIUM_PIN_HASH=auth.hash_pin("2468"), AQUARIUM_SECRET_KEY="k")
    assert c.get("/api/auth/sessions").status_code == 401
    me, handy, tablet = _login(c, ua="PC"), _login(c, ua="Handy"), _login(c, ua="Tablet")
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


def test_geraeteliste_ohne_pin_leer(client_factory):
    c = client_factory()
    assert c.get("/api/auth/sessions").json() == []


def test_pin_sperre(client_factory):
    c = client_factory({"auth": {"mode": "pin", "max_attempts": 2}},
                       AQUARIUM_PIN_HASH=auth.hash_pin("2468"), AQUARIUM_SECRET_KEY="test-schluessel")
    for _ in range(2):
        assert c.post("/api/auth/login", json={"pin": "0000"}).status_code == 401
    assert c.post("/api/auth/login", json={"pin": "2468"}).status_code == 429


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
    c = client_factory({"auth": {"mode": "pin"}}, AQUARIUM_PIN_HASH=auth.hash_pin("1"), AQUARIUM_SECRET_KEY="k")
    assert c.get("/api/dashboard", headers={"X-Lang": "de"}).json()["detail"] == "Nicht angemeldet"
    assert c.get("/api/dashboard", headers={"X-Lang": "en"}).json()["detail"] != "Nicht angemeldet"
