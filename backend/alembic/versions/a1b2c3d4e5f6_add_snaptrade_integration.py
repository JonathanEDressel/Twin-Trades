"""add snaptrade integration

Adds SnapTrade registration columns to users, extends brokerage_connections with
SnapTrade account metadata (and makes access_token_enc nullable since SnapTrade
rows hold no per-connection token), links user_portfolios to a brokerage account
so the same portfolio can be mirrored on multiple brokerages, and creates the
brokerage_position_cache table.

Revision ID: a1b2c3d4e5f6
Revises: f6a7b8c9d0e1
Create Date: 2026-05-31 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "a1b2c3d4e5f6"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # users: SnapTrade registration
    op.add_column("users", sa.Column("snaptrade_user_id", sa.String(length=255), nullable=True))
    op.add_column("users", sa.Column("snaptrade_user_secret_enc", sa.Text(), nullable=True))
    op.create_index("ix_users_snaptrade_user_id", "users", ["snaptrade_user_id"], unique=True)

    # brokerage_connections: SnapTrade rows store no per-connection token
    op.alter_column("brokerage_connections", "access_token_enc", existing_type=sa.Text(), nullable=True)
    op.add_column("brokerage_connections", sa.Column("brokerage_name", sa.String(length=100), nullable=True))
    op.add_column("brokerage_connections", sa.Column("account_name", sa.String(length=255), nullable=True))
    op.add_column("brokerage_connections", sa.Column("account_number_masked", sa.String(length=64), nullable=True))

    # user_portfolios: which brokerage account this membership mirrors on
    op.add_column("user_portfolios", sa.Column("brokerage_connection_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_user_portfolios_brokerage_connection",
        "user_portfolios", "brokerage_connections",
        ["brokerage_connection_id"], ["id"], ondelete="SET NULL",
    )

    # positions cache
    op.create_table(
        "brokerage_position_cache",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("brokerage_connection_id", sa.Integer(), nullable=False),
        sa.Column("snaptrade_account_id", sa.String(length=255), nullable=True),
        sa.Column("ticker", sa.String(length=10), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
        sa.Column("market_value", sa.Numeric(18, 2), nullable=False),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["brokerage_connection_id"], ["brokerage_connections.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("brokerage_position_cache")
    op.drop_constraint("fk_user_portfolios_brokerage_connection", "user_portfolios", type_="foreignkey")
    op.drop_column("user_portfolios", "brokerage_connection_id")
    op.drop_column("brokerage_connections", "account_number_masked")
    op.drop_column("brokerage_connections", "account_name")
    op.drop_column("brokerage_connections", "brokerage_name")
    op.alter_column("brokerage_connections", "access_token_enc", existing_type=sa.Text(), nullable=False)
    op.drop_index("ix_users_snaptrade_user_id", table_name="users")
    op.drop_column("users", "snaptrade_user_secret_enc")
    op.drop_column("users", "snaptrade_user_id")
