import importlib.util
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Engine,
    Float,
    ForeignKey,
    Integer,
    Index,
    JSON,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    create_engine,
    event,
    inspect,
    text,
)
from sqlalchemy.exc import IntegrityError, OperationalError


PROCESS_COLUMNS = (
    "id",
    "agent_id",
    "snapshot_uid",
    "pid",
    "name",
    "status",
    "cpu_percent",
    "memory_rss",
    "create_time",
    "health_status",
    "health_reasons",
    "recorded_at",
)


def _load_migration():
    path = (
        Path(__file__).parents[1]
        / "alembic"
        / "versions"
        / "c7e2a916d431_preserve_orphan_processes_and_add_snapshot_fk.py"
    )
    spec = importlib.util.spec_from_file_location("process_snapshot_integrity", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _database(url="sqlite:///:memory:", **engine_options):
    engine = create_engine(url, **engine_options)
    event.listen(
        engine,
        "connect",
        lambda dbapi_connection, _record: dbapi_connection.execute("PRAGMA foreign_keys=ON"),
    )
    metadata = MetaData()
    Table("agents", metadata, Column("id", Integer, primary_key=True))
    snapshots = Table(
        "agent_process_snapshots",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("snapshot_uid", String(36), nullable=False, unique=True),
        Column("agent_id", Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False),
        Column("process_count", Integer, nullable=False),
        Column("is_complete", Boolean, nullable=False),
        Column("recorded_at", DateTime(timezone=True), nullable=False),
        Index("ix_agent_process_snapshots_agent_id", "agent_id"),
        Index("ix_agent_process_snapshots_agent_recorded", "agent_id", "recorded_at"),
        Index("ix_agent_process_snapshots_id", "id"),
        Index("ix_agent_process_snapshots_snapshot_uid", "snapshot_uid", unique=True),
    )
    processes = Table(
        "agent_processes",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("agent_id", Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False),
        Column("snapshot_uid", String(36), nullable=False),
        Column("pid", Integer, nullable=False),
        Column("name", String(255), nullable=False),
        Column("status", String(50), nullable=False),
        Column("cpu_percent", Float, nullable=False),
        Column("memory_rss", BigInteger, nullable=False),
        Column("create_time", Float, nullable=False),
        Column("health_status", String(20), nullable=False),
        Column("health_reasons", JSON, nullable=False),
        Column("recorded_at", DateTime(timezone=True), nullable=False),
        Index("ix_agent_processes_agent_id", "agent_id"),
        Index("ix_agent_processes_agent_recorded_at", "agent_id", "recorded_at"),
        Index("ix_agent_processes_id", "id"),
        Index("ix_agent_processes_snapshot_uid", "snapshot_uid"),
    )
    metadata.create_all(engine)
    return engine


def _process_values(row_id, agent_id, uid, *, timestamp, name=None):
    return {
        "id": row_id,
        "agent_id": agent_id,
        "snapshot_uid": uid,
        "pid": 1000 + row_id,
        "name": name or f"process-{row_id}",
        "status": "running",
        "cpu_percent": row_id / 10,
        "memory_rss": row_id * 1024,
        "create_time": row_id + 0.25,
        "health_status": "healthy",
        "health_reasons": ["synthetic", f"row-{row_id}"],
        "recorded_at": timestamp,
    }


def _run_upgrade(connection, migration):
    migration.op = Operations(MigrationContext.configure(connection))
    migration.upgrade()


def _sqlite_state(connection):
    inspector = inspect(connection)
    table_state = {}
    for table_name in ("agent_processes", "agent_process_snapshots"):
        table_state[table_name] = {
            "columns": [
                (item["name"], str(item["type"]), item["nullable"], item.get("default"))
                for item in inspector.get_columns(table_name)
            ],
            "primary_key": inspector.get_pk_constraint(table_name),
            "foreign_keys": sorted(
                (item.get("name"), tuple(item.get("constrained_columns") or ()),
                 item.get("referred_table"), tuple(item.get("referred_columns") or ()),
                 tuple(sorted((item.get("options") or {}).items())))
                for item in inspector.get_foreign_keys(table_name)
            ),
            "unique_constraints": sorted(
                (item.get("name"), tuple(item.get("column_names") or ()))
                for item in inspector.get_unique_constraints(table_name)
            ),
            "indexes": sorted(
                (item.get("name"), tuple(item.get("column_names") or ()), bool(item.get("unique")),
                 tuple(sorted((key, str(value)) for key, value in (item.get("dialect_options") or {}).items())))
                for item in inspector.get_indexes(table_name)
            ),
            "rows": connection.execute(text(f'SELECT * FROM "{table_name}" ORDER BY id')).all(),
            "create_sql": connection.execute(
                text("SELECT sql FROM sqlite_master WHERE type='table' AND name=:table_name"),
                {"table_name": table_name},
            ).scalar_one(),
        }
    return {
        "tables": table_state,
        "archive_exists": "agent_processes_legacy" in inspector.get_table_names(),
        "revision": connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one(),
        "foreign_keys_enabled": connection.execute(text("PRAGMA foreign_keys")).scalar_one(),
    }


def _alembic_cli(backend_dir, database_url, *arguments):
    environment = os.environ.copy()
    environment["DATABASE_URL"] = database_url
    # Satisfy required Settings validation with a throwaway test value.
    environment["JWT_SECRET_KEY"] = "isolated-migration-test-key"
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(backend_dir / "alembic.ini"), *arguments],
        cwd=backend_dir,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


