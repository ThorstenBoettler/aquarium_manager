"""Bestandsbuch (2.12.0): Gruppen, Einzeltiere, Veränderungen und Fotos

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-07
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "stock_photos",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("created", sa.DateTime(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("thumb", sa.LargeBinary(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "stock_groups",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("scientific", sa.String(length=120), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("introduced", sa.DateTime(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("tag", sa.String(length=30), nullable=False),
        sa.Column("photo_id", sa.Integer(), nullable=True),
        sa.Column("archived", sa.DateTime(), nullable=True),
        sa.Column("user", sa.String(length=40), nullable=False),
        sa.Column("created", sa.DateTime(), nullable=False),
        sa.Column("updated", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["photo_id"], ["stock_photos.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_stock_groups_archived"), "stock_groups", ["archived"], unique=False)
    op.create_table(
        "stock_animals",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("introduced", sa.DateTime(), nullable=True),
        sa.Column("sex", sa.String(length=10), nullable=False),
        sa.Column("origin", sa.String(length=20), nullable=False),
        sa.Column("price", sa.Double(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("photo_id", sa.Integer(), nullable=True),
        sa.Column("gone", sa.DateTime(), nullable=True),
        sa.Column("gone_kind", sa.String(length=20), nullable=False),
        sa.Column("created", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["group_id"], ["stock_groups.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["photo_id"], ["stock_photos.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_stock_animals_group_id"), "stock_animals", ["group_id"], unique=False)
    op.create_table(
        "stock_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("time", sa.DateTime(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("count_after", sa.Integer(), nullable=False),
        sa.Column("animal_id", sa.Integer(), nullable=True),
        sa.Column("journal_id", sa.Integer(), nullable=True),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("user", sa.String(length=40), nullable=False),
        sa.Column("created", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["animal_id"], ["stock_animals.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["group_id"], ["stock_groups.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["journal_id"], ["journal_entries.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_stock_events_group_id"), "stock_events", ["group_id"], unique=False)
    op.create_index(op.f("ix_stock_events_time"), "stock_events", ["time"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_stock_events_time"), table_name="stock_events")
    op.drop_index(op.f("ix_stock_events_group_id"), table_name="stock_events")
    op.drop_table("stock_events")
    op.drop_index(op.f("ix_stock_animals_group_id"), table_name="stock_animals")
    op.drop_table("stock_animals")
    op.drop_index(op.f("ix_stock_groups_archived"), table_name="stock_groups")
    op.drop_table("stock_groups")
    op.drop_table("stock_photos")
