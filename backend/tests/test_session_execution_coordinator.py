
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

import pytest
from sqlalchemy import create_engine, update
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models import AgentSession, User
from app.services.session_execution_coordinator import (
    claim_session,
    renew_lease,
    release_session,
    is_execution_owner,
)


@pytest.fixture
def test_db(tmp_path):
    """Create an isolated file-based SQLite database."""

    database_path = tmp_path / "execution_coordinator_test.db"

    engine = create_engine(
        f"sqlite:///{database_path.as_posix()}",
        connect_args={
            "check_same_thread": False,
            "timeout": 10,
        },
        pool_pre_ping=True,
    )

    Base.metadata.create_all(bind=engine)

    TestingSessionLocal = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    db = TestingSessionLocal()

    user = User(
        email="coordinator-test@example.com",
        full_name="Coordinator Test User",
        hashed_password="test-hash",
    )

    db.add(user)
    db.flush()

    session = AgentSession(
        name="Coordinator Test Session",
        agent_type="website_monitor",
        task_config={
            "url": "https://example.com",
            "interval_seconds": 60,
        },
        owner_id=user.id,
        status="running",
    )

    db.add(session)
    db.commit()
    db.refresh(session)

    session_uid = session.session_uid

    db.close()

    yield TestingSessionLocal, session_uid

    engine.dispose()


def test_first_worker_can_claim_session(test_db):
    SessionLocal, session_uid = test_db

    db = SessionLocal()

    try:
        token = claim_session(
            db,
            session_uid,
            "worker-1",
        )

        assert token is not None

        assert is_execution_owner(
            db,
            session_uid,
            "worker-1",
            token,
        )

    finally:
        db.close()


def test_second_worker_cannot_claim_active_session(test_db):
    SessionLocal, session_uid = test_db

    db = SessionLocal()

    try:
        first_token = claim_session(
            db,
            session_uid,
            "worker-1",
        )

        second_token = claim_session(
            db,
            session_uid,
            "worker-2",
        )

        assert first_token is not None
        assert second_token is None

    finally:
        db.close()


def test_current_owner_can_renew_lease(test_db):
    SessionLocal, session_uid = test_db

    db = SessionLocal()

    try:
        token = claim_session(
            db,
            session_uid,
            "worker-1",
        )

        assert token is not None

        assert renew_lease(
            db,
            session_uid,
            "worker-1",
            token,
        )

    finally:
        db.close()


def test_expired_lease_can_be_claimed_by_another_worker(test_db):
    SessionLocal, session_uid = test_db

    db = SessionLocal()

    try:
        old_token = claim_session(
            db,
            session_uid,
            "worker-1",
        )

        assert old_token is not None

        db.execute(
            update(AgentSession)
            .where(AgentSession.session_uid == session_uid)
            .values(
                execution_lease_expires_at=(
                    datetime.now(timezone.utc)
                    - timedelta(seconds=5)
                )
            )
        )
        db.commit()

        new_token = claim_session(
            db,
            session_uid,
            "worker-2",
        )

        assert new_token is not None
        assert new_token != old_token

        assert is_execution_owner(
            db,
            session_uid,
            "worker-2",
            new_token,
        )

    finally:
        db.close()


def test_old_worker_cannot_renew_new_workers_lease(test_db):
    SessionLocal, session_uid = test_db

    db = SessionLocal()

    try:
        old_token = claim_session(
            db,
            session_uid,
            "worker-1",
        )

        assert old_token is not None

        db.execute(
            update(AgentSession)
            .where(AgentSession.session_uid == session_uid)
            .values(
                execution_lease_expires_at=(
                    datetime.now(timezone.utc)
                    - timedelta(seconds=5)
                )
            )
        )
        db.commit()

        new_token = claim_session(
            db,
            session_uid,
            "worker-2",
        )

        assert new_token is not None

        assert not renew_lease(
            db,
            session_uid,
            "worker-1",
            old_token,
        )

        assert is_execution_owner(
            db,
            session_uid,
            "worker-2",
            new_token,
        )

    finally:
        db.close()


def test_old_worker_cannot_release_new_workers_lease(test_db):
    SessionLocal, session_uid = test_db

    db = SessionLocal()

    try:
        old_token = claim_session(
            db,
            session_uid,
            "worker-1",
        )

        assert old_token is not None

        db.execute(
            update(AgentSession)
            .where(AgentSession.session_uid == session_uid)
            .values(
                execution_lease_expires_at=(
                    datetime.now(timezone.utc)
                    - timedelta(seconds=5)
                )
            )
        )
        db.commit()

        new_token = claim_session(
            db,
            session_uid,
            "worker-2",
        )

        assert new_token is not None

        assert not release_session(
            db,
            session_uid,
            "worker-1",
            old_token,
        )

        assert is_execution_owner(
            db,
            session_uid,
            "worker-2",
            new_token,
        )

    finally:
        db.close()


def test_stopped_session_cannot_be_claimed(test_db):
    SessionLocal, session_uid = test_db

    db = SessionLocal()

    try:
        db.execute(
            update(AgentSession)
            .where(AgentSession.session_uid == session_uid)
            .values(status="stopped")
        )
        db.commit()

        token = claim_session(
            db,
            session_uid,
            "worker-1",
        )

        assert token is None

    finally:
        db.close()


def test_only_one_worker_wins_simultaneous_claims(test_db):
    SessionLocal, session_uid = test_db

    worker_count = 8
    start_barrier = Barrier(worker_count)

    def attempt_claim(worker_number):
        db = SessionLocal()

        try:
            start_barrier.wait(timeout=10)

            return claim_session(
                db,
                session_uid,
                f"worker-{worker_number}",
            )

        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        futures = [
            executor.submit(attempt_claim, number)
            for number in range(worker_count)
        ]

        tokens = [
            future.result(timeout=15)
            for future in futures
        ]

    successful_tokens = [
        token for token in tokens
        if token is not None
    ]

    assert len(successful_tokens) == 1
