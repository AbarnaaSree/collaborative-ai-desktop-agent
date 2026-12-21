"""Add process snapshot completeness metadata."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "4c7de0a621d9"
down_revision: Union[str, Sequence[str], None] = "95cc31a65ec9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "agent_process_snapshots",
        sa.Column(
            "is_complete",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("agent_process_snapshots", "is_complete")
