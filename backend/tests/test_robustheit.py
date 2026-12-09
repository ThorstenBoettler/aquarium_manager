"""Robustheit (2.16.0): Push-Versand, Werte aus der Anfrage in InfluxDB-Abfragen, ioBroker-Ausfall, ungültige
gespeicherte Einstellungen, SQLite im WAL-Modus und komprimierte Antworten."""
from __future__ import annotations

import asyncio
import sqlite3
import time
from pathlib import Path

import pytest
import requests
from fastapi.testclient import TestClient

from app import config
from tests.test_users import PASSWORT, login


@pytest.fixture
def client(make_config, tmp_path: Path):
    """Demo mit Datenbank-Datei (für WAL und Sicherungen) und angemeldetem Admin."""
    path = tmp_path / "data" / "aquarium.db"
    make_config({"app": {"db_path": str(path)}, "auth": {"mode": "users"}}, AQUARIUM_SECRET_KEY="test-schluessel")
    from app.main import app

    with TestClient(app) as c:
        h = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=h).status_code == 200
        c.admin = h
        c.db = path
        yield c


# ------------------------------------------------------------------ Push
@pytest.mark.parametrize("url, ok", [
    ("https://fcm.googleapis.com/fcm/send/abc", True),                    # Chrome, Android, Opera
    ("https://updates.push.services.mozilla.com/wpush/v2/abc", True),    # Firefox
    ("https://web.push.apple.com/QGx", True),                             # Safari, iOS
    ("https://wns2-par02p.notify.windows.com/w/?token=abc", True),       # Edge
    ("http://fcm.googleapis.com/fcm/send/abc", False),                    # kein https
    ("https://fcm.googleapis.com:8443/fcm/send/abc", False),
    ("https://user@fcm.googleapis.com/fcm/send/abc", False),
    ("https://fcm.googleapis.com.example.org/abc", False),
    ("https://evilfcm.googleapis.com/abc", False),
    ("https://192.168.1.10/admin", False),
    ("https://localhost/x", False),
    ("kein link", False),
])
def test_push_nur_bekannte_dienste(url, ok):
    from app.push import endpoint_allowed

    assert endpoint_allowed(url) is ok


def test_push_abo_mit_fremder_adresse_abgelehnt(client):
    keys = {"p256dh": "k", "auth": "a"}
    r = client.post("/api/push/subscribe", json={"endpoint": "https://192.168.1.10/x", "keys": keys}, headers=client.admin)
    assert r.status_code == 422 and "Push-Dienst" in r.json()["detail"]
    r = client.post("/api/push/subscribe", json={"endpoint": "https://fcm.googleapis.com/fcm/send/x", "keys": keys},
                    headers=client.admin)
    assert r.status_code == 201


def test_push_versand_laeuft_nach_fehler_weiter(client, monkeypatch):
    """Ein nicht erreichbarer Push-Dienst darf die Zustellung an die übrigen Geräte nicht verhindern (bis 2.15 brach
    der Versand beim ersten Netzwerkfehler ab)."""
    import pywebpush

    from app import db, push

    with db.session() as s:
        for name in ("kaputt", "gut"):
            s.add(db.PushSubscription(endpoint=f"https://fcm.googleapis.com/fcm/send/{name}", p256dh="k", auth="a",
                                      user_agent=""))
    calls: list[tuple[str, object, object]] = []

    def fake_webpush(subscription_info, **kw):  # noqa: ANN001, ANN003, ANN202
        calls.append((subscription_info["endpoint"].rsplit("/", 1)[1], kw.get("timeout"), (kw.get("headers") or {}).get("Urgency")))
        if subscription_info["endpoint"].endswith("kaputt"):
            raise requests.ConnectionError("Push-Dienst nicht erreichbar")

    monkeypatch.setattr(pywebpush, "webpush", fake_webpush)
    assert asyncio.run(push.send_all("Titel", "Text", urgency="high")) == 1
    assert [c[0] for c in calls] == ["kaputt", "gut"]
    assert all(c[1] == push.SEND_TIMEOUT_S and c[2] == "high" for c in calls)
    assert push.subscription_count() == 2  # ein Netzwerkfehler löscht kein Abo


