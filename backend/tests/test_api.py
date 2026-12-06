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
