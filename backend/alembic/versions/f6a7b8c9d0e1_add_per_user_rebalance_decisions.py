"""add_per_user_rebalance_decisions_and_previous_holdings

Revision ID: f6a7b8c9d0e1
Revises: e5f3a1b02d88
Create Date: 2026-05-28 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f6a7b8c9d0e1'
down_revision: Union[str, None] = 'e5f3a1b02d88'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add previous_target_pct to rebalance_event_holdings so the diff
    # (old allocation vs. new allocation) can be shown to users before they approve.
    op.add_column(
        'rebalance_event_holdings',
        sa.Column('previous_target_pct', sa.Numeric(precision=18, scale=2), nullable=True),
    )

    # Per-user rebalance decision tracking.
    # Replaces the shared event status mutation on confirm/reject so each
    # portfolio member decides independently without blocking others.
    op.create_table(
        'user_rebalance_decisions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('event_id', sa.Integer(), nullable=False),
        sa.Column('decision', sa.String(length=20), nullable=False),  # "confirmed" | "ignored"
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['event_id'], ['rebalance_events.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'event_id', name='uq_user_rebalance_decision'),
    )
    op.create_index('ix_user_rebalance_decisions_event_id', 'user_rebalance_decisions', ['event_id'])
    op.create_index('ix_user_rebalance_decisions_user_id', 'user_rebalance_decisions', ['user_id'])


def downgrade() -> None:
    op.drop_index('ix_user_rebalance_decisions_user_id', table_name='user_rebalance_decisions')
    op.drop_index('ix_user_rebalance_decisions_event_id', table_name='user_rebalance_decisions')
    op.drop_table('user_rebalance_decisions')
    op.drop_column('rebalance_event_holdings', 'previous_target_pct')
