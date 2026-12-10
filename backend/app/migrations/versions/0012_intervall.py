"""Zeitpläne (2.21.0): Intervall-Schaltung je Zeitfenster, z. B. alle 3 Stunden für 15 Minuten an

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-10
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("schedule_slots") as batch:
        batch.add_column(sa.Column("interval_on", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("interval_every", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("schedule_slots") as batch:
        batch.drop_column("interval_every")
        batch.drop_column("interval_on")
