"""auth hardening: token versions, refresh-token families, OTP attempts, OAuth states

- users.token_version: bumping it revokes every access token for the user.
- refresh_tokens.family_id: one family per sign-in session; reuse of a rotated
  token revokes the family. Existing rows each become their own family.
- otp_tokens.attempts: codes are burned after 5 wrong guesses.
- oauth_states: single-use, hashed OAuth state values (replaces signed JWT state,
  which also worked as a login token).

Revision ID: b7c8d9e0f1a2
Revises: a1b2c3d4e5f6
Create Date: 2026-12-07 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "b7c8d9e0f1a2"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("otp_tokens", sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))

    op.add_column("refresh_tokens", sa.Column("family_id", sa.String(length=32), nullable=True))
    op.execute("UPDATE refresh_tokens SET family_id = REPLACE(UUID(), '-', '') WHERE family_id IS NULL")
    op.alter_column("refresh_tokens", "family_id", existing_type=sa.String(length=32), nullable=False)
    op.create_index("ix_refresh_tokens_family_id", "refresh_tokens", ["family_id"])

    op.create_table(
        "oauth_states",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("brokerage_slug", sa.String(length=50), nullable=False),
        sa.Column("state_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_oauth_states_user_id", "oauth_states", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_oauth_states_user_id", table_name="oauth_states")
    op.drop_table("oauth_states")
    op.drop_index("ix_refresh_tokens_family_id", table_name="refresh_tokens")
    op.drop_column("refresh_tokens", "family_id")
    op.drop_column("otp_tokens", "attempts")
    op.drop_column("users", "token_version")
