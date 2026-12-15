"""Sensorausfall (2.27.0): alarm_periods.dir nimmt auch die Ausfallursache auf (z. B. „implausible“)

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-15
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("alarm_periods") as batch:
        batch.alter_column("dir", existing_type=sa.String(length=4), type_=sa.String(length=12), existing_nullable=True)


def downgrade() -> None:
    with op.batch_alter_table("alarm_periods") as batch:
        batch.alter_column("dir", existing_type=sa.String(length=12), type_=sa.String(length=4), existing_nullable=True)
