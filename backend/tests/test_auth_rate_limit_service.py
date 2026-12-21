import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.database import Base
from app.models.auth_rate_limit_event import AuthRateLimitEvent
from app.services.auth_rate_limit_service import (
    begin_login_attempt,
    finish_login_attempt,
    normalize_account_identifier,
    normalize_client_ip,
)


def test_account_and_ip_identifiers_are_canonicalized():
    assert normalize_account_identifier(" User@Example.COM ") == "user@example.com"
    assert normalize_client_ip("::1") == "::1"
    assert normalize_client_ip("127.0.0.1") == "127.0.0.1"


def test_concurrent_login_reservations_share_database_limits(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(settings, "AUTH_LOGIN_ACCOUNT_MAX_FAILED_ATTEMPTS", 3)
    monkeypatch.setattr(settings, "AUTH_LOGIN_IP_MAX_FAILED_ATTEMPTS", 50)
    monkeypatch.setattr(settings, "AUTH_LOGIN_IP_ACCOUNT_MAX_FAILED_ATTEMPTS", 50)
    database_path = tmp_path / "concurrent-auth.db"
    engine = create_engine(
        f"sqlite:///{database_path}",
        connect_args={"check_same_thread": False, "timeout": 20},
    )
    Base.metadata.create_all(bind=engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    start_barrier = Barrier(12)

    def attempt_login():
        with sessions() as db:
            start_barrier.wait(timeout=10)
            reservation = begin_login_attempt(
                db,
                "parallel@example.com",
                "192.0.2.88",
            )
            if reservation.reservation_uid is not None:
                # Simulate password verification after the reservation
                # transaction has already committed and released the mutex.
                finish_login_attempt(
                    db,
                    reservation.reservation_uid,
                    succeeded=False,
                )
            return reservation

    try:
        with ThreadPoolExecutor(max_workers=12) as executor:
            results = list(executor.map(lambda _: attempt_login(), range(12)))

        allowed = [item for item in results if item.reservation_uid]
        denied = [item for item in results if item.retry_after]
        assert len(allowed) == 3
        assert len(denied) == 9
        assert all(item.retry_after > 0 for item in denied)
    finally:
        engine.dispose()


def test_successful_reservation_is_removed_but_failure_is_retained(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(settings, "AUTH_LOGIN_ACCOUNT_MAX_FAILED_ATTEMPTS", 1)
    monkeypatch.setattr(settings, "AUTH_LOGIN_IP_MAX_FAILED_ATTEMPTS", 10)
    monkeypatch.setattr(settings, "AUTH_LOGIN_IP_ACCOUNT_MAX_FAILED_ATTEMPTS", 10)
    engine = create_engine(f"sqlite:///{tmp_path / 'auth-events.db'}")
    Base.metadata.create_all(bind=engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)

    try:
        with sessions() as db:
            success = begin_login_attempt(db, "person@example.com", "192.0.2.9")
            assert success.reservation_uid is not None
            finish_login_attempt(db, success.reservation_uid, succeeded=True)

        with sessions() as db:
            first_failure = begin_login_attempt(
                db,
                "person@example.com",
                "192.0.2.9",
            )
            assert first_failure.reservation_uid is not None
            finish_login_attempt(
                db,
                first_failure.reservation_uid,
                succeeded=False,
            )

        # A fresh session sees the durable failed event and blocks the next
        # attempt. The earlier successful login did not consume the limit.
        with sessions() as db:
            blocked = begin_login_attempt(db, "person@example.com", "192.0.2.9")
            assert blocked.reservation_uid is None
            assert blocked.retry_after is not None
    finally:
        engine.dispose()


def test_expired_event_cleanup_has_a_created_at_index(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'auth-index.db'}")
    Base.metadata.create_all(bind=engine)
    try:
        with engine.connect() as connection:
            result = connection.execute(
                text(
                    "EXPLAIN QUERY PLAN SELECT id FROM auth_rate_limit_events "
                    "WHERE created_at < '2000-01-01 00:00:00'"
                )
            )
            query_plan = " ".join(str(row) for row in result)
        assert "ix_auth_rate_limit_created_at" in query_plan
    finally:
        engine.dispose()


def test_rate_limit_storage_lock_failure_is_fail_open_and_secret_safe(
    caplog,
):
    class FailingSession:
        rolled_back = False

        def get_bind(self):
            return SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))

        def execute(self, statement):
            raise SQLAlchemyError("db-password-must-not-be-logged")

        def rollback(self):
            self.rolled_back = True

    db = FailingSession()
    caplog.set_level(logging.WARNING)
    reservation = begin_login_attempt(
        db,
        "sensitive-user@example.com",
        "192.0.2.44",
    )

    assert reservation.reservation_uid is None
    assert reservation.retry_after is None
    assert db.rolled_back is True
    assert "db-password-must-not-be-logged" not in caplog.text
    assert "sensitive-user@example.com" not in caplog.text
    assert "192.0.2.44" not in caplog.text


def test_finalize_lock_failure_does_not_raise_or_log_secrets(caplog):
    class FailingSession:
        def rollback(self):
            pass

        def get_bind(self):
            return SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))

        def execute(self, statement):
            raise SQLAlchemyError("authorization-header-secret")

    caplog.set_level(logging.WARNING)
    finish_login_attempt(
        FailingSession(),
        "d112bc6d-2e14-4cf1-9040-91e6c25c7031",
        succeeded=False,
    )
    assert "authorization-header-secret" not in caplog.text
