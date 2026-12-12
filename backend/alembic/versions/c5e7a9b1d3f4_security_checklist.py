"""Security checklist: one row per Apple purchase, login failure reasons, alert index

* subscriptions.apple_original_transaction_id becomes unique, so two accounts
  can't both claim one purchase (the check in SubscriptionService could race).
* login_audits.reason records why an attempt failed; attempts refused because
  the account was already locked don't extend the lock.
* login_audits(ip_address, created_at) for the SecurityAlerts job.

Revision ID: c5e7a9b1d3f4
Revises: b3e5d7f9a1c2
"""
from alembic import op
import sqlalchemy as sa

revision = "c5e7a9b1d3f4"
down_revision = "b3e5d7f9a1c2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    duplicates = op.get_bind().execute(sa.text(
        "SELECT apple_original_transaction_id, COUNT(*) FROM subscriptions "
        "WHERE apple_original_transaction_id IS NOT NULL "
        "GROUP BY apple_original_transaction_id HAVING COUNT(*) > 1"
    )).fetchall()
    if duplicates:
        raise RuntimeError(
            f"{len(duplicates)} Apple purchase(s) have more than one subscriptions row. "
            "Merge them (keep the newest row per apple_original_transaction_id) and run the upgrade again."
        )
    op.create_unique_constraint(
        "uq_subscriptions_apple_original_transaction_id", "subscriptions", ["apple_original_transaction_id"]
    )
    op.add_column("login_audits", sa.Column("reason", sa.String(20), nullable=True))
    op.create_index("ix_login_audits_ip_created", "login_audits", ["ip_address", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_login_audits_ip_created", table_name="login_audits")
    op.drop_column("login_audits", "reason")
    op.drop_constraint("uq_subscriptions_apple_original_transaction_id", "subscriptions", type_="unique")
