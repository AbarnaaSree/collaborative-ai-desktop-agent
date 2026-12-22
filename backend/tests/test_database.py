import pytest
from sqlalchemy import create_engine, delete
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool
from types import SimpleNamespace

import app.core.database as database_module
from app.core.database import (
    Base,
    configure_sqlite_foreign_keys,
)
from app.models import Agent, AgentMetric, AgentSession, Notification, User


def _sqlite_engine(**kwargs):
    engine = create_engine("sqlite://", **kwargs)
    configure_sqlite_foreign_keys(engine)
    return engine


def test_sqlite_foreign_keys_are_enabled_for_each_pooled_connection():
    engine = _sqlite_engine(
        poolclass=QueuePool,
        pool_size=3,
        max_overflow=0,
        connect_args={"check_same_thread": False},
    )
    connections = []

    try:
        connections = [engine.connect() for _ in range(3)]
        assert [
            connection.exec_driver_sql("PRAGMA foreign_keys").scalar()
            for connection in connections
        ] == [1, 1, 1]
    finally:
        for connection in connections:
            connection.close()
        engine.dispose()


def test_sqlite_foreign_key_cascade_and_set_null_are_enforced():
    engine = _sqlite_engine()
    Base.metadata.create_all(engine)

    try:
        with Session(engine) as db:
            user = User(
                email="foreign-keys@example.test",
                full_name="Foreign Keys",
                hashed_password="test-only",
            )
            db.add(user)
            db.flush()

            agent = Agent(
                name="Test Agent",
                hostname="TEST-PC",
                operating_system="test",
                agent_version="1",
                registered_by=user.id,
            )
            db.add(agent)
            db.flush()

            metric = AgentMetric(
                agent_id=agent.id,
                cpu_usage=1,
                memory_usage=1,
                memory_total=2,
                memory_available=1,
                disk_usage=1,
                disk_total=2,
                disk_free=1,
                uptime_seconds=1,
            )
            session = AgentSession(
                name="Test Session",
                agent_type="website_monitor",
                owner_id=user.id,
                agent_id=agent.id,
                status="stopped",
            )
            notification = Notification(
                user_id=user.id,
                agent_id=agent.id,
                event_type="test",
                title="Test",
                message="Test notification",
            )
            db.add_all([metric, session, notification])
            db.commit()
            metric_id = metric.id
            session_id = session.id
            notification_id = notification.id

            db.execute(delete(Agent).where(Agent.id == agent.id))
            db.commit()

            assert db.get(AgentMetric, metric_id) is None
            assert db.get(AgentSession, session_id).agent_id is None
            assert db.get(Notification, notification_id).agent_id is None
    finally:
        engine.dispose()


def test_sqlite_rejects_invalid_foreign_key_reference():
    engine = _sqlite_engine()
    Base.metadata.create_all(engine)

    try:
        with Session(engine) as db:
            db.add(AgentMetric(
                agent_id=999,
                cpu_usage=1,
                memory_usage=1,
                memory_total=2,
                memory_available=1,
                disk_usage=1,
                disk_total=2,
                disk_free=1,
                uptime_seconds=1,
            ))
            with pytest.raises(DBAPIError, match="FOREIGN KEY constraint failed"):
                db.flush()
            db.rollback()
    finally:
        engine.dispose()


def test_foreign_key_hook_is_not_registered_for_postgresql_engine(monkeypatch):
    engine = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    registered = []
    monkeypatch.setattr(
        database_module.event,
        "listen",
        lambda *args, **kwargs: registered.append((args, kwargs)),
    )

    configure_sqlite_foreign_keys(engine)

    assert engine.dialect.name == "postgresql"
    assert registered == []
