"""Bestandsbuch: Gruppen, Veränderungen, Einzeltiere, Archiv, Tagebuch-Verknüpfung, Fotos, Rechte und Export."""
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
    from app.db import JournalEntry, StockGroup, StockPhoto, session
    from app.main import app

    from .test_users import PASSWORT, login, login_ready, make_user

    with TestClient(app) as c:
        admin = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=admin).status_code == 200
        make_user(c, admin, "pfleger", "user")
        make_user(c, admin, "gast", "viewer")
        c.viewer = login_ready(c, "gast")
        c.headers.update(login_ready(c, "pfleger"))
        with session() as s:  # Demo-Daten entfernen, jeder Test beginnt leer
            for g in s.query(StockGroup).all():
                s.delete(g)
            s.execute(delete(StockPhoto))
            s.execute(delete(JournalEntry))
        yield c


def ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def days_ago(n: float) -> int:
    return ms(datetime.now(timezone.utc) - timedelta(days=n))


def jpeg(w=1200, h=800) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (30, 120, 200)).save(buf, "JPEG")
    return buf.getvalue()


def group(c, **kw):
    body = {"name": "Neonsalmler", "scientific": "Paracheirodon innesi", "kind": "fish", "count": 10,
            "introduced": days_ago(30), **kw}
    r = c.post("/api/stock", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def event(c, gid, kind, amount=1, status=200, **kw):
    r = c.post(f"/api/stock/{gid}/events", json={"kind": kind, "amount": amount, **kw})
    assert r.status_code == status, r.text
    return r.json()


def journal(c, **params):
    return c.get("/api/journal", params=params).json()["entries"]


def test_gruppe_anlegen_mit_tagebuch(client):
    g = group(client, notes="Schwarm", tag="#Salmler ")
    assert (g["count"], g["tag"], g["archived"], g["kind"]) == (10, "Salmler", None, "fish")
    assert [e["kind"] for e in g["events"]] == ["start"] and g["events"][0]["user"] == "pfleger"
    assert g["history"] == [{"t": g["introduced"], "count": 10}]
    # Einsatz legt Tagebucheintrag mit Schlagwort an → erscheint auf der Detailseite und als Markierung
    entries = journal(client)
    assert len(entries) == 1 and entries[0]["category"] == "new_animal" and entries[0]["tags"] == ["Salmler"]
    assert "10 × Neonsalmler" in entries[0]["title"]
    assert [j["id"] for j in g["journal"]] == [entries[0]["id"]]
    # Ohne Schlagwort gilt der Name, ohne Tagebuch kein Eintrag
    g2 = group(client, name="Amanogarnele", kind="invertebrate", journal=False)
    assert g2["tag"] == "Amanogarnele" and len(journal(client)) == 1


def test_veraenderungen_passen_anzahl_an(client):
    g = group(client)
    g = event(client, g["id"], "add", 5, t=days_ago(20), note="Nachkauf")
    g = event(client, g["id"], "offspring", 3, t=days_ago(10))
    g = event(client, g["id"], "loss", 2, t=days_ago(5), journal=False)
    g = event(client, g["id"], "remove", 4, t=days_ago(1))
    assert g["count"] == 12
    assert [h["count"] for h in g["history"]] == [10, 15, 18, 16, 12]
    # Nachträglich mit früherem Datum: Verlauf wird neu gerechnet
    g = event(client, g["id"], "loss", 1, t=days_ago(25))
    assert [h["count"] for h in g["history"]] == [10, 9, 14, 17, 15, 11] and g["count"] == 11
    # Zählung setzt die Anzahl
    g = event(client, g["id"], "count", 13)
    assert g["count"] == 13 and g["events"][0]["kind"] == "count"
    # Kategorien der Tagebucheinträge
    cats = {e["category"] for e in journal(client)}
    assert {"new_animal", "offspring", "departure", "loss", "observation"} <= cats
    # Zurücknehmen löscht auch den Tagebucheintrag
    ev = next(e for e in g["events"] if e["kind"] == "offspring")
    n = len(journal(client))
    g = client.delete(f"/api/stock/{g['id']}/events/{ev['id']}").json()
    assert g["count"] == 13 and len(journal(client)) == n - 1  # Zählung am Ende bleibt maßgeblich
    assert client.delete(f"/api/stock/{g['id']}/events/{g['events'][-1]['id']}").status_code == 422  # Einsatz bleibt


def test_pruefungen(client):
    g = group(client, count=3)
    event(client, g["id"], "loss", 4, status=422)  # unter 0
    event(client, g["id"], "add", 0, status=422)
    event(client, g["id"], "start", 1, status=422)
    event(client, g["id"], "add", 1, status=400, t=ms(datetime.now(timezone.utc) + timedelta(days=2)))
    assert client.post("/api/stock", json={"name": "x", "kind": "drache"}).status_code == 422
    assert client.post("/api/stock", json={"name": "x", "count": 0}).status_code == 422
    # Ein Zugang lässt sich nicht zurücknehmen, wenn ein späterer Abgang dann unter 0 fiele
    g = event(client, g["id"], "add", 2, t=days_ago(20))
    g = event(client, g["id"], "loss", 4, t=days_ago(1))
    add = next(e for e in g["events"] if e["kind"] == "add")
    assert client.delete(f"/api/stock/{g['id']}/events/{add['id']}").status_code == 422
    assert client.get(f"/api/stock/{g['id']}").json()["count"] == 1


def test_archiv_und_zurueck(client):
    g = group(client, count=2)
    g = event(client, g["id"], "loss", 2)
    assert g["count"] == 0 and g["archived"] is not None
    lst = client.get("/api/stock").json()
    assert lst["summary"]["fish"] == {"count": 0, "groups": 0} and lst["groups"][0]["archived"]
    g = event(client, g["id"], "add", 3)
    assert g["count"] == 3 and g["archived"] is None


def test_zusammenfassung(client):
    group(client, count=12)
    group(client, name="Skalar", count=4)
    group(client, name="Garnele", kind="invertebrate", count=20)
    group(client, name="Wasserpest", kind="plant", count=5)
    s = client.get("/api/stock").json()["summary"]
    assert s["fish"] == {"count": 16, "groups": 2}
    assert s["invertebrate"] == {"count": 20, "groups": 1} and s["plant"]["groups"] == 1 and s["coral"]["groups"] == 0


def test_einzeltiere(client):
    g = group(client, name="Skalar", count=2)
    a = {"name": "Skalar mit Fleck", "sex": "male", "origin": "dealer", "price": 14.9, "introduced": days_ago(30)}
    g = client.post(f"/api/stock/{g['id']}/animals", json=a).json()
    g = client.post(f"/api/stock/{g['id']}/animals", json={**a, "name": "Dame", "sex": "female", "origin": "bred"}).json()
    assert g["count"] == 2 and g["animals_active"] == 2 and (g["males"], g["females"]) == (1, 1)
    # Ein drittes geht nur als Neuzugang (Anzahl +1)
    r = client.post(f"/api/stock/{g['id']}/animals", json={"name": "Drei"})
    assert r.status_code == 422
    g = client.post(f"/api/stock/{g['id']}/animals", json={"name": "Drei", "added": True}).json()
    assert g["count"] == 3 and g["events"][0]["kind"] == "add"
    assert any("Drei" in e["title"] for e in journal(client))
    # Ohne Tier auswählen kann die Anzahl nicht unter die aktiven Einzeltiere fallen
    event(client, g["id"], "loss", 1, status=422)
    fleck = next(x for x in g["animals"] if x["name"] == "Skalar mit Fleck")
    g = event(client, g["id"], "loss", 5, animal_id=fleck["id"], note="Krank")
    assert g["count"] == 2 and g["events"][0]["amount"] == 1 and g["events"][0]["animal"] == "Skalar mit Fleck"
    fleck = next(x for x in g["animals"] if x["id"] == fleck["id"])
    assert fleck["gone_kind"] == "loss" and fleck["gone"] and g["animals_active"] == 2
    event(client, g["id"], "remove", animal_id=fleck["id"], status=422)  # schon im Archiv
    event(client, g["id"], "add", animal_id=fleck["id"], status=422)
    # Zurücknehmen holt das Tier zurück
    g = client.delete(f"/api/stock/{g['id']}/events/{g['events'][0]['id']}").json()
    assert g["count"] == 3 and next(x for x in g["animals"] if x["id"] == fleck["id"])["gone"] is None
    # Bearbeiten und Löschen (Anzahl bleibt)
    r = client.put(f"/api/stock/{g['id']}/animals/{fleck['id']}", json={**a, "name": "Fleck", "price": None})
    assert r.status_code == 200 and next(x for x in r.json()["animals"] if x["id"] == fleck["id"])["price"] is None
    g = client.delete(f"/api/stock/{g['id']}/animals/{fleck['id']}").json()
    assert g["count"] == 3 and g["animals_total"] == 2
    # Ungültige Werte
    assert client.post(f"/api/stock/{g['id']}/animals", json={"name": "x", "sex": "?"}).status_code == 422
    assert client.post(f"/api/stock/{g['id']}/animals", json={"name": "x", "origin": "Zoo"}).status_code == 422
    # Pflanzen haben keine Einzeltiere, und Typwechsel mit Einzeltieren geht nicht
    p = group(client, name="Wasserpest", kind="plant")
    assert client.post(f"/api/stock/{p['id']}/animals", json={"name": "x"}).status_code == 422
    r = client.put(f"/api/stock/{g['id']}", json={"name": "Skalar", "kind": "plant"})
    assert r.status_code == 422


def test_stammdaten_aendern(client):
    g = group(client)
    r = client.put(f"/api/stock/{g['id']}", json={"name": "Roter Neon", "kind": "fish", "count": 999, "tag": "Neon",
                                                  "introduced": days_ago(40)})
    assert r.status_code == 200, r.text
    g = r.json()
    assert (g["name"], g["count"], g["tag"]) == ("Roter Neon", 10, "Neon")  # Anzahl nur über Veränderungen
    assert g["history"][0]["t"] == g["introduced"]


def test_tagebuch_verknuepfung_ueber_schlagwort(client):
    g = group(client, tag="Salmler", journal=False)
    client.post("/api/journal", json={"title": "Salmler fressen gut", "tags": ["salmler"]})
    client.post("/api/journal", json={"title": "Andere", "tags": ["Salmlerei"]})
    j = client.get(f"/api/stock/{g['id']}").json()["journal"]
    assert [e["title"] for e in j] == ["Salmler fressen gut"]
    # Gelöschter Tagebucheintrag: Veränderung bleibt, ohne Verweis
    g = event(client, g["id"], "add", 2)
    jid = g["events"][0]["journal_id"]
    assert client.delete(f"/api/journal/{jid}").status_code == 200
    g = client.get(f"/api/stock/{g['id']}").json()
    assert g["events"][0]["journal_id"] is None and g["count"] == 12


def test_fotos(client):
    g = group(client)
    r = client.put(f"/api/stock/{g['id']}/photo", content=jpeg(3000, 2000), headers={"Content-Type": "image/jpeg"})
    assert r.status_code == 200, r.text
    pid = r.json()["photo"]
    img = Image.open(io.BytesIO(client.get(f"/api/stock/photos/{pid}").content))
    assert max(img.size) == 1920
    assert client.get(f"/api/stock/photos/{pid}", params={"thumb": True}, headers=client.viewer).status_code == 200
    # Ersetzen entfernt das alte Foto
    pid2 = client.put(f"/api/stock/{g['id']}/photo", content=jpeg(), headers={"Content-Type": "image/jpeg"}).json()["photo"]
    assert pid2 != pid and client.get(f"/api/stock/photos/{pid}").status_code == 404
    assert client.put(f"/api/stock/{g['id']}/photo", content=b"kein bild").status_code == 422
    a = client.post(f"/api/stock/{g['id']}/animals", json={"name": "Fleck"}).json()["animals"][0]
    r = client.put(f"/api/stock/{g['id']}/animals/{a['id']}/photo", content=jpeg(), headers={"Content-Type": "image/jpeg"})
    apid = r.json()["animals"][0]["photo"]
    assert apid and client.delete(f"/api/stock/{g['id']}/animals/{a['id']}/photo").json()["animals"][0]["photo"] is None
    assert client.get(f"/api/stock/photos/{apid}").status_code == 404
    # Gruppe löschen entfernt alle Fotos, Tagebuch bleibt
    n = len(journal(client))
    assert client.delete(f"/api/stock/{g['id']}").status_code == 200
    assert client.get(f"/api/stock/photos/{pid2}").status_code == 404
    assert client.get(f"/api/stock/{g['id']}").status_code == 404 and len(journal(client)) == n


def test_rechte(client):
    g = group(client)
    v = client.viewer
    assert client.get("/api/stock", headers=v).status_code == 200
    assert client.get(f"/api/stock/{g['id']}", headers=v).status_code == 200
    assert client.post("/api/stock", json={"name": "x"}, headers=v).status_code == 403
    assert client.post(f"/api/stock/{g['id']}/events", json={"kind": "add"}, headers=v).status_code == 403
    assert client.delete(f"/api/stock/{g['id']}", headers=v).status_code == 403


def test_export(client):
    g = group(client, notes="=1+1")
    client.post(f"/api/stock/{g['id']}/animals", json={"name": "Fleck", "sex": "female", "price": 2.5})
    event(client, g["id"], "loss", 1, note="krank")
    r = client.get("/api/export/stock", headers=client.viewer)
    assert r.status_code == 200 and "bestand" in r.headers["content-disposition"]
    text = r.content.decode("utf-8-sig")
    assert "Neonsalmler;Paracheirodon innesi;;9;" in text and "Fleck" in text and "weiblich" in text and "2,50" in text
    assert "'=1+1" in text  # Formelschutz
    r = client.get("/api/export/stock-events", headers=client.viewer)
    lines = r.content.decode("utf-8-sig").splitlines()
    assert len(lines) == 3 and "Verlust" in lines[1] and "krank" in lines[1]


def test_sicherung_enthaelt_bestand(make_config, tmp_path):
    """Bestand und Fotos liegen in der Datenbank: Sicherung und Wiederherstellung bringen sie zurück."""
    db = tmp_path / "data" / "aquarium.db"
    make_config({"app": {"demo": True, "db_path": str(db)}, "auth": {"mode": "users"}}, AQUARIUM_SECRET_KEY="k")
    from app import backup
    from app.db import StockGroup, StockPhoto, session
    from app.main import app

    from .test_users import PASSWORT, login

    with TestClient(app) as c:
        admin = login(c, "admin", "aquarium")
        c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=admin)
        c.headers.update(login(c, "admin"))
        demo = c.get("/api/stock").json()
        assert demo["summary"]["fish"]["groups"] >= 2  # Demo-Bestand
        g = group(c, name="Zebrabärbling")
        pid = c.put(f"/api/stock/{g['id']}/photo", content=jpeg(800, 600)).json()["photo"]
        before = c.get(f"/api/stock/photos/{pid}").content
        saved = backup.create()
        with session() as s:
            for x in s.query(StockGroup).all():
                s.delete(x)
            s.execute(delete(StockPhoto))
        assert c.get(f"/api/stock/{g['id']}").status_code == 404
        backup.restore(backup.resolve(saved["name"]))
        assert c.get(f"/api/stock/{g['id']}").json()["count"] == 10
        assert c.get(f"/api/stock/photos/{pid}").content == before
