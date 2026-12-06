"""Browser-Push (Web Push mit VAPID): Schlüssel, Abonnements und Versand."""
from __future__ import annotations

import asyncio
import base64
import json
import logging

from sqlalchemy import select

from .config import get_config
from .db import PushSubscription, Setting, session

log = logging.getLogger("aquarium.push")
_keys: tuple[str, str] | None = None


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


def _send_one(sub: dict, payload: str) -> int | None:
    """Sendet eine Nachricht. Gibt den HTTP-Status bei Fehlern zurück (404/410 = Abo ungültig), sonst None."""
    from py_vapid import Vapid01
    from pywebpush import WebPushException, webpush

    pem, _ = get_vapid()
    try:
        webpush(subscription_info=sub, data=payload, vapid_private_key=Vapid01.from_pem(pem.encode()),
                vapid_claims={"sub": get_config().notifications.contact}, ttl=3600)
        return None
    except WebPushException as e:
        status = getattr(e.response, "status_code", None)
        log.warning("Push fehlgeschlagen (%s): %s", status, e)
        return status or 0


async def send_all(title: str, body: str, tag: str = "aquarium", url: str = "/", endpoint: str | None = None,
                   user_id: int | None = None) -> int:
    """Sendet an alle Abonnements (oder nur an `endpoint` bzw. die Geräte von `user_id`). Ungültige Abonnements werden
    entfernt. Gibt die Zahl erfolgreicher Zustellungen zurück."""
    with session() as s:
        subs = [(x.id, {"endpoint": x.endpoint, "keys": {"p256dh": x.p256dh, "auth": x.auth}})
                for x in s.scalars(_select(endpoint, user_id))]
    payload = json.dumps({"title": title, "body": body, "tag": tag, "url": url})
    ok, dead = 0, []
    for sid, sub in subs:
        status = await asyncio.to_thread(_send_one, sub, payload)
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