def _seed(engine):
    timestamp = datetime(2026, 12, 22, tzinfo=timezone.utc)
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO agents(id) VALUES (1), (2), (3)"))
        connection.execute(
            text(
                "INSERT INTO agent_process_snapshots "
                "(id, snapshot_uid, agent_id, process_count, is_complete, recorded_at) "
                "VALUES (1, 'valid-a', 1, 2, 1, :ts), (2, 'valid-b', 2, 1, 1, :ts)"
            ),
            {"ts": timestamp},
        )
        process = PROCESS_COLUMNS
        quoted = ",".join(f'"{name}"' for name in process)
        placeholders = ",".join(f":{name}" for name in process)
        connection.execute(
            text(f"INSERT INTO agent_processes ({quoted}) VALUES ({placeholders})"),
            [
                {**row, "health_reasons": json.dumps(row["health_reasons"])}
                for row in [
                    _process_values(11, 1, "valid-a", timestamp=timestamp),
                    _process_values(12, 2, "valid-b", timestamp=timestamp.replace(day=21)),
                    _process_values(21, 1, "orphan-a", timestamp=timestamp.replace(day=20)),
                    _process_values(22, 1, "orphan-a", timestamp=timestamp.replace(day=19)),
                    _process_values(23, 3, "orphan-b", timestamp=timestamp.replace(day=18)),
                    # Same UID under another agent is still an orphan for agent 3.
                    _process_values(24, 3, "valid-a", timestamp=timestamp.replace(day=17)),
                ]
            ],
        )


