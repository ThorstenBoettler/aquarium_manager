"""Tagebuch: Einträge, Filter, Fotos (Verkleinerung, EXIF), Markierungen, Rechte, Export und Sicherung."""
from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import delete


@pytest.fixture
def client(make_config):
    """Angemeldet als Benutzer mit Rolle „user“; zusätzlich `c.viewer` = Kopfzeilen eines Betrachters."""
    make_config({"auth": {"mode": "users"}}, AQUARIUM_SECRET_KEY="test-schluessel")
    from app.db import JournalEntry, session
    from app.main import app

    from .test_users import PASSWORT, login, login_ready, make_user

    with TestClient(app) as c:
        admin = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=admin).status_code == 200
        make_user(c, admin, "pfleger", "user")
        make_user(c, admin, "gast", "viewer")
        c.viewer = login_ready(c, "gast")
        c.headers.update(login_ready(c, "pfleger"))
        with session() as s:  # Demo-Einträge entfernen, jeder Test beginnt leer
            s.execute(delete(JournalEntry))
        yield c


def ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def jpeg(w=3000, h=2000, color=(30, 120, 200), orientation: int | None = None) -> bytes:
    img = Image.new("RGB", (w, h), color)
    buf = io.BytesIO()
    if orientation:
        exif = Image.Exif()
        exif[0x0112] = orientation
        exif[0x8825] = {2: (52.0, 31.0, 0.0)}  # GPS-Position, muss verschwinden
        img.save(buf, "JPEG", exif=exif)
    else:
        img.save(buf, "JPEG")
    return buf.getvalue()


