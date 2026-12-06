from __future__ import annotations
from .i18n import _

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import auth, push
from .config import get_config
from .db import PushSubscription, session

router = APIRouter(prefix="/api/push", dependencies=[Depends(auth.require_auth)])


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
    ua = (request.headers.get("user-agent") or "")[:200]
    with session() as s:
        row = s.scalars(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint)).first()
        if row:
            row.p256dh, row.auth, row.user_agent = body.keys.p256dh, body.keys.auth, ua
        else:
            s.add(PushSubscription(endpoint=body.endpoint, p256dh=body.keys.p256dh, auth=body.keys.auth, user_agent=ua))
    return {"ok": True}


@router.post("/unsubscribe", status_code=204)
def unsubscribe(body: EndpointIn):
    with session() as s:
        row = s.scalars(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint)).first()
        if row:
            s.delete(row)


@router.post("/test")
async def test():
    if not await asyncio.to_thread(push.subscription_count):
        raise HTTPException(400, _("Auf keinem Gerät sind Benachrichtigungen aktiviert."))
    sent = await push.send_all("Aquarium", "Testnachricht: Benachrichtigungen funktionieren.", tag="test")
    if not sent:
        raise HTTPException(502, _("Die Nachricht konnte nicht zugestellt werden (Push-Dienst nicht erreichbar oder Abo ungültig)."))
    return {"sent": sent}
