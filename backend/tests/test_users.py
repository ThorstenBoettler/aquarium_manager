"""Benutzerverwaltung und Rollen: Rechte je Rolle an jedem Endpunkt, Konten verwalten, Protokoll mit Benutzer."""
from __future__ import annotations

import re

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app import auth

PASSWORT = "geheim-123"


@pytest.fixture
def app_client(make_config):
    """App mit Benutzerkonten (Gastzugang aus), Standard-Admin mit geändertem Passwort und je einem Konto pro Rolle."""
    make_config({"auth": {"mode": "users"}}, AQUARIUM_SECRET_KEY="test-schluessel")
    from app.main import app

    with TestClient(app) as c:
        h = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=h).status_code == 200
        c.headers_by_role = {"admin": h}
        for role in ("viewer", "user"):
            make_user(c, h, f"ein-{role}", role)
            c.headers_by_role[role] = login_ready(c, f"ein-{role}")
        yield c


def login(c, username, password=PASSWORT, ua="test"):
    r = c.post("/api/auth/login", json={"username": username, "password": password}, headers={"User-Agent": ua})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def make_user(c, admin, name, role):
    r = c.post("/api/users", json={"username": name, "password": "start-passwort", "role": role}, headers=admin)
    assert r.status_code == 201, r.text
    return r.json()


def login_ready(c, name, ua="test"):
    """Erste Anmeldung mit dem vom Admin vergebenen Passwort, Passwort ändern."""
    h = login(c, name, "start-passwort", ua)
    assert c.post("/api/auth/password", json={"current": "start-passwort", "new": PASSWORT}, headers=h).status_code == 200
    return h


def user_id(c, name):
    users = c.get("/api/users", headers=c.headers_by_role["admin"]).json()["users"]
    return next(u["id"] for u in users if u["username"] == name)


# ------------------------------------------------------------ Rechte je Endpunkt
def required_role(route: APIRoute, method: str) -> str | None:
    """Rolle, die der Server für diesen Endpunkt verlangt (aus den guard-Abhängigkeiten); None = öffentlich."""
    for dep in route.dependant.dependencies:
        fn = dep.call
        if hasattr(fn, "read"):
            role = getattr(route.endpoint, "_min_role", None)
            return role or (fn.read if method in ("GET", "HEAD") else fn.write)
    return None


def all_routes():
    """Alle API-Endpunkte, direkt aus den Routern (unabhängig davon, wie FastAPI sie in der App verschachtelt)."""
    from fastapi import APIRouter

    from app import main

    routers = [v for mod in (main, *[getattr(main, n) for n in dir(main) if n.startswith("api_")])
               for v in vars(mod).values() if isinstance(v, APIRouter)]
    seen = set()
    for router in routers:
        for r in router.routes:
            if isinstance(r, APIRoute) and r.path.startswith("/api/"):
                for m in r.methods:
                    if (m, r.path) not in seen:
                        seen.add((m, r.path))
                        yield r, m


PUBLIC = {("GET", "/api/health"), ("GET", "/api/auth/status"), ("POST", "/api/auth/login"), ("POST", "/api/auth/logout")}
# Schreibende Endpunkte, die schon Betrachter (und Gäste) dürfen
VIEWER_WRITES = {
    ("POST", "/api/push/subscribe"), ("POST", "/api/push/unsubscribe"), ("POST", "/api/push/test"),
    ("POST", "/api/water/salt-calc"), ("POST", "/api/auth/password"),
    ("DELETE", "/api/auth/sessions"), ("DELETE", "/api/auth/sessions/{session_id}"),
}
ADMIN_PREFIXES = ("/api/settings", "/api/system", "/api/users")


def test_jeder_endpunkt_hat_die_erwartete_rolle(demo_config):
    seen = 0
    for route, method in all_routes():
        key = (method, route.path)
        role = required_role(route, method)
        seen += 1
        if key in PUBLIC:
            assert role is None, key
        elif route.path.startswith(ADMIN_PREFIXES):
            assert role == "admin", key
        elif method in ("GET", "HEAD") or key in VIEWER_WRITES:
            assert role == "viewer", key
        else:
            assert role == "user", key  # alles Schreibende braucht mindestens „Benutzer“
    assert seen > 50


