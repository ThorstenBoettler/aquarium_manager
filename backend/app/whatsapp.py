"""WhatsApp-Benachrichtigungen über ein selbst betriebenes OpenWA (https://github.com/rmyndharis/OpenWA), ab 2.29.0.

Zusätzlich zu Web-Push gehen ausgewählte Meldungen als WhatsApp-Nachricht an genau einen Empfänger (Telefonnummer
oder Gruppe). Die App nutzt nur wenige Endpunkte der OpenWA-REST-API, angemeldet mit dem Header `X-API-Key`:

- POST /api/sessions/{id}/messages/send-text   Nachricht senden (Schlüssel mit Rolle Operator)
- GET  /api/sessions/{id}                      Status der Sitzung (Überwachung, Verbindungstest)
- GET  /api/sessions                           Sitzungen zur Auswahl
- GET  /api/sessions/{id}/groups               Gruppen zur Auswahl, Test „Mitglied der Gruppe?“
- GET  /api/sessions/{id}/contacts/check/{nr}  Test „Nummer bei WhatsApp?“

Versand über eine Warteschlange mit eigener Hintergrundaufgabe, damit ein langsames OpenWA nie die Push-Alarme
aufhält: Meldungen aus wenigen Sekunden gehen als eine Nachricht raus, höchstens `max_per_hour` Nachrichten pro Stunde,
Fehler werden mit demselben Idempotency-Key bis zu einer Stunde lang wiederholt (OpenWA schickt dann nichts doppelt).

Der API-Token steht nicht in der Konfiguration: Er liegt verschlüsselt in der Tabelle `settings` (Schlüssel aus dem
Geheimschlüssel der App, gebunden an den Server der URL) oder in der Umgebungsvariable AQUARIUM_OPENWA_TOKEN. Er
verlässt den Server nur in Richtung OpenWA und steht in keiner Antwort und keinem Log.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import re
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

import httpx

from . import i18n, watchdog
from .config import OpenWaCfg, get_config, get_secrets
from .i18n import _

log = logging.getLogger("aquarium.whatsapp")

TOKEN_KEY = "openwa_token"            # Tabelle settings: Token, verschlüsselt (Fernet)
TOKEN_HOST_KEY = "openwa_token_host"  # Tabelle settings: Server, für den der Token eingegeben wurde
MAX_TEXT = 4096                        # Grenze von OpenWA für send-text
BUNDLE_S = 3                           # Meldungen aus so vielen Sekunden gehen als eine Nachricht raus
BACKOFF_S = (60, 120, 300, 600, 900)   # Wartezeit vor dem 1., 2., … erneuten Versuch, danach alle 15 Minuten
GIVE_UP_S = 3600                       # so lange wird eine Nachricht höchstens wiederholt
MONITOR_S = 300                        # Status der Sitzung so oft prüfen
LOOP_S = 2
TIMEOUT = httpx.Timeout(20.0, connect=5.0)  # OpenWA simuliert vor dem Senden bis zu 5 s lang Tippen
RECENT = 20
ICONS = {"alarm": "🔴", "warn": "⚠️", "clear": "✅", "info": "🔔", "test": "💬"}
RETRY_KINDS = {"unreachable", "timeout", "not_ready", "server", "pacing"}
DEMO_URL = "http://openwa.demo:2785"
DEMO_SESSION = "8f3c2b1a-0000-4000-8000-00000000a0a0"
_transport: httpx.AsyncBaseTransport | None = None  # Tests: httpx.MockTransport statt Netz


# ------------------------------------------------------------------ Einstellungen
def enabled() -> bool:
    """WhatsApp eingeschaltet und vollständig eingerichtet (Server, Sitzung, Empfänger)."""
    c = get_config().openwa
    return bool(c.enabled and c.url and c.session_id and c.target)


def wants(category: str) -> bool:
    """Soll diese Meldungsart (Schlüssel wie in notifications, dazu vacation und all_clear) per WhatsApp raus?"""
    return enabled() and bool(getattr(get_config().openwa.send, category, False))


def normalize_target(raw: str) -> str:
    """Empfänger als Chat-ID von WhatsApp: Telefonnummer -> 491711234567@c.us, Gruppe -> 120363…@g.us.

    Akzeptiert +49 171 1234567, 0049…, 49171…, (0) in der Mitte, die Chat-IDs selbst (@c.us, @s.whatsapp.net, @g.us,
    @lid) und Gruppen-IDs ohne @g.us (mehr als 15 Ziffern oder altes Format Nummer-Zeitstempel)."""
    v = (raw or "").strip()
    if not v:
        raise ValueError(_("Empfänger fehlt."))
    if "chat.whatsapp.com" in v.lower():
        raise ValueError(_("Das ist ein Einladungslink. Bitte die Gruppen-ID eintragen oder „Gruppen laden“ nutzen."))
    unknown = _("Unbekanntes Format. Erwartet: Telefonnummer mit Ländervorwahl (+49 171 …) oder Gruppen-ID (…@g.us).")
    if "@" in v:
        local, _sep, host = v.partition("@")
        host = host.lower()
        host = "c.us" if host == "s.whatsapp.net" else host
        if host not in ("c.us", "g.us", "lid") or not re.fullmatch(r"\d+(-\d+)?", local):
            raise ValueError(unknown)
        if host == "c.us":
            _phone_digits(local)
        return f"{local}@{host}"
    if re.fullmatch(r"\d{6,}-\d{6,}", v):  # alte Gruppen-ID (Nummer des Gründers-Zeitstempel)
        return f"{v}@g.us"
    compact = re.sub(r"[\s()/.\-]", "", v.replace("(0)", ""))
    if compact.startswith("+"):
        digits = compact[1:]
    elif compact.startswith("00"):
        digits = compact[2:]
    elif compact.startswith("0"):
        raise ValueError(_("Bitte die Nummer mit Ländervorwahl eingeben, z. B. +49 171 1234567."))
    else:
        digits = compact
    if not digits.isdigit():
        raise ValueError(unknown)
    if len(digits) > 15:  # länger als jede Telefonnummer (E.164): Gruppen-ID ohne @g.us
        return f"{digits}@g.us"
    return f"{_phone_digits(digits)}@c.us"


def _phone_digits(digits: str) -> str:
    if digits.startswith("0"):
        raise ValueError(_("Bitte die Nummer mit Ländervorwahl eingeben, z. B. +49 171 1234567."))
    if not 7 <= len(digits) <= 15:
        raise ValueError(_("Die Telefonnummer ist zu kurz oder zu lang."))
    return digits


def target_kind(chat_id: str | None) -> str | None:
    if not chat_id:
        return None
    return {"c.us": "phone", "g.us": "group", "lid": "lid"}.get(chat_id.rpartition("@")[2])


# ------------------------------------------------------------------ Token
def _host(url: str | None) -> str:
    try:
        return (urlsplit((url or "").strip()).hostname or "").lower()
    except ValueError:
        return ""


def _fernet():  # noqa: ANN202
    from cryptography.fernet import Fernet

    from .auth import signing_secret

    digest = hmac.new(signing_secret().encode(), b"aquarium:openwa-token", hashlib.sha256).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _stored() -> tuple[str | None, str | None, bool]:
    """(Token, Server, lesbar). Nicht lesbar = mit einem anderen Geheimschlüssel verschlüsselt (Sicherung von einer
    anderen Installation zurückgespielt)."""
    from .db import Setting, session

    with session() as s:
        row, host = s.get(Setting, TOKEN_KEY), s.get(Setting, TOKEN_HOST_KEY)
        enc, bound = (row.value if row else None), (host.value if host else None)
    if not enc:
        return None, bound, True
    try:
        return _fernet().decrypt(enc.encode()).decode(), bound, True
    except Exception:  # noqa: BLE001 - InvalidToken, kaputter Eintrag
        return None, bound, False


def token_for(url: str | None) -> str | None:
    """Token für diesen Server: aus AQUARIUM_OPENWA_TOKEN, sonst der gespeicherte, wenn er für denselben Server
    eingegeben wurde. So geht ein gespeicherter Token nie an einen anderen Server."""
    env = get_secrets().openwa_token
    if env:
        return env
    tok, bound, _ok = _stored()
    return tok if tok and bound == _host(url) else None


def _hint(tok: str) -> str | None:
    return "…" + tok[-4:] if len(tok) >= 16 else None


def token_info(url: str | None) -> dict:
    """Für die Einstellungsseite: gesetzt?, Quelle (env/app), letzte 4 Zeichen. Nie der Token selbst."""
    env = get_secrets().openwa_token
    if env:
        return {"set": True, "source": "env", "hint": _hint(env), "other_host": False, "unreadable": False}
    tok, bound, readable = _stored()
    if not readable:
        return {"set": False, "source": "app", "hint": None, "other_host": False, "unreadable": True}
    if not tok:
        return {"set": False, "source": None, "hint": None, "other_host": False, "unreadable": False}
    other = bound != _host(url)
    return {"set": not other, "source": "app", "hint": _hint(tok), "other_host": other, "unreadable": False}


def set_token(token: str, url: str) -> None:
    tok = (token or "").strip()
    if not 8 <= len(tok) <= 1000 or any(c.isspace() or not c.isprintable() for c in tok):
        raise ValueError(_("Ungültiger API-Token (8 bis 1000 Zeichen ohne Leerzeichen)."))
    from .db import Setting, session

    enc = _fernet().encrypt(tok.encode()).decode()
    with session() as s:
        for key, value in ((TOKEN_KEY, enc), (TOKEN_HOST_KEY, _host(url))):
            row = s.get(Setting, key)
            if row:
                row.value = value
            else:
                s.add(Setting(key=key, value=value))
    log.info("OpenWA: API-Token gespeichert (für %s)", _host(url))


def clear_token() -> None:
    from .db import Setting, session

    with session() as s:
        for key in (TOKEN_KEY, TOKEN_HOST_KEY):
            row = s.get(Setting, key)
            if row:
                s.delete(row)


def _token(cfg: OpenWaCfg) -> str | None:
    return token_for(cfg.url) or ("demo" if get_config().app.demo else None)


# ------------------------------------------------------------------ OpenWA-API
class OpenWaError(Exception):
    """Fehler beim Aufruf von OpenWA. `kind`: unreachable, timeout, auth, forbidden, not_found, bad_request,
    not_ready, pacing, server, unknown_outcome, redirect, no_token, other."""

    def __init__(self, kind: str, text: str, status: int | None = None, retry_after: float | None = None) -> None:
        super().__init__(text)
        self.kind, self.text, self.status, self.retry_after = kind, text, status, retry_after

    @property
    def retry(self) -> bool:
        return self.kind in RETRY_KINDS


def base_url(url: str | None) -> str:
    u = (url or "").strip().rstrip("/") or DEMO_URL
    return u[:-4].rstrip("/") if u.lower().endswith("/api") else u


def _client() -> httpx.AsyncClient:
    transport = _transport or (httpx.MockTransport(_demo) if get_config().app.demo else None)
    # Keine Weiterleitungen: Der Token soll nur an den eingetragenen Server gehen
    return httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False, transport=transport)


def _payload(r: httpx.Response) -> dict:
    try:
        data = r.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _message(r: httpx.Response) -> str:
    data = _payload(r)
    msg = data.get("message") if data else r.text
    if isinstance(msg, list):
        msg = "; ".join(str(m) for m in msg)
    return str(msg or "").strip()[:300]


def _error(r: httpx.Response) -> OpenWaError:
    s, data, msg = r.status_code, _payload(r), _message(r)
    code = data.get("code")
    after = data.get("retryAfterSeconds")
    after = float(after) if isinstance(after, (int, float)) else None
    if 300 <= s < 400:
        return OpenWaError("redirect", _("OpenWA leitet weiter ({s}). Bitte die Adresse ohne Umweg eintragen (z. B. https statt http).", s=s), s)
    if s == 401:
        return OpenWaError("auth", _("OpenWA lehnt den API-Token ab (ungültig, abgelaufen oder widerrufen)."), s)
    if s == 403:
        return OpenWaError("forbidden", _("Der API-Token darf das nicht ({m}). Nötig ist ein Schlüssel mit Rolle Operator für diese Sitzung und diesen Chat.", m=msg or "403"), s)
    if s == 404:
        return OpenWaError("not_found", _("Nicht gefunden: {m}", m=msg or _("Sitzung unbekannt")), s)
    if s == 429:
        return OpenWaError("pacing", _("OpenWA bremst den Versand ({m}).", m=msg or "429"), s, after)
    if s == 409 and code == "IDEMPOTENCY_OUTCOME_UNKNOWN":
        return OpenWaError("unknown_outcome", _("Unklar, ob die Nachricht rausging. Sie wird deshalb nicht noch einmal gesendet."), s)
    if s == 409:
        return OpenWaError("not_ready", _("OpenWA ist gerade beschäftigt ({m}).", m=msg or "409"), s, after)
    if s == 400 and re.search(r"not (active|started|ready|connected)", msg, re.I):
        return OpenWaError("not_ready", _("Die WhatsApp-Sitzung ist nicht verbunden ({m}).", m=msg), s)
    if s == 400:
        return OpenWaError("bad_request", _("OpenWA lehnt die Anfrage ab: {m}", m=msg or "400"), s)
    if s in (502, 503, 504):
        return OpenWaError("not_ready", _("OpenWA ist vorübergehend nicht bereit ({s}).", s=s), s, after)
    if s >= 500:
        return OpenWaError("server", _("Fehler in OpenWA ({s}: {m}).", s=s, m=msg or "-"), s)
    return OpenWaError("other", _("Unerwartete Antwort von OpenWA ({s}: {m}).", s=s, m=msg or "-"), s)


async def _call(method: str, url: str | None, token: str, path: str, body: dict | None = None,
                headers: dict[str, str] | None = None):  # noqa: ANN202 - JSON (dict oder Liste)
    hdr = {"X-API-Key": token, "Accept": "application/json", **(headers or {})}
    try:
        async with _client() as client:
            r = await client.request(method, base_url(url) + "/api" + path, json=body, headers=hdr)
    except httpx.TimeoutException:
        raise OpenWaError("timeout", _("Keine Antwort von OpenWA (Zeitüberschreitung).")) from None
    except (httpx.HTTPError, httpx.InvalidURL) as e:
        # Nur der Fehlertyp: Meldungen von httpx können die Adresse enthalten, nie aber den Token (Header)
        raise OpenWaError("unreachable", _("OpenWA nicht erreichbar ({e}). Adresse und Port prüfen.", e=type(e).__name__)) from None
    if r.status_code >= 300:
        raise _error(r)
    try:
        return r.json()
    except ValueError:
        return {}


def _sid(sid: str) -> str:
    return quote(sid, safe="")


async def get_session(url: str | None, token: str, sid: str) -> dict:
    data = await _call("GET", url, token, f"/sessions/{_sid(sid)}")
    return data if isinstance(data, dict) else {}


async def list_sessions(url: str | None, token: str) -> list[dict]:
    data = await _call("GET", url, token, "/sessions")
    return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []


async def list_groups(url: str | None, token: str, sid: str) -> list[dict]:
    data = await _call("GET", url, token, f"/sessions/{_sid(sid)}/groups")
    return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []


async def check_number(url: str | None, token: str, sid: str, digits: str) -> dict:
    data = await _call("GET", url, token, f"/sessions/{_sid(sid)}/contacts/check/{quote(digits, safe='')}")
    return data if isinstance(data, dict) else {}


async def send_text(url: str | None, token: str, sid: str, chat_id: str, text: str, idem: str) -> dict:
    data = await _call("POST", url, token, f"/sessions/{_sid(sid)}/messages/send-text",
                       {"chatId": chat_id, "text": text[:MAX_TEXT]}, {"Idempotency-Key": idem})
    return data if isinstance(data, dict) else {}


def status_text(status: str | None, restriction: dict | None = None) -> str:
    names = {"created": _("angelegt, nicht gestartet"), "initializing": _("startet"), "qr_ready": _("wartet auf QR-Code"),
             "authenticating": _("meldet sich an"), "ready": _("verbunden"), "disconnected": _("getrennt"),
             "action_required": _("Eingriff nötig"), "failed": _("fehlgeschlagen")}
    out = names.get(status or "", status or _("unbekannt"))
    if isinstance(restriction, dict) and restriction.get("kind"):
        out += " · " + _("Sperre durch WhatsApp: {k}", k=restriction.get("code") or restriction["kind"])
    return out


def not_ready_text(status: str | None, restriction: dict | None = None) -> str:
    return _("Die WhatsApp-Sitzung ist nicht verbunden (Status: {s}). Im OpenWA-Dashboard neu verbinden (QR-Code scannen).",
             s=status_text(status, restriction))


# ------------------------------------------------------------------ Nachrichten
@dataclass
class Item:
    key: str     # Art der Meldung (Tag wie beim Push); eine neuere mit demselben Schlüssel ersetzt eine wartende
    title: str
    body: str
    icon: str = "alarm"
    clear: bool = False  # Entwarnung
    at: float = field(default_factory=time.time)


def _cut(text: str) -> str:
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT - 1] + "…"


def message_text(items: list[Item]) -> str:
    """Text der WhatsApp-Nachricht: Titel fett mit App-Titel davor; mehrere Meldungen untereinander."""
    app = get_config().app.title
    if len(items) == 1:
        it = items[0]
        return _cut(f"{ICONS.get(it.icon, '')} *{app}: {it.title}*\n{it.body}".strip())
    head = "*" + _("{app}: {n} Meldungen", app=app, n=len(items)) + "*"
    parts = [f"{ICONS.get(it.icon, '')} *{it.title}*\n{it.body}".strip() for it in items]
    for shown in range(len(parts), 0, -1):
        rest = len(parts) - shown
        tail = ["… " + _("und {n} weitere Meldungen, Details in der App.", n=rest)] if rest else []
        text = "\n\n".join([head, *parts[:shown], *tail])
        if len(text) <= MAX_TEXT:
            return text
    return _cut("\n\n".join([head, parts[0]]))


def test_text(user: str | None) -> str:
    tz = ZoneInfo(get_config().app.timezone)
    now = datetime.now(tz)
    body = _("WhatsApp-Benachrichtigungen funktionieren. Ausgelöst von {u} am {d} um {t} Uhr.",
             u=user or _("Gast"), d=now.strftime("%d.%m.%Y"), t=now.strftime("%H:%M"))
    return message_text([Item("test", _("Testnachricht"), body, icon="test")])


@dataclass
class Batch:
    """Eine WhatsApp-Nachricht (eine oder mehrere Meldungen), wird bis zu GIVE_UP_S lang wiederholt."""
    items: list[Item]
    text: str
    idem: str
    first: float
    attempts: int = 0
    next_try: float = 0.0


@dataclass
class Health:
    ok: bool | None = None          # None = noch nicht geprüft
    kind: str | None = None
    text: str | None = None
    down_since: float | None = None
    checked: float | None = None
    status: str | None = None       # Status der Sitzung laut OpenWA
    name: str | None = None
    phone: str | None = None

    def good(self, now: float) -> None:
        self.ok, self.kind, self.text, self.down_since = True, None, None, None
        self.checked = self.checked or now

    def bad(self, kind: str, text: str, now: float) -> None:
        self.ok, self.kind, self.text = False, kind, text
        self.down_since = self.down_since or now


class Sender:
    """Warteschlange und Hintergrundaufgabe „WhatsApp-Versand“ (eine je App)."""

    def __init__(self) -> None:
        self.queue: list[Item] = []
        self.batch: Batch | None = None
        self.sent_at: deque[float] = deque()             # Zeitpunkte der letzten Nachrichten (Stundenlimit)
        self.recent: deque[dict] = deque(maxlen=RECENT)  # für die Einstellungsseite
        self.health = Health()
        self.lost: tuple[float, str] | None = None       # Nachricht endgültig nicht zugestellt (seit, Grund)
        self.next_check = 0.0
        self.sig: tuple | None = None

    # ---- Einreihen (Notifier, Urlaub)
    def enqueue(self, key: str, title: str, body: str, icon: str = "alarm", clear: bool = False) -> bool:
        if not enabled():
            return False
        if clear and any(q.key == key and not q.clear for q in self.queue):
            # Der Alarm wartet noch und ist schon vorbei: beide fallen weg
            self.queue = [q for q in self.queue if q.key != key]
            return True
        self.queue = [q for q in self.queue if q.key != key]
        self.queue.append(Item(key, title, body, icon, clear))
        return True

    # ---- Hintergrund
    async def run(self) -> None:
        while True:
            try:
                await self.step()
            except Exception:  # noqa: BLE001
                log.exception("WhatsApp-Versand fehlgeschlagen")
            watchdog.beat("whatsapp")
            await asyncio.sleep(LOOP_S)

    async def step(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        cfg = get_config().openwa
        if not enabled():
            if self.queue or self.batch or self.sig:
                self.queue.clear()
                self.batch = None
                self.health, self.lost, self.sig = Health(), None, None
            return
        sig = (cfg.url, cfg.session_id, cfg.target)
        if sig != self.sig:  # neue Einstellungen: Zustand vergessen, gleich prüfen
            self.sig, self.health, self.lost, self.next_check = sig, Health(), None, now
        if cfg.monitor and now >= self.next_check:
            self.next_check = now + MONITOR_S
            await self.check(now)
        await self.send_due(now)

    async def check(self, now: float) -> None:
        cfg = get_config().openwa
        token = _token(cfg)
        self.health.checked = now
        if not token:
            self.health.bad("no_token", _("Es ist kein gültiger API-Token gespeichert. Bitte unter Einstellungen > Benachrichtigungen eintragen."), now)
            return
        try:
            s = await get_session(cfg.url, token, cfg.session_id or "")
        except OpenWaError as e:
            self.health.bad(e.kind, e.text, now)
            return
        self.health.status, self.health.name, self.health.phone = s.get("status"), s.get("name"), s.get("phone")
        if s.get("status") == "ready":
            self.health.good(now)
        else:
            self.health.bad("not_ready", not_ready_text(s.get("status"), s.get("restriction")), now)

    async def send_due(self, now: float) -> None:
        cfg = get_config().openwa
        if self.batch is None:
            if not self.queue or now - self.queue[0].at < BUNDLE_S:
                return
            while self.sent_at and now - self.sent_at[0] >= 3600:
                self.sent_at.popleft()
            if len(self.sent_at) >= cfg.max_per_hour:
                return  # Stundenlimit: der Rest sammelt sich und geht danach in einer Nachricht raus
            items, self.queue = self.queue, []
            with i18n.use(i18n.default_lang()):
                text = message_text(items)
            self.batch = Batch(items, text, uuid.uuid4().hex, now)
        b = self.batch
        if now < b.next_try:
            return
        token = _token(cfg)
        try:
            if not token:
                raise OpenWaError("no_token", _("Es ist kein gültiger API-Token gespeichert. Bitte unter Einstellungen > Benachrichtigungen eintragen."))
            await send_text(cfg.url, token, cfg.session_id or "", cfg.target or "", b.text, b.idem)
        except OpenWaError as e:
            b.attempts += 1
            wait = e.retry_after if e.kind == "pacing" and e.retry_after else BACKOFF_S[min(b.attempts, len(BACKOFF_S)) - 1]
            if e.retry and now + wait - b.first <= GIVE_UP_S:
                b.next_try = now + wait
                self._note(b, "retry", e.text, now)
                if e.kind != "pacing":
                    self.health.bad(e.kind, e.text, now)
                log.info("WhatsApp: Versand fehlgeschlagen (%s), neuer Versuch in %d s", e.kind, int(wait))
                return
            state = "unclear" if e.kind == "unknown_outcome" else "failed"
            self._note(b, state, e.text, now)
            if state == "failed":
                self.lost = self.lost or (now, e.text)
                if e.kind not in RETRY_KINDS:
                    self.health.bad(e.kind, e.text, now)
            log.warning("WhatsApp: Nachricht nicht zugestellt (%s): %s", e.kind, e.text)
            self.batch = None
            return
        self.sent_at.append(now)
        self._note(b, "sent", None, now)
        self.lost = None
        self.health.good(now)
        self.batch = None

    def _note(self, b: Batch, state: str, error: str | None, now: float) -> None:
        for entry in self.recent:
            if entry["id"] == b.idem:
                entry.update(state=state, error=error, time=int(now * 1000), attempts=b.attempts)
                return
        title = b.items[0].title if len(b.items) == 1 else _("{n} Meldungen", n=len(b.items))
        self.recent.append({"id": b.idem, "time": int(now * 1000), "title": title, "count": len(b.items),
                            "state": state, "error": error, "attempts": b.attempts})

    def note_test(self, c: OpenWaCfg, ok: bool, error: str | None, now: float | None = None) -> None:
        now = time.time() if now is None else now
        self.recent.append({"id": uuid.uuid4().hex, "time": int(now * 1000), "title": _("Testnachricht"), "count": 1,
                            "state": "test" if ok else "failed", "error": error, "attempts": 1})
        cfg = get_config().openwa
        if ok and (c.url, c.session_id, c.target) == (cfg.url, cfg.session_id, cfg.target):
            self.health.good(now)
            self.lost = None

    # ---- Zustand für Notifier und Einstellungen
    def problem(self) -> tuple[float, str, bool] | None:
        """(seit, Grund, sofort melden) oder None. Sofort = eine Nachricht ist endgültig verloren; Verbindungsprobleme
        erst nach `monitor_after_min`."""
        if self.lost:
            return self.lost[0], _("Eine Nachricht konnte nicht zugestellt werden: {e}", e=self.lost[1]), True
        h = self.health
        if h.ok is False and h.down_since:
            return h.down_since, h.text or "", False
        return None

    def view(self) -> dict:
        h = self.health
        return {"ok": h.ok, "kind": h.kind, "error": h.text, "since": int(h.down_since * 1000) if h.down_since else None,
                "checked": int(h.checked * 1000) if h.checked else None, "status": h.status,
                "status_text": status_text(h.status) if h.status else None, "name": h.name, "phone": h.phone,
                "queued": len(self.queue) + (len(self.batch.items) if self.batch else 0),
                "sent_last_hour": sum(1 for t in self.sent_at if time.time() - t < 3600),
                "recent": list(reversed(self.recent))}


_sender: Sender | None = None


def get_sender() -> Sender:
    global _sender
    if _sender is None:
        _sender = Sender()
    return _sender


def enqueue(key: str, title: str, body: str, icon: str = "alarm", clear: bool = False) -> int:
    """Meldung für WhatsApp einreihen; 1 = angenommen (oder mit wartendem Alarm verrechnet), 0 = WhatsApp aus."""
    return int(get_sender().enqueue(key, title, body, icon, clear))


def problem() -> tuple[float, str, bool] | None:
    if not enabled() or not get_config().openwa.monitor:
        return None
    return get_sender().problem()


def unknown() -> bool:
    """Zustand noch nicht geprüft (z. B. gerade gestartet): eine laufende Störungsmeldung bleibt stehen."""
    return enabled() and get_config().openwa.monitor and get_sender().health.ok is None and not get_sender().lost


def status_view() -> dict:
    cfg = get_config().openwa
    return {"enabled": enabled(), "token": token_info(cfg.url), **get_sender().view()}


# ------------------------------------------------------------------ Einstellungsseite: Auswahl und Test
async def probe_sessions(url: str | None, token: str) -> dict:
    try:
        rows = await list_sessions(url, token)
    except OpenWaError as e:
        hint = _("Ist der Schlüssel auf einzelne Chats beschränkt, lässt sich die Liste nicht laden. Dann die Session ID aus dem OpenWA-Dashboard kopieren.") if e.kind == "forbidden" else None
        return {"ok": False, "error": e.text, "hint": hint}
    return {"ok": True, "sessions": [{"id": str(r.get("id") or ""), "name": r.get("name") or "", "status": r.get("status"),
                                      "status_text": status_text(r.get("status")), "phone": r.get("phone")}
                                     for r in rows if r.get("id")]}


async def probe_groups(url: str | None, token: str, sid: str) -> dict:
    try:
        rows = await list_groups(url, token, sid)
    except OpenWaError as e:
        return {"ok": False, "error": e.text}
    groups = [{"id": str(r["id"]), "name": str(r.get("name") or r["id"])} for r in rows if str(r.get("id", "")).endswith("@g.us")]
    return {"ok": True, "groups": sorted(groups, key=lambda g: g["name"].lower())}


async def run_test(c: OpenWaCfg, token: str, user: str | None) -> dict:
    """Verbindung Schritt für Schritt prüfen und eine Testnachricht schicken. Jeder Schritt mit ok (None =
    übersprungen) und Text; beim ersten Fehler ist Schluss."""
    steps: list[dict] = []

    def step(key: str, ok: bool | None, text: str) -> None:
        steps.append({"key": key, "ok": ok, "text": text})

    def done(ok: bool) -> dict:
        get_sender().note_test(c, ok, None if ok else next((s["text"] for s in steps if s["ok"] is False), None))
        return {"ok": ok, "steps": steps}

    sid, target = c.session_id or "", c.target or ""
    try:
        s = await get_session(c.url, token, sid)
    except OpenWaError as e:
        if e.kind in ("unreachable", "timeout", "redirect", "other"):
            step("reach", False, e.text)
        elif e.kind in ("auth", "forbidden"):
            step("reach", True, _("OpenWA erreichbar"))
            step("token", False, e.text)
        else:
            step("reach", True, _("OpenWA erreichbar"))
            step("token", True, _("API-Token gültig"))
            step("session", False, _("Sitzung nicht gefunden. Bitte die Session ID (UUID) prüfen.") if e.kind == "not_found" else e.text)
        return done(False)
    step("reach", True, _("OpenWA erreichbar"))
    step("token", True, _("API-Token gültig"))
    name = s.get("name") or sid
    if s.get("status") != "ready":
        step("session", False, not_ready_text(s.get("status"), s.get("restriction")))
        return done(False)
    phone = f" (+{s['phone']})" if s.get("phone") else ""
    step("session", True, _("Sitzung „{n}“{p} verbunden", n=name, p=phone))

    kind = target_kind(target)
    try:
        if kind == "group":
            groups = await list_groups(c.url, token, sid)
            hit = next((g for g in groups if g.get("id") == target), None)
            if hit is None:
                step("target", False, _("Die OpenWA-Nummer ist nicht Mitglied dieser Gruppe (oder die Gruppen-ID stimmt nicht)."))
                return done(False)
            step("target", True, _("Gruppe „{n}“ gefunden", n=hit.get("name") or target))
        elif kind == "phone":
            digits = target.partition("@")[0]
            if s.get("phone") and str(s["phone"]) == digits:
                step("target", False, _("Das ist die Nummer der OpenWA-Sitzung selbst. Eigene Nachrichten lösen auf dem Handy keine Benachrichtigung aus; bitte eine andere Nummer oder eine Gruppe eintragen."))
                return done(False)
            r = await check_number(c.url, token, sid, digits)
            if r.get("exists") is False:
                step("target", False, _("Die Nummer +{d} ist nicht bei WhatsApp.", d=digits))
                return done(False)
            step("target", True, _("Nummer +{d} ist bei WhatsApp", d=digits))
        else:
            step("target", None, _("Empfänger nicht geprüft"))
    except OpenWaError as e:
        if e.kind == "forbidden":
            step("target", None, _("Empfänger nicht geprüft (der Schlüssel darf das nicht, das ist in Ordnung)"))
        else:
            step("target", False, e.text)
            return done(False)

    try:
        with i18n.use(i18n.default_lang()):
            text = test_text(user)
        await send_text(c.url, token, sid, target, text, uuid.uuid4().hex)
    except OpenWaError as e:
        step("send", False, e.text)
        return done(False)
    step("send", True, _("Testnachricht von OpenWA angenommen. Kommt sie nicht an: einmal vom Handy an die OpenWA-Nummer schreiben und sie als Kontakt speichern."))
    return done(True)


# ------------------------------------------------------------------ Demo
def _demo(request: httpx.Request) -> httpx.Response:
    """Simuliertes OpenWA für den Demo-Modus: eine verbundene Sitzung, eine Gruppe, jede Nummer ist bei WhatsApp."""
    path = request.url.path
    session = {"id": DEMO_SESSION, "name": "aquarium", "status": "ready", "phone": "4915100000000", "pushName": "Aquarium",
               "lastError": None, "restriction": None, "engineLoaded": True}
    if request.method == "GET" and path == "/api/sessions":
        return httpx.Response(200, json=[session])
    m = re.fullmatch(r"/api/sessions/([^/]+)(/.*)?", path)
    if not m:
        return httpx.Response(404, json={"statusCode": 404, "message": "Not Found"})
    sid, rest = m.group(1), m.group(2) or ""
    if rest == "" and request.method == "GET":
        return httpx.Response(200, json={**session, "id": sid})
    if rest == "/groups":
        return httpx.Response(200, json=[{"id": "120363000000000001@g.us", "name": "Aquarium-Alarm", "linkedParentJID": None}])
    if rest.startswith("/contacts/check/"):
        digits = rest.rsplit("/", 1)[1]
        return httpx.Response(200, json={"number": digits, "exists": True, "whatsappId": f"{digits}@c.us"})
    if rest == "/messages/send-text" and request.method == "POST":
        body = json.loads(request.content or b"{}")
        log.info("Demo-WhatsApp an %s: %s", body.get("chatId"), str(body.get("text", "")).replace("\n", " | "))
        return httpx.Response(201, json={"messageId": "demo_" + uuid.uuid4().hex[:8], "timestamp": int(time.time())})
    return httpx.Response(404, json={"statusCode": 404, "message": "Not Found"})
