"""Wasserwerte aus LabCom (2.32.0): zuletzt übernommener Messwert und Grenzwerte je Parameter

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-22
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "labcom_readings",
        sa.Column("parameter", sa.String(length=60), nullable=False),
        sa.Column("account_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("measurement_id", sa.String(length=40), nullable=True),
        sa.Column("t", sa.BigInteger(), nullable=True),
        sa.Column("raw", sa.String(length=40), nullable=True),
        sa.Column("unit", sa.String(length=40), nullable=False),
        sa.Column("value", sa.Double(), nullable=True),
        sa.Column("ideal_low", sa.Double(), nullable=True),
        sa.Column("ideal_high", sa.Double(), nullable=True),
        sa.Column("issue", sa.String(length=12), nullable=True),
        sa.Column("issue_t", sa.BigInteger(), nullable=True),
        sa.PrimaryKeyConstraint("parameter"),
    )


def downgrade() -> None:
    op.drop_table("labcom_readings")
