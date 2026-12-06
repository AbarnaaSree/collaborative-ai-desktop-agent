
"""add team_id to agent sessions

Revision ID: 3f5f0f3f3ab3
Revises: 809dc052f886
Create Date: 2026-12-06 12:43:15.484067
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "3f5f0f3f3ab3"
down_revision: Union[str, Sequence[str], None] = "809dc052f886"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add team ownership to agent sessions."""

    with op.batch_alter_table("agent_sessions") as batch_op:
        batch_op.add_column(
            sa.Column("team_id", sa.Integer(), nullable=True)
        )

        batch_op.create_foreign_key(
            "fk_agent_sessions_team_id_teams",
            "teams",
            ["team_id"],
            ["id"],
            ondelete="SET NULL",
        )

        batch_op.create_index(
            "ix_agent_sessions_team_id",
            ["team_id"],
            unique=False,
        )


def downgrade() -> None:
    """Remove team ownership from agent sessions."""

    with op.batch_alter_table("agent_sessions") as batch_op:
        batch_op.drop_index("ix_agent_sessions_team_id")

        batch_op.drop_constraint(
            "fk_agent_sessions_team_id_teams",
            type_="foreignkey",
        )

        batch_op.drop_column("team_id")