def _call(c, method, path, headers):
    url = re.sub(r"\{[^}]+\}", "1", path)
    if method == "GET":
        return c.get(url, headers=headers)
    return c.request(method, url, json={}, headers=headers)


SKIP = {("POST", "/api/system/restart")}  # wirkt im Demo-Modus nicht, trotzdem nicht aufrufen


def test_rollen_matrix_ueber_http(app_client):
    """Jeder Endpunkt: zu niedrige Rolle → 403, ausreichende Rolle → kein 401/403. Ohne Anmeldung → 401."""
    c = app_client
    checked = 0
    for route, method in all_routes():
        key = (method, route.path)
        if key in PUBLIC or key in SKIP or route.path.startswith(("/api/auth/", "/api/users")):
            continue  # Anmeldung und Konten haben eigene Tests (sonst meldet sich der Test selbst ab)
        need = required_role(route, method)
        assert _call(c, method, route.path, {}).status_code == 401, key
        for role in auth.ROLES:
            status = _call(c, method, route.path, c.headers_by_role[role]).status_code
            if auth.RANK[role] < auth.RANK[need]:
                assert status == 403, (key, role, status)
            else:
                assert status not in (401, 403), (key, role, status)
        checked += 1
    assert checked > 40


def test_benutzerverwaltung_nur_admin(app_client):
    c = app_client
    for role in ("viewer", "user"):
        h = c.headers_by_role[role]
        assert c.get("/api/users", headers=h).status_code == 403
        assert c.post("/api/users", json={"username": "x1", "password": PASSWORT, "role": "admin"}, headers=h).status_code == 403
        assert c.put("/api/users/1", json={"role": "viewer"}, headers=h).status_code == 403
        assert c.delete("/api/users/1", headers=h).status_code == 403
        assert c.put("/api/users/guest-access", json={"enabled": True}, headers=h).status_code == 403
    assert c.get("/api/users", headers=c.headers_by_role["admin"]).status_code == 200


# ------------------------------------------------------------------ Gastzugang
def test_gastzugang_schalter(app_client):
    c = app_client
    admin = c.headers_by_role["admin"]
    assert c.get("/api/dashboard").status_code == 401
    assert c.put("/api/users/guest-access", json={"enabled": True}, headers=admin).json() == {"guest_access": True}
    status = c.get("/api/auth/status").json()
    assert status["guest_access"] is True and status["role"] == "viewer" and status["user"] is None
    assert c.get("/api/dashboard").status_code == 200
    assert c.post("/api/devices/light/state", json={"on": True}).status_code == 403
    assert c.get("/api/settings").status_code == 403
    assert c.post("/api/auth/password", json={"current": "a", "new": "bbbbbbbb"}).status_code == 401
    c.put("/api/users/guest-access", json={"enabled": False}, headers=admin)
    assert c.get("/api/dashboard").status_code == 401



