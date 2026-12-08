"""Sicherung und Wiederherstellung der Datenbank über die Einstellungen (nur Admin)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import backup, migrate
from tests.test_migrations import SCHEMAS, _legacy
from tests.test_users import PASSWORT, login, login_ready, make_user


@pytest.fixture
def client(make_config, tmp_path: Path):
    path = tmp_path / "data" / "aquarium.db"
    make_config({"app": {"db_path": str(path)}, "auth": {"mode": "users"}}, AQUARIUM_SECRET_KEY="test-schluessel")
    from app.main import app

    with TestClient(app) as c:
        h = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=h).status_code == 200
        c.admin = h
        c.db = path
        yield c


def _water_notes(path: Path) -> list[str]:
    con = sqlite3.connect(path)
    try:
        return [r[0] for r in con.execute("SELECT note FROM water_changes WHERE note != 'Demo' ORDER BY id")]
    finally:
        con.close()


def _add_change(c, note: str) -> None:
    r = c.post("/api/water/changes", json={"liters": 50, "note": note}, headers=c.admin)
    assert r.status_code in (200, 201), r.text


def test_sichern_auflisten_herunterladen_loeschen(client):
    c = client
    _add_change(c, "eins")
    r = c.post("/api/system/backups", headers=c.admin)
    assert r.status_code == 201, r.text
    name = r.json()["name"]
    assert name.startswith("aquarium-manuell-") and r.json()["kind"] == "manuell"
    lst = c.get("/api/system/backups", headers=c.admin).json()
    assert lst["available"] is True and lst["folder"].endswith("backups")
    assert [b["name"] for b in lst["backups"]] == [name]
    dl = c.get(f"/api/system/backups/{name}", headers=c.admin)
    assert dl.status_code == 200 and dl.content[:16] == b"SQLite format 3\x00"
    assert "attachment" in dl.headers["content-disposition"]
    saved = c.db.parent / "backups" / name
    assert _water_notes(saved) == ["eins"]
    # Kein Pfad außerhalb des Sicherungsordners
    for bad in ("..%2Faquarium.db", "aquarium.db", "x.txt", ".wiederherstellung.tmp"):
        assert c.get(f"/api/system/backups/{bad}", headers=c.admin).status_code == 404, bad
    assert c.delete(f"/api/system/backups/{name}", headers=c.admin).json() == {"ok": True}
    assert c.get("/api/system/backups", headers=c.admin).json()["backups"] == []


def test_nur_admin(client):
    c = client
    make_user(c, c.admin, "nutzer", "user")
    h = login_ready(c, "nutzer")
    assert c.get("/api/system/backups", headers=h).status_code == 403
    assert c.post("/api/system/backups", headers=h).status_code == 403
    assert c.post("/api/system/restore", content=b"x", headers=h).status_code == 403
    assert c.get("/api/system/backups").status_code == 401


def test_aufbewahrung_manueller_sicherungen(client, monkeypatch):
    monkeypatch.setattr(backup, "KEEP_MANUAL", 3)
    for _ in range(5):
        assert client.post("/api/system/backups", headers=client.admin).status_code == 201
    names = [b["name"] for b in client.get("/api/system/backups", headers=client.admin).json()["backups"]]
    assert len(names) == 3 and len(set(names)) == 3


def test_wiederherstellen_aus_liste(client):
    c = client
    _add_change(c, "vorher")
    name = c.post("/api/system/backups", headers=c.admin).json()["name"]
    _add_change(c, "danach")
    assert _water_notes(c.db) == ["vorher", "danach"]

    r = c.post(f"/api/system/backups/{name}/restore", headers=c.admin)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["restored"] == name and body["restarting"] is False  # im Test ohne systemd/Docker kein Neustart
    assert body["safety_backup"].startswith("aquarium-vor-wiederherstellung-")
    assert _water_notes(c.db) == ["vorher"]
    # Laufende App sieht den neuen Stand sofort, der vorherige Stand ist gesichert
    notes = [w["note"] for w in c.get("/api/water/changes", headers=c.admin).json()["changes"] if w["note"] != "Demo"]
    assert notes == ["vorher"]
    assert _water_notes(c.db.parent / "backups" / body["safety_backup"]) == ["vorher", "danach"]
    kinds = {b["kind"] for b in c.get("/api/system/backups", headers=c.admin).json()["backups"]}
    assert kinds == {"manuell", "vor-wiederherstellung"}


def test_wiederherstellen_startet_neu_wenn_ueberwacht(client, monkeypatch):
    from app import api_settings
    from app.config import get_config

    calls = []
    monkeypatch.setattr(get_config().app, "demo", False)
    monkeypatch.setenv("AQUARIUM_SUPERVISED", "1")
    monkeypatch.setattr(api_settings, "_schedule_exit", lambda: calls.append(1))
    name = client.post("/api/system/backups", headers=client.admin).json()["name"]
    r = client.post(f"/api/system/backups/{name}/restore", headers=client.admin).json()
    assert r["restarting"] is True and calls == [1]


def test_upload_alter_datenbank_wird_migriert(client, tmp_path):
    """Eine Sicherung von v1.8.4 (vor Alembic) wird beim Wiederherstellen auf den aktuellen Stand gebracht."""
    c = client
    old = tmp_path / "alt" / "aquarium.db"
    _legacy(old, "v1.8.4")
    r = c.post("/api/system/restore", content=old.read_bytes(), headers={**c.admin, "Content-Type": "application/octet-stream"})
    assert r.status_code == 200, r.text
    assert r.json()["migrated_from"] is None
    con = sqlite3.connect(c.db)
    try:
        assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == migrate.head_revision()
        assert con.execute("SELECT note FROM water_changes").fetchall() == [("alt",)]
    finally:
        con.close()
    # Die alte Datenbank hatte noch keine Benutzer: wie beim Start gibt es wieder das Standard-Konto
    assert c.get("/api/system/backups", headers=c.admin).status_code == 401
    h = login(c, "admin", "aquarium")
    assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=h).status_code == 200
    kinds = sorted(b["kind"] for b in c.get("/api/system/backups", headers=h).json()["backups"])
    assert kinds == ["hochgeladen", "vor-wiederherstellung"]


@pytest.mark.parametrize("content, text", [
    (b"", "Keine Datei"),
    (b"kein sqlite" * 10, "keine SQLite-Datenbank"),
])
def test_upload_ungueltig(client, content, text):
    c = client
    r = c.post("/api/system/restore", content=content, headers=c.admin)
    assert r.status_code == 422 and text in r.json()["detail"]
    assert c.get("/api/system/backups", headers=c.admin).json()["backups"] == []  # nichts liegen geblieben


def test_upload_fremde_datenbank_und_neuere_version(client, tmp_path):
    c = client
    fremd = tmp_path / "fremd.db"
    con = sqlite3.connect(fremd)
    con.execute("CREATE TABLE irgendwas (id INTEGER)")
    con.commit()
    con.close()
    r = c.post("/api/system/restore", content=fremd.read_bytes(), headers=c.admin)
    assert r.status_code == 422 and "keine Datenbank des Aquarien Managers" in r.json()["detail"]

    neu = tmp_path / "neu.db"
    src, con = sqlite3.connect(c.db), sqlite3.connect(neu)
    src.backup(con)  # die laufende Datenbank ist im WAL-Modus: nur über die Backup-API vollständig kopierbar
    src.close()
    con.execute("PRAGMA journal_mode=DELETE")
    con.execute("UPDATE alembic_version SET version_num = '9999_zukunft'")
    con.commit()
    con.close()
    r = c.post("/api/system/restore", content=neu.read_bytes(), headers=c.admin)
    assert r.status_code == 422 and "neueren Version" in r.json()["detail"]
    # Die laufende Datenbank ist unverändert
    assert c.get("/api/dashboard", headers=c.admin).status_code == 200


def test_upload_zu_gross(client, monkeypatch):
    monkeypatch.setattr(backup, "MAX_UPLOAD", 100)
    r = client.post("/api/system/restore", content=b"x" * 500, headers=client.admin)
    assert r.status_code == 413
    assert client.get("/api/system/backups", headers=client.admin).json()["backups"] == []


def test_demo_modus_ohne_datei(make_config):
    make_config({"auth": {"mode": "none"}})
    from app.main import app

    with TestClient(app) as c:
        # Gast = Betrachter: Admin-Endpunkt bleibt gesperrt
        assert c.get("/api/system/backups").status_code in (401, 403)
    with pytest.raises(backup.BackupError) as e:
        backup.create()
    assert e.value.status == 409


def test_migrations_sicherungen_erscheinen_in_der_liste(client):
    path = migrate.backup(client.db, "vor-migration")
    lst = client.get("/api/system/backups", headers=client.admin).json()["backups"]
    assert [(b["name"], b["kind"]) for b in lst] == [(path.name, "vor-migration")]


def test_schema_abzuege_vorhanden():
    assert (SCHEMAS / "v1.8.4.sql").exists()
