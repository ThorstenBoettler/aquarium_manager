"""Baseline: Schema von v1.8.4, auch für Datenbanken von vor Alembic

Bis v1.8.4 legte die App Tabellen mit `create_all` an und ergänzte Spalten per `ALTER TABLE` (`_migrate`).
Diese Migration bringt jede solche Datenbank auf denselben Stand: Fehlende Tabellen, Spalten und Indizes werden
angelegt, Vorhandenes bleibt unangetastet. Auf einer leeren Datenbank legt sie das ganze Schema an.

Revision ID: 0001
Revises:
Create Date: 2026-12-06
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _late(table: str) -> list[sa.Column]:
    """Spalten, die ältere Versionen nachträglich per ALTER TABLE ergänzt haben (früher db._migrate).

    Liefert bei jedem Aufruf neue Column-Objekte, weil eines nur zu einer Tabelle gehören darf."""
    return {
        "water_parameters": [sa.Column("target_value", sa.Double(), nullable=True)],
        "schedule_slots": [
            sa.Column("start_mode", sa.String(10), nullable=False, server_default="fixed"),
            sa.Column("start_offset", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("end_mode", sa.String(10), nullable=False, server_default="fixed"),
            sa.Column("end_offset", sa.Integer(), nullable=False, server_default="0"),
        ],
        "maintenance_tasks": [
            sa.Column("pre_alert_days", sa.Integer(), nullable=True),
            sa.Column("notified_pre", sa.Integer(), nullable=True),
        ],
    }.get(table, [])


def _tables() -> list[tuple[str, list]]:
    """Alle Tabellen im Stand v1.8.4, Eltern vor Kindern."""
    return [
        ("schedules", [
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("device_key", sa.String(50), nullable=False),
            sa.Column("name", sa.String(80), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False),
            sa.Column("days", sa.String(20), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        ]),
        ("schedule_slots", [
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("schedule_id", sa.Integer(), nullable=False),
            sa.Column("start", sa.String(5), nullable=False),
            sa.Column("end", sa.String(5), nullable=False),
            *_late("schedule_slots"),
            sa.ForeignKeyConstraint(["schedule_id"], ["schedules.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        ]),
        ("water_parameters", [
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("key", sa.String(40), nullable=False),
            sa.Column("name", sa.String(60), nullable=False),
            sa.Column("unit", sa.String(20), nullable=False),
            sa.Column("decimals", sa.Integer(), nullable=False),
            *_late("water_parameters"),
            sa.Column("target_min", sa.Double(), nullable=True),
            sa.Column("target_max", sa.Double(), nullable=True),
            sa.Column("interval_days", sa.Integer(), nullable=True),
            sa.Column("enabled", sa.Boolean(), nullable=False),
            sa.Column("sort", sa.Integer(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("key"),
        ]),
        ("water_changes", [
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("time", sa.DateTime(), nullable=False),
            sa.Column("liters", sa.Double(), nullable=True),
            sa.Column("percent", sa.Double(), nullable=True),
            sa.Column("note", sa.String(200), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        ]),
        ("push_subscriptions", [
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("endpoint", sa.String(600), nullable=False),
            sa.Column("p256dh", sa.String(200), nullable=False),
            sa.Column("auth", sa.String(100), nullable=False),
            sa.Column("user_agent", sa.String(200), nullable=False),
            sa.Column("created", sa.DateTime(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("endpoint"),
        ]),
        ("pump_profiles", [
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(80), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False),
            sa.Column("days", sa.String(20), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        ]),
        ("pump_steps", [
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("profile_id", sa.Integer(), nullable=False),
            sa.Column("time", sa.String(5), nullable=False),
            sa.Column("percent", sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(["profile_id"], ["pump_profiles.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        ]),
        ("maintenance_tasks", [
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(80), nullable=False),
            sa.Column("interval_days", sa.Integer(), nullable=False),
            sa.Column("note", sa.String(200), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False),
            sa.Column("notified_due", sa.Integer(), nullable=True),
            *_late("maintenance_tasks"),
            sa.PrimaryKeyConstraint("id"),
        ]),
        ("maintenance_log", [
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("task_id", sa.Integer(), nullable=False),
            sa.Column("time", sa.DateTime(), nullable=False),
            sa.Column("note", sa.String(200), nullable=False),
            sa.ForeignKeyConstraint(["task_id"], ["maintenance_tasks.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        ]),
        ("auth_sessions", [
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("sid", sa.String(64), nullable=False),
            sa.Column("created", sa.DateTime(), nullable=False),
            sa.Column("expires", sa.DateTime(), nullable=False),
            sa.Column("last_seen", sa.DateTime(), nullable=False),
            sa.Column("user_agent", sa.String(200), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("sid"),
        ]),
        ("login_failures", [
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("client", sa.String(64), nullable=False),
            sa.Column("time", sa.DateTime(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        ]),
        ("settings", [
            sa.Column("key", sa.String(50), nullable=False),
            sa.Column("value", sa.String(200), nullable=False),
            sa.PrimaryKeyConstraint("key"),
        ]),
        # Läuft an SQLAlchemy vorbei (config.py liest sie per sqlite3, bevor die Datenbank initialisiert ist)
        ("config_overrides", [
            sa.Column("section", sa.Text(), nullable=False),
            sa.Column("value", sa.Text(), nullable=False),
            sa.PrimaryKeyConstraint("section"),
        ]),
    ]


INDEXES = [("ix_login_failures_client", "login_failures", ["client"]),
           ("ix_login_failures_time", "login_failures", ["time"])]


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    existing = set(insp.get_table_names())
    for name, items in _tables():
        if name not in existing:
            op.create_table(name, *items)
            continue
        # Datenbank von vor Alembic: nachträglich ergänzte Spalten nachholen
        have = {c["name"] for c in insp.get_columns(name)}
        for col in _late(name):
            if col.name not in have:
                op.add_column(name, col)
    for ix, table, cols in INDEXES:
        if ix not in {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}:
            op.create_index(ix, table, cols)


def downgrade() -> None:
    raise NotImplementedError("Die Baseline lässt sich nicht zurückrollen. Zum Zurückgehen die Sicherung einspielen.")
