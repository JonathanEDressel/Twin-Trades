"""Direct (user-present) connectors: device-bound login and recorded consent

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
"""
from alembic import op
import sqlalchemy as sa

revision = "f2a3b4c5d6e7"
down_revision = "e1f2a3b4c5d6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("brokerage_connections", sa.Column("direct_login_enc", sa.Text(), nullable=True))
    op.create_table(
        "direct_consents",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("broker", sa.String(30), nullable=False),
        sa.Column("version", sa.String(30), nullable=False),
        sa.Column("consented_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ip_address", sa.String(64), nullable=True),
        sa.Column("user_agent", sa.String(255), nullable=True),
    )
    op.create_index("ix_direct_consents_user_id", "direct_consents", ["user_id"])


def downgrade() -> None:
    op.drop_table("direct_consents")     # its index goes with it (MySQL won't drop it first: FK)
    op.drop_column("brokerage_connections", "direct_login_enc")
