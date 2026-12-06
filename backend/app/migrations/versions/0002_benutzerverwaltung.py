"""Benutzerverwaltung (2.0.0): Tabelle users, Sitzungen und Push-Abos gehören einem Benutzer, Protokoll mit Benutzer

Alle Sitzungen aus der PIN-Zeit werden gelöscht: Nach dem Update meldet sich jedes Gerät neu an. Das
Standard-Admin-Konto legt die App beim Start an (db._ensure_admin), nicht diese Migration.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-06
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("username", sa.String(length=40), nullable=False),
        sa.Column("password_hash", sa.String(length=200), nullable=False),
        sa.Column("role", sa.String(length=10), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("must_change_password", sa.Boolean(), nullable=False),
        sa.Column("created", sa.DateTime(), nullable=False),
        sa.Column("last_login", sa.DateTime(), nullable=True),
        sa.Column("deleted", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("username"),
    )
    op.execute("DELETE FROM auth_sessions")  # PIN-Sitzungen haben keinen Benutzer: neu anmelden
    with op.batch_alter_table("auth_sessions") as batch_op:
        batch_op.add_column(sa.Column("user_id", sa.Integer(), nullable=False))
        batch_op.create_index("ix_auth_sessions_user_id", ["user_id"], unique=False)
        batch_op.create_foreign_key("fk_auth_sessions_user_id", "users", ["user_id"], ["id"], ondelete="CASCADE")

    # Vorhandene Push-Abos bleiben (ohne Benutzer) und werden beim nächsten Aktivieren dem Benutzer zugeordnet
    with op.batch_alter_table("push_subscriptions") as batch_op:
        batch_op.add_column(sa.Column("user_id", sa.Integer(), nullable=True))
        batch_op.create_index("ix_push_subscriptions_user_id", ["user_id"], unique=False)
        batch_op.create_foreign_key("fk_push_subscriptions_user_id", "users", ["user_id"], ["id"], ondelete="CASCADE")

    with op.batch_alter_table("maintenance_log") as batch_op:
        batch_op.add_column(sa.Column("user", sa.String(length=40), server_default="", nullable=False))
    with op.batch_alter_table("water_changes") as batch_op:
        batch_op.add_column(sa.Column("user", sa.String(length=40), server_default="", nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("water_changes") as batch_op:
        batch_op.drop_column("user")
    with op.batch_alter_table("maintenance_log") as batch_op:
        batch_op.drop_column("user")
    with op.batch_alter_table("push_subscriptions") as batch_op:
        batch_op.drop_constraint("fk_push_subscriptions_user_id", type_="foreignkey")
        batch_op.drop_index("ix_push_subscriptions_user_id")
        batch_op.drop_column("user_id")
    op.execute("DELETE FROM auth_sessions")
    with op.batch_alter_table("auth_sessions") as batch_op:
        batch_op.drop_constraint("fk_auth_sessions_user_id", type_="foreignkey")
        batch_op.drop_index("ix_auth_sessions_user_id")
        batch_op.drop_column("user_id")
    op.drop_table("users")
