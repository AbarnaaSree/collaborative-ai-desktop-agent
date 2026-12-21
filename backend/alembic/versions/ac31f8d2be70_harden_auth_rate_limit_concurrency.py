"""Serialize auth limits and index event expiration cleanup."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "ac31f8d2be70"
down_revision: Union[str, Sequence[str], None] = "f61ab82d9c40"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "auth_rate_limit_events",
        sa.Column(
            "status",
            sa.String(length=16),
            server_default="recorded",
            nullable=False,
        ),
    )
    op.add_column(
        "auth_rate_limit_events",
        sa.Column("reservation_uid", sa.String(length=36), nullable=True),
    )
    op.create_index(
        "ix_auth_rate_limit_created_at",
        "auth_rate_limit_events",
        ["created_at"],
    )
    op.create_index(
        "ix_auth_rate_limit_reservation_uid",
        "auth_rate_limit_events",
        ["reservation_uid"],
    )
    op.create_table(
        "auth_rate_limit_mutex",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "lock_version",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.CheckConstraint(
            "id = 1",
            name="ck_auth_rate_limit_mutex_singleton",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.bulk_insert(
        sa.table(
            "auth_rate_limit_mutex",
            sa.column("id", sa.Integer()),
            sa.column("lock_version", sa.Integer()),
        ),
        [{"id": 1, "lock_version": 0}],
    )


def downgrade() -> None:
    op.drop_table("auth_rate_limit_mutex")
    op.drop_index(
        "ix_auth_rate_limit_reservation_uid",
        table_name="auth_rate_limit_events",
    )
    op.drop_index(
        "ix_auth_rate_limit_created_at",
        table_name="auth_rate_limit_events",
    )
    op.drop_column("auth_rate_limit_events", "reservation_uid")
    op.drop_column("auth_rate_limit_events", "status")