def test_ungueltiges_token_wird_bei_gastzugang_zum_gast_und_geloggt(app_client, caplog):
    """Bei eingeschaltetem Gastzugang antwortet der Server auf ein nicht mehr gültiges Token mit „Gast“ statt 401.
    Das Frontend erkennt das am fehlenden `user` (2.30.1); den Grund findet man im Journal, einmal je Token und Stunde."""
    c = app_client
    admin = c.headers_by_role["admin"]
    c.put("/api/users/guest-access", json={"enabled": True}, headers=admin)
    tablet = login(c, "ein-user", ua="Tablet")
    assert c.get("/api/auth/status", headers=tablet).json()["user"]["username"] == "ein-user"
    sid = next(s["id"] for s in c.get("/api/auth/sessions", headers=tablet).json() if s["current"])
    assert c.delete(f"/api/auth/sessions/{sid}", headers=tablet).status_code == 200  # „Angemeldete Geräte“ → abmelden
    auth._REJECTED.clear()
    with caplog.at_level("WARNING", logger="aquarium"):
        for _ in range(3):
            st = c.get("/api/auth/status", headers=tablet).json()
            assert st["authenticated"] is True and st["user"] is None and st["role"] == "viewer"
    hits = [r.getMessage() for r in caplog.records if "Anmeldung eines Geräts abgelehnt" in r.getMessage()]
    assert len(hits) == 1 and "abgemeldet" in hits[0]
    assert tablet["Authorization"][7:] not in hits[0]  # nie das Token selbst

    caplog.clear()
    with caplog.at_level("WARNING", logger="aquarium"):
        c.get("/api/auth/status", headers={"Authorization": "Bearer abc.123.falsch"})
    assert any("Signatur" in r.getMessage() for r in caplog.records)
    c.put("/api/users/guest-access", json={"enabled": False}, headers=admin)

# ------------------------------------------------------------- Konten verwalten
def test_benutzer_anlegen_und_pruefen(app_client):
    c = app_client
    admin = c.headers_by_role["admin"]
    neu = make_user(c, admin, "Neu.Er", "user")
    assert neu["username"] == "neu.er" and neu["must_change_password"] is True and neu["active"] is True
    assert c.post("/api/users", json={"username": "NEU.ER", "password": PASSWORT, "role": "user"}, headers=admin).status_code == 409
    assert c.post("/api/users", json={"username": "a", "password": PASSWORT, "role": "user"}, headers=admin).status_code == 422
    assert c.post("/api/users", json={"username": "mit leer", "password": PASSWORT, "role": "user"}, headers=admin).status_code == 422
    assert c.post("/api/users", json={"username": "kurz", "password": "1234567", "role": "user"}, headers=admin).status_code == 422
    assert c.post("/api/users", json={"username": "rolle", "password": PASSWORT, "role": "chef"}, headers=admin).status_code == 422
    # Neues Konto muss zuerst das Passwort ändern
    h = login(c, "neu.er", "start-passwort")
    assert c.get("/api/dashboard", headers=h).status_code == 403
    names = [u["username"] for u in c.get("/api/users", headers=admin).json()["users"]]
    assert names == ["admin", "ein-user", "ein-viewer", "neu.er"]


def test_rolle_aendern_wirkt_sofort(app_client):
    c = app_client
    h = c.headers_by_role["viewer"]
    assert c.post("/api/devices/light/state", json={"on": True}, headers=h).status_code == 403
    c.put(f"/api/users/{user_id(c, 'ein-viewer')}", json={"role": "user"}, headers=c.headers_by_role["admin"])
    assert c.post("/api/devices/light/state", json={"on": True}, headers=h).status_code == 200
    assert c.get("/api/auth/me", headers=h).json()["role"] == "user"


def test_deaktivieren_meldet_ab_und_sperrt_login(app_client):
    c = app_client
    admin = c.headers_by_role["admin"]
    h = c.headers_by_role["user"]
    uid = user_id(c, "ein-user")
    assert c.put(f"/api/users/{uid}", json={"active": False}, headers=admin).json()["active"] is False
    assert c.get("/api/dashboard", headers=h).status_code == 401
    assert c.post("/api/auth/login", json={"username": "ein-user", "password": PASSWORT}).status_code == 401
    c.put(f"/api/users/{uid}", json={"active": True}, headers=admin)
    login(c, "ein-user")


def test_passwort_zuruecksetzen(app_client):
    c = app_client
    admin = c.headers_by_role["admin"]
    uid = user_id(c, "ein-user")
    assert c.post(f"/api/users/{uid}/password", json={"password": "kurz"}, headers=admin).status_code == 422
    r = c.post(f"/api/users/{uid}/password", json={"password": "vom-admin-1"}, headers=admin)
    assert r.json()["must_change_password"] is True
    assert c.get("/api/dashboard", headers=c.headers_by_role["user"]).status_code == 401  # abgemeldet
    h = login(c, "ein-user", "vom-admin-1")
    assert c.get("/api/dashboard", headers=h).status_code == 403  # erst Passwort ändern


