"""Alembic-Umgebung der Aquarium-App.

Im Betrieb ruft `db.py` die Migrationen beim Start selbst auf und reicht die offene Verbindung über
`config.attributes["connection"]` herein. Für die Entwicklung (`cd backend && alembic revision --autogenerate -m ...`)
baut env.py selbst eine Verbindung aus `sqlalchemy.url` in alembic.ini bzw. `app.db_path` der Konfiguration.
"""
from __future__ import annotations

from alembic import context
from sqlalchemy import create_engine, pool

from app.db import Base

# Tabellen, die nicht über SQLAlchemy-Modelle laufen und die Autogenerate deshalb nicht anfassen darf
UNMANAGED_TABLES = {"config_overrides"}

target_metadata = Base.metadata


def include_object(obj, name, type_, reflected, compare_to):  # noqa: ANN001
    return not (type_ == "table" and name in UNMANAGED_TABLES)


def _configure(connection) -> None:  # noqa: ANN001
    context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True,
                      include_object=include_object)
    with context.begin_transaction():
        context.run_migrations()


def run() -> None:
    cfg = context.config
    connection = cfg.attributes.get("connection")
    if connection is not None:
        _configure(connection)
        return
    url = cfg.get_main_option("sqlalchemy.url")
    if not url:
        from app.config import get_config

        url = f"sqlite:///{get_config().app.db_path}"
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as conn:
        _configure(conn)


if context.is_offline_mode():
    raise SystemExit("Offline-Modus (--sql) wird nicht unterstützt.")
run()
