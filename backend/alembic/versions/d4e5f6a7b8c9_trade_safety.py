"""Trade safety: confirmed batches, audit chain, per-copy positions, revocation

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
"""
from alembic import op
import sqlalchemy as sa

revision = "d4e5f6a7b8c9"
down_revision = "c3d4e5f6a7b8"
branch_labels = None
depends_on = None

OLD_TRADE_STATUS = sa.Enum("pending", "filled", "cancelled", "failed", name="tradestatus")
NEW_TRADE_STATUS = sa.Enum("pending", "submitting", "submitted", "filled", "cancelled", "failed", name="tradestatus")


def upgrade() -> None:
    conn = op.get_bind()

    # Check first, before changing anything: the new unique index needs one row
    # per (user, brokerage, account). Fail cleanly rather than half-migrate.
    duplicates = conn.execute(sa.text(
        "SELECT user_id, brokerage_slug, account_id, COUNT(*) AS n FROM brokerage_connections "
        "WHERE account_id IS NOT NULL GROUP BY user_id, brokerage_slug, account_id HAVING COUNT(*) > 1"
    )).fetchall()
    if duplicates:
        raise RuntimeError(
            f"{len(duplicates)} brokerage accounts have duplicate connection rows; merge them before "
            "running this migration (SELECT user_id, brokerage_slug, account_id FROM brokerage_connections "
            "GROUP BY 1,2,3 HAVING COUNT(*) > 1)."
        )

    # users: trading switches
    op.add_column("users", sa.Column("live_trading_enabled", sa.Boolean(), nullable=False, server_default="0"))
    op.add_column("users", sa.Column("per_order_limit", sa.Numeric(18, 2), nullable=False, server_default="5000.00"))
    op.add_column("users", sa.Column("daily_limit", sa.Numeric(18, 2), nullable=False, server_default="25000.00"))

    # brokerage_connections: revocation + SnapTrade authorization id
    op.add_column("brokerage_connections", sa.Column("brokerage_authorization_id", sa.String(255), nullable=True))
    op.add_column("brokerage_connections", sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True))
    # Rows already switched off were disconnected by their users: keep them off.
    conn.execute(sa.text("UPDATE brokerage_connections SET revoked_at = updated_at WHERE is_active = 0"))
    op.create_unique_constraint("uq_brokerage_account", "brokerage_connections", ["user_id", "brokerage_slug", "account_id"])

    op.create_table(
        "trade_batches",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("kind", sa.Enum("initial_buy", "rebalance", "full_sell", name="tradebatchkind"), nullable=False),
        sa.Column("status", sa.Enum("previewed", "confirmed", "executing", "completed", "partial", "failed",
                                    "expired", "cancelled", name="tradebatchstatus"), nullable=False),
        sa.Column("portfolio_id", sa.Integer(), sa.ForeignKey("portfolios.id", ondelete="SET NULL"), nullable=True),
        sa.Column("rebalance_event_id", sa.Integer(), sa.ForeignKey("rebalance_events.id", ondelete="SET NULL"), nullable=True),
        sa.Column("brokerage_connection_id", sa.Integer(), sa.ForeignKey("brokerage_connections.id", ondelete="SET NULL"), nullable=True),
        sa.Column("amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("execute_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_trade_batches_status_expires", "trade_batches", ["status", "expires_at"])

    # trades: ordering safety columns (trade_batch_orders refers to trades, so first)
    op.alter_column("trades", "ticker", existing_type=sa.String(10), type_=sa.String(15), existing_nullable=False)
    op.alter_column("trades", "status", existing_type=OLD_TRADE_STATUS, type_=NEW_TRADE_STATUS, existing_nullable=False)
    op.add_column("trades", sa.Column("client_order_id", sa.String(36), nullable=True))
    op.create_unique_constraint("uq_trades_client_order_id", "trades", ["client_order_id"])
    op.add_column("trades", sa.Column("batch_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_trades_batch", "trades", "trade_batches", ["batch_id"], ["id"], ondelete="SET NULL")
    op.add_column("trades", sa.Column("filled_units", sa.Numeric(18, 6), nullable=True))

    op.create_table(
        "trade_batch_orders",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("batch_id", sa.Integer(), sa.ForeignKey("trade_batches.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("membership_id", sa.Integer(), sa.ForeignKey("user_portfolios.id", ondelete="SET NULL"), nullable=True),
        sa.Column("brokerage_connection_id", sa.Integer(), sa.ForeignKey("brokerage_connections.id", ondelete="SET NULL"), nullable=True),
        sa.Column("ticker", sa.String(15), nullable=False),
        sa.Column("action", sa.String(4), nullable=False),
        sa.Column("units", sa.Numeric(18, 6), nullable=True),
        sa.Column("notional", sa.Numeric(18, 2), nullable=True),
        sa.Column("est_price", sa.Numeric(18, 4), nullable=True),
        sa.Column("est_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("status", sa.Enum("planned", "submitting", "submitted", "filled", "deferred", "blocked",
                                    "failed", "cancelled", name="batchorderstatus"), nullable=False),
        sa.Column("client_order_id", sa.String(36), nullable=False, unique=True),
        sa.Column("trade_id", sa.Integer(), sa.ForeignKey("trades.id", ondelete="SET NULL"), nullable=True),
        sa.Column("block_reason", sa.String(255), nullable=True),
    )

    op.create_table(
        "user_confirmations",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("batch_id", sa.Integer(), sa.ForeignKey("trade_batches.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("step_up_jti", sa.String(64), nullable=False),
        sa.Column("session_id", sa.String(64), nullable=False),
        sa.Column("disclaimer_version", sa.String(32), nullable=False),
        sa.Column("ip_address", sa.String(45), nullable=True),
        sa.Column("user_agent", sa.String(500), nullable=True),
    )

    op.create_table(
        "brokerage_audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("batch_id", sa.Integer(), sa.ForeignKey("trade_batches.id", ondelete="SET NULL"), nullable=True),
        sa.Column("batch_order_id", sa.Integer(), sa.ForeignKey("trade_batch_orders.id", ondelete="SET NULL"), nullable=True),
        sa.Column("brokerage_connection_id", sa.Integer(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("event", sa.String(32), nullable=False),
        sa.Column("ticker", sa.String(15), nullable=True),
        sa.Column("action", sa.String(4), nullable=True),
        sa.Column("amount", sa.String(32), nullable=True),
        sa.Column("broker_order_id", sa.String(255), nullable=True),
        sa.Column("detail", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("entry_hash", sa.String(64), nullable=False, unique=True),
    )

    op.create_table(
        "membership_positions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("membership_id", sa.Integer(), sa.ForeignKey("user_portfolios.id", ondelete="CASCADE"), nullable=False),
        sa.Column("ticker", sa.String(15), nullable=False),
        sa.Column("units", sa.Numeric(18, 6), nullable=False),
        sa.Column("cost_basis", sa.Numeric(18, 2), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("membership_id", "ticker", name="uq_membership_position"),
    )


def downgrade() -> None:
    # Written to be re-runnable: MySQL DDL isn't transactional, so a downgrade
    # that stopped halfway must be able to pick up where it left off.
    conn = op.get_bind()
    insp = sa.inspect(conn)
    tables = set(insp.get_table_names())

    def columns(table: str) -> set[str]:
        return {c["name"] for c in insp.get_columns(table)}

    def constraint_names(table: str) -> set[str]:
        names = {i["name"] for i in insp.get_indexes(table)}
        names |= {u["name"] for u in insp.get_unique_constraints(table)}
        names |= {f["name"] for f in insp.get_foreign_keys(table)}
        return names

    for table in ("membership_positions", "brokerage_audit_logs", "user_confirmations", "trade_batch_orders"):
        if table in tables:
            op.drop_table(table)

    trade_cols = columns("trades")
    trade_cons = constraint_names("trades")
    if "filled_units" in trade_cols:
        op.drop_column("trades", "filled_units")
    if "fk_trades_batch" in trade_cons:
        op.drop_constraint("fk_trades_batch", "trades", type_="foreignkey")
    if "batch_id" in trade_cols:
        op.drop_column("trades", "batch_id")
    if "uq_trades_client_order_id" in trade_cons:
        op.drop_constraint("uq_trades_client_order_id", "trades", type_="unique")
    if "client_order_id" in trade_cols:
        op.drop_column("trades", "client_order_id")
    op.execute("UPDATE trades SET status = 'pending' WHERE status IN ('submitting', 'submitted')")
    op.alter_column("trades", "status", existing_type=NEW_TRADE_STATUS, type_=OLD_TRADE_STATUS, existing_nullable=False)
    op.alter_column("trades", "ticker", existing_type=sa.String(15), type_=sa.String(10), existing_nullable=False)

    if "trade_batches" in tables:
        op.drop_table("trade_batches")  # takes ix_trade_batches_status_expires with it

    broker_cons = constraint_names("brokerage_connections")
    if "uq_brokerage_account" in broker_cons:
        # MySQL lets the user_id foreign key borrow the unique index (it leads
        # with user_id), so give the key its own index before dropping it.
        if "ix_brokerage_connections_user_id" not in broker_cons:
            op.create_index("ix_brokerage_connections_user_id", "brokerage_connections", ["user_id"])
        op.drop_constraint("uq_brokerage_account", "brokerage_connections", type_="unique")
    broker_cols = columns("brokerage_connections")
    for col in ("revoked_at", "brokerage_authorization_id"):
        if col in broker_cols:
            op.drop_column("brokerage_connections", col)

    user_cols = columns("users")
    for col in ("daily_limit", "per_order_limit", "live_trading_enabled"):
        if col in user_cols:
            op.drop_column("users", col)
