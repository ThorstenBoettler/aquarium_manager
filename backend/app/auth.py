"""PIN-Login mit langlebigem, signiertem Token; jedes Token gehört zu einer widerrufbaren Sitzung in der Datenbank."""
from __future__ import annotations
from .i18n import _

import base64
import hashlib
import hmac
import ipaddress
import logging
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from fastapi import HTTPException, Request
from sqlalchemy import delete, select

from . import db
from .config import _db_path, get_config, get_secrets, raw_yaml

log = logging.getLogger("aquarium")

# scrypt-Parameter (müssen zu scripts/hash_pin.py passen)
_N, _R, _P = 2**14, 8, 1
_TOUCH_SECONDS = 300  # „zuletzt aktiv“ höchstens alle 5 Minuten schreiben
MIN_SECRET_LEN = 32  # kürzere Secret Keys werden akzeptiert, aber im Log bemängelt
SECRET_FILE = "secret_key"  # Ersatzschlüssel neben der Datenbank, falls AQUARIUM_SECRET_KEY fehlt


def hash_pin(pin: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.scrypt(pin.encode(), salt=salt, n=_N, r=_R, p=_P)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_pin(pin: str, stored: str) -> bool:
    try:
        scheme, salt_b64, digest_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
    except ValueError:
        return False
    actual = hashlib.scrypt(pin.encode(), salt=salt, n=_N, r=_R, p=_P)
    return hmac.compare_digest(actual, expected)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)  # wie überall in der DB: UTC ohne Zeitzone


def secret_file() -> Path | None:
    """Ort des Ersatzschlüssels (neben der Datenbank); None bei Datenbank im Speicher (Demo)."""
    path = _db_path(raw_yaml())
    return None if path == ":memory:" else Path(path).parent / SECRET_FILE


@lru_cache
def signing_secret() -> str:
    """Secret Key zum Signieren der Token – nie leer.

    Reihenfolge: AQUARIUM_SECRET_KEY, sonst ein einmal erzeugter und gespeicherter Zufallsschlüssel neben der
    Datenbank (`secret_key`, nur für den Dienst lesbar). Geht auch das nicht (Demo mit Datenbank im Speicher,
    Verzeichnis nicht beschreibbar), gilt ein Zufallsschlüssel nur bis zum nächsten Neustart.
    """
    key = get_secrets().secret_key.strip()
    if key:
        if len(key) < MIN_SECRET_LEN:
            log.warning("AQUARIUM_SECRET_KEY ist kürzer als %d Zeichen. Besser: python3 -c "
                        "'import secrets; print(secrets.token_hex(32))'", MIN_SECRET_LEN)
        return key
    path = secret_file()
    if path is not None:
        try:
            stored = path.read_text(encoding="utf-8").strip() if path.exists() else ""
            if stored:
                return stored
            key = secrets.token_hex(32)
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(key + "\n")
            log.warning("AQUARIUM_SECRET_KEY fehlt – Zufallsschlüssel erzeugt und in %s gespeichert", path)
            return key
        except OSError as e:
            log.error("AQUARIUM_SECRET_KEY fehlt und %s ist nicht nutzbar (%s) – Anmeldungen gelten nur bis "
                      "zum nächsten Neustart", path, e)
    return secrets.token_hex(32)


def _key() -> bytes:
    """Signierschlüssel. Der PIN-Hash fließt mit ein: neue PIN oder neuer Secret Key macht alle Token ungültig."""
    return hashlib.sha256(f"{signing_secret()}\0{get_secrets().pin_hash}".encode()).digest()


def _sign(payload: str) -> str:
    return hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()


def create_token(user_agent: str = "") -> str:
    """Neue Sitzung anlegen; Token-Form `<Sitzungs-ID>.<Ablauf>.<HMAC>`."""
    now = _utcnow()
    expires = int(time.time()) + get_config().auth.token_days * 86400
    sid = secrets.token_urlsafe(24)
    with db.session() as s:
        s.execute(delete(db.AuthSession).where(db.AuthSession.expires < now))  # Abgelaufenes aufräumen
        s.add(db.AuthSession(sid=sid, created=now, last_seen=now, user_agent=user_agent[:200],
                             expires=datetime.fromtimestamp(expires, timezone.utc).replace(tzinfo=None)))
    payload = f"{sid}.{expires}"
    return f"{payload}.{_sign(payload)}"


def _parse(token: str) -> str | None:
    """Sitzungs-ID aus einem echten, nicht abgelaufenen Token (ohne Datenbank-Prüfung)."""
    try:
        sid, expires, sig = token.split(".")
        if not sid or not hmac.compare_digest(sig, _sign(f"{sid}.{expires}")):
            return None
        return sid if int(expires) > time.time() else None
    except ValueError:
        return None