def test_migration_preserves_orphans_and_adds_composite_integrity():
    engine = _database()
    _seed(engine)
    migration = _load_migration()
    with engine.begin() as connection:
        _run_upgrade(connection, migration)
        assert connection.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
        assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
        assert connection.execute(text("SELECT COUNT(*) FROM agent_processes")).scalar_one() == 2
        assert connection.execute(text("SELECT COUNT(*) FROM agent_processes_legacy")).scalar_one() == 4
        assert connection.execute(text("SELECT id FROM agent_processes ORDER BY id")).scalars().all() == [11, 12]
        live_rows = connection.execute(
            text("SELECT * FROM agent_processes_legacy ORDER BY id")
        ).mappings().all()
        assert [row["id"] for row in live_rows] == [21, 22, 23, 24]
        assert live_rows[0]["health_reasons"] == '["synthetic", "row-21"]'
        assert live_rows[0]["recorded_at"] == "2026-12-20 00:00:00+00:00"
        assert dict(live_rows[0]) == {
            "id": 21,
            "agent_id": 1,
            "snapshot_uid": "orphan-a",
            "pid": 1021,
            "name": "process-21",
            "status": "running",
            "cpu_percent": 2.1,
            "memory_rss": 21504,
            "create_time": 21.25,
            "health_status": "healthy",
            "health_reasons": '["synthetic", "row-21"]',
            "recorded_at": "2026-12-20 00:00:00+00:00",
        }
        assert not inspect(connection).get_foreign_keys("agent_processes_legacy")
        fks = inspect(connection).get_foreign_keys("agent_processes")
        assert any(
            fk["constrained_columns"] == ["agent_id", "snapshot_uid"]
            and fk["referred_table"] == "agent_process_snapshots"
            and fk["options"].get("ondelete") == "CASCADE"
            for fk in fks
        )
        assert any(
            index["name"] == "ix_agent_processes_agent_snapshot_uid"
            for index in inspect(connection).get_indexes("agent_processes")
        )

        with pytest.raises(IntegrityError):
            connection.execute(
                text("INSERT INTO agent_processes "
                     "(id, agent_id, snapshot_uid, pid, name, status, cpu_percent, memory_rss, "
                     "create_time, health_status, health_reasons, recorded_at) "
                     "VALUES (50, 1, 'not-there', 1, 'x', 'running', 0, 1, 1, 'healthy', '[]', :ts)"),
                {"ts": datetime.now(timezone.utc)},
            )
        with pytest.raises(IntegrityError):
            connection.execute(
                text("INSERT INTO agent_processes "
                     "(id, agent_id, snapshot_uid, pid, name, status, cpu_percent, memory_rss, "
                     "create_time, health_status, health_reasons, recorded_at) "
                     "VALUES (51, 3, 'valid-a', 1, 'x', 'running', 0, 1, 1, 'healthy', '[]', :ts)"),
                {"ts": datetime.now(timezone.utc)},
            )

        # Archival rows have no agent FK and survive the original agent deletion.
        connection.execute(text("DELETE FROM agents WHERE id=3"))
        assert connection.execute(
            text("SELECT COUNT(*) FROM agent_processes_legacy WHERE agent_id=3")
        ).scalar_one() == 2

        # Deleting matching snapshot metadata cascades canonical process rows.
        connection.execute(text("DELETE FROM agent_process_snapshots WHERE agent_id=1 AND snapshot_uid='valid-a'"))
        assert connection.execute(text("SELECT COUNT(*) FROM agent_processes WHERE id=11")).scalar_one() == 0
        assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
    engine.dispose()


def test_migration_enforces_composite_snapshot_unique_constraint():
    engine = _database()
    _seed(engine)
    migration = _load_migration()

    with engine.begin() as connection:
        _run_upgrade(connection, migration)
        inspector = inspect(connection)
        unique_constraints = inspector.get_unique_constraints("agent_process_snapshots")
        unique_indexes = inspector.get_indexes("agent_process_snapshots")
        composite_columns = ["agent_id", "snapshot_uid"]

        assert any(
            constraint.get("column_names") == composite_columns
            for constraint in unique_constraints
        ) or any(
            index.get("unique") and index.get("column_names") == composite_columns
            for index in unique_indexes
        )

        with pytest.raises(IntegrityError):
            connection.execute(
                text("INSERT INTO agent_process_snapshots "
                     "(id, snapshot_uid, agent_id, process_count, is_complete, recorded_at) "
                     "VALUES (99, 'valid-a', 1, 0, 1, :ts)"),
                {"ts": datetime.now(timezone.utc)},
            )
    engine.dispose()


def test_migration_rolls_back_forced_failure(monkeypatch):
    engine = _database()
    _seed(engine)
    migration = _load_migration()

    def fail_after_archive(_bind, _count, _checksum):
        raise RuntimeError("forced verification failure")

    monkeypatch.setattr(migration, "_verify_archive", fail_after_archive)
    with pytest.raises(RuntimeError, match="forced verification failure"):
        with engine.begin() as connection:
            _run_upgrade(connection, migration)

    with engine.connect() as connection:
        assert "agent_processes_legacy" not in inspect(connection).get_table_names()
        assert connection.execute(text("SELECT COUNT(*) FROM agent_processes")).scalar_one() == 6
        assert connection.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
    engine.dispose()


def test_migration_fails_closed_when_archive_partial_state_exists():
    engine = _database()
    _seed(engine)
    migration = _load_migration()
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE agent_processes_legacy (id INTEGER PRIMARY KEY)"))
        with pytest.raises(RuntimeError, match="unexpected partial or prior state"):
            _run_upgrade(connection, migration)
    engine.dispose()


