"""add session logs

Revision ID: a71c9d2e4b60
Revises: ffc2d2963a73
"""

from alembic import op
import sqlalchemy as sa


revision = "a71c9d2e4b60"
down_revision = "ffc2d2963a73"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "session_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "session_id",
            sa.Integer(),
            sa.ForeignKey("agent_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(50), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )

    op.create_index(
        "ix_session_logs_id",
        "session_logs",
        ["id"],
    )
    op.create_index(
        "ix_session_logs_session_id",
        "session_logs",
        ["session_id"],
    )
    op.create_index(
        "ix_session_logs_event_type",
        "session_logs",
        ["event_type"],
    )
    op.create_index(
        "ix_session_logs_created_at",
        "session_logs",
        ["created_at"],
    )
    op.create_index(
        "ix_session_logs_session_created",
        "session_logs",
        ["session_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_session_logs_session_created",
        table_name="session_logs",
    )
    op.drop_index(
        "ix_session_logs_created_at",
        table_name="session_logs",
    )
    op.drop_index(
        "ix_session_logs_event_type",
        table_name="session_logs",
    )
    op.drop_index(
        "ix_session_logs_session_id",
        table_name="session_logs",
    )
    op.drop_index("ix_session_logs_id", table_name="session_logs")
    op.drop_table("session_logs")