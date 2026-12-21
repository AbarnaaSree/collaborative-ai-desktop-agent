"""Database-backed throttling for public authentication endpoints."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.auth_rate_limit_event import (
    AuthRateLimitEvent,
    AuthRateLimitMutex,
)

logger = logging.getLogger(__name__)

_RECORDED_STATUSES = ("recorded", "failed")
_RESERVATION_LEASE_SECONDS = 60


@dataclass(frozen=True)
class LoginAttemptReservation:
    """Result of an atomic login-attempt reservation."""

    reservation_uid: str | None = None
    retry_after: int | None = None


def normalize_account_identifier(identifier: str) -> str:
    """Normalize the same email identifier used by user authentication."""

    return identifier.strip().casefold()


def normalize_client_ip(client_ip: str | None) -> str:
    """Canonicalize an ASGI peer IP without consulting forwarding headers."""

    value = (client_ip or "unknown").strip()
    try:
        return ipaddress.ip_address(value).compressed
    except ValueError:
        return value.casefold() or "unknown"


def _bucket_key(scope: str, value: str) -> str:
    # HMAC prevents raw email addresses and IP addresses being stored in the
    # event table. Domain separation keeps identifiers from crossing scopes.
    secret = settings.JWT_SECRET_KEY.get_secret_value().encode("utf-8")
    message = f"auth-rate-limit:v1:{scope}:{value}".encode("utf-8")
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def _login_buckets(email: str, client_ip: str) -> list[tuple[str, int]]:
    normalized_email = normalize_account_identifier(email)
    normalized_ip = normalize_client_ip(client_ip)
    return [
        (
            _bucket_key("login-account", normalized_email),
            settings.AUTH_LOGIN_ACCOUNT_MAX_FAILED_ATTEMPTS,
        ),
        (
            _bucket_key("login-ip", normalized_ip),
            settings.AUTH_LOGIN_IP_MAX_FAILED_ATTEMPTS,
        ),
        (
            _bucket_key(
                "login-ip-account",
                f"{normalized_ip}\0{normalized_email}",
            ),
            settings.AUTH_LOGIN_IP_ACCOUNT_MAX_FAILED_ATTEMPTS,
        ),
    ]


def _acquire_database_mutex(db: Session) -> bool:
    """Serialize brief limiter transactions across workers/processes.

    SQLite obtains its database write reservation from the upsert/update;
    PostgreSQL serializes on the singleton row update. For other SQLAlchemy
    dialects, use SELECT FOR UPDATE on the row created by the migration.
    """

    table = AuthRateLimitMutex.__table__
    dialect = db.get_bind().dialect.name
    if dialect == "sqlite":
        statement = sqlite_insert(table).values(id=1, lock_version=0)
        db.execute(statement.on_conflict_do_nothing(index_elements=["id"]))
    elif dialect == "postgresql":
        statement = postgresql_insert(table).values(id=1, lock_version=0)
        db.execute(statement.on_conflict_do_nothing(index_elements=["id"]))
    else:
        mutex = db.scalar(
            select(AuthRateLimitMutex)
            .where(AuthRateLimitMutex.id == 1)
            .with_for_update()
        )
        if mutex is None:
            return False

    result = db.execute(
        update(AuthRateLimitMutex)
        .where(AuthRateLimitMutex.id == 1)
        .values(lock_version=AuthRateLimitMutex.lock_version + 1)
    )
    return result.rowcount == 1


def _event_expiry(
    created_at: datetime,
    status: str,
    window_seconds: int,
) -> datetime:
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    lifetime = (
        min(_RESERVATION_LEASE_SECONDS, window_seconds)
        if status == "pending"
        else window_seconds
    )
    return created_at + timedelta(seconds=lifetime)


def _retry_after(
    db: Session,
    buckets: list[tuple[str, int]],
    window_seconds: int,
) -> int | None:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=window_seconds)
    pending_cutoff = now - timedelta(
        seconds=min(_RESERVATION_LEASE_SECONDS, window_seconds)
    )
    retry_values: list[int] = []

    for key, limit in buckets:
        active_filter = or_(
            and_(
                AuthRateLimitEvent.status == "pending",
                AuthRateLimitEvent.created_at >= pending_cutoff,
            ),
            and_(
                AuthRateLimitEvent.status.in_(_RECORDED_STATUSES),
                AuthRateLimitEvent.created_at >= cutoff,
            ),
        )
        matching = (
            AuthRateLimitEvent.bucket_key == key,
            active_filter,
        )
        count = db.scalar(
            select(func.count(AuthRateLimitEvent.id)).where(*matching)
        ) or 0
        if count < limit:
            continue

        # Normal operation can reach the limit but not exceed it because
        # reservations are serialized. Older rows from a prior version may
        # exceed the limit; use the full window as a conservative bounded
        # retry rather than loading an unbounded event list into application
        # memory.
        if count > limit:
            retry_values.append(window_seconds)
            continue

        candidates: list[datetime] = []
        for status_filter, event_cutoff, event_status in (
            (
                AuthRateLimitEvent.status == "pending",
                pending_cutoff,
                "pending",
            ),
            (
                AuthRateLimitEvent.status.in_(_RECORDED_STATUSES),
                cutoff,
                "failed",
            ),
        ):
            created_at = db.scalar(
                select(AuthRateLimitEvent.created_at)
                .where(
                    AuthRateLimitEvent.bucket_key == key,
                    status_filter,
                    AuthRateLimitEvent.created_at >= event_cutoff,
                )
                .order_by(AuthRateLimitEvent.created_at.asc())
                .limit(1)
            )
            if created_at is not None:
                candidates.append(
                    _event_expiry(created_at, event_status, window_seconds)
                )
        if not candidates:
            continue
        unlock_at = min(candidates)
        retry_values.append(max(1, math.ceil((unlock_at - now).total_seconds())))

    return max(retry_values) if retry_values else None


def _prune_expired_events(db: Session) -> None:
    now = datetime.now(timezone.utc)
    retention_seconds = max(
        settings.AUTH_LOGIN_WINDOW_SECONDS,
        settings.AUTH_REGISTRATION_WINDOW_SECONDS,
        _RESERVATION_LEASE_SECONDS,
    )
    db.execute(
        delete(AuthRateLimitEvent).where(
            AuthRateLimitEvent.created_at
            < now - timedelta(seconds=retention_seconds)
        )
    )


def _fail_open(db: Session) -> None:
    db.rollback()
    # Avoid logging exception details, which can include database connection
    # information. Authentication remains available if throttling storage fails.
    logger.warning(
        "Authentication rate-limit storage is unavailable; request allowed "
        "to continue without rate limiting."
    )


def begin_login_attempt(
    db: Session,
    email: str,
    client_ip: str,
) -> LoginAttemptReservation:
    """Atomically check limits and reserve a short-lived attempt slot.

    The database mutex is released before password verification. A successful
    login deletes its pending events; a failure converts them to permanent
    window events. Pending reservations expire after at most 60 seconds if a
    worker exits before finalizing.
    """

    buckets = _login_buckets(email, client_ip)
    db.rollback()
    try:
        if not _acquire_database_mutex(db):
            _fail_open(db)
            return LoginAttemptReservation()
        _prune_expired_events(db)
        retry_after = _retry_after(
            db,
            buckets,
            settings.AUTH_LOGIN_WINDOW_SECONDS,
        )
        if retry_after is not None:
            db.rollback()
            return LoginAttemptReservation(retry_after=retry_after)

        reservation_uid = str(uuid4())
        now = datetime.now(timezone.utc)
        db.add_all(
            [
                AuthRateLimitEvent(
                    bucket_key=key,
                    created_at=now,
                    status="pending",
                    reservation_uid=reservation_uid,
                )
                for key, _ in buckets
            ]
        )
        db.commit()
        return LoginAttemptReservation(reservation_uid=reservation_uid)
    except SQLAlchemyError:
        _fail_open(db)
        return LoginAttemptReservation()


def finish_login_attempt(
    db: Session,
    reservation_uid: str | None,
    *,
    succeeded: bool,
) -> None:
    """Release a successful reservation or retain it as a failed attempt."""

    if reservation_uid is None:
        return
    db.rollback()
    try:
        if not _acquire_database_mutex(db):
            _fail_open(db)
            return
        matching = (
            AuthRateLimitEvent.reservation_uid == reservation_uid,
            AuthRateLimitEvent.status == "pending",
        )
        if succeeded:
            db.execute(delete(AuthRateLimitEvent).where(*matching))
        else:
            db.execute(
                update(AuthRateLimitEvent)
                .where(*matching)
                .values(status="failed", reservation_uid=None)
            )
        db.commit()
    except SQLAlchemyError:
        _fail_open(db)


def consume_registration_rate_limit(
    db: Session,
    client_ip: str | None,
) -> int | None:
    """Atomically consume a valid registration request for the peer IP."""

    key = _bucket_key("registration-ip", normalize_client_ip(client_ip))
    buckets = [(key, settings.AUTH_REGISTRATION_IP_MAX_ATTEMPTS)]
    db.rollback()
    try:
        if not _acquire_database_mutex(db):
            _fail_open(db)
            return None
        _prune_expired_events(db)
        retry_after = _retry_after(
            db,
            buckets,
            settings.AUTH_REGISTRATION_WINDOW_SECONDS,
        )
        if retry_after is not None:
            db.rollback()
            return retry_after
        db.add(
            AuthRateLimitEvent(
                bucket_key=key,
                created_at=datetime.now(timezone.utc),
                status="recorded",
            )
        )
        db.commit()
        return None
    except SQLAlchemyError:
        _fail_open(db)
        return None
