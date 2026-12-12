"""Google Play Billing next to Apple

* subscriptions.store (apple | google); apple_transaction_id becomes nullable
  (still unique) so a Google row can be stored.
* Google columns: purchase token, its SHA-256 (unique: one purchase, one account),
  latest order id and whether the purchase was acknowledged.
* apple_last_signed_at -> last_event_ms (Apple signedDate or Google eventTimeMillis).
* subscription_billing_events.store and google_order_id (billed once per order).
* users.store_account_token: random per-user id handed to the stores at purchase.
* google_notifications: Pub/Sub messageId replay guard and outcome.

Revision ID: d7f9b1c3e5a7
Revises: c5e7a9b1d3f4
"""
from alembic import op
import sqlalchemy as sa

revision = "d7f9b1c3e5a7"
down_revision = "c5e7a9b1d3f4"
branch_labels = None
depends_on = None

_STORE = sa.Enum("apple", "google", name="subscriptionstore")


def upgrade() -> None:
    op.add_column("subscriptions", sa.Column("store", _STORE, nullable=False, server_default="apple"))
    op.alter_column("subscriptions", "apple_transaction_id", existing_type=sa.String(255), nullable=True)
    op.add_column("subscriptions", sa.Column("google_purchase_token", sa.Text(), nullable=True))
    op.add_column("subscriptions", sa.Column("google_token_hash", sa.String(64), nullable=True))
    op.create_unique_constraint("uq_subscriptions_google_token_hash", "subscriptions", ["google_token_hash"])
    op.add_column("subscriptions", sa.Column("google_order_id", sa.String(64), nullable=True))
    op.add_column("subscriptions", sa.Column("google_acknowledged", sa.Boolean(), nullable=False,
                                             server_default=sa.text("0")))
    op.alter_column("subscriptions", "apple_last_signed_at", new_column_name="last_event_ms",
                    existing_type=sa.BigInteger(), existing_nullable=True)

    op.add_column("subscription_billing_events",
                  sa.Column("store", _STORE, nullable=False, server_default="apple"))
    op.add_column("subscription_billing_events", sa.Column("google_order_id", sa.String(64), nullable=True))
    op.create_index("ix_subscription_billing_events_google_order_id", "subscription_billing_events",
                    ["google_order_id"])

    op.add_column("users", sa.Column("store_account_token", sa.String(64), nullable=True))
    op.create_unique_constraint("uq_users_store_account_token", "users", ["store_account_token"])

    op.create_table(
        "google_notifications",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("message_id", sa.String(128), nullable=False),
        sa.Column("notification_type", sa.String(40), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=True),
        sa.Column("event_time_ms", sa.BigInteger(), nullable=True),
        sa.Column("outcome", sa.String(30), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("message_id", name="uq_google_notifications_message_id"),
    )
    op.create_index("ix_google_notifications_token_hash", "google_notifications", ["token_hash"])


def downgrade() -> None:
    bind = op.get_bind()
    google_rows = bind.execute(sa.text("SELECT COUNT(*) FROM subscriptions WHERE store = 'google'")).scalar()
    if google_rows:
        raise RuntimeError(
            f"{google_rows} Google Play subscription(s) exist; downgrading would lose them "
            "(apple_transaction_id can't be NOT NULL again). Refusing."
        )
    op.drop_index("ix_google_notifications_token_hash", table_name="google_notifications")
    op.drop_table("google_notifications")
    op.drop_constraint("uq_users_store_account_token", "users", type_="unique")
    op.drop_column("users", "store_account_token")
    op.drop_index("ix_subscription_billing_events_google_order_id", table_name="subscription_billing_events")
    op.drop_column("subscription_billing_events", "google_order_id")
    op.drop_column("subscription_billing_events", "store")
    op.alter_column("subscriptions", "last_event_ms", new_column_name="apple_last_signed_at",
                    existing_type=sa.BigInteger(), existing_nullable=True)
    op.drop_column("subscriptions", "google_acknowledged")
    op.drop_column("subscriptions", "google_order_id")
    op.drop_constraint("uq_subscriptions_google_token_hash", "subscriptions", type_="unique")
    op.drop_column("subscriptions", "google_token_hash")
    op.drop_column("subscriptions", "google_purchase_token")
    op.alter_column("subscriptions", "apple_transaction_id", existing_type=sa.String(255), nullable=False)
    op.drop_column("subscriptions", "store")
