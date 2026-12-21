from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AuthRateLimitEvent(Base):
    """Timestamped, pseudonymous authentication rate-limit event."""

    __tablename__ = "auth_rate_limit_events"
    __table_args__ = (
        Index(
            "ix_auth_rate_limit_key_created",
            "bucket_key",
            "created_at",
        ),
        Index("ix_auth_rate_limit_created_at", "created_at"),
        Index("ix_auth_rate_limit_reservation_uid", "reservation_uid"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bucket_key: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="recorded",
        server_default="recorded",
    )
    reservation_uid: Mapped[str | None] = mapped_column(
        String(36),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class AuthRateLimitMutex(Base):
    """Database row used to serialize short auth rate-limit transactions."""

    __tablename__ = "auth_rate_limit_mutex"
    __table_args__ = (CheckConstraint("id = 1", name="ck_auth_rate_limit_mutex_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lock_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
