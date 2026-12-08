"""Per-portfolio dollar amounts: allocated amount, contributions, add/withdraw batches

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
"""
from alembic import op
import sqlalchemy as sa

revision = "b8c9d0e1f2a3"
down_revision = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None

OLD_KINDS = ("initial_buy", "rebalance", "full_sell")
NEW_KINDS = OLD_KINDS + ("add_funds", "withdraw")


def upgrade() -> None:
    op.add_column("user_portfolios", sa.Column("allocated_amount", sa.Numeric(18, 2), nullable=True))
    op.add_column("trade_batches", sa.Column("membership_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_trade_batches_membership", "trade_batches", "user_portfolios",
                          ["membership_id"], ["id"], ondelete="SET NULL")
    op.alter_column("trade_batches", "kind", existing_type=sa.Enum(*OLD_KINDS, name="tradebatchkind"),
                    type_=sa.Enum(*NEW_KINDS, name="tradebatchkind"), existing_nullable=False)
    op.create_table(
        "portfolio_contributions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("membership_id", sa.Integer(), sa.ForeignKey("user_portfolios.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("kind", sa.Enum("start", "add", "withdraw", name="contributionkind"), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("batch_id", sa.Integer(), sa.ForeignKey("trade_batches.id", ondelete="SET NULL"),
                  nullable=True, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    # Copies joined with money before this: their start amount is the confirmed initial buy.
    op.execute(
        "UPDATE user_portfolios SET allocated_amount = ("
        " SELECT MAX(tb.amount) FROM trade_batches tb"
        " JOIN trade_batch_orders tbo ON tbo.batch_id = tb.id"
        " WHERE tbo.membership_id = user_portfolios.id AND tb.kind = 'initial_buy'"
        " AND tb.confirmed_at IS NOT NULL)"
    )


def downgrade() -> None:
    # Re-runnable: MySQL DDL isn't transactional, so a stopped downgrade can resume.
    insp = sa.inspect(op.get_bind())
    if "portfolio_contributions" in insp.get_table_names():
        op.drop_table("portfolio_contributions")
    op.execute("DELETE FROM trade_batches WHERE kind IN ('add_funds', 'withdraw')")
    op.alter_column("trade_batches", "kind", existing_type=sa.Enum(*NEW_KINDS, name="tradebatchkind"),
                    type_=sa.Enum(*OLD_KINDS, name="tradebatchkind"), existing_nullable=False)
    batch_cols = {c["name"] for c in insp.get_columns("trade_batches")}
    if "membership_id" in batch_cols:
        fks = {fk["name"] for fk in insp.get_foreign_keys("trade_batches")}
        if "fk_trade_batches_membership" in fks:
            op.drop_constraint("fk_trade_batches_membership", "trade_batches", type_="foreignkey")
        op.drop_column("trade_batches", "membership_id")
    if "allocated_amount" in {c["name"] for c in insp.get_columns("user_portfolios")}:
        op.drop_column("user_portfolios", "allocated_amount")
