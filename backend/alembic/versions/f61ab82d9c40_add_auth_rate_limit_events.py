"""Add persistent authentication rate-limit events."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f61ab82d9c40"
down_revision: Union[str, Sequence[str], None] = "4c7de0a621d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "auth_rate_limit_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bucket_key", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_auth_rate_limit_key_created",
        "auth_rate_limit_events",
        ["bucket_key", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_auth_rate_limit_key_created",
        table_name="auth_rate_limit_events",
    )
    op.drop_table("auth_rate_limit_events")
