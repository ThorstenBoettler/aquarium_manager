from __future__ import annotations
from .i18n import _

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import auth, push
from .config import get_config
from .db import PushSubscription, session

router = APIRouter(prefix="/api/push", dependencies=[Depends(auth.guard(read="viewer", write="viewer"))])


class Keys(BaseModel):
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)


class SubscribeIn(BaseModel):
    endpoint: str = Field(max_length=600)
    keys: Keys


class EndpointIn(BaseModel):
    endpoint: str


@router.get("/config")
def push_config(endpoint: str | None = None):
    with session() as s:
        n = len(list(s.scalars(select(PushSubscription))))
        mine = bool(endpoint) and s.scalars(select(PushSubscription).where(PushSubscription.endpoint == endpoint)).first() is not None
    return {"public_key": push.get_vapid()[1], "subscriptions": n, "this_device": mine,
            "contact_set": get_config().notifications.contact != "mailto:admin@example.com"}


@router.post("/subscribe", status_code=201)
def subscribe(body: SubscribeIn, request: Request):
    """Push für dieses Gerät – jede Rolle, auch Gäste. Das Abo gehört dem angemeldeten Benutzer."""
    if not push.endpoint_allowed(body.endpoint):
        raise HTTPException(422, _("Unbekannter Push-Dienst. Benachrichtigungen funktionieren mit Chrome, Edge, Firefox und Safari."))
    ua = (request.headers.get("user-agent") or "")[:200]
    uid = auth.user_of(request).user_id
    with session() as s:
        row = s.scalars(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint)).first()
        if row:
            row.p256dh, row.auth, row.user_agent, row.user_id = body.keys.p256dh, body.keys.auth, ua, uid
        else:
            s.add(PushSubscription(endpoint=body.endpoint, p256dh=body.keys.p256dh, auth=body.keys.auth, user_agent=ua,
                                   user_id=uid))
    return {"ok": True}


@router.post("/unsubscribe", status_code=204)
def unsubscribe(body: EndpointIn):
    with session() as s:
        row = s.scalars(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint)).first()
        if row:
            s.delete(row)


class TestIn(BaseModel):
    endpoint: str | None = None


@router.post("/test")
async def test(request: Request, body: TestIn | None = None):
    """Testnachricht an dieses Gerät (endpoint), sonst an alle Geräte des angemeldeten Benutzers."""
    p = auth.user_of(request)
    endpoint = body.endpoint if body else None
    if endpoint is None and p.guest:
        raise HTTPException(400, _("Auf keinem Gerät sind Benachrichtigungen aktiviert."))
    if not await asyncio.to_thread(push.subscription_count, endpoint, None if endpoint else p.user_id):
        raise HTTPException(400, _("Auf keinem Gerät sind Benachrichtigungen aktiviert."))
    sent = await push.send_all("Aquarium", "Testnachricht: Benachrichtigungen funktionieren.", tag="test",
                               endpoint=endpoint, user_id=None if endpoint else p.user_id)
    if not sent:
        raise HTTPException(502, _("Die Nachricht konnte nicht zugestellt werden (Push-Dienst nicht erreichbar oder Abo ungültig)."))
    return {"sent": sent}
