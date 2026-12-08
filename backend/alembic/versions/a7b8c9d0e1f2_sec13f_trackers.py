"""13F trackers: filers, filings, holdings, CUSIP-to-ticker cache

Revision ID: a7b8c9d0e1f2
Revises: e5f6a7b8c9d0
"""
from alembic import op
import sqlalchemy as sa

revision = "a7b8c9d0e1f2"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sec13f_filers",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("cik", sa.Integer(), nullable=False, unique=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "sec13f_filings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("filer_id", sa.Integer(), sa.ForeignKey("sec13f_filers.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("accession", sa.String(20), nullable=False, unique=True),
        sa.Column("form", sa.String(10), nullable=False),
        sa.Column("period", sa.Date(), nullable=True),
        sa.Column("filed_date", sa.Date(), nullable=True),
        sa.Column("is_amendment", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("amendment_type", sa.String(16), nullable=True),
        sa.Column("report_type", sa.String(40), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error", sa.String(300), nullable=True),
        sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "sec13f_holdings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("filing_id", sa.Integer(), sa.ForeignKey("sec13f_filings.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("cusip", sa.String(9), nullable=False),
        sa.Column("issuer", sa.String(200), nullable=False, server_default=""),
        sa.Column("title_class", sa.String(60), nullable=False, server_default=""),
        sa.Column("value", sa.Numeric(20, 2), nullable=False),
        sa.Column("shares", sa.Numeric(24, 4), nullable=True),
        sa.Column("share_type", sa.String(3), nullable=True),
        sa.Column("put_call", sa.String(4), nullable=True),
    )
    op.create_table(
        "security_identifiers",
        sa.Column("cusip", sa.String(9), primary_key=True),
        sa.Column("ticker", sa.String(15), nullable=True),
        sa.Column("name", sa.String(200), nullable=True),
        sa.Column("security_type", sa.String(40), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    # Re-runnable: MySQL DDL isn't transactional, so a stopped downgrade can resume.
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    for table in ("security_identifiers", "sec13f_holdings", "sec13f_filings", "sec13f_filers"):
        if table in tables:
            op.drop_table(table)