def test_passwort_aendern_meldet_andere_geraete_ab(app_client):
    c = app_client
    handy = login(c, "ein-user", ua="Handy")
    pc = login(c, "ein-user", ua="PC")
    assert c.post("/api/auth/password", json={"current": PASSWORT, "new": "ganz-neu-99"}, headers=pc).status_code == 200
    assert c.get("/api/dashboard", headers=handy).status_code == 401
    assert c.get("/api/dashboard", headers=pc).status_code == 200


def test_letzter_admin_und_eigenes_konto_geschuetzt(app_client):
    c = app_client
    admin = c.headers_by_role["admin"]
    me = user_id(c, "admin")
    assert c.put(f"/api/users/{me}", json={"role": "user"}, headers=admin).status_code == 409
    assert c.put(f"/api/users/{me}", json={"active": False}, headers=admin).status_code == 409
    assert c.delete(f"/api/users/{me}", headers=admin).status_code == 409
    # zweiter Admin: der erste kann von ihm herabgestuft werden, aber nicht der letzte
    chef2 = make_user(c, admin, "chef2", "admin")["id"]
    h2 = login_ready(c, "chef2")
    assert c.put(f"/api/users/{me}", json={"role": "user"}, headers=h2).status_code == 200
    assert c.delete(f"/api/users/{chef2}", headers=h2).status_code == 409  # eigenes Konto
    assert c.get("/api/users", headers=admin).status_code == 403  # Rolle sofort weg


def test_unbekannter_benutzer(app_client):
    admin = app_client.headers_by_role["admin"]
    assert app_client.put("/api/users/999", json={"role": "user"}, headers=admin).status_code == 404
    assert app_client.delete("/api/users/999", headers=admin).status_code == 404


# ------------------------------------------------------------ Geräte je Benutzer
def test_geraete_nur_eigene_admin_alle(app_client):
    c = app_client
    user, admin = c.headers_by_role["user"], c.headers_by_role["admin"]
    own = c.get("/api/auth/sessions", headers=user).json()
    assert {s["user"] for s in own} == {"ein-user"}
    assert {s["user"] for s in c.get("/api/auth/sessions", headers=user, params={"all_users": True}).json()} == {"ein-user"}
    everyone = c.get("/api/auth/sessions", headers=admin, params={"all_users": True}).json()
    assert {s["user"] for s in everyone} == {"admin", "ein-user", "ein-viewer"}
    admin_sid = next(s["id"] for s in everyone if s["user"] == "admin")
    viewer_sid = next(s["id"] for s in everyone if s["user"] == "ein-viewer")
    assert c.delete(f"/api/auth/sessions/{admin_sid}", headers=user).status_code == 404  # fremde Sitzung
    assert c.delete(f"/api/auth/sessions/{viewer_sid}", headers=admin).status_code == 200  # Admin darf
    assert c.get("/api/dashboard", headers=c.headers_by_role["viewer"]).status_code == 401


def test_push_jede_rolle_fuer_eigenes_geraet(app_client):
    from app import db

    c = app_client
    sub = {"endpoint": "https://fcm.googleapis.com/fcm/send/v1", "keys": {"p256dh": "k", "auth": "a"}}
    assert c.post("/api/push/subscribe", json=sub, headers=c.headers_by_role["viewer"]).status_code == 201
    with db.session() as s:
        row = s.scalars(db.select(db.PushSubscription)).one()
        assert row.user_id == user_id(c, "ein-viewer")
    assert c.get("/api/push/config", params={"endpoint": sub["endpoint"]}, headers=c.headers_by_role["viewer"]).json()["this_device"]


