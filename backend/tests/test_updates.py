"""Hinweis auf neue Versionen (GitHub-Releases), ohne echte Netzwerkzugriffe."""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from app import __version__, updates
from tests.test_users import PASSWORT, login, login_ready, make_user


class FakeGitHub:
    def __init__(self, status=200, tag="v99.0.0", exc=None):
        self.status, self.tag, self.exc, self.calls, self.tokens = status, tag, exc, 0, []

    async def __call__(self, repo, token):
        self.calls += 1
        self.tokens.append(token)
        if self.exc:
            raise self.exc
        body = {"tag_name": self.tag, "html_url": f"https://github.com/{repo}/releases/tag/{self.tag}",
                "published_at": "2026-12-24T10:00:00Z", "name": self.tag}
        return httpx.Response(self.status, json=body if self.status == 200 else {"message": "Not Found"})


@pytest.fixture
def client(make_config):
    opened = []

    def _make(gh: FakeGitHub, updates_cfg: dict | None = None, **env):
        make_config({"auth": {"mode": "users"}, "updates": {"enabled": True, **(updates_cfg or {})}},
                    AQUARIUM_SECRET_KEY="test-schluessel", **env)
        updates._fetch = gh  # nach dem Test zurückgesetzt (unten)
        from app.main import app

        c = TestClient(app).__enter__()
        opened.append(c)
        h = login(c, "admin", "aquarium")
        c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=h)
        c.admin = h
        return c

    original = updates._fetch
    yield _make
    for c in opened:
        c.__exit__(None, None, None)
    updates._fetch = original


def test_versionen_vergleichen():
    assert updates.is_newer("v2.10.0", "2.9.9")
    assert updates.is_newer("3.0.0", "2.99.99")
    assert not updates.is_newer("v2.3.0", "2.3.0")
    assert not updates.is_newer("v2.2.0", "2.3.0")
    assert not updates.is_newer("nightly", "2.3.0")
    assert updates.parse("v2.3.0-beta1") == (2, 3, 0)


def test_neue_version_und_cache(client):
    gh = FakeGitHub(tag="v99.0.0")
    c = client(gh)
    r = c.get("/api/system/update", headers=c.admin).json()
    assert r["newer"] is True and r["latest"] == "99.0.0" and r["current"] == __version__
    assert r["url"].endswith("/releases/tag/v99.0.0") and r["error"] is None
    c.get("/api/system/update", headers=c.admin)
    assert gh.calls == 1  # gecacht
    c.get("/api/system/update?force=true", headers=c.admin)
    assert gh.calls == 1  # erzwungen erst nach 30 s erneut
    updates._cache["ThorstenBoettler/aquarium_manager"]["checked"] -= 60
    c.get("/api/system/update?force=true", headers=c.admin)
    assert gh.calls == 2


def test_aktuell(client):
    c = client(FakeGitHub(tag=f"v{__version__}"))
    r = c.get("/api/system/update", headers=c.admin).json()
    assert r["newer"] is False and r["latest"] == __version__ and r["error"] is None


def test_privates_repository(client):
    c = client(FakeGitHub(status=404))
    r = c.get("/api/system/update", headers=c.admin).json()
    assert r["error"] == "private" and r["newer"] is False and "AQUARIUM_GITHUB_TOKEN" in r["message"]


def test_token_wird_mitgeschickt(client):
    gh = FakeGitHub(status=404)
    c = client(gh, AQUARIUM_GITHUB_TOKEN="ghp_test")
    r = c.get("/api/system/update", headers=c.admin).json()
    assert gh.tokens == ["ghp_test"] and r["error"] == "not_found"


@pytest.mark.parametrize("gh, code", [
    (FakeGitHub(status=401), "token"),
    (FakeGitHub(status=403), "rate_limit"),
    (FakeGitHub(status=500), "http"),
    (FakeGitHub(exc=httpx.ConnectError("weg")), "network"),
])
def test_fehler_ohne_absturz(client, gh, code):
    c = client(gh)
    r = c.get("/api/system/update", headers=c.admin)
    assert r.status_code == 200 and r.json()["error"] == code


def test_abschaltbar(client):
    gh = FakeGitHub()
    c = client(gh, {"enabled": False})
    r = c.get("/api/system/update", headers=c.admin).json()
    assert r["enabled"] is False and r["newer"] is False and gh.calls == 0
    # In der App wieder einschalten (Abschnitt „updates“, sofort wirksam)
    assert c.put("/api/settings/updates", json={"value": {"enabled": True, "repo": "a/b", "interval_h": 24}},
                 headers=c.admin).json()["restart_required"] is False
    r = c.get("/api/system/update", headers=c.admin).json()
    assert r["enabled"] is True and r["repo"] == "a/b" and gh.calls == 1
    bad = c.put("/api/settings/updates", json={"value": {"enabled": True, "repo": "kein repo"}}, headers=c.admin)
    assert bad.status_code == 422


def test_nur_admin(client):
    c = client(FakeGitHub())
    make_user(c, c.admin, "nutzer", "user")
    h = login_ready(c, "nutzer")
    assert c.get("/api/system/update", headers=h).status_code == 403