def make(c, **kw):
    body = {"title": "Neue Brut", "text": "Viele kleine Garnelen", "category": "offspring", "tags": ["Garnelen"], **kw}
    r = c.post("/api/journal", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_anlegen_aendern_loeschen(client):
    e = make(client, tags=["#Garnelen", " garnelen ", "Red  Fire"], medication="X", dose="1 ml", days=3)
    assert e["tags"] == ["Garnelen", "Red Fire"]  # ohne #, doppelte (Groß/klein) entfernt, Leerzeichen bereinigt
    assert e["user"] == "pfleger" and e["photos"] == []
    assert e["medication"] is None and e["days"] is None  # nur bei Kategorie Medikament
    assert abs(e["t"] - ms(datetime.now(timezone.utc))) < 5000

    when = ms(datetime.now(timezone.utc) - timedelta(days=2))
    r = client.put(f"/api/journal/{e['id']}", json={"t": when, "title": "Behandlung", "category": "medication",
                                                    "medication": "Ektol cri", "dose": "20 ml", "days": 5})
    assert r.status_code == 200, r.text
    e = r.json()
    assert (e["t"], e["medication"], e["dose"], e["days"], e["tags"]) == (when, "Ektol cri", "20 ml", 5, [])
    assert e["updated"] is not None

    assert client.get(f"/api/journal/{e['id']}").json()["title"] == "Behandlung"
    assert client.delete(f"/api/journal/{e['id']}").status_code == 200
    assert client.get(f"/api/journal/{e['id']}").status_code == 404


def test_pruefungen(client):
    future = ms(datetime.now(timezone.utc) + timedelta(hours=1))
    assert client.post("/api/journal", json={"title": "x", "t": future}).status_code == 400
    assert client.post("/api/journal", json={"title": "   "}).status_code == 422
    assert client.post("/api/journal", json={"title": "x", "tags": ["a" * 31]}).status_code == 422
    assert client.post("/api/journal", json={"title": "x", "tags": [str(i) for i in range(21)]}).status_code == 422
    # eigene Kategorie ist erlaubt
    assert make(client, category="Quarantäne")["category"] == "Quarantäne"


def test_filter_und_liste(client):
    now = datetime.now(timezone.utc)
    make(client, title="A", category="observation", tags=["Skalar"], t=ms(now - timedelta(days=10)))
    make(client, title="B", category="medication", tags=["skalar", "Salmler"], t=ms(now - timedelta(days=5)))
    make(client, title="C", category="loss", tags=[], text="Ein Neon tot", t=ms(now - timedelta(days=1)))

    r = client.get("/api/journal").json()
    assert [e["title"] for e in r["entries"]] == ["C", "B", "A"] and r["total"] == 3
    assert {c["key"] for c in r["categories"]} == {"observation", "medication", "loss"}
    assert r["tags"][0] == {"tag": "Skalar", "count": 2}

    titles = lambda **p: [e["title"] for e in client.get("/api/journal", params=p).json()["entries"]]  # noqa: E731
    assert titles(category="medication") == ["B"]
    assert titles(tag="SKALAR") == ["B", "A"]
    assert titles(q="neon") == ["C"]
    assert titles(start=ms(now - timedelta(days=7)), end=ms(now - timedelta(days=2))) == ["B"]
    page = client.get("/api/journal", params={"limit": 2, "offset": 2}).json()
    assert [e["title"] for e in page["entries"]] == ["A"] and page["total"] == 3

    m = client.get("/api/journal/markers", params={"start": ms(now - timedelta(days=6)), "end": ms(now)}).json()["markers"]
    assert [(x["title"], x["category"]) for x in m] == [("B", "medication"), ("C", "loss")]


def test_fotos_werden_verkleinert_und_gedreht(client):
    e = make(client)
    raw = jpeg(4000, 3000, orientation=6)  # EXIF: um 90° gedreht aufgenommen
    r = client.post(f"/api/journal/{e['id']}/photos", content=raw, headers={"Content-Type": "image/jpeg"})
    assert r.status_code == 200, r.text
    p = r.json()["photos"][0]
    assert (p["w"], p["h"]) == (1440, 1920)  # Hochformat nach dem Drehen, lange Seite 1920
    assert p["size"] < len(raw)

    full = client.get(f"/api/journal/photos/{p['id']}")
    assert full.status_code == 200 and full.headers["content-type"] == "image/jpeg"
    img = Image.open(io.BytesIO(full.content))
    assert img.size == (1440, 1920)
    assert not img.getexif()  # keine Metadaten (GPS) mehr
    thumb = Image.open(io.BytesIO(client.get(f"/api/journal/photos/{p['id']}", params={"thumb": True}).content))
    assert max(thumb.size) == 480

    # PNG mit Transparenz und kleines Bild (wird nicht vergrößert)
    buf = io.BytesIO()
    Image.new("RGBA", (300, 200), (0, 0, 0, 0)).save(buf, "PNG")
    e2 = client.post(f"/api/journal/{e['id']}/photos", content=buf.getvalue()).json()
    assert (e2["photos"][1]["w"], e2["photos"][1]["h"]) == (300, 200)

    # Foto löschen; Eintrag löschen entfernt die übrigen Fotos mit
    e3 = client.delete(f"/api/journal/{e['id']}/photos/{p['id']}").json()
    assert [x["id"] for x in e3["photos"]] == [e2["photos"][1]["id"]]
    assert client.get(f"/api/journal/photos/{p['id']}").status_code == 404
    client.delete(f"/api/journal/{e['id']}")
    assert client.get(f"/api/journal/photos/{e2['photos'][1]['id']}").status_code == 404


def test_fotos_ungueltig_und_grenzen(client, monkeypatch):
    from app import api_journal, photos

    e = make(client)
    assert client.post(f"/api/journal/{e['id']}/photos", content=b"kein bild").status_code == 422
    assert client.post(f"/api/journal/{e['id']}/photos", content=b"").status_code == 422
    assert client.post("/api/journal/999999/photos", content=jpeg(10, 10)).status_code == 404
    monkeypatch.setattr(photos, "MAX_UPLOAD", 1000)
    assert client.post(f"/api/journal/{e['id']}/photos", content=jpeg(400, 400, (1, 2, 3)) + b"x" * 2000).status_code == 413
    monkeypatch.setattr(photos, "MAX_UPLOAD", 30 * 2**20)
    monkeypatch.setattr(api_journal, "MAX_PHOTOS", 2)
    for _ in range(2):
        assert client.post(f"/api/journal/{e['id']}/photos", content=jpeg(20, 20)).status_code == 200
    assert client.post(f"/api/journal/{e['id']}/photos", content=jpeg(20, 20)).status_code == 422


def test_betrachter_darf_nur_ansehen(client):
    e = make(client)
    client.post(f"/api/journal/{e['id']}/photos", content=jpeg(50, 50))
    v = client.viewer
    assert client.get("/api/journal", headers=v).status_code == 200
    pid = client.get(f"/api/journal/{e['id']}", headers=v).json()["photos"][0]["id"]
    assert client.get(f"/api/journal/photos/{pid}", headers=v).status_code == 200
    assert client.post("/api/journal", json={"title": "x"}, headers=v).status_code == 403
    assert client.put(f"/api/journal/{e['id']}", json={"title": "x"}, headers=v).status_code == 403
    assert client.post(f"/api/journal/{e['id']}/photos", content=jpeg(50, 50), headers=v).status_code == 403
    assert client.delete(f"/api/journal/{e['id']}", headers=v).status_code == 403


def test_csv_export(client):
    e = make(client, category="medication", medication="Ektol cri", dose="20 ml", days=5, tags=["Salmler", "Neon"])
    client.post(f"/api/journal/{e['id']}/photos", content=jpeg(50, 50))
    r = client.get("/api/export/journal", headers={"X-Lang": "de"})
    assert r.status_code == 200 and "tagebuch" in r.headers["content-disposition"]
    lines = r.content.decode("utf-8-sig").splitlines()
    assert lines[0].startswith("Zeit;Kategorie;Titel")
    assert ";Medikament;Neue Brut;Viele kleine Garnelen;Salmler, Neon;Ektol cri;20 ml;5;1;pfleger" in lines[1]


def test_fotos_stecken_in_der_sicherung(make_config, tmp_path):
    """Fotos liegen in der Datenbank: eine Sicherung enthält sie, die Wiederherstellung bringt sie zurück."""
    db = tmp_path / "data" / "aquarium.db"
    make_config({"app": {"demo": True, "db_path": str(db)}, "auth": {"mode": "users"}}, AQUARIUM_SECRET_KEY="k")
    from app import backup
    from app.db import JournalEntry, JournalPhoto, session
    from app.main import app

    from .test_users import PASSWORT, login

    with TestClient(app) as c:
        admin = login(c, "admin", "aquarium")
        c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=admin)
        c.headers.update(login(c, "admin"))
        e = make(c)
        pid = c.post(f"/api/journal/{e['id']}/photos", content=jpeg(800, 600)).json()["photos"][0]["id"]
        before = c.get(f"/api/journal/photos/{pid}").content
        saved = backup.create()
        with session() as s:
            s.execute(delete(JournalPhoto))
            s.execute(delete(JournalEntry))
        assert c.get(f"/api/journal/photos/{pid}").status_code == 404
        backup.restore(backup.resolve(saved["name"]))
        assert c.get(f"/api/journal/photos/{pid}").content == before
