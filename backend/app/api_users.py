"""Anmeldung, eigenes Konto, angemeldete Geräte und Benutzerverwaltung (Admin)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from . import __version__, auth, users, whatsapp
from .config import get_config
from .db import set_setting
from .i18n import _

public = APIRouter(prefix="/api/auth")
account = APIRouter(prefix="/api/auth", dependencies=[Depends(auth.guard(read="viewer", write="viewer"))])
admin = APIRouter(prefix="/api/users", dependencies=[Depends(auth.guard(read="admin", write="admin"))])


def _fail(e: users.UserError) -> HTTPException:
    return HTTPException(e.status, str(e))


def _me(p: auth.Principal | None) -> dict | None:
    if p is None or p.guest:
        return None
    return {"id": p.user_id, "username": p.username, "role": p.role, "must_change_password": p.must_change_password}


# ------------------------------------------------------------------ Anmeldung
class LoginBody(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=users.MAX_PASSWORD)


@public.get("/status")
def auth_status(request: Request):
    p = auth.principal(request)
    guest = auth.guest_access()
    return {
        "authenticated": p is not None,
        "user": _me(p),
        "role": p.role if p else None,
        "guest_access": guest,
        "auth_required": not guest,  # Kompatibilität mit Oberflächen bis 1.9
        "title": get_config().app.title,
        "version": __version__,
        "temp_unit": get_config().display.temperature_unit,  # Anzeige in °C oder °F
        "features": get_config().features.model_dump(),  # eingeschaltete Funktionen (Menü, Kacheln, Knöpfe)
        "whatsapp": whatsapp.enabled(),  # Alarme gehen zusätzlich per WhatsApp raus (Hinweis für alle Rollen)
    }


@public.post("/login")
def login(body: LoginBody, request: Request):
    ip = auth.client_key(request)
    wait = auth.check_lockout(ip)
    if wait:
        raise HTTPException(429, detail=_("Zu viele Versuche. Bitte in {n} Min. erneut versuchen.", n=wait // 60 + 1))
    user = users.authenticate(body.username, body.password)
    if user is None:
        auth.register_failure(ip)
        raise HTTPException(401, detail=_("Benutzername oder Passwort falsch"))
    auth.clear_failures(ip)
    token = auth.create_token(user.id, request.headers.get("user-agent", ""))
    return {"token": token, "user": {"id": user.id, "username": user.username, "role": user.role,
                                     "must_change_password": user.must_change_password}}


@public.post("/logout")
def logout(request: Request):
    """Widerruft das mitgeschickte Token (dieses Gerät). Ohne gültiges Token passiert nichts."""
    sid = auth.current_session(request)
    if sid:
        auth.revoke(sid)
    return {"ok": True}


# ------------------------------------------------------------- Eigenes Konto
class PasswordChange(BaseModel):
    current: str = Field(max_length=users.MAX_PASSWORD)
    new: str = Field(max_length=users.MAX_PASSWORD)


def _logged_in(request: Request) -> auth.Principal:
    p = auth.current_user(request)
    if p is None:
        raise HTTPException(401, detail=_("Nicht angemeldet"))
    return p


@account.get("/me")
@auth.allow_pending
def me(request: Request):
    return _me(auth.principal(request))


@account.post("/password")
@auth.allow_pending
def change_password(body: PasswordChange, request: Request):
    p = _logged_in(request)
    try:
        users.change_own_password(p.user_id, body.current, body.new, p.sid)
    except users.UserError as e:
        raise _fail(e)
    return {"ok": True}


@account.get("/sessions")
def auth_sessions(request: Request, all_users: bool = False):
    """Angemeldete Geräte: die eigenen; Admins mit all_users=true die aller Benutzer."""
    p = auth.current_user(request)
    if p is None:
        return []  # Gast
    everyone = all_users and p.can("admin")
    return auth.list_sessions(p.sid, None if everyone else p.user_id)


@account.delete("/sessions/{session_id}")
def revoke_session(session_id: int, request: Request):
    p = _logged_in(request)
    if auth.revoke_id(session_id, None if p.can("admin") else p.user_id) is None:
        raise HTTPException(404, detail=_("Sitzung nicht gefunden"))
    return {"ok": True}


@account.delete("/sessions")
def revoke_sessions(request: Request, keep_current: bool = True):
    """Alle eigenen Geräte abmelden – standardmäßig außer dem aufrufenden."""
    p = _logged_in(request)
    return {"revoked": auth.revoke_all(p.user_id, p.sid if keep_current else None)}


# ---------------------------------------------------------- Benutzerverwaltung
class UserIn(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=users.MAX_PASSWORD)
    role: str


class UserPatch(BaseModel):
    role: str | None = None
    active: bool | None = None


class PasswordReset(BaseModel):
    password: str = Field(max_length=users.MAX_PASSWORD)


class GuestIn(BaseModel):
    enabled: bool


@admin.get("")
def list_users():
    return {"users": users.list_users(), "guest_access": auth.guest_access(), "roles": list(auth.ROLES),
            "min_password": users.MIN_PASSWORD}


@admin.post("", status_code=201)
def create_user(body: UserIn):
    try:
        return users.create(body.username, body.password, body.role)
    except users.UserError as e:
        raise _fail(e)


@admin.put("/guest-access")
def set_guest_access(body: GuestIn):
    set_setting("guest_access", "1" if body.enabled else "0")
    return {"guest_access": body.enabled}


@admin.put("/{user_id}")
def update_user(user_id: int, body: UserPatch, request: Request):
    try:
        return users.update(user_id, auth.user_of(request).user_id, body.role, body.active)
    except users.UserError as e:
        raise _fail(e)


@admin.post("/{user_id}/password")
def reset_password(user_id: int, body: PasswordReset):
    try:
        return users.reset_password(user_id, body.password)
    except users.UserError as e:
        raise _fail(e)


@admin.delete("/{user_id}")
def delete_user(user_id: int, request: Request):
    try:
        users.remove(user_id, auth.user_of(request).user_id)
    except users.UserError as e:
        raise _fail(e)
    return {"ok": True}
