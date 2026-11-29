from threading import Event, Thread

from app.services import session_runner


def test_execute_session_exits_when_stopped(monkeypatch):
    stop_event = Event()
    check_count = 0

    class FakeSession:
        status = "running"
        agent_type = "website_monitor"
        task_config = {
            "url": "https://example.com",
            "interval_seconds": 5,
        }

    class FakeQuery:
        def filter(self, *args, **kwargs):
            return self

        def first(self):
            return FakeSession()

    class FakeDB:
        def query(self, *args, **kwargs):
            return FakeQuery()

        def close(self):
            pass

    monkeypatch.setattr(
        session_runner,
        "SessionLocal",
        lambda: FakeDB(),
    )

    def fake_get_status(session_uid):
        return "running"

    def fake_check(session_uid, url):
        nonlocal check_count
        check_count += 1
        stop_event.set()
        return True

    monkeypatch.setattr(
        session_runner,
        "get_session_status",
        fake_get_status,
    )
    monkeypatch.setattr(
        session_runner,
        "execute_website_monitor_check",
        fake_check,
    )

    session_runner.execute_session("session-1", stop_event)

    assert check_count == 1

def test_execute_session_stops_after_active_check_finishes(monkeypatch):
    stop_event = Event()
    check_started = Event()
    allow_check_to_finish = Event()
    check_count = 0

    class FakeSession:
        status = "running"
        agent_type = "website_monitor"
        task_config = {
            "url": "https://example.com",
            "interval_seconds": 5,
        }

    class FakeQuery:
        def filter(self, *args, **kwargs):
            return self

        def first(self):
            return FakeSession()

    class FakeDB:
        def query(self, *args, **kwargs):
            return FakeQuery()

        def close(self):
            pass

    monkeypatch.setattr(
        session_runner,
        "SessionLocal",
        lambda: FakeDB(),
    )

    def fake_get_status(session_uid):
        return "running"

    def fake_check(session_uid, url):
        nonlocal check_count
        check_count += 1
        check_started.set()

        allow_check_to_finish.wait(timeout=3)
        return True

    monkeypatch.setattr(
        session_runner,
        "get_session_status",
        fake_get_status,
    )
    monkeypatch.setattr(
        session_runner,
        "execute_website_monitor_check",
        fake_check,
    )

    worker = Thread(
        target=session_runner.execute_session,
        args=("session-1", stop_event),
    )
    worker.start()

    assert check_started.wait(timeout=2)

    # Simulate the user stopping the session during the check.
    stop_event.set()
    allow_check_to_finish.set()

    worker.join(timeout=3)

    assert not worker.is_alive()
    assert check_count == 1

def test_execute_session_pauses_and_resumes(monkeypatch):
    stop_event = Event()
    check_count = 0
    current_status = {"value": "running"}

    class FakeSession:
        status = "running"
        agent_type = "website_monitor"
        task_config = {
            "url": "https://example.com",
            "interval_seconds": 5,
        }

    class FakeQuery:
        def filter(self, *args, **kwargs):
            return self

        def first(self):
            return FakeSession()

    class FakeDB:
        def query(self, *args, **kwargs):
            return FakeQuery()

        def close(self):
            pass

    monkeypatch.setattr(
        session_runner,
        "SessionLocal",
        lambda: FakeDB(),
    )

    def fake_get_status(session_uid):
        return current_status["value"]

    def fake_check(session_uid, url):
        nonlocal check_count
        check_count += 1

        if check_count == 1:
            current_status["value"] = "paused"

        elif check_count == 2:
            stop_event.set()

        return True

    def fake_sleep(seconds):
        # Simulate the user resuming the session.
        current_status["value"] = "running"

    monkeypatch.setattr(
        session_runner,
        "get_session_status",
        fake_get_status,
    )
    monkeypatch.setattr(
        session_runner,
        "execute_website_monitor_check",
        fake_check,
    )
    monkeypatch.setattr(
        session_runner.time,
        "sleep",
        fake_sleep,
    )

    session_runner.execute_session("session-1", stop_event)

    assert check_count == 2

