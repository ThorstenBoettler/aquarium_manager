"""Vorrat beim Wasserwechsel (2.6.0): Salz/Aufbereiter je Liter oder aus dem Salzrechner ausbuchen

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-06
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("supply_items") as batch_op:
        batch_op.add_column(sa.Column("salt_link", sa.String(length=10), nullable=True))
    with op.batch_alter_table("supply_log") as batch_op:
        batch_op.add_column(sa.Column("water_change_id", sa.Integer(), nullable=True))
        batch_op.create_index("ix_supply_log_water_change_id", ["water_change_id"], unique=False)
        batch_op.create_foreign_key("fk_supply_log_water_change_id", "water_changes", ["water_change_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    with op.batch_alter_table("supply_log") as batch_op:
        batch_op.drop_constraint("fk_supply_log_water_change_id", type_="foreignkey")
        batch_op.drop_index("ix_supply_log_water_change_id")
        batch_op.drop_column("water_change_id")
    with op.batch_alter_table("supply_items") as batch_op:
        batch_op.drop_column("salt_link")
