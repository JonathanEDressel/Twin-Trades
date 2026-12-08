"""Performance vs SPY: price history and portfolio performance

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "c9d0e1f2a3b4"
down_revision = "b8c9d0e1f2a3"
branch_labels = None
depends_on = None

LONG_TEXT = sa.Text().with_variant(mysql.MEDIUMTEXT(), "mysql")


def upgrade() -> None:
    op.create_table(
        "price_history",
        sa.Column("ticker", sa.String(15), primary_key=True),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("closes", LONG_TEXT, nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "portfolio_performance",
        sa.Column("portfolio_id", sa.Integer(), sa.ForeignKey("portfolios.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("basis", sa.String(20), nullable=False),
        sa.Column("start_day", sa.Date(), nullable=False),
        sa.Column("end_day", sa.Date(), nullable=False),
        sa.Column("full_period", sa.Boolean(), nullable=False),
        sa.Column("return_pct", sa.Numeric(12, 2), nullable=False),
        sa.Column("benchmark_pct", sa.Numeric(12, 2), nullable=True),
        sa.Column("coverage", sa.Numeric(5, 3), nullable=False),
        sa.Column("reliable", sa.Boolean(), nullable=False),
        sa.Column("rebalances", sa.Integer(), nullable=False),
        sa.Column("series", sa.JSON(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    for table in ("portfolio_performance", "price_history"):
        if table in tables:
            op.drop_table(table)
