"""Preserve orphan process history and enforce snapshot ownership.

Revision ID: c7e2a916d431
Revises: ac31f8d2be70
"""

from __future__ import annotations

import hashlib
import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy import inspect, text


revision: str = "c7e2a916d431"
down_revision: Union[str, Sequence[str], None] = "ac31f8d2be70"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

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
ARCHIVE_TABLE = "agent_processes_legacy"
COMPOSITE_FK = "fk_agent_processes_snapshot_agent_uid"
COMPOSITE_UQ = "uq_agent_process_snapshots_agent_uid"
CHILD_INDEX = "ix_agent_processes_agent_snapshot_uid"
EXPECTED_INDEXES = {
    "agent_processes": {
        "ix_agent_processes_agent_id": (("agent_id",), False),
        "ix_agent_processes_agent_recorded_at": (("agent_id", "recorded_at"), False),
        "ix_agent_processes_id": (("id",), False),
        "ix_agent_processes_snapshot_uid": (("snapshot_uid",), False),
    },
    "agent_process_snapshots": {
        "ix_agent_process_snapshots_agent_id": (("agent_id",), False),
        "ix_agent_process_snapshots_agent_recorded": (("agent_id", "recorded_at"), False),
        "ix_agent_process_snapshots_id": (("id",), False),
        "ix_agent_process_snapshots_snapshot_uid": (("snapshot_uid",), True),
    },
}


def _fail(message: str) -> None:
    raise RuntimeError(f"Process snapshot integrity migration aborted: {message}")


def _schema_preflight(bind) -> None:
    inspector = inspect(bind)
    required_tables = {"agents", "agent_processes", "agent_process_snapshots"}
    missing = required_tables.difference(inspector.get_table_names())
    if missing:
        _fail(f"required tables are missing: {sorted(missing)}")
    if ARCHIVE_TABLE in inspector.get_table_names():
        _fail(f"{ARCHIVE_TABLE} already exists; unexpected partial or prior state")

    process_columns = tuple(c["name"] for c in inspector.get_columns("agent_processes"))
    if set(process_columns) != set(PROCESS_COLUMNS):
        _fail(f"unexpected agent_processes columns: {process_columns}")
    if inspector.get_pk_constraint("agent_processes").get("constrained_columns") != ["id"]:
        _fail("unexpected agent_processes primary key")
    snapshot_columns = {c["name"] for c in inspector.get_columns("agent_process_snapshots")}
    if not {"id", "agent_id", "snapshot_uid", "process_count", "is_complete", "recorded_at"}.issubset(snapshot_columns):
        _fail(f"unexpected agent_process_snapshots columns: {sorted(snapshot_columns)}")
    if inspector.get_pk_constraint("agent_process_snapshots").get("constrained_columns") != ["id"]:
        _fail("unexpected agent_process_snapshots primary key")
    for table_name, expected_indexes in EXPECTED_INDEXES.items():
        actual_indexes = {item["name"]: item for item in inspector.get_indexes(table_name)}
        for index_name, (expected_columns, expected_unique) in expected_indexes.items():
            index = actual_indexes.get(index_name)
            if index is None:
                _fail(f"expected index {index_name} is missing")
            if tuple(index.get("column_names") or ()) != expected_columns:
                _fail(f"index {index_name} has unexpected ordered columns: {index.get('column_names')}")
            if bool(index.get("unique")) != expected_unique:
                _fail(f"index {index_name} has unexpected uniqueness")
            dialect_options = index.get("dialect_options") or {}
            if any(
                dialect_options.get(where_key) is not None
                for where_key in ("sqlite_where", "postgresql_where")
            ):
                _fail(f"partial index {index_name} is not expected")

    if bind.dialect.name == "sqlite":
        fk_enabled = bind.execute(text("PRAGMA foreign_keys")).scalar_one()
        if fk_enabled != 1:
            _fail("SQLite foreign-key enforcement is not enabled on this connection")

    process_fks = inspector.get_foreign_keys("agent_processes")
    if not any(
        fk.get("constrained_columns") == ["agent_id"]
        and fk.get("referred_table") == "agents"
        and fk.get("referred_columns") == ["id"]
        and (fk.get("options") or {}).get("ondelete", "").upper() == "CASCADE"
        for fk in process_fks
    ):
        _fail("the existing direct agent_id cascade foreign key is missing")

    duplicates = bind.execute(text("""
        SELECT COUNT(*) FROM (
            SELECT agent_id, snapshot_uid FROM agent_process_snapshots
            GROUP BY agent_id, snapshot_uid HAVING COUNT(*) > 1
        ) AS duplicate_pairs
    """)).scalar_one()
    if duplicates:
        _fail(f"found {duplicates} duplicate parent composite keys")

    null_keys = bind.execute(text("""
        SELECT
          (SELECT COUNT(*) FROM agent_processes WHERE agent_id IS NULL OR snapshot_uid IS NULL) +
          (SELECT COUNT(*) FROM agent_process_snapshots WHERE agent_id IS NULL OR snapshot_uid IS NULL)
    """)).scalar_one()
    if null_keys:
        _fail(f"found {null_keys} null process/snapshot key values")

    missing_agents = bind.execute(text("""
        SELECT
          (SELECT COUNT(*) FROM agent_processes p LEFT JOIN agents a ON a.id=p.agent_id WHERE a.id IS NULL) +
          (SELECT COUNT(*) FROM agent_process_snapshots s LEFT JOIN agents a ON a.id=s.agent_id WHERE a.id IS NULL)
    """)).scalar_one()
    if missing_agents:
        _fail(f"found {missing_agents} process or snapshot rows with missing agents")