def test_execute_session_pauses_during_active_check(monkeypatch):
    stop_event = Event()
    check_started = Event()
    allow_check_to_finish = Event()
    paused_detected = Event()
    resume_event = Event()

    check_count = 0
    current_status = {"value": "running"}

    class FakeSession:
        status = "running"
        agent_type = "website_monitor"
        task_config = {
            "url": "https://example.com",
            "interval_seconds": 5,
        }

    class FakeQuery:
        def filter(self, *args, **kwargs):
            return self

        def first(self):
            return FakeSession()

    class FakeDB:
        def query(self, *args, **kwargs):
            return FakeQuery()

        def close(self):
            pass

    monkeypatch.setattr(
        session_runner,
        "SessionLocal",
        lambda: FakeDB(),
    )

    def fake_get_status(session_uid):
        return current_status["value"]

    def fake_check(session_uid, url):
        nonlocal check_count
        check_count += 1
        check_started.set()

        allow_check_to_finish.wait(timeout=3)
        return True

    def fake_sleep(seconds):
        if current_status["value"] == "paused":
            paused_detected.set()
            resume_event.wait(timeout=3)
            current_status["value"] = "running"
        else:
            stop_event.set()

    monkeypatch.setattr(
        session_runner,
        "get_session_status",
        fake_get_status,
    )
    monkeypatch.setattr(
        session_runner,
        "execute_website_monitor_check",
        fake_check,
    )
    monkeypatch.setattr(
        session_runner.time,
        "sleep",
        fake_sleep,
    )

    worker = Thread(
        target=session_runner.execute_session,
        args=("session-1", stop_event),
    )
    worker.start()

    assert check_started.wait(timeout=2)

    current_status["value"] = "paused"
    allow_check_to_finish.set()

    assert paused_detected.wait(timeout=3)

    # Resume the session.
    resume_event.set()

    worker.join(timeout=3)

    assert not worker.is_alive()
    assert check_count == 2

def test_execute_session_marks_failed_on_unexpected_error(monkeypatch):
    failed_sessions = []

    class FakeSession:
        status = "running"
        agent_type = "website_monitor"
        task_config = {
            "url": "https://example.com",
            "interval_seconds": 5,
        }

    class FakeQuery:
        def filter(self, *args, **kwargs):
            return self

        def first(self):
            return FakeSession()

    class FakeDB:
        def query(self, *args, **kwargs):
            return FakeQuery()

        def close(self):
            pass

    monkeypatch.setattr(
        session_runner,
        "SessionLocal",
        lambda: FakeDB(),
    )

    def raise_unexpected_error(session_uid):
        raise RuntimeError("Unexpected status lookup failure")

    monkeypatch.setattr(
        session_runner,
        "get_session_status",
        raise_unexpected_error,
    )

    monkeypatch.setattr(
        session_runner,
        "mark_session_failed",
        lambda session_uid, message: failed_sessions.append(
            (session_uid, message)
        ),
    )

    session_runner.execute_session("session-1", Event())

    assert failed_sessions == [
        ("session-1", "Unexpected status lookup failure")
    ]


def test_execute_session_continues_after_unavailable_website(monkeypatch):
    stop_event = Event()
    check_count = 0
    recorded_results = []

    class FakeSession:
        status = "running"
        agent_type = "website_monitor"
        task_config = {
            "url": "https://example.com",
            "interval_seconds": 5,
        }

    class FakeQuery:
        def filter(self, *args, **kwargs):
            return self

        def first(self):
            return FakeSession()

    class FakeDB:
        def query(self, *args, **kwargs):
            return FakeQuery()

        def close(self):
            pass

    monkeypatch.setattr(
        session_runner,
        "SessionLocal",
        lambda: FakeDB(),
    )

    def fake_get_status(session_uid):
        return "running"

    def fake_check(session_uid, url):
        nonlocal check_count
        check_count += 1

        if check_count == 1:
            recorded_results.append({
                "is_available": False,
                "error_message": "Temporary DNS failure",
            })
        else:
            recorded_results.append({
                "is_available": True,
                "status_code": 200,
            })
            stop_event.set()

        return True

    monkeypatch.setattr(
        session_runner,
        "get_session_status",
        fake_get_status,
    )

    monkeypatch.setattr(
        session_runner,
        "execute_website_monitor_check",
        fake_check,
    )

    monkeypatch.setattr(
        session_runner.time,
        "sleep",
        lambda seconds: None,
    )

    session_runner.execute_session("session-1", stop_event)

    assert check_count == 2
    assert recorded_results[0]["is_available"] is False
    assert recorded_results[1]["is_available"] is True
