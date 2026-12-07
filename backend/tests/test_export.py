"""CSV-Export: Excel-Format je Sprache, Inhalte aller Exporte, Rechte (Viewer darf exportieren)."""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

EXPORTS = ["/api/export/temperature?range=24h", "/api/export/water-values", "/api/export/water-changes", "/api/export/log?range=7d",
           "/api/export/maintenance", "/api/export/costs", "/api/export/supplies", "/api/export/supplies/stock"]


@pytest.fixture
def client(make_config):
    """Angemeldet als „user“ (zum Anlegen von Daten); dazu ein Viewer-Konto in c.viewer."""
    make_config({"auth": {"mode": "users"}}, AQUARIUM_SECRET_KEY="test-schluessel")
    from app.main import app

    from .test_users import PASSWORT, login, login_ready, make_user

    with TestClient(app) as c:
        admin = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=admin).status_code == 200
        make_user(c, admin, "pfleger", "user")
        make_user(c, admin, "gast", "viewer")
        c.viewer = login_ready(c, "gast")
        c.headers.update(login_ready(c, "pfleger"))
        yield c


def rows(r, sep=";") -> list[list[str]]:
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert r.content.startswith("﻿".encode())  # BOM, damit Excel UTF-8 erkennt
    return list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=sep))


def test_tabelle_deutsch_und_englisch(demo_config):
    from app.export import Table

    t = Table(["Zeit", "Wert"], lang="de")
    t.add(t.time(datetime(2026, 7, 1, 10, 0, tzinfo=timezone.utc)), t.num(1234.5))
    t.add(t.time(None), t.num(None))
    assert t.text() == "﻿Zeit;Wert\r\n01.07.2026 12:00:00;1234,5\r\n;\r\n"  # Sommerzeit Berlin = UTC+2

    e = Table(["Time", "Value"], lang="en")
    e.add(e.time(1_767_225_600_000), e.num(0.1 + 0.2), e.num(3, 2))
    assert e.text() == "﻿Time,Value\r\n2026-01-01 01:00:00,0.3,3.00\r\n"


def test_trenner_im_text_und_formeln(demo_config):
    from app.export import Table

    t = Table(["A", "B", "C"], lang="de")
    t.add("Futter; Flocken", "=HYPERLINK(1)", t.num(-1.5))
    out = t.text()
    assert '"Futter; Flocken"' in out
    assert "'=HYPERLINK(1)" in out  # Formel wird entschärft
    assert out.endswith(";-1,5\r\n")  # negative Zahl bleibt Zahl


def test_viewer_darf_alles_exportieren(client):
    for url in EXPORTS:
        r = client.get(url, headers=client.viewer)
        assert r.status_code == 200, (url, r.text)
        assert "attachment" in r.headers["content-disposition"]


def test_temperatur(client):
    data = rows(client.get("/api/export/temperature?range=24h"))
    assert data[0] == ["Zeit", "Temperatur (°C)"]
    assert len(data) > 100  # 24 h in 1-Minuten-Schritten (Demo)
    assert "," in data[1][1] and "." in data[1][0]
    start = "2026-01-01T00:00:00Z"
    assert client.get(f"/api/export/temperature?start={start}&end=2025-12-01T00:00:00Z").status_code == 400
    assert client.get(f"/api/export/temperature?start=2024-01-01T00:00:00Z&end={start}").status_code == 400  # > 366 Tage


def test_englisch_mit_komma(client):
    data = rows(client.get("/api/export/temperature?range=6h", headers={"X-Lang": "en"}), sep=",")
    assert data[0] == ["Time", "Temperature (°C)"]
    assert "." in data[1][1] and data[1][0][4] == "-"
    client.get("/api/health", headers={"X-Lang": "de"})


def test_export_schritt():
    from datetime import timedelta

    from app.api_export import MAX_TEMP_ROWS, export_step

    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert export_step(t0, t0 + timedelta(days=30)) == 60
    step = export_step(t0, t0 + timedelta(days=366))
    assert 366 * 86400 / step <= MAX_TEMP_ROWS


def test_wasserwechsel_und_wasserwerte(client):
    assert client.post("/api/water/changes", json={"liters": 50, "note": "mit Vlies"}).status_code == 201
    data = rows(client.get("/api/export/water-changes"))
    assert data[0][:3] == ["Zeit", "Liter", "Prozent"]
    me = [r for r in data[1:] if r[5] == "mit Vlies"]
    assert me and me[0][1] == "50" and me[0][6] == "pfleger"

    data = rows(client.get("/api/export/water-values"))
    assert data[0][0] == "Zeit" and len(data[0]) > 2  # eine Spalte je Parameter (Demo)
    assert len(data) > 2 and all(len(r) == len(data[0]) for r in data)
    t = int(datetime.now(timezone.utc).timestamp() * 1000) - 60_000
    assert client.post("/api/water/values", json={"t": t, "values": {"nitrat": 31}}).status_code in (200, 201)
    data = rows(client.get("/api/export/water-values"))
    col = next(i for i, h in enumerate(data[0]) if h.startswith("Nitrat"))
    assert data[1][col] == "31"


def test_wartung_und_vorrat(client):
    r = client.post("/api/maintenance", json={"name": "Filter reinigen", "interval_days": 14})
    tid = r.json()["id"]
    assert client.post(f"/api/maintenance/{tid}/done", json={"note": "Schwamm getauscht"}).status_code == 200
    data = rows(client.get("/api/export/maintenance"))
    assert ["Filter reinigen", "14", "Schwamm getauscht", "pfleger"] == data[1][1:]

    it = client.post("/api/supplies", json={"name": "Granulat X", "category": "food", "unit": "g", "quantity": 100}).json()
    assert client.post(f"/api/supplies/{it['id']}/use", json={"amount": 2.5, "note": ""}).status_code == 200
    book = [r for r in rows(client.get("/api/export/supplies"))[1:] if r[1] == "Granulat X"]
    assert [r[3:5] for r in book] == [["Verbraucht", "-2,5"], ["Bestand gesetzt", "100"]]
    stock = [r for r in rows(client.get("/api/export/supplies/stock"))[1:] if r[0] == "Granulat X"]
    assert stock[0][1:4] == ["Futter", "97,5", "g"]


def test_schaltprotokoll_und_kosten(client):
    data = rows(client.get("/api/export/log?range=7d"))
    assert data[0] == ["Zeit", "Gerät", "Zustand", "Quelle", "Szene", "Benutzer"]
    assert len(data) > 1 and {r[2] for r in data[1:]} <= {"an", "aus"}
    assert client.get("/api/export/log?range=5y").status_code == 400

    data = rows(client.get("/api/export/costs?start=2026-01-01&end=2026-01-03"))
    assert data[0][0] == "Datum" and data[0][-1] == "Gesamt (€)"
    assert [r[0] for r in data[1:]] == ["03.01.2026", "02.01.2026", "01.01.2026"]
    assert client.get("/api/export/costs?start=2026-01-03&end=2026-01-01").status_code == 400