def _orphan_predicate(alias: str = "p") -> str:
    return (
        f"NOT EXISTS (SELECT 1 FROM agent_process_snapshots s "
        f"WHERE s.agent_id={alias}.agent_id AND s.snapshot_uid={alias}.snapshot_uid)"
    )


def _canonical_predicate(alias: str = "p") -> str:
    return (
        f"EXISTS (SELECT 1 FROM agent_process_snapshots s "
        f"WHERE s.agent_id={alias}.agent_id AND s.snapshot_uid={alias}.snapshot_uid)"
    )


def _row_checksum(bind, table: str, predicate: str) -> tuple[int, str]:
    """Hash ordered source/destination rows using same-dialect DB values.

    This is a same-database copy verification, not a cross-dialect canonical
    encoding; PostgreSQL and SQLite checksums are not compared to one another.
    """
    # Stream rows in bounded batches; the complete table is never materialized.
    columns = ", ".join(f'"{column}"' for column in PROCESS_COLUMNS)
    result = bind.execute(text(f'SELECT {columns} FROM "{table}" p WHERE {predicate} ORDER BY p.id'))
    digest = hashlib.sha256()
    count = 0
    while True:
        batch = result.fetchmany(1000)
        if not batch:
            break
        for row in batch:
            normalized = []
            for value in row:
                if isinstance(value, (bytes, bytearray)):
                    normalized.append({"bytes": value.hex()})
                elif hasattr(value, "isoformat"):
                    normalized.append(value.isoformat())
                else:
                    normalized.append(value)
            digest.update(json.dumps(normalized, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
            digest.update(b"\n")
            count += 1
    return count, digest.hexdigest()


def _verify_archive(bind, source_count: int, source_checksum: str) -> None:
    archived_count, archived_checksum = _row_checksum(bind, ARCHIVE_TABLE, "1=1")
    if (archived_count, archived_checksum) != (source_count, source_checksum):
        _fail(
            "legacy archive count/checksum mismatch "
            f"(source={source_count}/{source_checksum}, archive={archived_count}/{archived_checksum})"
        )


def _sync_postgresql_sequence(bind, table_name: str) -> None:
    if bind.dialect.name != "postgresql":
        return
    sequence_name = bind.execute(
        text("SELECT pg_get_serial_sequence(:table_name, 'id')"),
        {"table_name": table_name},
    ).scalar_one_or_none()
    if sequence_name is None:
        # A UUID/manual key or a schema without a generated id needs no sequence.
        return
    max_id = bind.execute(text(f'SELECT MAX(id) FROM "{table_name}"')).scalar_one()
    if max_id is None:
        bind.execute(text("SELECT setval(CAST(:sequence_name AS regclass), 1, false)"), {"sequence_name": sequence_name})
    else:
        bind.execute(text("SELECT setval(CAST(:sequence_name AS regclass), :max_id, true)"), {"sequence_name": sequence_name, "max_id": max_id})


def _acquire_migration_locks(bind) -> None:
    """Block writes before classification and retain locks through transaction end."""
    if bind.dialect.name == "sqlite":
        raw_connection = bind.connection.driver_connection
        if not raw_connection.in_transaction:
            # RESERVED writer lock is acquired now, before any reads. Other
            # connections may read but cannot write until this transaction ends.
            bind.exec_driver_sql("BEGIN IMMEDIATE")
        if not raw_connection.in_transaction:
            _fail("SQLite did not retain the immediate migration transaction")
        mode = bind.execute(text("PRAGMA locking_mode")).scalar_one().lower()
        if mode != "normal":
            _fail(f"unsupported SQLite locking mode: {mode}")
        return
    if bind.dialect.name == "postgresql":
        bind.execute(text(
            "LOCK TABLE agent_processes, agent_process_snapshots "
            "IN ACCESS EXCLUSIVE MODE"
        ))
        return
    _fail(f"unsupported database dialect {bind.dialect.name!r}; migration requires SQLite or PostgreSQL")


def _create_legacy_table() -> None:
    op.create_table(
        ARCHIVE_TABLE,
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("agent_id", sa.Integer(), nullable=False),
        sa.Column("snapshot_uid", sa.String(length=36), nullable=False),
        sa.Column("pid", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("cpu_percent", sa.Float(), nullable=False),
        sa.Column("memory_rss", sa.BigInteger(), nullable=False),
        sa.Column("create_time", sa.Float(), nullable=False),
        sa.Column("health_status", sa.String(length=20), nullable=False),
        sa.Column("health_reasons", sa.JSON(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_agent_processes_legacy_agent_snapshot_uid",
        ARCHIVE_TABLE,
        ["agent_id", "snapshot_uid"],
    )


def _verify_constraints(bind) -> None:
    inspector = inspect(bind)
    fks = inspector.get_foreign_keys("agent_processes")
    if not any(
        fk.get("name") == COMPOSITE_FK
        and fk.get("constrained_columns") == ["agent_id", "snapshot_uid"]
        and fk.get("referred_table") == "agent_process_snapshots"
        and fk.get("referred_columns") == ["agent_id", "snapshot_uid"]
        and (fk.get("options") or {}).get("ondelete", "").upper() == "CASCADE"
        for fk in fks
    ):
        _fail("composite process-to-snapshot cascade foreign key is missing")
    if not any(
        fk.get("constrained_columns") == ["agent_id"]
        and fk.get("referred_table") == "agents"
        and fk.get("referred_columns") == ["id"]
        and (fk.get("options") or {}).get("ondelete", "").upper() == "CASCADE"
        for fk in fks
    ):
        _fail("direct process-to-agent cascade foreign key was not retained")

    unique_constraints = inspector.get_unique_constraints("agent_process_snapshots")
    if not any(
        u.get("name") == COMPOSITE_UQ
        and u.get("column_names") == ["agent_id", "snapshot_uid"]
        for u in unique_constraints
    ):
        # SQLite may expose a batch-created unique constraint as an index.
        unique_indexes = inspector.get_indexes("agent_process_snapshots")
        if not any(
            i.get("unique")
            and i.get("column_names") == ["agent_id", "snapshot_uid"]
            for i in unique_indexes
        ):
            _fail("parent composite unique key is missing")


def upgrade() -> None:
    bind = op.get_bind()
    if op.get_context().as_sql:
        _fail("offline SQL generation is unsupported; run this data migration online")
    _acquire_migration_locks(bind)
    _schema_preflight(bind)

    orphan_count, orphan_checksum = _row_checksum(
        bind, "agent_processes", _orphan_predicate()
    )
    canonical_count, canonical_checksum = _row_checksum(
        bind, "agent_processes", _canonical_predicate()
    )
    total_count = bind.execute(text("SELECT COUNT(*) FROM agent_processes")).scalar_one()
    if orphan_count + canonical_count != total_count:
        _fail("orphan and canonical classification does not equal total process rows")

    _create_legacy_table()
    columns = ", ".join(f'"{column}"' for column in PROCESS_COLUMNS)
    op.get_bind().execute(text(
        f'INSERT INTO "{ARCHIVE_TABLE}" ({columns}) '
        f'SELECT {columns} FROM "agent_processes" p WHERE {_orphan_predicate()}'
    ))
    _verify_archive(bind, orphan_count, orphan_checksum)
    _sync_postgresql_sequence(bind, ARCHIVE_TABLE)

    # The transfer is verified before canonical orphan rows leave the live table.
    bind.execute(text(
        'DELETE FROM "agent_processes" WHERE NOT EXISTS '
        '(SELECT 1 FROM "agent_process_snapshots" s '
        'WHERE s.agent_id="agent_processes".agent_id '
        'AND s.snapshot_uid="agent_processes".snapshot_uid)'
    ))
    remaining = bind.execute(text("SELECT COUNT(*) FROM agent_processes")).scalar_one()
    if remaining != canonical_count:
        _fail(f"canonical row count changed unexpectedly: expected {canonical_count}, got {remaining}")
    remaining_count, remaining_checksum = _row_checksum(bind, "agent_processes", "1=1")
    if (remaining_count, remaining_checksum) != (canonical_count, canonical_checksum):
        _fail("canonical rows changed while preserving historical orphans")

    with op.batch_alter_table(
        "agent_process_snapshots", recreate="always", naming_convention={"uq": "uq_%(table_name)s_%(column_0_name)s"}
    ) as batch_op:
        batch_op.create_unique_constraint(
            COMPOSITE_UQ, ["agent_id", "snapshot_uid"]
        )
    _sync_postgresql_sequence(bind, "agent_process_snapshots")

    with op.batch_alter_table("agent_processes", recreate="always") as batch_op:
        batch_op.create_foreign_key(
            COMPOSITE_FK,
            "agent_process_snapshots",
            ["agent_id", "snapshot_uid"],
            ["agent_id", "snapshot_uid"],
            ondelete="CASCADE",
        )
        batch_op.create_index(CHILD_INDEX, ["agent_id", "snapshot_uid"])
    _sync_postgresql_sequence(bind, "agent_processes")

    _verify_archive(bind, orphan_count, orphan_checksum)
    _verify_constraints(bind)
    violations = bind.execute(text("PRAGMA foreign_key_check")).fetchall() if bind.dialect.name == "sqlite" else []
    if violations:
        _fail(f"PRAGMA foreign_key_check found {len(violations)} violations")
    if bind.execute(text(f'SELECT COUNT(*) FROM "agent_processes" p WHERE {_orphan_predicate()}')).scalar_one():
        _fail("orphan process rows remain in canonical table")


def downgrade() -> None:
    """Remove enforcement, retaining archived rows outside the canonical table.

    This is intentionally not a full data restoration: legacy rows are not
    copied back into agent_processes. Require explicit Alembic acknowledgement
    with ``-x allow_lossy_process_snapshot_downgrade=true``.
    """
    bind = op.get_bind()
    if op.get_context().as_sql:
        _fail("offline SQL generation is unsupported for this migration")
    acknowledgement = context.get_x_argument(as_dictionary=True)
    if acknowledgement.get("allow_lossy_process_snapshot_downgrade") != "true":
        _fail("downgrade requires -x allow_lossy_process_snapshot_downgrade=true")
    if ARCHIVE_TABLE not in inspect(bind).get_table_names():
        _fail("legacy archive is missing; refusing downgrade")
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("agent_processes", recreate="always") as batch_op:
            batch_op.drop_constraint(COMPOSITE_FK, type_="foreignkey")
            batch_op.drop_index(CHILD_INDEX)
        with op.batch_alter_table("agent_process_snapshots", recreate="always") as batch_op:
            batch_op.drop_constraint(COMPOSITE_UQ, type_="unique")
    else:
        op.drop_constraint(COMPOSITE_FK, "agent_processes", type_="foreignkey")
        op.drop_index(CHILD_INDEX, table_name="agent_processes")
        op.drop_constraint(COMPOSITE_UQ, "agent_process_snapshots", type_="unique")
    # Keep agent_processes_legacy: downgrade must never discard archived data.