def token_session(token: str) -> str | None:
    """Sitzungs-ID, wenn das Token gültig und nicht widerrufen ist, sonst None."""
    sid = _parse(token)
    if sid is None:
        return None
    now = _utcnow()
    with db.session() as s:
        row = s.scalars(select(db.AuthSession).where(db.AuthSession.sid == sid)).first()
        if row is None or row.expires < now:
            return None
        if (now - row.last_seen).total_seconds() > _TOUCH_SECONDS:
            row.last_seen = now
    return sid


def token_valid(token: str) -> bool:
    return token_session(token) is not None


def revoke(sid: str) -> None:
    with db.session() as s:
        s.execute(delete(db.AuthSession).where(db.AuthSession.sid == sid))


def revoke_all(keep_sid: str | None = None) -> int:
    """Alle Sitzungen widerrufen (optional außer `keep_sid`); liefert die Anzahl."""
    with db.session() as s:
        stmt = delete(db.AuthSession)
        if keep_sid:
            stmt = stmt.where(db.AuthSession.sid != keep_sid)
        return s.execute(stmt).rowcount or 0


def list_sessions(current_sid: str | None) -> list[dict]:
    now = _utcnow()
    ms = lambda d: int(d.replace(tzinfo=timezone.utc).timestamp() * 1000)  # noqa: E731
    with db.session() as s:
        rows = s.scalars(select(db.AuthSession).where(db.AuthSession.expires >= now)
                         .order_by(db.AuthSession.last_seen.desc())).all()
        return [{"id": r.id, "user_agent": r.user_agent, "created": ms(r.created), "last_seen": ms(r.last_seen),
                 "expires": ms(r.expires), "current": r.sid == current_sid} for r in rows]


def revoke_id(session_id: int) -> str | None:
    """Sitzung per Datenbank-ID widerrufen; liefert ihre Sitzungs-ID (None = nicht gefunden)."""
    with db.session() as s:
        row = s.get(db.AuthSession, session_id)
        if row is None:
            return None
        sid = row.sid
        s.delete(row)
        return sid


def bearer(request: Request) -> str:
    header = request.headers.get("authorization", "")
    return header[7:] if header.startswith("Bearer ") else ""


def auth_required() -> bool:
    return get_config().auth.mode == "pin"


@lru_cache
def _networks(entries: tuple[str, ...]) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    return tuple(ipaddress.ip_network(e, strict=False) for e in entries)


def _is_trusted(addr: str, nets) -> bool:  # noqa: ANN001
    try:
        ip = ipaddress.ip_address(addr.strip().strip("[]"))
    except ValueError:
        return False
    return any(ip in n for n in nets)


def client_key(request: Request) -> str:
    """Schlüssel für die Login-Sperre: die IP des Geräts.

    Kommt die Verbindung von einem Proxy aus `auth.trusted_proxies`, wird X-Forwarded-For von rechts gelesen und
    der erste Eintrag genommen, der kein vertrauenswürdiger Proxy ist. Weiter links stehende Einträge kann der Client
    selbst gefälscht haben und werden deshalb nie verwendet. Ohne konfigurierte Proxys zählt nur die Verbindungs-IP.
    """
    host = request.client.host if request.client else "unknown"
    nets = _networks(tuple(get_config().auth.trusted_proxies))
    if nets and _is_trusted(host, nets):
        hops = [h.strip() for line in request.headers.getlist("x-forwarded-for") for h in line.split(",") if h.strip()]
        for hop in reversed(hops):
            host = hop
            if not _is_trusted(hop, nets):
                break
    return host[:64]


def check_lockout(client: str) -> int:
    """Verbleibende Sperrsekunden (0 = nicht gesperrt). Räumt dabei verfallene Fehlversuche aller Clients auf."""
    cfg = get_config().auth
    window = timedelta(minutes=cfg.lockout_min)
    now = _utcnow()
    with db.session() as s:
        s.execute(delete(db.LoginFailure).where(db.LoginFailure.time <= now - window))
        times = s.scalars(select(db.LoginFailure.time).where(db.LoginFailure.client == client)
                          .order_by(db.LoginFailure.time)).all()
    if len(times) >= cfg.max_attempts:
        # Sperre endet, wenn so viele Versuche verfallen sind, dass wieder einer frei ist
        oldest = times[len(times) - cfg.max_attempts]
        return max(1, int((oldest + window - now).total_seconds()))
    return 0


def register_failure(client: str) -> None:
    with db.session() as s:
        s.add(db.LoginFailure(client=client[:64], time=_utcnow()))


def clear_failures(client: str) -> None:
    with db.session() as s:
        s.execute(delete(db.LoginFailure).where(db.LoginFailure.client == client))


def current_session(request: Request) -> str | None:
    """Sitzungs-ID der Anfrage (einmal je Anfrage ermittelt)."""
    if not hasattr(request.state, "auth_sid"):
        token = bearer(request)
        request.state.auth_sid = token_session(token) if token else None
    return request.state.auth_sid


def is_authenticated(request: Request) -> bool:
    if not auth_required():
        return True
    return current_session(request) is not None


def require_auth(request: Request) -> None:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail=_("Nicht angemeldet"))
