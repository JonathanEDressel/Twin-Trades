"""brokerage_connections.nickname: the user's own name for an account

Revision ID: b3e5d7f9a1c2
Revises: a8d2f4b6c0e1
"""
from alembic import op
import sqlalchemy as sa

revision = "b3e5d7f9a1c2"
down_revision = "a8d2f4b6c0e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("brokerage_connections", sa.Column("nickname", sa.String(40), nullable=True))


def downgrade() -> None:
    op.drop_column("brokerage_connections", "nickname")
