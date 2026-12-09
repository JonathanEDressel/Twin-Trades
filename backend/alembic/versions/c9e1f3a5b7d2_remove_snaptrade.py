"""remove snaptrade

SnapTrade is no longer used: Robinhood and Fidelity go through the direct, user-present
connectors. Any SnapTrade connection is switched off for good (its account has no adapter
left), and the SnapTrade-only columns and the position cache are dropped. The per-user
SnapTrade secret is dropped with its column, so nothing of it is left at rest.

Revision ID: c9e1f3a5b7d2
Revises: f2a3b4c5d6e7
Create Date: 2026-12-08 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "c9e1f3a5b7d2"
down_revision = "f2a3b4c5d6e7"
branch_labels = None
depends_on = None


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text(
        "UPDATE brokerage_connections SET is_active = 0, access_token_enc = NULL, refresh_token_enc = NULL, "
        "revoked_at = COALESCE(revoked_at, CURRENT_TIMESTAMP) WHERE brokerage_slug = 'snaptrade'"
    ))

    if "brokerage_position_cache" in sa.inspect(bind).get_table_names():
        op.drop_table("brokerage_position_cache")
    if "brokerage_authorization_id" in _columns("brokerage_connections"):
        op.drop_column("brokerage_connections", "brokerage_authorization_id")

    user_cols = _columns("users")
    if "snaptrade_user_id" in user_cols:
        indexes = {i["name"] for i in sa.inspect(bind).get_indexes("users")}
        if "ix_users_snaptrade_user_id" in indexes:
            op.drop_index("ix_users_snaptrade_user_id", table_name="users")
        op.drop_column("users", "snaptrade_user_id")
    if "snaptrade_user_secret_enc" in user_cols:
        op.drop_column("users", "snaptrade_user_secret_enc")


def downgrade() -> None:
    op.add_column("users", sa.Column("snaptrade_user_secret_enc", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("snaptrade_user_id", sa.String(length=255), nullable=True))
    op.create_index("ix_users_snaptrade_user_id", "users", ["snaptrade_user_id"], unique=True)
    op.add_column("brokerage_connections", sa.Column("brokerage_authorization_id", sa.String(255), nullable=True))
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
