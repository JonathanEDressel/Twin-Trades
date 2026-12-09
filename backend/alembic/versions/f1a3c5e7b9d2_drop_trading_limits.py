"""drop per-order and daily trading limits

The per-user limits were removed: approving each batch (swipe, Face ID, password) and the
live-trading switch remain the controls.

Revision ID: f1a3c5e7b9d2
Revises: e7c9a1b3d5f0
Create Date: 2026-12-09 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "f1a3c5e7b9d2"
down_revision = "e7c9a1b3d5f0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("users", "per_order_limit")
    op.drop_column("users", "daily_limit")


def downgrade() -> None:
    op.add_column("users", sa.Column("daily_limit", sa.Numeric(18, 2), nullable=False, server_default="25000.00"))
    op.add_column("users", sa.Column("per_order_limit", sa.Numeric(18, 2), nullable=False, server_default="5000.00"))
