"""Brokerage connections: can_trade (read-only vs trading logins)

Revision ID: e1f2a3b4c5d6
Revises: d0e1f2a3b4c5
"""
from alembic import op
import sqlalchemy as sa

revision = "e1f2a3b4c5d6"
down_revision = "d0e1f2a3b4c5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Null for existing rows: unknown until the next account sync reads SnapTrade's
    # authorization type.
    op.add_column("brokerage_connections", sa.Column("can_trade", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("brokerage_connections", "can_trade")
