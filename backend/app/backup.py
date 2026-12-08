"""Sicherung und Wiederherstellung der SQLite-Datenbank (Einstellungen > Sicherung, nur Admin).

Sicherungen liegen in `backups/` neben der Datenbank (normal /var/lib/aquarium/backups, im Container im Volume
data/backups). Dort legen auch die Start-Migration („vor-migration“) und deploy/install.sh („vor-update“) ihre
Sicherungen ab; die Liste zeigt alle.

Wiederherstellen:
1. Datei prüfen (SQLite, Integrität, Tabellen der App, Migrationsstand nicht neuer als diese Version).
2. Kopie davon auf den aktuellen Stand migrieren – die Datenbank ist danach sofort passend zum Programm.
3. Aktuelle Datenbank sichern („vor-wiederherstellung“).
4. Inhalt per SQLite-Backup-API in die laufende Datenbank kopieren (atomar, die Datei bleibt dieselbe – Rechte,
   Eigentümer und Docker-Volume ändern sich nicht).
5. App neu starten (systemd bzw. Docker startet sie wieder), damit alle Einstellungen und Zustände neu gelesen werden.
"""
from __future__ import annotations

import logging
import re
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, pool

from . import migrate
from .config import get_config
from .i18n import _

log = logging.getLogger("aquarium.backup")

KEEP_MANUAL = 10      # selbst erstellte Sicherungen
KEEP_RESTORE = 5      # automatische Sicherungen vor einer Wiederherstellung und hochgeladene Dateien
MAX_UPLOAD = 512 * 1024 * 1024
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,150}\.db$")
STAMP_RE = re.compile(r"-(\d{8}-\d{6})(?:-\d+)?$")
KINDS = ("manuell", "vor-migration", "vor-update", "vor-wiederherstellung", "hochgeladen")
APP_TABLES = {"schedules", "settings"}  # gibt es in jeder Version der App
_lock = threading.Lock()


