"""ticker logos served by the API

Revision ID: a8d2f4b6c0e1
Revises: f1a3c5e7b9d2
Create Date: 2026-12-09 18:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision = "a8d2f4b6c0e1"
down_revision = "f1a3c5e7b9d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ticker_logos",
        sa.Column("symbol", sa.String(16), primary_key=True),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("content_type", sa.String(20), nullable=True),
        sa.Column("data", sa.LargeBinary(length=200_000).with_variant(mysql.MEDIUMBLOB(), "mysql"), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("ticker_logos")
