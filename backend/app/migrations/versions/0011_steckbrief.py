"""Bestand (2.20.0): Steckbrief je Art, eigene Felder und Preis pro Stück für den Wert des Besatzes

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-09
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TEXTS = (("habitat", sa.String(length=200)), ("breeding", sa.Text()), ("water", sa.String(length=200)), ("behavior", sa.Text()),
         ("keeping", sa.Text()), ("size", sa.String(length=200)), ("tank", sa.String(length=200)), ("diet", sa.Text()))
NUMBERS = ("price", "temp_min", "temp_max", "ph_min", "ph_max")


def upgrade() -> None:
    with op.batch_alter_table("stock_groups") as batch:
        for name in NUMBERS:
            batch.add_column(sa.Column(name, sa.Double(), nullable=True))
        for name, type_ in TEXTS:
            batch.add_column(sa.Column(name, type_, nullable=False, server_default=""))
        batch.add_column(sa.Column("extra", sa.Text(), nullable=False, server_default="[]"))


def downgrade() -> None:
    with op.batch_alter_table("stock_groups") as batch:
        batch.drop_column("extra")
        for name, _type in reversed(TEXTS):
            batch.drop_column(name)
        for name in reversed(NUMBERS):
            batch.drop_column(name)
