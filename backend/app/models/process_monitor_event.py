
from datetime import datetime

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ProcessMonitorEvent(Base):
    """Store individual events detected by a process monitoring session."""

    __tablename__ = "process_monitor_events"

    id: Mapped[int] = mapped_column(
        primary_key=True,
        index=True,
    )

    session_id: Mapped[int] = mapped_column(
        ForeignKey("agent_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    event_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    pid: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    process_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    process_create_time: Mapped[float] = mapped_column(
        Float,
        nullable=False,
    )

    previous_data: Mapped[dict | None] = mapped_column(
        JSON,
        nullable=True,
    )

    current_data: Mapped[dict | None] = mapped_column(
        JSON,
        nullable=True,
    )

    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        Index(
            "ix_process_monitor_events_session_recorded",
            "session_id",
            "recorded_at",
        ),
    )
