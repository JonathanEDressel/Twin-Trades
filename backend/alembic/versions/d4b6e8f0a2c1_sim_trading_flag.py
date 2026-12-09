"""per-user simulated trading flag

The simulated (test) brokerage used to be offered to every admin. It is now off for
everyone until an admin turns it on for a specific user (users.sim_trading_enabled).

Revision ID: d4b6e8f0a2c1
Revises: c9e1f3a5b7d2
Create Date: 2026-12-08 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "d4b6e8f0a2c1"
down_revision = "c9e1f3a5b7d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("sim_trading_enabled", sa.Boolean(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("users", "sim_trading_enabled")
