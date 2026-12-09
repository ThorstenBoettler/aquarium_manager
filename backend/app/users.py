"""Benutzerkonten: anlegen, Rollen, Passwörter, Deaktivieren und Löschen (Name bleibt danach gesperrt)."""
from __future__ import annotations

import re
from datetime import datetime, timezone

from sqlalchemy import delete, func, select

from . import auth, db
from .i18n import _

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,39}$")
MIN_PASSWORD = 8
MAX_PASSWORD = 200


class UserError(ValueError):
    """Fehler mit Meldung für die Oberfläche; `status` ist der passende HTTP-Status."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _ms(d: datetime | None) -> int | None:
    return int(d.replace(tzinfo=timezone.utc).timestamp() * 1000) if d else None


def normalize(username: str) -> str:
    return username.strip().lower()


def check_password(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise UserError(_("Das Passwort muss mindestens {n} Zeichen lang sein.", n=MIN_PASSWORD))
    if len(password) > MAX_PASSWORD:
        raise UserError(_("Das Passwort ist zu lang."))


def out(u: db.User) -> dict:
    return {"id": u.id, "username": u.username, "role": u.role, "active": u.active,
            "must_change_password": u.must_change_password, "created": _ms(u.created), "last_login": _ms(u.last_login)}


def list_users() -> list[dict]:
    with db.session() as s:
        return [out(u) for u in s.scalars(select(db.User).where(db.User.deleted.is_(None)).order_by(db.User.username))]


def deleted_names() -> set[str]:
    """Namen gelöschter Konten (für den Zusatz „gelöscht“ in Protokollen)."""
    with db.session() as s:
        return set(s.scalars(select(db.User.username).where(db.User.deleted.is_not(None))))


def mark_deleted(rows: list[dict], key: str = "user") -> list[dict]:
    """Ergänzt `user_deleted` an Protokolleinträgen, deren Benutzer inzwischen gelöscht ist."""
    gone = deleted_names()
    for r in rows:
        r["user_deleted"] = bool(r.get(key)) and r[key] in gone
    return rows


def authenticate(username: str, password: str) -> db.User | None:
    """Benutzer bei richtigem Passwort und aktivem Konto, sonst None (gleiche Rechenzeit bei unbekanntem Namen)."""
    with db.session() as s:
        u = s.scalars(select(db.User).where(db.User.username == normalize(username))).first()
        if u is None or u.deleted is not None or not u.password_hash:
            auth.verify_password(password, auth._DUMMY_HASH)
            return None
        if not auth.verify_password(password, u.password_hash) or not u.active:
            return None
        u.last_login = _now()
        return u


def _get(s, user_id: int) -> db.User:  # noqa: ANN001
    u = s.get(db.User, user_id)
    if u is None or u.deleted is not None:
        raise UserError(_("Benutzer nicht gefunden"), 404)
    return u


def _other_admins(s, user_id: int) -> int:  # noqa: ANN001
    return s.scalar(select(func.count()).select_from(db.User).where(
        db.User.role == "admin", db.User.active, db.User.deleted.is_(None), db.User.id != user_id)) or 0


def create(username: str, password: str, role: str) -> dict:
    name = normalize(username)
    if not USERNAME_RE.match(name):
        raise UserError(_("Ungültiger Benutzername: 2–40 Zeichen, nur a–z, 0–9, Punkt, Minus und Unterstrich."))
    if role not in auth.ROLES:
        raise UserError(_("Unbekannte Rolle"))
    check_password(password)
    with db.session() as s:
        existing = s.scalars(select(db.User).where(db.User.username == name)).first()
        if existing is not None:
            if existing.deleted is not None:
                raise UserError(_("Der Benutzername „{n}“ gehörte einem gelöschten Konto und bleibt gesperrt.", n=name), 409)
            raise UserError(_("Den Benutzernamen „{n}“ gibt es schon.", n=name), 409)
        # Neues Konto: Passwort hat der Admin vergeben, also beim ersten Anmelden ändern lassen
        u = db.User(username=name, password_hash=auth.hash_password(password), role=role, must_change_password=True)
        s.add(u)
        s.flush()
        return out(u)


def update(user_id: int, actor_id: int | None, role: str | None = None, active: bool | None = None) -> dict:
    with db.session() as s:
        u = _get(s, user_id)
        if role is not None and role not in auth.ROLES:
            raise UserError(_("Unbekannte Rolle"))
        demote = role is not None and role != "admin" and u.role == "admin"
        deactivate = active is False and u.active
        if (demote or deactivate) and user_id == actor_id:
            raise UserError(_("Das eigene Konto kann man nicht herabstufen oder deaktivieren."), 409)
        if (demote or deactivate) and u.role == "admin" and not _other_admins(s, user_id):
            raise UserError(_("Es muss mindestens ein aktiver Admin bleiben."), 409)
        if role is not None:
            u.role = role
        if active is not None:
            u.active = active
        result = out(u)
    if deactivate:
        auth.revoke_all(user_id)  # sofort abmelden
    return result


def reset_password(user_id: int, password: str) -> dict:
    """Admin vergibt ein neues Passwort; der Benutzer muss es beim nächsten Anmelden ändern."""
    check_password(password)
    with db.session() as s:
        u = _get(s, user_id)
        u.password_hash = auth.hash_password(password)
        u.must_change_password = True
        result = out(u)
    auth.revoke_all(user_id)
    return result


def change_own_password(user_id: int, current: str, new: str, keep_sid: str | None) -> None:
    check_password(new)
    with db.session() as s:
        u = _get(s, user_id)
        if not auth.verify_password(current, u.password_hash):
            raise UserError(_("Das bisherige Passwort stimmt nicht."), 400)
        if auth.verify_password(new, u.password_hash):
            raise UserError(_("Das neue Passwort muss sich vom bisherigen unterscheiden."))
        u.password_hash = auth.hash_password(new)
        first = u.must_change_password
        u.must_change_password = False
    auth.revoke_all(user_id, keep_sid)  # andere Geräte mit dem alten Passwort abmelden
    if first:
        db.forget_initial_password()


def remove(user_id: int, actor_id: int | None) -> None:
    """Löschen: Sitzungen und Push-Abos weg, Name bleibt gesperrt, Protokolle behalten den Namen als Text."""
    with db.session() as s:
        u = _get(s, user_id)
        if user_id == actor_id:
            raise UserError(_("Das eigene Konto kann man nicht löschen."), 409)
        if u.role == "admin" and u.active and not _other_admins(s, user_id):
            raise UserError(_("Es muss mindestens ein aktiver Admin bleiben."), 409)
        u.deleted = _now()
        u.active = False
        u.password_hash = ""
        s.execute(delete(db.AuthSession).where(db.AuthSession.user_id == user_id))
        s.execute(delete(db.PushSubscription).where(db.PushSubscription.user_id == user_id))


def set_password_cli(username: str, password: str, make_admin: bool = False) -> str:
    """Notfall über die Kommandozeile (scripts/reset_password.py): Passwort setzen, Konto aktivieren.
    Fehlt das Konto, wird es angelegt. Liefert eine Beschreibung."""
    name = normalize(username)
    check_password(password)
    with db.session() as s:
        u = s.scalars(select(db.User).where(db.User.username == name)).first()
        if u is not None and u.deleted is not None:
            raise UserError(_("Der Benutzername „{n}“ gehörte einem gelöschten Konto und bleibt gesperrt.", n=name), 409)
        if u is None:
            if not USERNAME_RE.match(name):
                raise UserError(_("Ungültiger Benutzername: 2–40 Zeichen, nur a–z, 0–9, Punkt, Minus und Unterstrich."))
            u = db.User(username=name, role="admin" if make_admin else "viewer")
            s.add(u)
            what = "angelegt"
        else:
            what = "geändert"
        u.password_hash = auth.hash_password(password)
        u.active = True
        u.must_change_password = True
        if make_admin:
            u.role = "admin"
        s.flush()
        uid, role = u.id, u.role
    auth.revoke_all(uid)
    return f"Konto „{name}“ ({role}) {what}; Passwort muss bei der nächsten Anmeldung geändert werden."


def main(argv: list[str]) -> int:
    """Notfall-Zugang: `python -m app.users passwort <name> [--admin]` (fragt das neue Passwort ab)."""
    import getpass
    import logging

    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    args = [a for a in argv if a != "--admin"]
    if len(args) != 2 or args[0] != "passwort":
        print("Aufruf: python -m app.users passwort <benutzername> [--admin]\n"
              "Setzt ein neues Passwort (muss bei der Anmeldung geändert werden), aktiviert das Konto und meldet\n"
              "seine Geräte ab. Fehlt das Konto, wird es angelegt; --admin gibt ihm die Rolle Admin.")
        return 2
    password = getpass.getpass("Neues Passwort (mind. 8 Zeichen): ")
    if password != getpass.getpass("Passwort wiederholen: "):
        print("Die Passwörter stimmen nicht überein.")
        return 1
    try:
        print(set_password_cli(args[1], password, make_admin="--admin" in argv))
    except UserError as e:
        print(e)
        return 1
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main(sys.argv[1:]))
