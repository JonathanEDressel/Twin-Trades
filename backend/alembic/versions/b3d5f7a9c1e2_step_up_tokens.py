"""Single-use step-up tokens for sensitive admin actions

* used_step_up_tokens: the jti of every spent X-Step-Up-Token until it expires.

Revision ID: b3d5f7a9c1e2
Revises: a2c4e6f8b0d1
"""
from alembic import op
import sqlalchemy as sa

revision = "b3d5f7a9c1e2"
down_revision = "a2c4e6f8b0d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "used_step_up_tokens",
        sa.Column("jti", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_used_step_up_tokens_user_id", "used_step_up_tokens", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_used_step_up_tokens_user_id", table_name="used_step_up_tokens")
    op.drop_table("used_step_up_tokens")
