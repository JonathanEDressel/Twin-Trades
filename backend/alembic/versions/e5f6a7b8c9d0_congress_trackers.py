"""Congress trackers: disclosures, member portraits, allocation drafts, portfolio source

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None

LONG_TEXT = sa.Text().with_variant(mysql.MEDIUMTEXT(), "mysql")
PORTFOLIO_SOURCE = sa.Enum("curated", "congress", "sec13f", name="portfoliosource")
DRAFT_STATUS = sa.Enum("draft", "published", "discarded", name="draftstatus")


def upgrade() -> None:
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", LONG_TEXT, nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "congress_members",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("member_key", sa.String(120), nullable=False, unique=True),
        sa.Column("bioguide_id", sa.String(10), nullable=True, index=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("party", sa.String(1), nullable=True),
        sa.Column("chamber", sa.String(10), nullable=False),
        sa.Column("state", sa.String(2), nullable=True),
        sa.Column("district", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(120), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "congress_filings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("source_id", sa.String(64), nullable=False),
        sa.Column("member_id", sa.Integer(), sa.ForeignKey("congress_members.id", ondelete="SET NULL"),
                  nullable=True, index=True),
        sa.Column("filer_name", sa.String(120), nullable=False),
        sa.Column("filed_date", sa.Date(), nullable=True),
        sa.Column("url", sa.String(500), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error", sa.String(300), nullable=True),
        sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("parser_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source", "source_id", name="uq_congress_filing_source"),
    )
    op.create_table(
        "congress_trades",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("filing_id", sa.Integer(), sa.ForeignKey("congress_filings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("member_id", sa.Integer(), sa.ForeignKey("congress_members.id", ondelete="SET NULL"), nullable=True),
        sa.Column("row_no", sa.Integer(), nullable=False),
        sa.Column("owner", sa.String(8), nullable=False, server_default="self"),
        sa.Column("ticker", sa.String(15), nullable=True),
        sa.Column("asset_name", sa.String(200), nullable=False, server_default=""),
        sa.Column("asset_type", sa.String(32), nullable=True),
        sa.Column("tx_type", sa.String(16), nullable=False),
        sa.Column("tx_date", sa.Date(), nullable=True),
        sa.Column("disclosed_date", sa.Date(), nullable=True),
        sa.Column("amount_low", sa.Numeric(15, 2), nullable=True),
        sa.Column("amount_high", sa.Numeric(15, 2), nullable=True),
        sa.Column("description", sa.String(300), nullable=True),
        sa.UniqueConstraint("filing_id", "row_no", name="uq_congress_trade_row"),
    )
    op.create_index("ix_congress_trades_member_date", "congress_trades", ["member_id", "tx_date"])
    op.create_table(
        "congress_holdings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("filing_id", sa.Integer(), sa.ForeignKey("congress_filings.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("member_id", sa.Integer(), sa.ForeignKey("congress_members.id", ondelete="SET NULL"),
                  nullable=True, index=True),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("owner", sa.String(8), nullable=False, server_default="self"),
        sa.Column("ticker", sa.String(15), nullable=True),
        sa.Column("asset_name", sa.String(200), nullable=False, server_default=""),
        sa.Column("asset_type", sa.String(32), nullable=True),
        sa.Column("value_low", sa.Numeric(15, 2), nullable=True),
        sa.Column("value_high", sa.Numeric(15, 2), nullable=True),
        sa.Column("description", sa.String(300), nullable=True),
    )
    op.create_table(
        "congress_photos",
        sa.Column("bioguide_id", sa.String(10), primary_key=True),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("data", sa.LargeBinary(length=300_000), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "portfolio_allocation_drafts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("portfolio_id", sa.Integer(), sa.ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False),
        sa.Column("holdings", sa.JSON(), nullable=False),
        sa.Column("allocation_hash", sa.String(64), nullable=False),
        sa.Column("method", sa.JSON(), nullable=True),
        sa.Column("warnings", sa.JSON(), nullable=False),
        sa.Column("status", DRAFT_STATUS, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_allocation_drafts_portfolio_status", "portfolio_allocation_drafts", ["portfolio_id", "status"])

    op.add_column("portfolios", sa.Column("source", PORTFOLIO_SOURCE, nullable=False, server_default="curated"))
    op.add_column("portfolios", sa.Column("source_type", sa.String(16), nullable=True))
    op.add_column("portfolios", sa.Column("source_key", sa.String(64), nullable=True))
    op.add_column("portfolios", sa.Column("allocation_hash", sa.String(64), nullable=True))
    op.add_column("portfolios", sa.Column("max_positions", sa.Integer(), nullable=True))


def downgrade() -> None:
    # Re-runnable: MySQL DDL isn't transactional, so a stopped downgrade can resume.
    insp = sa.inspect(op.get_bind())
    tables = set(insp.get_table_names())
    portfolio_cols = {c["name"] for c in insp.get_columns("portfolios")}
    for col in ("max_positions", "allocation_hash", "source_key", "source_type", "source"):
        if col in portfolio_cols:
            op.drop_column("portfolios", col)
    for table in ("portfolio_allocation_drafts", "congress_photos", "congress_holdings", "congress_trades",
                  "congress_filings", "congress_members", "app_settings"):
        if table in tables:
            op.drop_table(table)
