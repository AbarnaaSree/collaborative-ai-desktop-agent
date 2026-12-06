
from threading import Event, Lock, Thread
from uuid import uuid4

from app.core.database import SessionLocal
from app.services.session_runner import execute_session
from app.services.session_execution_coordinator import (
    claim_session,
    release_session,
)


class SessionWorkerManager:
    """Manage session workers with database-backed execution ownership."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._workers: dict[
            str, tuple[Thread, Event, str, str]
        ] = {}
        self._worker_id = str(uuid4())

    def start(self, session_uid: str) -> bool:
        """Claim a session and start its worker."""

        with self._lock:
            existing = self._workers.get(session_uid)

            if existing is not None:
                thread, stop_event, _, _ = existing

                if thread.is_alive():
                    if not stop_event.is_set():
                        return False

                    thread.join()

            db = SessionLocal()

            try:
                execution_token = claim_session(
                    db,
                    session_uid,
                    self._worker_id,
                )
            finally:
                db.close()

            if execution_token is None:
                return False

            stop_event = Event()

            thread = Thread(
                target=execute_session,
                args=(
                    session_uid,
                    stop_event,
                    self._worker_id,
                    execution_token,
                ),
                name=f"session-worker-{session_uid}",
                daemon=True,
            )

            self._workers[session_uid] = (
                thread,
                stop_event,
                self._worker_id,
                execution_token,
            )

            try:
                thread.start()
            except Exception:
                db = SessionLocal()

                try:
                    release_session(
                        db,
                        session_uid,
                        self._worker_id,
                        execution_token,
                    )
                finally:
                    db.close()

                self._workers.pop(session_uid, None)
                raise

            return True

    def stop(self, session_uid: str) -> None:
        """Signal a worker to stop."""

        with self._lock:
            worker = self._workers.get(session_uid)

        if worker is not None:
            _, stop_event, _, _ = worker
            stop_event.set()

    def stop_all_and_wait(self) -> None:
        """Signal all workers and wait for them to exit."""

        with self._lock:
            workers = list(self._workers.values())

        for _, stop_event, _, _ in workers:
            stop_event.set()

        for thread, _, _, _ in workers:
            thread.join()


session_worker_manager = SessionWorkerManager()
