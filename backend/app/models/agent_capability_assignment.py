from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AgentCapabilityAssignment(Base):
    """Maps supported capabilities to individual agents."""

    __tablename__ = "agent_capability_assignments"

    __table_args__ = (
        UniqueConstraint(
            "agent_id",
            "capability_id",
            name="uq_agent_capability_assignment",
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
        index=True,
    )

    agent_id: Mapped[int] = mapped_column(
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    capability_id: Mapped[int] = mapped_column(
        ForeignKey("agent_capabilities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    version: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    is_enabled: Mapped[bool] = mapped_column(
        default=True,
        nullable=False,
    )

    last_reported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )