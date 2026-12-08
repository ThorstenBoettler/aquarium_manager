"""Datenbank-Migrationen mit Alembic (Skripte in app/migrations/versions).

Die App ruft `upgrade()` beim Start auf. Datenbanken von vor v1.9.0 (ohne Tabelle `alembic_version`) bringt die
Baseline-Migration 0001 auf den Stand von v1.8.4 und markiert sie damit als migriert; neue Datenbanken entstehen
komplett aus den Migrationen. Bevor an einer vorhandenen Datenbank etwas geändert wird, legt die App eine Sicherung
in `backups/` neben der Datenbank an.

Von Hand (im Projektordner backend/ bzw. /opt/aquarium/backend, mit AQUARIUM_CONFIG wie der Dienst):
    python -m app.migrate status    # aktuelle und neueste Revision anzeigen
    python -m app.migrate upgrade   # ausstehende Migrationen anwenden
"""
from __future__ import annotations

import logging
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, inspect

log = logging.getLogger("aquarium.db")
logging.getLogger("alembic.runtime.plugins").setLevel(logging.WARNING)  # sonst je Start sieben Zeilen im Journal

MIGRATIONS_DIR = Path(__file__).with_name("migrations")
BACKUP_DIR = "backups"
KEEP_BACKUPS = 5


def alembic_config() -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    return cfg


def head_revision() -> str | None:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def standalone(con: sqlite3.Connection) -> None:
    """Kopie einer Datenbank im WAL-Modus auf das klassische Journal umstellen: Die Sicherung ist dann eine einzelne,
    in sich vollständige Datei (ohne -wal/-shm daneben), die sich überall öffnen und herunterladen lässt."""
    con.execute("PRAGMA journal_mode=DELETE")


def backup(path: str | Path, reason: str = "vor-migration", keep: int = KEEP_BACKUPS) -> Path:
    """Konsistente Kopie per SQLite-Backup-API (auch bei laufender App sicher). Ältere Sicherungen derselben Art
    werden auf `keep` begrenzt."""
    src = Path(path)
    folder = src.parent / BACKUP_DIR
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now()
    target = folder / f"{src.stem}-{reason}-{stamp:%Y%m%d-%H%M%S}{src.suffix}"
    n = 1
    while target.exists():  # zwei Sicherungen in derselben Sekunde
        n += 1
        target = folder / f"{src.stem}-{reason}-{stamp:%Y%m%d-%H%M%S}-{n}{src.suffix}"
    s, t = sqlite3.connect(src, timeout=30), sqlite3.connect(target)
    try:
        s.backup(t)
        standalone(t)
    finally:
        t.close()
        s.close()
    old = sorted(folder.glob(f"{src.stem}-{reason}-*{src.suffix}"), key=lambda p: (p.stat().st_mtime, p.name))
    for p in old[:-keep]:
        p.unlink(missing_ok=True)
    return target


def upgrade(engine: Engine, path: str) -> None:
    """Wendet ausstehende Migrationen an. `path` ist der Datenbankpfad aus der Konfiguration (":memory:" im Demo-Modus)."""
    head, current = head_revision(), current_revision(engine)
    if current == head:
        return
    has_tables = bool(set(inspect(engine).get_table_names()) - {"alembic_version"})
    if path != ":memory:" and has_tables:
        log.info("Datenbank-Sicherung vor der Migration: %s", backup(path))
    if current is None and has_tables:
        log.info("Datenbank von vor Alembic erkannt, wird auf die Baseline gebracht")
    log.info("Datenbank-Migration %s → %s", current or "leer", head)
    apply(engine)


def apply(engine: Engine) -> None:
    """Alle ausstehenden Migrationen auf `engine` anwenden (ohne Sicherung)."""
    with engine.connect() as conn:
        # Fremdschlüssel aus: SQLite-Batch-Migrationen bauen Tabellen neu (DROP TABLE), und mit aktiven
        # Fremdschlüsseln würde das ON DELETE CASCADE die abhängigen Zeilen löschen.
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.commit()
        try:
            cfg = alembic_config()
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")
            conn.commit()
            broken = conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
            if broken:
                log.warning("Fremdschlüssel nach der Migration verletzt: %s", broken[:10])
        finally:
            conn.rollback()
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
            conn.commit()


def main(argv: list[str]) -> int:
    from sqlalchemy import create_engine

    from .config import get_config
    from .db import _factory

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    cmd = argv[0] if argv else "status"
    if cmd not in ("status", "upgrade"):
        print(__doc__)
        return 2
    path = get_config().app.db_path
    if path == ":memory:":
        print("Demo-Modus ohne db_path: Datenbank liegt nur im Speicher.")
        return 0
    if cmd == "upgrade":
        _factory()  # öffnet die Datenbank und migriert dabei
    if not Path(path).exists():
        print(f"{path} existiert noch nicht (wird beim ersten Start angelegt). Neueste Migration: {head_revision()}")
        return 0
    engine = create_engine(f"sqlite:///{path}")
    print(f"{path}: Stand {current_revision(engine) or 'ohne Alembic'}, neueste Migration {head_revision()}")
    engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
