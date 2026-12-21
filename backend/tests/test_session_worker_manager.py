from threading import Event

from threading import Barrier, Event, Lock, Thread

from app.services import session_worker_manager as worker_manager_module
from app.services.session_worker_manager import SessionWorkerManager

def test_start_worker_and_ignore_duplicate_start(monkeypatch):
    manager = worker_manager_module.SessionWorkerManager()
    monkeypatch.setattr(
        worker_manager_module,
        "claim_session",
        lambda db, session_uid, worker_id: "test-execution-token",
    )
    started = Event()
    finished = Event()

    def fake_execute_session(
        session_uid,
        stop_event,
        worker_id,
        execution_token,
    ):
        started.set()
        stop_event.wait()
        finished.set()

    monkeypatch.setattr(
        worker_manager_module,
        "execute_session",
        fake_execute_session,
    )

    assert manager.start("session-1") is True
    assert started.wait(timeout=2)

    # A second start should not create another worker.
    assert manager.start("session-1") is False

    manager.stop("session-1")
    manager.stop_all_and_wait()

    assert finished.is_set()


def test_stop_all_signals_and_waits_for_workers(monkeypatch):
    manager = worker_manager_module.SessionWorkerManager()
    monkeypatch.setattr(
        worker_manager_module,
        "claim_session",
        lambda db, session_uid, worker_id: "test-execution-token",
    )
    started = {}
    finished = {}

    def fake_execute_session(
        session_uid,
        stop_event,
        worker_id,
        execution_token,
    ):
        started[session_uid] = Event()
        finished[session_uid] = Event()

        started[session_uid].set()
        stop_event.wait()
        finished[session_uid].set()

    monkeypatch.setattr(
        worker_manager_module,
        "execute_session",
        fake_execute_session,
    )

    assert manager.start("session-1") is True
    assert manager.start("session-2") is True

    assert started["session-1"].wait(timeout=2)
    assert started["session-2"].wait(timeout=2)

    manager.stop_all_and_wait()

    assert finished["session-1"].is_set()
    assert finished["session-2"].is_set()

def test_stopped_worker_can_be_restarted(monkeypatch):
    manager = worker_manager_module.SessionWorkerManager()
    monkeypatch.setattr(
        worker_manager_module,
        "claim_session",
        lambda db, session_uid, worker_id: "test-execution-token",
    )

    first_started = Event()
    first_finished = Event()
    second_started = Event()
    second_finished = Event()

    call_count = 0

    def fake_execute_session(
        session_uid,
        stop_event,
        worker_id,
        execution_token,
    ):
        nonlocal call_count
        call_count += 1

        if call_count == 1:
            first_started.set()
            stop_event.wait()
            first_finished.set()
        else:
            second_started.set()
            stop_event.wait()
            second_finished.set()

    monkeypatch.setattr(
        worker_manager_module,
        "execute_session",
        fake_execute_session,
    )

    # Start the first worker.
    assert manager.start("session-1") is True
    assert first_started.wait(timeout=2)

    # Stop and wait for the first worker to finish.
    manager.stop("session-1")
    manager.stop_all_and_wait()

    assert first_finished.is_set()

    # Start the same session again.
    assert manager.start("session-1") is True
    assert second_started.wait(timeout=2)

    # Stop and wait for the restarted worker.
    manager.stop("session-1")
    manager.stop_all_and_wait()

    assert second_finished.is_set()
    assert call_count == 2

def test_concurrent_start_creates_only_one_worker(monkeypatch):
    manager = SessionWorkerManager()
    monkeypatch.setattr(
        worker_manager_module,
        "claim_session",
        lambda db, session_uid, worker_id: "test-execution-token",
    )

    start_barrier = Barrier(8)
    worker_started = Event()
    calls_lock = Lock()
    results_lock = Lock()

    call_count = 0
    results = []

    def fake_execute_session(
        session_uid,
        stop_event,
        worker_id,
        execution_token,
    ):
        nonlocal call_count

        with calls_lock:
            call_count += 1

        worker_started.set()
        stop_event.wait()

    monkeypatch.setattr(
        "app.services.session_worker_manager.execute_session",
        fake_execute_session,
    )

    def call_start():
        start_barrier.wait()
        result = manager.start("session-1")

        with results_lock:
            results.append(result)

    callers = [
        Thread(target=call_start)
        for _ in range(8)
    ]

    for caller in callers:
        caller.start()

    for caller in callers:
        caller.join(timeout=3)
        assert not caller.is_alive()

    assert results.count(True) == 1
    assert results.count(False) == 7
    assert worker_started.wait(timeout=2)

    manager.stop_all_and_wait()

    assert call_count == 1

def test_stop_signals_worker_and_worker_exits(monkeypatch):
    manager = SessionWorkerManager()
    monkeypatch.setattr(
        worker_manager_module,
        "claim_session",
        lambda db, session_uid, worker_id: "test-execution-token",
    )

    started = Event()
    finished = Event()

    def fake_execute_session(
        session_uid,
        stop_event,
        worker_id,
        execution_token,
    ):
        started.set()
        stop_event.wait()
        finished.set()

    monkeypatch.setattr(
        worker_manager_module,
        "execute_session",
        fake_execute_session,
    )

    assert manager.start("session-stop-test") is True
    assert started.wait(timeout=2)

    manager.stop("session-stop-test")

    manager.stop_all_and_wait()

    assert finished.is_set()


def test_shutdown_wait_is_bounded_and_does_not_clear_active_worker(monkeypatch, caplog):
    manager = SessionWorkerManager()
    monkeypatch.setattr(
        worker_manager_module,
        "claim_session",
        lambda db, session_uid, worker_id: "test-execution-token",
    )
    allow_exit = Event()
    started = Event()

    def unresponsive_worker(
        session_uid,
        stop_event,
        worker_id,
        execution_token,
    ):
        started.set()
        allow_exit.wait()

    monkeypatch.setattr(
        worker_manager_module,
        "execute_session",
        unresponsive_worker,
    )

    assert manager.start("session-bounded-shutdown") is True
    assert started.wait(timeout=2)

    manager.stop_all_and_wait(timeout_seconds=0)

    assert "still hold their leases" in caplog.text
    assert manager._workers["session-bounded-shutdown"][0].is_alive()
    allow_exit.set()
    manager.stop_all_and_wait(timeout_seconds=2)
    assert not manager._workers["session-bounded-shutdown"][0].is_alive()
