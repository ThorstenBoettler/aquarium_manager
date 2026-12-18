"""Anmeldung mit Benutzername und Passwort, Rollen und langlebige, signierte Token.

Jedes Token gehört zu einer widerrufbaren Sitzung (auth_sessions) eines Benutzers. Rollen: viewer (nur ansehen),
user (schalten und Daten pflegen), admin (alles). Der Server prüft die Rolle bei jeder Anfrage über `guard`.
"""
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
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from fastapi import HTTPException, Request
from sqlalchemy import delete, select

from . import db, i18n
from .config import _db_path, get_config, get_secrets, raw_yaml

log = logging.getLogger("aquarium")

# scrypt-Parameter für Passwort-Hashes
_N, _R, _P = 2**14, 8, 1
_TOUCH_SECONDS = 300  # „zuletzt aktiv“ höchstens alle 5 Minuten schreiben
MIN_SECRET_LEN = 32  # kürzere Secret Keys werden akzeptiert, aber im Log bemängelt
SECRET_FILE = "secret_key"  # Ersatzschlüssel neben der Datenbank, falls AQUARIUM_SECRET_KEY fehlt


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_b64, digest_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
    except ValueError:
        return False
    actual = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    return hmac.compare_digest(actual, expected)


_DUMMY_HASH = hash_password("x" * 12)  # gleiche Rechenzeit bei unbekanntem Benutzernamen

def _utcnow() -> datetime:
    return db.utcnow()  # wie überall in der DB: UTC ohne Zeitzone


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
    """Signierschlüssel. Neuer Secret Key macht alle Token ungültig; „users“ trennt ihn von den PIN-Token bis 1.9."""
    return hashlib.sha256(f"{signing_secret()}\0users".encode()).digest()


def _sign(payload: str) -> str:
    return hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()


def create_token(user_id: int, user_agent: str = "") -> str:
    """Neue Sitzung anlegen; Token-Form `<Sitzungs-ID>.<Ablauf>.<HMAC>`."""
    now = _utcnow()
    expires = int(time.time()) + get_config().auth.token_days * 86400
    sid = secrets.token_urlsafe(24)
    with db.session() as s:
        s.execute(delete(db.AuthSession).where(db.AuthSession.expires < now))  # Abgelaufenes aufräumen
        s.add(db.AuthSession(sid=sid, user_id=user_id, created=now, last_seen=now, user_agent=user_agent[:200],
                             expires=datetime.fromtimestamp(expires, timezone.utc).replace(tzinfo=None)))
    payload = f"{sid}.{expires}"
    return f"{payload}.{_sign(payload)}"


def _parse(token: str) -> str | None:
    """Sitzungs-ID aus einem echten, nicht abgelaufenen Token (ohne Datenbank-Prüfung)."""
    try:
        sid, expires, sig = token.split(".")
        if not sid or not hmac.compare_digest(sig, _sign(f"{sid}.{expires}")):
            _rejected(token, "Signatur passt nicht, z. B. weil sich der Secret Key geändert hat")
            return None
        if int(expires) <= time.time():
            _rejected(token, "Anmeldung abgelaufen (auth.token_days)")
            return None
        return sid
    except ValueError:
        _rejected(token, "kein gültiges Token")
        return None


_REJECTED: dict[str, float] = {}  # Kennung des Tokens → wann zuletzt geloggt


def _rejected(token: str, reason: str) -> None:
    """Abgelehnte Anmeldung ins Log schreiben, je Token höchstens einmal pro Stunde.

    Hilft bei „plötzlich abgemeldet“: Ohne Hinweis sieht ein Gerät mit ungültigem Token bei eingeschaltetem
    Gastzugang einfach alles nur noch als Gast. Geloggt wird nur eine kurze Kennung, nie das Token selbst."""
    key = hashlib.sha256(token.encode()).hexdigest()[:8]
    now = time.time()
    if now - _REJECTED.get(key, 0.0) < 3600:
        return
    if len(_REJECTED) >= 500:
        _REJECTED.clear()
    _REJECTED[key] = now
    log.warning("Anmeldung eines Geräts abgelehnt (Token %s): %s. Das Gerät muss sich neu anmelden.", key, reason)


