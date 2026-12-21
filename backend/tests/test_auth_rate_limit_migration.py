import importlib.util
from datetime import datetime, timezone
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import (
    Column,
    DateTime,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    inspect,
    select,
    text,
)


def _load_migration():
    migration_path = (
        Path(__file__).parents[1]
        / "alembic"
        / "versions"
        / "ac31f8d2be70_harden_auth_rate_limit_concurrency.py"
    )
    spec = importlib.util.spec_from_file_location(
        "auth_rate_limit_hardening_migration",
        migration_path,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_auth_rate_limit_migration_is_additive_and_reversible(
    monkeypatch,
    tmp_path,
):
    migration = _load_migration()
    assert migration.down_revision == "f61ab82d9c40"

    engine = create_engine(f"sqlite:///{tmp_path / 'migration-test.db'}")
    metadata = MetaData()
    events = Table(
        "auth_rate_limit_events",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("bucket_key", String(64), nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Index("ix_auth_rate_limit_key_created", "bucket_key", "created_at"),
    )
    metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(
            events.insert().values(
                id=1,
                bucket_key="a" * 64,
                created_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
            )
        )
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()

    inspector = inspect(engine)
    columns_after_upgrade = {
        item["name"]
        for item in inspector.get_columns("auth_rate_limit_events")
    }
    assert {"id", "bucket_key", "created_at", "status", "reservation_uid"} <= columns_after_upgrade
    index_names = {
        item["name"]
        for item in inspector.get_indexes("auth_rate_limit_events")
    }
    assert "ix_auth_rate_limit_created_at" in index_names
    assert "ix_auth_rate_limit_reservation_uid" in index_names

    with engine.begin() as connection:
        old_record = connection.execute(
            select(
                events.c.bucket_key,
                text("status"),
                text("reservation_uid"),
            ).where(events.c.id == 1)
        ).one()
        assert old_record.bucket_key == "a" * 64
        assert old_record.status == "recorded"
        assert old_record.reservation_uid is None
        assert connection.execute(
            text("SELECT id, lock_version FROM auth_rate_limit_mutex")
        ).one() == (1, 0)

        migration.op = Operations(MigrationContext.configure(connection))
        migration.downgrade()

    inspector = inspect(engine)
    assert set(inspector.get_table_names()) == {"auth_rate_limit_events"}
    assert {
        item["name"]
        for item in inspector.get_columns("auth_rate_limit_events")
    } == {"id", "bucket_key", "created_at"}
    assert {
        item["name"]
        for item in inspector.get_indexes("auth_rate_limit_events")
    } == {"ix_auth_rate_limit_key_created"}
    engine.dispose()
