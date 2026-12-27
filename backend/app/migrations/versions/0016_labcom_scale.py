"""Wasserwerte aus LabCom (2.33.0): Skalierungsfaktor, mit dem der letzte Messwert übernommen wurde

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-27
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("labcom_readings") as b:
        b.add_column(sa.Column("scale", sa.Double(), nullable=False, server_default="1"))


def downgrade() -> None:
    with op.batch_alter_table("labcom_readings") as b:
        b.drop_column("scale")
