"""Live trading on for everyone; only a site admin turns it off.

Revision ID: e9b1d3f5a7c9
Revises: d7f9b1c3e5a7
"""
from alembic import op
import sqlalchemy as sa

revision = "e9b1d3f5a7c9"
down_revision = "d7f9b1c3e5a7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("users", "live_trading_enabled", existing_type=sa.Boolean(),
                    existing_nullable=False, server_default=sa.text("1"))
    op.execute("UPDATE users SET live_trading_enabled = 1")


def downgrade() -> None:
    # Only the default goes back; who has it on stays as it is (the old values aren't kept).
    op.alter_column("users", "live_trading_enabled", existing_type=sa.Boolean(),
                    existing_nullable=False, server_default=sa.text("0"))