def test_checksum_mismatch_fails_closed_and_duplicate_archive_ids_are_rejected():
    engine = _database()
    _seed(engine)
    migration = _load_migration()
    with engine.begin() as connection:
        migration.op = Operations(MigrationContext.configure(connection))
        migration._create_legacy_table()
        connection.execute(
            text("INSERT INTO agent_processes_legacy "
                 "SELECT * FROM agent_processes WHERE id=21")
        )
        with pytest.raises(RuntimeError, match="checksum mismatch"):
            migration._verify_archive(connection, 1, "not-the-real-checksum")
        with pytest.raises(IntegrityError):
            connection.execute(
                text("INSERT INTO agent_processes_legacy "
                     "SELECT * FROM agent_processes WHERE id=21")
            )
    engine.dispose()


def test_empty_orphan_set_and_large_copy():
    engine = _database()
    timestamp = datetime(2026, 12, 22, tzinfo=timezone.utc)
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO agents(id) VALUES (1)"))
        connection.execute(
            text("INSERT INTO agent_process_snapshots "
                 "(id, snapshot_uid, agent_id, process_count, is_complete, recorded_at) "
                 "VALUES (1, 'large-valid', 1, 1205, 1, :ts)"),
            {"ts": timestamp},
        )
        rows = [
            {**_process_values(i, 1, "large-valid", timestamp=timestamp),
             "health_reasons": json.dumps(["bulk", str(i)])}
            for i in range(1, 1206)
        ]
        quoted = ",".join(f'"{name}"' for name in PROCESS_COLUMNS)
        placeholders = ",".join(f":{name}" for name in PROCESS_COLUMNS)
        connection.execute(text(f"INSERT INTO agent_processes ({quoted}) VALUES ({placeholders})"), rows)
    with engine.begin() as connection:
        _run_upgrade(connection, _load_migration())
        assert connection.execute(text("SELECT COUNT(*) FROM agent_processes")).scalar_one() == 1205
        assert connection.execute(text("SELECT COUNT(*) FROM agent_processes_legacy")).scalar_one() == 0
        assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
    engine.dispose()


def test_sqlite_write_lock_blocks_process_and_snapshot_writes(tmp_path):
    database_path = tmp_path / "lock-rehearsal.db"
    engine = _database(f"sqlite:///{database_path}", connect_args={"timeout": 0.1})
    _seed(engine)
    migration = _load_migration()
    with engine.connect() as migration_connection:
        migration._acquire_migration_locks(migration_connection)
        with engine.connect() as writer_connection:
            with pytest.raises(OperationalError, match="locked"):
                writer_connection.execute(text("UPDATE agent_processes SET name='raced' WHERE id=11"))
            writer_connection.rollback()
            with pytest.raises(OperationalError, match="locked"):
                writer_connection.execute(text("UPDATE agent_process_snapshots SET process_count=9 WHERE id=1"))
            writer_connection.rollback()
        migration_connection.rollback()
    engine.dispose()


@pytest.mark.parametrize(
    "replacement_sql",
    [
        "CREATE INDEX ix_agent_processes_agent_recorded_at ON agent_processes(recorded_at)",
        "CREATE INDEX ix_agent_processes_agent_recorded_at ON agent_processes(agent_id, recorded_at) WHERE agent_id=1",
    ],
)
def test_preflight_rejects_wrong_or_partial_index_definition(replacement_sql):
    engine = _database()
    _seed(engine)
    migration = _load_migration()
    with engine.begin() as connection:
        connection.execute(text("DROP INDEX ix_agent_processes_agent_recorded_at"))
        connection.execute(text(replacement_sql))
        migration.op = Operations(MigrationContext.configure(connection))
        with pytest.raises(RuntimeError, match="index ix_agent_processes_agent_recorded_at"):
            migration._schema_preflight(connection)
    engine.dispose()


def test_complete_alembic_chain_upgrades_disposable_sqlite_from_base(tmp_path):
    backend_dir = Path(__file__).parents[1]
    database_url = f"sqlite:///{(tmp_path / 'whole-chain.db').as_posix()}"
    result = _alembic_cli(backend_dir, database_url, "upgrade", "c7e2a916d431")
    assert result.returncode == 0, result.stdout + result.stderr
    engine = _database(database_url)
    with engine.connect() as connection:
        inspector = inspect(connection)
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "c7e2a916d431"
        assert "agent_processes_legacy" in inspector.get_table_names()
        assert connection.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
        assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
        assert any(
            fk.get("constrained_columns") == ["agent_id", "snapshot_uid"]
            and fk.get("referred_table") == "agent_process_snapshots"
            for fk in inspector.get_foreign_keys("agent_processes")
        )
    engine.dispose()


