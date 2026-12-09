"""Browser-Push (Web Push mit VAPID): Schlüssel, Abonnements und Versand."""
from __future__ import annotations

import asyncio
import base64
import json
import logging
from collections.abc import Callable
from urllib.parse import urlsplit

from sqlalchemy import select

from . import i18n
from .config import get_config
from .db import PushSubscription, Setting, User, session

log = logging.getLogger("aquarium.push")
Text = str | Callable[[], str]  # fester Text oder Funktion, die ihn in der Sprache des Empfängers baut (i18n.use)
_keys: tuple[str, str] | None = None
SEND_TIMEOUT_S = 10  # je Abo; ohne Timeout könnte ein hängender Push-Dienst die Benachrichtigungen blockieren
# Push-Dienste der Browser (Chrome/Edge/Opera/Samsung: Google bzw. Microsoft, Firefox: Mozilla, Safari: Apple).
# Abo-Adressen anderer Server werden abgelehnt: der Server schickt dorthin bei jedem Alarm eine Anfrage.
PUSH_HOSTS = ("fcm.googleapis.com", "android.googleapis.com", "push.services.mozilla.com", "push.apple.com",
              "notify.windows.com")


def get_vapid() -> tuple[str, str]:
    """(privater Schlüssel als PEM, öffentlicher Schlüssel base64url). Wird beim ersten Aufruf erzeugt und gespeichert."""
    global _keys
    if _keys:
        return _keys
    from cryptography.hazmat.primitives import serialization
    from py_vapid import Vapid01

    with session() as s:
        row = s.get(Setting, "vapid_private_pem")
        if row:
            v = Vapid01.from_pem(row.value.encode())
        else:
            v = Vapid01()
            v.generate_keys()
            s.add(Setting(key="vapid_private_pem", value=v.private_pem().decode()))
            log.info("VAPID-Schlüssel für Browser-Push erzeugt")
        pem = v.private_pem().decode()
    pub = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    _keys = (pem, base64.urlsafe_b64encode(pub).rstrip(b"=").decode())
    return _keys


def endpoint_allowed(endpoint: str) -> bool:
    """Nur https-Adressen der bekannten Push-Dienste (Host gleich oder Unterdomain eines Eintrags in PUSH_HOSTS)."""
    try:
        url = urlsplit(endpoint.strip())
        port = url.port
    except ValueError:
        return False
    host = (url.hostname or "").lower().rstrip(".")
    if url.scheme != "https" or port not in (None, 443) or url.username or url.password:
        return False
    return any(host == h or host.endswith("." + h) for h in PUSH_HOSTS)


def _host(endpoint: str) -> str:
    try:
        return urlsplit(endpoint).hostname or "?"
    except ValueError:
        return "?"


def _select(endpoint: str | None = None, user_id: int | None = None):  # noqa: ANN202
    stmt = select(PushSubscription)
    if endpoint is not None:
        stmt = stmt.where(PushSubscription.endpoint == endpoint)
    if user_id is not None:
        stmt = stmt.where(PushSubscription.user_id == user_id)
    return stmt


def subscription_count(endpoint: str | None = None, user_id: int | None = None) -> int:
    with session() as s:
        return len(list(s.scalars(_select(endpoint, user_id))))


def _send_one(sub: dict, payload: str, urgency: str = "normal") -> int | None:
    """Sendet eine Nachricht. Gibt None bei Erfolg zurück, sonst den HTTP-Status (404/410 = Abo ungültig) bzw. 0 bei
    Netzwerkfehlern. Wirft nie: ein nicht erreichbarer Push-Dienst darf die übrigen Abos nicht aufhalten."""
    from py_vapid import Vapid01
    from pywebpush import WebPushException, webpush

    try:
        pem, _ = get_vapid()
        webpush(subscription_info=sub, data=payload, vapid_private_key=Vapid01.from_pem(pem.encode()),
                vapid_claims={"sub": get_config().notifications.contact}, ttl=3600, timeout=SEND_TIMEOUT_S,
                headers={"Urgency": urgency})
        return None
    except WebPushException as e:
        status = getattr(e.response, "status_code", None)
        log.warning("Push an %s fehlgeschlagen (%s): %s", _host(sub["endpoint"]), status, e)
        return status or 0
    except Exception as e:  # noqa: BLE001 - Netzwerkfehler, Timeout, kaputtes Abo
        log.warning("Push an %s fehlgeschlagen: %s: %s", _host(sub["endpoint"]), type(e).__name__, e)
        return 0


def recipient_languages() -> set[str]:
    """Sprachen, in denen gerade Push-Nachrichten gebraucht werden (Benutzer ohne gespeicherte Sprache und Geräte
    ohne Konto bekommen die Sprache des Servers)."""
    return {lang for _sid, _sub, lang in _subscriptions()}


def _subscriptions(endpoint: str | None = None, user_id: int | None = None) -> list[tuple[int, dict, str]]:
    stmt = _select(endpoint, user_id).add_columns(User.language).outerjoin(User, User.id == PushSubscription.user_id)
    with session() as s:
        return [(x.id, {"endpoint": x.endpoint, "keys": {"p256dh": x.p256dh, "auth": x.auth}},
                 i18n.normalize(lang) or i18n.default_lang()) for x, lang in s.execute(stmt)]


def render(text: Text, lang: str) -> str:
    if not callable(text):
        return text
    with i18n.use(lang):
        return text()


async def send_all(title: Text, body: Text, tag: str = "aquarium", url: str = "/", endpoint: str | None = None,
                   user_id: int | None = None, urgency: str = "normal") -> int:
    """Sendet an alle Abonnements (oder nur an `endpoint` bzw. die Geräte von `user_id`). Ungültige Abonnements werden
    entfernt. Gibt die Zahl erfolgreicher Zustellungen zurück. `urgency` = "high" für Alarme (Handys stellen sie dann
    auch im Energiesparmodus sofort zu). Titel und Text als Funktion (z. B. `lambda: _("…")`) werden für jeden
    Empfänger in dessen Sprache gebaut."""
    subs = await asyncio.to_thread(_subscriptions, endpoint, user_id)
    payloads: dict[str, str] = {}
    ok, dead = 0, []
    for sid, sub, lang in subs:
        if lang not in payloads:
            payloads[lang] = json.dumps({"title": render(title, lang), "body": render(body, lang), "tag": tag, "url": url})
        status = await asyncio.to_thread(_send_one, sub, payloads[lang], urgency)
        if status is None:
            ok += 1
        elif status in (404, 410):
            dead.append(sid)
    if dead:
        with session() as s:
            for sid in dead:
                row = s.get(PushSubscription, sid)
                if row:
                    s.delete(row)
    return ok