# ------------------------------------------------------------------ Werte aus der Anfrage in InfluxDB-Abfragen
def test_geraetefilter_nur_bekannte_geraete(client):
    h = client.admin
    assert client.get("/api/log/events", params={"device": 'x") |> yield()'}, headers=h).status_code == 404
    assert client.get("/api/log/events", params={"device": "filter"}, headers=h).status_code == 200
    assert client.get("/api/log/events", params={"device": "feeding"}, headers=h).status_code == 200
    assert client.get("/api/export/log", params={"device": 'x"'}, headers=h).status_code == 404
    assert client.get("/api/water/entries", params={"key": 'kh") |> yield()'}, headers=h).status_code == 404
    assert client.get("/api/water/entries", params={"key": "kh"}, headers=h).status_code == 200
    assert client.delete("/api/water/values/kh%22/1700000000000", headers=h).status_code == 404


def test_flux_werte_werden_maskiert(demo_config):
    from app.events import InfluxEventStore

    flux = InfluxEventStore().query_flux("-1h", "now()", 'a") |> drop() //')
    assert 'r.device == "a\\") |> drop() //"' in flux


# ------------------------------------------------------------------ ioBroker-Ausfall
class Unreachable:
    async def get_many(self, ids):  # noqa: ANN001, ANN201
        return dict.fromkeys(ids), False

    async def set(self, *_):  # noqa: ANN002, ANN201
        raise AssertionError("ohne ioBroker wird nichts geschaltet")


def test_iobroker_ausfall_zustaende_unbekannt(make_config):
    make_config({"heating": {"device": "heater"}})
    from app.controls import get_controls
    from app.heating import get_heating

    ctl = get_controls()
    asyncio.run(ctl.refresh())
    assert ctl.io_ok and ctl.on["filter"] is True and ctl.pump_speed is not None and ctl.wc_active is False

    ctl.io = Unreachable()
    asyncio.run(ctl.refresh())
    assert not ctl.io_ok
    assert set(ctl.on.values()) == {None}
    assert ctl.pump_speed is None and ctl.feed_active is None and ctl.wc_active is None
    assert {d["on"] for d in ctl.snapshot()["devices"]} == {None}

    # Die Regelung rechnet nicht mit dem alten Zustand weiter, sondern wartet
    h = get_heating()
    asyncio.run(h.regulate((int(time.time() * 1000), 24.0)))
    assert h.state == "unknown" and h.lock is None


# ------------------------------------------------------------------ Ungültige gespeicherte Einstellungen
def test_ungueltiger_abschnitt_verwirft_nur_sich_selbst(demo_config):
    config.write_override("tank", {"volume_l": 300})
    config.write_override("heating", {"device": "heater", "hysteresis_c": 99})
    config.get_config.cache_clear()
    cfg = config.get_config()
    assert cfg.tank.volume_l == 300            # gültiger Abschnitt gilt weiter
    assert cfg.heating.hysteresis_c == 0.2     # ungültiger fällt auf config.yaml zurück
    assert list(config.invalid_sections) == ["heating"] and "hysteresis_c" in config.invalid_sections["heating"]


def test_einstellungen_zeigen_ungueltige_abschnitte(client):
    h = client.admin
    config.write_override("heating", {"hysteresis_c": 99})
    assert [i["section"] for i in client.get("/api/settings", headers=h).json()["invalid"]] == ["heating"]
    # Andere Abschnitte lassen sich trotzdem speichern, der fehlerhafte lässt sich korrigieren
    assert client.put("/api/settings/tank", json={"value": {"volume_l": 200}}, headers=h).status_code == 200
    assert client.put("/api/settings/heating", json={"value": {"hysteresis_c": 0.3}}, headers=h).status_code == 200
    assert client.get("/api/settings", headers=h).json()["invalid"] == []
    assert config.get_config().heating.hysteresis_c == 0.3


# ------------------------------------------------------------------ SQLite und Komprimierung
def test_sqlite_wal_und_eigenstaendige_sicherung(client):
    con = sqlite3.connect(client.db)
    try:
        assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        con.close()
    name = client.post("/api/system/backups", headers=client.admin).json()["name"]
    saved = client.db.parent / "backups" / name
    con = sqlite3.connect(saved)
    try:
        assert con.execute("PRAGMA journal_mode").fetchone()[0] == "delete"  # Sicherung = eine einzelne Datei
        assert con.execute("SELECT count(*) FROM users").fetchone()[0] >= 1
    finally:
        con.close()


def test_antworten_komprimiert(client):
    r = client.get("/api/settings", headers={**client.admin, "Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers.get("content-encoding") == "gzip"
    r = client.get("/api/health", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in r.headers  # kleine Antworten bleiben unkomprimiert