# ------------------------------------------------------- Löschen und Protokoll
def test_loeschen_behaelt_protokoll_und_sperrt_namen(app_client):
    from app import db

    c = app_client
    admin, user = c.headers_by_role["admin"], c.headers_by_role["user"]
    uid = user_id(c, "ein-user")
    c.post("/api/push/subscribe", json={"endpoint": "https://fcm.googleapis.com/fcm/send/u", "keys": {"p256dh": "k", "auth": "a"}}, headers=user)
    wc = c.post("/api/water/changes", json={"t": None, "liters": 50, "percent": None, "note": ""}, headers=user).json()
    assert wc["user"] == "ein-user" and wc["user_deleted"] is False
    task = c.post("/api/maintenance", json={"name": "UV", "interval_days": 90, "note": "", "enabled": True,
                                            "pre_alert_days": None, "last_done": None}, headers=user).json()
    done = c.post(f"/api/maintenance/{task['id']}/done", json={}, headers=user).json()
    assert done["log"][0]["user"] == "ein-user"

    assert c.delete(f"/api/users/{uid}", headers=admin).json() == {"ok": True}
    assert c.get("/api/dashboard", headers=user).status_code == 401
    assert c.post("/api/auth/login", json={"username": "ein-user", "password": PASSWORT}).status_code == 401
    assert "ein-user" not in [u["username"] for u in c.get("/api/users", headers=admin).json()["users"]]
    with db.session() as s:
        assert s.scalars(db.select(db.PushSubscription).where(db.PushSubscription.user_id == uid)).all() == []
        assert s.scalars(db.select(db.AuthSession).where(db.AuthSession.user_id == uid)).all() == []
    # Name bleibt gesperrt
    r = c.post("/api/users", json={"username": "ein-user", "password": PASSWORT, "role": "user"}, headers=admin)
    assert r.status_code == 409 and "gesperrt" in r.json()["detail"]
    # Protokolle behalten den Namen mit Zusatz „gelöscht“
    change = next(x for x in c.get("/api/water/changes", headers=admin).json()["changes"] if x["id"] == wc["id"])
    assert change["user"] == "ein-user" and change["user_deleted"] is True
    task = next(t for t in c.get("/api/maintenance", headers=admin).json()["tasks"] if t["id"] == task["id"])
    assert task["log"][0]["user"] == "ein-user" and task["log"][0]["user_deleted"] is True


def test_schaltprotokoll_mit_benutzer(app_client):
    import asyncio

    from app.controls import get_controls

    c = app_client
    user = c.headers_by_role["user"]
    current = {d["key"]: d["on"] for d in c.get("/api/controls", headers=user).json()["devices"]}
    assert c.post("/api/devices/light/state", json={"on": not current["light"]}, headers=user).status_code == 200
    asyncio.run(get_controls().refresh())
    events = c.get("/api/log/events", params={"range": "24h", "device": "light"}, headers=user).json()
    assert events[0]["source"] == "app" and events[0]["user"] == "ein-user" and events[0]["user_deleted"] is False
    c.delete(f"/api/users/{user_id(c, 'ein-user')}", headers=c.headers_by_role["admin"])
    events = c.get("/api/log/events", params={"range": "24h", "device": "light"}, headers=c.headers_by_role["viewer"]).json()
    assert events[0]["user"] == "ein-user" and events[0]["user_deleted"] is True


def test_notfall_passwort_ueber_kommandozeile(app_client):
    from app import users

    c = app_client
    assert "geändert" in users.set_password_cli("admin", "notfall-123")
    assert c.get("/api/dashboard", headers=c.headers_by_role["admin"]).status_code == 401  # alle Sitzungen weg
    h = login(c, "admin", "notfall-123")
    assert c.get("/api/auth/me", headers=h).json()["must_change_password"] is True
    assert "angelegt" in users.set_password_cli("retter", "notfall-123", make_admin=True)
    assert c.post("/api/auth/login", json={"username": "retter", "password": "notfall-123"}).json()["user"]["role"] == "admin"
