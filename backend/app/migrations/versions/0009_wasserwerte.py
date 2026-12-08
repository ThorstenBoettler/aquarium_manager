"""Wasserwerte in der App-Datenbank (2.17.0): bisher nur in der InfluxDB, jetzt hier (und dort weiter mitgeschrieben)

Die vorhandenen Werte übernimmt die App nach dem Start einmalig aus der InfluxDB (water.import_loop), weil dafür die
InfluxDB erreichbar sein muss; bis dahin liest sie weiter dort.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-08
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "water_values",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("parameter", sa.String(length=60), nullable=False),
        sa.Column("t", sa.BigInteger(), nullable=False),
        sa.Column("value", sa.Double(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("parameter", "t", name="uq_water_values_parameter_t"),
    )
    op.create_index("ix_water_values_t", "water_values", ["t"])


def downgrade() -> None:
    op.drop_index("ix_water_values_t", table_name="water_values")
    op.drop_table("water_values")