@pytest.mark.parametrize(
    "failure_point",
    ["after_archive_verification", "after_canonical_orphan_removal", "after_parent_rebuild", "after_child_rebuild"],
)
def test_real_alembic_online_sqlite_failures_roll_back_everything(
    tmp_path, monkeypatch, failure_point
):
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from app.core.config import settings

    database_path = tmp_path / f"alembic-{failure_point}.db"
    database_url = f"sqlite:///{database_path.as_posix()}"
    engine = _database(database_url)
    _seed(engine)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
        connection.execute(text("INSERT INTO alembic_version(version_num) VALUES ('ac31f8d2be70')"))
    with engine.connect() as connection:
        pre_migration_state = _sqlite_state(connection)
    engine.dispose()

    monkeypatch.setattr(settings, "DATABASE_URL", database_url)
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).parents[1] / "alembic"))
    script = ScriptDirectory.from_config(config)
    statement_markers = {
        "after_archive_verification": 'DELETE FROM "agent_processes"',
        "after_canonical_orphan_removal": "CREATE TABLE _alembic_tmp_agent_process_snapshots",
        "after_parent_rebuild": "CREATE TABLE _alembic_tmp_agent_processes",
        "after_child_rebuild": "PRAGMA foreign_key_check",
    }
    marker = statement_markers[failure_point].lower()

    def fail_at_statement(_conn, _cursor, statement, _parameters, _context, _executemany):
        if marker in statement.lower():
            raise RuntimeError(f"forced failure at {failure_point}")

    event.listen(Engine, "before_cursor_execute", fail_at_statement)
    with pytest.raises(RuntimeError, match=f"forced failure at {failure_point}"):
        try:
            command.upgrade(config, "c7e2a916d431")
        finally:
            event.remove(Engine, "before_cursor_execute", fail_at_statement)

    verification_engine = _database(database_url)
    with verification_engine.connect() as connection:
        assert _sqlite_state(connection) == pre_migration_state
        assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
    verification_engine.dispose()


def test_actual_alembic_cli_downgrade_requires_ack_and_preserves_archive(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from app.core.config import settings

    backend_dir = Path(__file__).parents[1]
    database_url = f"sqlite:///{(tmp_path / 'downgrade-cli.db').as_posix()}"
    engine = _database(database_url)
    _seed(engine)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
        connection.execute(text("INSERT INTO alembic_version(version_num) VALUES ('ac31f8d2be70')"))
    engine.dispose()

    monkeypatch.setattr(settings, "DATABASE_URL", database_url)
    config = Config(str(backend_dir / "alembic.ini"))
    config.set_main_option("script_location", str(backend_dir / "alembic"))
    command.upgrade(config, "c7e2a916d431")

    engine = _database(database_url)
    with engine.connect() as connection:
        archive_before = connection.execute(
            text("SELECT * FROM agent_processes_legacy ORDER BY id")
        ).all()
        assert len(archive_before) == 4
    engine.dispose()

    rejected = _alembic_cli(backend_dir, database_url, "downgrade", "ac31f8d2be70")
    assert rejected.returncode != 0
    assert "downgrade requires -x allow_lossy_process_snapshot_downgrade=true" in (
        rejected.stdout + rejected.stderr
    )

    accepted = _alembic_cli(
        backend_dir,
        database_url,
        "-x",
        "allow_lossy_process_snapshot_downgrade=true",
        "downgrade",
        "ac31f8d2be70",
    )
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr

    engine = _database(database_url)
    with engine.connect() as connection:
        inspector = inspect(connection)
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "ac31f8d2be70"
        assert connection.execute(text("SELECT * FROM agent_processes_legacy ORDER BY id")).all() == archive_before
        assert connection.execute(text("SELECT COUNT(*) FROM agent_processes")).scalar_one() == 2
        assert not any(
            fk.get("constrained_columns") == ["agent_id", "snapshot_uid"]
            for fk in inspector.get_foreign_keys("agent_processes")
        )
        assert not any(
            unique.get("column_names") == ["agent_id", "snapshot_uid"]
            for unique in inspector.get_unique_constraints("agent_process_snapshots")
        )
        assert connection.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
        assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
    engine.dispose()
