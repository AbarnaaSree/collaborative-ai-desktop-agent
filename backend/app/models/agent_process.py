from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AgentProcess(Base):
    """Store process information collected by a desktop agent."""

    __tablename__ = "agent_processes"

    __table_args__ = (
        ForeignKeyConstraint(
            ["agent_id", "snapshot_uid"],
            ["agent_process_snapshots.agent_id", "agent_process_snapshots.snapshot_uid"],
            name="fk_agent_processes_snapshot_agent_uid",
            ondelete="CASCADE",
        ),
        Index(
            "ix_agent_processes_agent_recorded_at",
            "agent_id",
            "recorded_at",
        ),
        Index(
            "ix_agent_processes_snapshot_uid",
            "snapshot_uid",
        ),
        Index(
            "ix_agent_processes_agent_snapshot_uid",
            "agent_id",
            "snapshot_uid",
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

    snapshot_uid: Mapped[str] = mapped_column(
        String(36),
        nullable=False,
    )

    pid: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    cpu_percent: Mapped[float] = mapped_column(Float, nullable=False)
    memory_rss: Mapped[int] = mapped_column(BigInteger, nullable=False)
    create_time: Mapped[float] = mapped_column(Float, nullable=False)
    health_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="healthy",
    )

    health_reasons: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class AgentProcessLegacy(Base):
    """Immutable historical process rows preserved during integrity migration.

    This table deliberately has no foreign keys: archived records must survive
    deletion of their original agent and are excluded from live process APIs.
    """

    __tablename__ = "agent_processes_legacy"

    id: Mapped[int] = mapped_column(primary_key=True)
    agent_id: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    pid: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    cpu_percent: Mapped[float] = mapped_column(Float, nullable=False)
    memory_rss: Mapped[int] = mapped_column(BigInteger, nullable=False)
    create_time: Mapped[float] = mapped_column(Float, nullable=False)
    health_status: Mapped[str] = mapped_column(String(20), nullable=False)
    health_reasons: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index("ix_agent_processes_legacy_agent_snapshot_uid", "agent_id", "snapshot_uid"),
    )
