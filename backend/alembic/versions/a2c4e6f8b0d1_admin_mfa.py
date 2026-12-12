"""Authenticator-app 2FA for admin roles

* users: totp_secret_enc / totp_pending_enc (sealed with the user's data key),
  totp_enabled_at, totp_last_step (each 30-second code is accepted once).
* refresh_tokens.mfa_verified_at: when the session proved its second factor.
* mfa_recovery_codes: one-time codes, stored as SHA-256.

Revision ID: a2c4e6f8b0d1
Revises: e9b1d3f5a7c9
"""
from alembic import op
import sqlalchemy as sa

revision = "a2c4e6f8b0d1"
down_revision = "e9b1d3f5a7c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("totp_secret_enc", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("totp_pending_enc", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("totp_enabled_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("totp_last_step", sa.BigInteger(), nullable=True))
    op.add_column("refresh_tokens", sa.Column("mfa_verified_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "mfa_recovery_codes",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("code_hash", name="uq_mfa_recovery_codes_code_hash"),
    )
    op.create_index("ix_mfa_recovery_codes_user_id", "mfa_recovery_codes", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_mfa_recovery_codes_user_id", table_name="mfa_recovery_codes")
    op.drop_table("mfa_recovery_codes")
    op.drop_column("refresh_tokens", "mfa_verified_at")
    op.drop_column("users", "totp_last_step")
    op.drop_column("users", "totp_enabled_at")
    op.drop_column("users", "totp_pending_enc")
    op.drop_column("users", "totp_secret_enc")
