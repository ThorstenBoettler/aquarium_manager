"""Alarm-Historie (2.26.0): Start und Ende der Alarme für die Bänder im Temperaturverlauf

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-12
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "alarm_periods",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=40), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("dir", sa.String(length=4), nullable=True),
        sa.Column("start", sa.DateTime(), nullable=False),
        sa.Column("end", sa.DateTime(), nullable=True),
        sa.Column("last_seen", sa.DateTime(), nullable=False),
        sa.Column("peak", sa.Double(), nullable=True),
        sa.Column("ended", sa.String(length=10), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_alarm_periods_start"), "alarm_periods", ["start"], unique=False)
    op.create_index(op.f("ix_alarm_periods_end"), "alarm_periods", ["end"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_alarm_periods_end"), table_name="alarm_periods")
    op.drop_index(op.f("ix_alarm_periods_start"), table_name="alarm_periods")
    op.drop_table("alarm_periods")
