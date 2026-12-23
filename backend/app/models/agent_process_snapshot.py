
from datetime import datetime

from sqlalchemy import (
    DateTime,
    Boolean,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AgentProcessSnapshot(Base):
    """Store metadata for every process collection cycle."""

    __tablename__ = "agent_process_snapshots"

    id: Mapped[int] = mapped_column(
        primary_key=True,
        index=True,
    )

    snapshot_uid: Mapped[str] = mapped_column(
        String(36),
        unique=True,
        nullable=False,
        index=True,
    )

    agent_id: Mapped[int] = mapped_column(
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    process_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    is_complete: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=true(),
    )

    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "agent_id",
            "snapshot_uid",
            name="uq_agent_process_snapshots_agent_uid",
        ),
        Index(
            "ix_agent_process_snapshots_agent_recorded",
            "agent_id",
            "recorded_at",
        ),
    )