class BackupError(Exception):
    """Fehler mit verständlicher Meldung für die Oberfläche; `status` = HTTP-Status."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def db_path() -> Path:
    path = get_config().app.db_path
    if path == ":memory:":
        raise BackupError(_("Im Demo-Modus liegt die Datenbank nur im Speicher – Sicherungen sind nicht möglich."), 409)
    return Path(path)


def folder() -> Path:
    return db_path().parent / migrate.BACKUP_DIR


def _kind(stem: str, db_stem: str) -> str:
    rest = stem[len(db_stem) + 1:] if stem.startswith(db_stem + "-") else stem
    rest = STAMP_RE.sub("", rest)
    return rest if rest in KINDS else "andere"


def list_backups() -> list[dict]:
    src, path = db_path(), folder()
    if not path.is_dir():
        return []
    out = []
    for p in path.glob("*.db"):
        if not p.is_file() or not NAME_RE.match(p.name):
            continue
        st = p.stat()
        out.append({"name": p.name, "size": st.st_size, "time": int(st.st_mtime * 1000), "kind": _kind(p.stem, src.stem)})
    return sorted(out, key=lambda b: (b["time"], b["name"]), reverse=True)


def resolve(name: str) -> Path:
    """Pfad einer vorhandenen Sicherung; nur Dateinamen im Sicherungsordner (kein Pfad von außen)."""
    if not NAME_RE.match(name):
        raise BackupError(_("Ungültiger Dateiname"), 404)
    base = folder().resolve()
    p = (base / name).resolve()
    if p.parent != base or not p.is_file():
        raise BackupError(_("Sicherung nicht gefunden"), 404)
    return p


def create(reason: str = "manuell") -> dict:
    with _lock:
        src = db_path()
        if not src.is_file():
            raise BackupError(_("Datenbank nicht gefunden: {p}", p=str(src)), 404)
        target = migrate.backup(src, reason, keep=KEEP_MANUAL if reason == "manuell" else KEEP_RESTORE)
    log.info("Datenbank gesichert: %s", target)
    st = target.stat()
    return {"name": target.name, "size": st.st_size, "time": int(st.st_mtime * 1000), "kind": reason}


def delete(name: str) -> None:
    with _lock:
        resolve(name).unlink()


# ----------------------------------------------------------------------------------------- Prüfen
def inspect_file(path: Path) -> str | None:
    """Prüft eine Sicherungsdatei und liefert ihren Migrationsstand (None = Datenbank von vor 1.9.0)."""
    with open(path, "rb") as f:
        if f.read(16) != b"SQLite format 3\x00":
            raise BackupError(_("Die Datei ist keine SQLite-Datenbank."))
    try:
        # immutable: Datei nur lesen, ohne Sperren und ohne -wal/-shm daneben anzulegen (auch bei einer Kopie im WAL-Modus)
        con = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
        try:
            ok = con.execute("PRAGMA quick_check").fetchone()
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            revision = None
            if "alembic_version" in tables:
                row = con.execute("SELECT version_num FROM alembic_version").fetchone()
                revision = row[0] if row else None
        finally:
            con.close()
    except sqlite3.DatabaseError as e:
        raise BackupError(_("Die Datei ist beschädigt oder keine gültige Datenbank ({e}).", e=str(e))) from None
    if not ok or ok[0] != "ok":
        raise BackupError(_("Die Datenbank ist beschädigt (Integritätsprüfung: {e}).", e=str(ok[0] if ok else "?")))
    if not APP_TABLES <= tables:
        raise BackupError(_("Die Datei ist keine Datenbank des Aquarien Managers."))
    if revision is not None:
        scripts = ScriptDirectory.from_config(migrate.alembic_config())
        if revision not in {s.revision for s in scripts.walk_revisions()}:
            raise BackupError(_("Die Sicherung stammt von einer neueren Version der App (Datenbankstand {r}). "
                                "Bitte zuerst die App aktualisieren.", r=revision))
    return revision


# ---------------------------------------------------------------------------------- Wiederherstellen
def _migrated_copy(source: Path) -> Path:
    """Kopie der Sicherung im Sicherungsordner, auf den Datenbankstand dieser Version gebracht."""
    tmp = folder() / ".wiederherstellung.tmp"
    tmp.unlink(missing_ok=True)
    s, t = sqlite3.connect(f"file:{source}?mode=ro&immutable=1", uri=True), sqlite3.connect(tmp)
    try:
        s.backup(t)
        migrate.standalone(t)
    finally:
        t.close()
        s.close()
    engine = create_engine(f"sqlite:///{tmp}", poolclass=pool.NullPool)
    try:
        migrate.apply(engine)
    except Exception as e:
        tmp.unlink(missing_ok=True)
        log.exception("Migration der Sicherung fehlgeschlagen")
        raise BackupError(_("Die Sicherung ließ sich nicht auf den aktuellen Stand bringen ({e}).", e=type(e).__name__)) from None
    finally:
        engine.dispose()
    return tmp


def _after_restore() -> None:
    """Wie beim Start: Standardwerte ergänzen und – falls die Sicherung von vor 2.0.0 stammt – das Standard-Admin-Konto
    anlegen, damit man sich auch ohne Neustart wieder anmelden kann."""
    from .db import _apply_defaults, _ensure_admin, session

    with session() as s:
        _apply_defaults(s)
        _ensure_admin(s)


def restore(source: Path) -> dict:
    """Ersetzt den Inhalt der laufenden Datenbank durch `source` (siehe Moduldoku). Gibt die Sicherung des
    vorherigen Stands zurück."""
    with _lock:
        live = db_path()
        revision = inspect_file(source)
        folder().mkdir(parents=True, exist_ok=True)
        tmp = _migrated_copy(source)
        try:
            safety = migrate.backup(live, "vor-wiederherstellung", keep=KEEP_RESTORE) if live.is_file() else None
            from .db import _factory

            engine = _factory().kw["bind"]
            engine.dispose()  # offene Verbindungen des Pools schließen, damit die Kopie nicht warten muss
            s, t = sqlite3.connect(tmp), sqlite3.connect(live, timeout=30)
            try:
                s.backup(t)
            finally:
                t.close()
                s.close()
            engine.dispose()  # Verbindungen, die zwischendurch geöffnet wurden, sehen sonst ein altes Schema
            _after_restore()
        finally:
            tmp.unlink(missing_ok=True)
    log.warning("Datenbank aus %s wiederhergestellt (Stand der Sicherung: %s); vorheriger Stand gesichert in %s",
                source.name, revision or "vor 1.9.0", safety.name if safety else "-")
    return {"restored": source.name, "safety_backup": safety.name if safety else None,
            "migrated_from": revision, "at": datetime.now().isoformat(timespec="seconds")}


def upload_target() -> Path:
    """Ziel für eine hochgeladene Datei; sie bleibt als Sicherung „hochgeladen“ in der Liste."""
    folder().mkdir(parents=True, exist_ok=True)
    src = db_path()
    return folder() / f"{src.stem}-hochgeladen-{datetime.now():%Y%m%d-%H%M%S}{src.suffix}"


def prune_uploads() -> None:
    src = db_path()
    old = sorted(folder().glob(f"{src.stem}-hochgeladen-*{src.suffix}"), key=lambda p: (p.stat().st_mtime, p.name))
    for p in old[:-KEEP_RESTORE]:
        p.unlink(missing_ok=True)