def token_session(token: str, lang: str | None = None) -> Principal | None:
    """Angemeldeter Benutzer, wenn das Token gültig, nicht widerrufen und das Konto aktiv ist, sonst None.
    `lang` (Sprache der Oberfläche) wird beim Konto gespeichert: Push-Nachrichten kommen in dieser Sprache. Bei Admins
    wird sie auch die Sprache des Servers (Hintergrundmeldungen, Geräte ohne Konto)."""
    sid = _parse(token)
    if sid is None:
        return None
    now = _utcnow()
    with db.session() as s:
        row = s.scalars(select(db.AuthSession).where(db.AuthSession.sid == sid)).first()
        if row is None or row.expires < now:
            _rejected(token, "Sitzung unbekannt, abgemeldet oder widerrufen (Einstellungen → Angemeldete Geräte, "
                             "Passwortwechsel, Sicherung zurückgespielt)" if row is None else "Sitzung abgelaufen")
            return None
        user = s.get(db.User, row.user_id)
        if user is None or not user.active or user.deleted is not None:
            _rejected(token, "Konto deaktiviert oder gelöscht")
            return None
        if (now - row.last_seen).total_seconds() > _TOUCH_SECONDS:
            row.last_seen = now
        if lang and user.language != lang:
            user.language = lang
        p = Principal(user.id, user.username, user.role, user.must_change_password, sid)
    if lang and p.role == "admin" and i18n.set_lang(lang):
        db.set_setting("language", lang)
    return p


def token_valid(token: str) -> bool:
    return token_session(token) is not None


def revoke(sid: str) -> None:
    with db.session() as s:
        s.execute(delete(db.AuthSession).where(db.AuthSession.sid == sid))


def revoke_all(user_id: int | None = None, keep_sid: str | None = None) -> int:
    """Sitzungen widerrufen – eines Benutzers oder (user_id None) aller, optional außer `keep_sid`; liefert die Anzahl."""
    with db.session() as s:
        stmt = delete(db.AuthSession)
        if user_id is not None:
            stmt = stmt.where(db.AuthSession.user_id == user_id)
        if keep_sid:
            stmt = stmt.where(db.AuthSession.sid != keep_sid)
        return s.execute(stmt).rowcount or 0


def list_sessions(current_sid: str | None, user_id: int | None) -> list[dict]:
    """Angemeldete Geräte eines Benutzers (user_id None = aller Benutzer, für Admins)."""
    now = _utcnow()
    ms = lambda d: int(d.replace(tzinfo=timezone.utc).timestamp() * 1000)  # noqa: E731
    with db.session() as s:
        stmt = (select(db.AuthSession, db.User.username).join(db.User, db.User.id == db.AuthSession.user_id)
                .where(db.AuthSession.expires >= now).order_by(db.AuthSession.last_seen.desc()))
        if user_id is not None:
            stmt = stmt.where(db.AuthSession.user_id == user_id)
        return [{"id": r.id, "user": name, "user_agent": r.user_agent, "created": ms(r.created),
                 "last_seen": ms(r.last_seen), "expires": ms(r.expires), "current": r.sid == current_sid}
                for r, name in s.execute(stmt).all()]


def revoke_id(session_id: int, user_id: int | None = None) -> str | None:
    """Sitzung per Datenbank-ID widerrufen (nur eigene, außer user_id None); liefert ihre Sitzungs-ID oder None."""
    with db.session() as s:
        row = s.get(db.AuthSession, session_id)
        if row is None or (user_id is not None and row.user_id != user_id):
            return None
        sid = row.sid
        s.delete(row)
        return sid


