"""Tiered pricing: portfolio slots per product and verified Apple notifications

Revision ID: d0e1f2a3b4c5
Revises: c9d0e1f2a3b4
"""
from alembic import op
import sqlalchemy as sa

revision = "d0e1f2a3b4c5"
down_revision = "c9d0e1f2a3b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("subscriptions", sa.Column("product_id", sa.String(200), nullable=True))
    op.add_column("subscriptions", sa.Column("portfolio_slots", sa.Integer(), nullable=True))
    op.add_column("subscriptions", sa.Column("renews_to_product_id", sa.String(200), nullable=True))
    op.add_column("subscriptions", sa.Column("apple_last_signed_at", sa.BigInteger(), nullable=True))
    # Existing purchases were the original products, which stay unlimited (slots NULL).
    op.execute("UPDATE subscriptions SET product_id = CONCAT('com.twintrades.app.', plan) WHERE product_id IS NULL"
               if op.get_bind().dialect.name == "mysql" else
               "UPDATE subscriptions SET product_id = 'com.twintrades.app.' || plan WHERE product_id IS NULL")
    op.create_table(
        "apple_notifications",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("notification_uuid", sa.String(64), nullable=False, unique=True),
        sa.Column("notification_type", sa.String(40), nullable=False),
        sa.Column("subtype", sa.String(40), nullable=True),
        sa.Column("original_transaction_id", sa.String(255), nullable=True),
        sa.Column("signed_date", sa.BigInteger(), nullable=True),
        sa.Column("outcome", sa.String(30), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_apple_notifications_original_transaction_id", "apple_notifications",
                    ["original_transaction_id"])


def downgrade() -> None:
    op.drop_index("ix_apple_notifications_original_transaction_id", table_name="apple_notifications")
    op.drop_table("apple_notifications")
    for column in ("apple_last_signed_at", "renews_to_product_id", "portfolio_slots", "product_id"):
        op.drop_column("subscriptions", column)
