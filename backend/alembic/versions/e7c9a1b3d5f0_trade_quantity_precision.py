"""trades.quantity keeps six decimals

Fractional sells are sent in units with six decimals (e.g. 0.004 shares); the column kept
two, so MySQL silently rounded them in the trade history.

Revision ID: e7c9a1b3d5f0
Revises: d4b6e8f0a2c1
Create Date: 2026-12-08 18:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "e7c9a1b3d5f0"
down_revision = "d4b6e8f0a2c1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("trades", "quantity", existing_type=sa.Numeric(18, 2), type_=sa.Numeric(18, 6),
                    existing_nullable=False)


def downgrade() -> None:
    op.alter_column("trades", "quantity", existing_type=sa.Numeric(18, 6), type_=sa.Numeric(18, 2),
                    existing_nullable=False)