def bearer(request: Request) -> str:
    header = request.headers.get("authorization", "")
    return header[7:] if header.startswith("Bearer ") else ""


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


# ----------------------------------------------------------------- Rollen
ROLES = ("viewer", "user", "admin")
RANK = {r: i for i, r in enumerate(ROLES)}
PASSWORD_CHANGE = "password_change_required"  # Wert des Headers X-Auth-Reason bei erzwungenem Passwortwechsel


@dataclass(frozen=True)
class Principal:
    """Wer eine Anfrage stellt: ein angemeldeter Benutzer oder ein Gast (user_id None, Rolle viewer)."""
    user_id: int | None
    username: str | None
    role: str
    must_change_password: bool = False
    sid: str | None = None

    @property
    def guest(self) -> bool:
        return self.user_id is None

    def can(self, role: str) -> bool:
        return RANK[self.role] >= RANK[role]


GUEST = Principal(None, None, "viewer")


def guest_access() -> bool:
    """Ansehen ohne Anmeldung (Rolle viewer). Schalter in der Benutzerverwaltung; ohne gespeicherten Wert gilt
    `auth.mode: none` aus der config.yaml als „an“ (so verhält sich eine 1.x-Installation ohne PIN weiter offen)."""
    value = db.get_setting("guest_access")
    if value == "":
        return get_config().auth.mode == "none"
    return value == "1"


def current_user(request: Request) -> Principal | None:
    """Angemeldeter Benutzer der Anfrage (einmal je Anfrage ermittelt), ohne Gast."""
    if not hasattr(request.state, "auth_user"):
        token = bearer(request)
        lang = i18n.normalize(request.headers.get("x-lang"))
        request.state.auth_user = token_session(token, lang) if token else None
    return request.state.auth_user


def current_session(request: Request) -> str | None:
    p = current_user(request)
    return p.sid if p else None


def principal(request: Request) -> Principal | None:
    """Benutzer oder Gast (wenn Gastzugang an); None = nicht angemeldet."""
    return current_user(request) or (GUEST if guest_access() else None)


def min_role(role: str):
    """Decorator für Endpunkte, die eine andere Rolle brauchen als die Regel in `guard`."""
    def deco(fn):
        fn._min_role = role
        return fn
    return deco


def allow_pending(fn):
    """Endpunkt ist auch erlaubt, solange das Passwort noch geändert werden muss."""
    fn._allow_pending = True
    return fn


def check(request: Request, role: str, allow_pending_change: bool = False) -> Principal:
    p = principal(request)
    if p is None:
        raise HTTPException(status_code=401, detail=_("Nicht angemeldet"))
    if p.must_change_password and not allow_pending_change:
        raise HTTPException(status_code=403, detail=_("Bitte zuerst das Passwort ändern."),
                            headers={"X-Auth-Reason": PASSWORD_CHANGE})
    if not p.can(role):
        raise HTTPException(status_code=403, detail=_("Dafür fehlt die Berechtigung."))
    return p


def guard(read: str = "viewer", write: str = "user"):
    """Abhängigkeit für einen ganzen Router: Lesen (GET) braucht `read`, alles andere `write`. Ein Endpunkt kann
    mit @min_role eine andere Rolle verlangen. So ist jeder neue schreibende Endpunkt automatisch geschützt."""
    def dependency(request: Request) -> Principal:
        endpoint = request.scope.get("endpoint")
        role = getattr(endpoint, "_min_role", None) or (read if request.method in ("GET", "HEAD") else write)
        return check(request, role, getattr(endpoint, "_allow_pending", False))
    dependency.read, dependency.write = read, write  # für Tests
    return dependency


def user_of(request: Request) -> Principal:
    """Der von `guard` bereits geprüfte Aufrufer (für Endpunkte, die den Benutzernamen protokollieren)."""
    p = principal(request)
    assert p is not None
    return p
