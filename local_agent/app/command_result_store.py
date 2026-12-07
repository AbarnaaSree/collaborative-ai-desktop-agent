
import os
import sqlite3
from pathlib import Path


def get_database_path() -> Path:
    """Return a persistent database path outside the project directory."""

    if os.name == "nt":
        base_dir = Path(
            os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")
        )
    else:
        base_dir = Path.home() / ".local" / "share"

    data_dir = base_dir / "CollaborativeAIDesktopAgent"
    data_dir.mkdir(parents=True, exist_ok=True)

    return data_dir / "command_queue.sqlite3"


class CommandResultStore:
    """Persist command execution states and results across agent restarts."""

    def __init__(self, database_path: Path | str | None = None):
        self.database_path = Path(database_path or get_database_path())
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self):
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self):
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS command_results (
                    command_uid TEXT PRIMARY KEY,
                    state TEXT NOT NULL,
                    status TEXT,
                    result_message TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )

    def begin_command(self, command_uid: str) -> bool:
        """Persist execution intent. Return False if this command already exists."""

        if not command_uid:
            raise ValueError("Command UID is required.")

        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO command_results (
                    command_uid,
                    state
                )
                VALUES (?, 'executing')
                """,
                (command_uid,),
            )
            return cursor.rowcount == 1

    def save_result(
        self,
        command_uid: str,
        status: str,
        result_message: str,
    ):
        """Persist a completed result awaiting backend acknowledgement."""

        if status not in {"succeeded", "failed"}:
            raise ValueError("Invalid command result status.")

        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE command_results
                SET state = 'result_pending',
                    status = ?,
                    result_message = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE command_uid = ?
                  AND state = 'executing'
                """,
                (status, result_message, command_uid),
            )

            if cursor.rowcount != 1:
                raise ValueError(
                    f"Command is not in executing state: {command_uid}"
                )

    def recover_interrupted_commands(self):
        """Mark unfinished executions uncertain instead of executing them again."""

        with self._connect() as connection:
            connection.execute(
                """
                UPDATE command_results
                SET state = 'result_pending',
                    status = 'failed',
                    result_message = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE state = 'executing'
                """,
                (
                    "Agent restarted while this command was executing. "
                    "The outcome could not be confirmed safely; "
                    "the command was not executed again.",
                ),
            )

    def get_pending_results(self) -> list[dict]:
        """Return results waiting for backend acknowledgement."""

        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT command_uid, status, result_message
                FROM command_results
                WHERE state = 'result_pending'
                ORDER BY created_at, command_uid
                """
            ).fetchall()

        return [dict(row) for row in rows]

    def acknowledge_result(self, command_uid: str):
        """Delete a result only after the backend acknowledges it."""

        with self._connect() as connection:
            connection.execute(
                """
                DELETE FROM command_results
                WHERE command_uid = ?
                  AND state = 'result_pending'
                """,
                (command_uid,),
            )
