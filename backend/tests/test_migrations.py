"""Alembic-Migrationen: neue Datenbank, Datenbanken von vor Alembic (v1.7.2, v1.8.4, frühe Version), Sicherung."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import text

from app import db, migrate

SCHEMAS = Path(__file__).with_name("legacy_schemas")
# Schema-Abzüge, erzeugt mit create_all der Modelle des jeweiligen Stands
LEGACY = ["early_9b0d1b4", "v1.7.2", "v1.8.4"]


@pytest.fixture
def file_db(make_config, tmp_path: Path):
    """Konfiguration mit Datenbank-Datei; liefert eine Funktion, die die App-Datenbank öffnet (wie beim Start)."""
    path = tmp_path / "data" / "aquarium.db"
    make_config({"app": {"db_path": str(path)}})

    def _open():
        db.init_db()
        return db._factory().kw["bind"]

    return path, _open


def _legacy(path: Path, schema: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript((SCHEMAS / f"{schema}.sql").read_text(encoding="utf-8"))
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.execute("INSERT INTO schedules (id, device_key, name, enabled, days) VALUES (1, 'light', 'Alt', 1, '0,1,2')")
    con.execute("INSERT INTO schedule_slots (schedule_id, start, \"end\") VALUES (1, '08:00', '12:00')")
    con.execute("INSERT INTO water_changes (time, liters, percent, note) VALUES ('2026-11-01 10:00:00', 100, 20, 'alt')")
    con.execute("INSERT INTO settings (key, value) VALUES ('language', 'en')")
    if "maintenance_tasks" in tables:
        con.execute("INSERT INTO maintenance_tasks (id, name, interval_days, note, enabled) VALUES (1, 'UV', 180, '', 1)")
        con.execute("INSERT INTO maintenance_log (task_id, time, note) VALUES (1, '2026-10-01 10:00:00', '')")
    if "auth_sessions" in tables:
        con.execute("INSERT INTO auth_sessions (sid, created, expires, last_seen, user_agent) VALUES "
                    "('abc', '2026-12-01 10:00:00', '2027-01-01 10:00:00', '2026-12-01 10:00:00', 'Test')")
    con.execute("CREATE TABLE config_overrides (section TEXT PRIMARY KEY, value TEXT NOT NULL)")
    con.execute("INSERT INTO config_overrides VALUES ('electricity', '{\"price_eur_kwh\": 0.3}')")
    con.commit()
    con.close()


def _assert_matches_models(engine) -> None:
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"include_object": _skip_unmanaged})
        assert ctx.get_current_revision() == migrate.head_revision()
        assert compare_metadata(ctx, db.Base.metadata) == []


def _skip_unmanaged(obj, name, type_, reflected, compare_to):  # noqa: ANN001
    return not (type_ == "table" and name in {"config_overrides", "alembic_version"})


def test_fresh_database_created_by_migrations(file_db):
    path, open_db = file_db
    engine = open_db()
    _assert_matches_models(engine)
    assert not (path.parent / "backups").exists()  # nichts zu sichern
    with db.session() as s:
        assert s.scalar(text("PRAGMA foreign_keys")) == 1
        assert s.scalar(text("SELECT count(*) FROM water_parameters")) == len(db.DEFAULT_PARAMS)
        assert s.scalar(text("SELECT count(*) FROM config_overrides")) == 0


@pytest.mark.parametrize("schema", LEGACY)
def test_legacy_database_is_upgraded_and_keeps_data(file_db, schema):
    path, open_db = file_db
    _legacy(path, schema)
    engine = open_db()
    _assert_matches_models(engine)
    with db.session() as s:
        q = lambda sql: s.scalar(text(sql))  # noqa: E731
        assert q("SELECT count(*) FROM schedule_slots") == 1  # kein Datenverlust durch ON DELETE CASCADE
        assert q("SELECT start_mode || start_offset FROM schedule_slots") == "fixed0"
        assert q("SELECT note FROM water_changes") == "alt"
        assert q("SELECT value FROM settings WHERE key = 'language'") == "en"
        assert q("SELECT value FROM config_overrides") == '{"price_eur_kwh": 0.3}'
        assert q("SELECT count(*) FROM water_parameters") == len(db.DEFAULT_PARAMS)
        if schema != "early_9b0d1b4":
            assert q("SELECT count(*) FROM maintenance_log") == 1
            assert q("SELECT user FROM maintenance_log") == ""
        assert q("SELECT user FROM water_changes") == ""
        assert q("SELECT count(*) FROM auth_sessions") == 0  # 2.0.0: PIN-Sitzungen weg, alle melden sich neu an
        assert q("SELECT username || role || must_change_password FROM users") == "adminadmin1"  # Standard-Admin
        assert q("PRAGMA foreign_keys") == 1
    backups = list((path.parent / "backups").glob("aquarium-vor-migration-*.db"))
    assert len(backups) == 1
    con = sqlite3.connect(backups[0])
    assert con.execute("SELECT count(*) FROM schedule_slots").fetchone()[0] == 1
    assert "alembic_version" not in {r[0] for r in con.execute("SELECT name FROM sqlite_master")}
    con.close()


def test_second_start_changes_nothing(file_db):
    path, open_db = file_db
    _legacy(path, "v1.7.2")
    open_db()
    db._factory.cache_clear()
    engine = open_db()
    _assert_matches_models(engine)
    assert len(list((path.parent / "backups").iterdir())) == 1


def test_backup_rotation(tmp_path: Path, monkeypatch):
    path = tmp_path / "aquarium.db"
    sqlite3.connect(path).close()
    names = iter(f"2026120{i}-120000" for i in range(1, 9))

    class FakeNow:
        def __format__(self, spec):  # noqa: ANN001
            return next(names)

    monkeypatch.setattr(migrate, "datetime", type("D", (), {"now": staticmethod(lambda: FakeNow())}))
    for _ in range(8):
        migrate.backup(path)
    kept = sorted(p.name for p in (tmp_path / "backups").iterdir())
    assert len(kept) == migrate.KEEP_BACKUPS
    assert kept[-1] == "aquarium-vor-migration-20261208-120000.db"


def test_demo_in_memory_database(demo_config):
    db.init_db()
    with db.session() as s:
        assert s.scalar(text("SELECT version_num FROM alembic_version")) == migrate.head_revision()
        assert s.scalar(text("SELECT count(*) FROM schedules")) == 1


def test_status_command(file_db, capsys):
    path, _ = file_db
    assert migrate.main(["status"]) == 0
    assert "existiert noch nicht" in capsys.readouterr().out
    assert migrate.main(["upgrade"]) == 0
    assert f"Stand {migrate.head_revision()}" in capsys.readouterr().out
