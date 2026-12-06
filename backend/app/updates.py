"""Hinweis auf eine neuere Version: fragt das neueste Release auf GitHub ab (nur für Admins sichtbar).

Das Ergebnis wird gecacht (`updates.interval_h`, bei Fehlern 1 Stunde), damit die App GitHub nur selten fragt
(ohne Anmeldung erlaubt GitHub 60 Anfragen pro Stunde und IP). Ist das Repository privat, antwortet GitHub ohne Token
mit 404: dann meldet die App das ruhig als „nicht abrufbar“. Mit einem Token in AQUARIUM_GITHUB_TOKEN (fein
granuliert, nur Lesezugriff auf das Repository) klappt die Abfrage auch bei privaten Repositories.
"""
from __future__ import annotations

import logging
import re
import time

import httpx

from . import __version__
from .config import get_config, get_secrets
from .i18n import _

log = logging.getLogger("aquarium.updates")

ERROR_RETRY_S = 3600
MIN_FORCE_S = 30
_cache: dict = {}  # repo -> {"checked": s, "result": {...}}

VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)")


def parse(version: str | None) -> tuple[int, int, int] | None:
    m = VERSION_RE.match((version or "").strip())
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def is_newer(latest: str | None, current: str = __version__) -> bool:
    a, b = parse(latest), parse(current)
    return bool(a and b and a > b)


async def _fetch(repo: str, token: str) -> httpx.Response:
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
               "User-Agent": f"aquarium-manager/{__version__}"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
        return await client.get(f"https://api.github.com/repos/{repo}/releases/latest", headers=headers)


def _error(code: str, message: str) -> dict:
    return {"latest": None, "newer": False, "url": None, "published": None, "error": code, "message": message}


async def _query(repo: str, token: str) -> dict:
    try:
        r = await _fetch(repo, token)
    except httpx.HTTPError as e:
        return _error("network", _("GitHub nicht erreichbar ({e}).", e=type(e).__name__))
    if r.status_code == 404:
        if token:
            return _error("not_found", _("Keine Veröffentlichung gefunden (Repository {r} ohne Release oder Token ohne Zugriff).", r=repo))
        return _error("private", _("Repository {r} ist privat oder existiert nicht – ohne Token lässt sich nicht nach "
                                   "neuen Versionen suchen. Abhilfe: Repository öffentlich machen oder "
                                   "AQUARIUM_GITHUB_TOKEN setzen, oder den Hinweis abschalten.", r=repo))
    if r.status_code == 401:
        return _error("token", _("GitHub lehnt den Token in AQUARIUM_GITHUB_TOKEN ab (ungültig oder abgelaufen)."))
    if r.status_code in (403, 429):
        return _error("rate_limit", _("GitHub begrenzt gerade die Anfragen. Die App versucht es später erneut."))
    if r.status_code != 200:
        return _error("http", _("Unerwartete Antwort von GitHub (HTTP {s}).", s=r.status_code))
    try:
        data = r.json()
        tag = str(data["tag_name"])
    except (ValueError, KeyError, TypeError):
        return _error("http", _("Unerwartete Antwort von GitHub."))
    return {"latest": tag.lstrip("vV"), "newer": is_newer(tag), "url": data.get("html_url"),
            "published": data.get("published_at"), "name": data.get("name") or tag, "error": None, "message": None}


async def status(force: bool = False) -> dict:
    cfg = get_config().updates
    base = {"enabled": cfg.enabled, "current": __version__, "repo": cfg.repo}
    if not cfg.enabled:
        return {**base, **_error("disabled", ""), "checked": None}
    now = time.time()
    hit = _cache.get(cfg.repo)
    if hit:
        age = now - hit["checked"]
        max_age = cfg.interval_h * 3600 if hit["result"]["error"] is None else ERROR_RETRY_S
        if age < (MIN_FORCE_S if force else max_age):
            return {**base, **hit["result"], "newer": is_newer(hit["result"]["latest"]), "checked": int(hit["checked"] * 1000)}
    result = await _query(cfg.repo, get_secrets().github_token)
    if result["error"]:
        log.info("Update-Prüfung: %s", result["message"])
    elif result["newer"]:
        log.info("Neue Version verfügbar: %s (installiert: %s)", result["latest"], __version__)
    _cache[cfg.repo] = {"checked": now, "result": result}
    return {**base, **result, "checked": int(now * 1000)}
