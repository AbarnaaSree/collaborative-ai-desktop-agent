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

def test_execute_session_marks_failed_on_unsafe_dns_resolution(monkeypatch):
    failed_sessions = []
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

    monkeypatch.setattr(
        session_runner,
        "get_session_status",
        lambda session_uid: "running",
    )

    def fake_check(session_uid, url):
        nonlocal check_count
        check_count += 1
        raise ValueError(
            "Website hostname resolves to a private or non-public IP"
        )

    monkeypatch.setattr(
        session_runner,
        "execute_website_monitor_check",
        fake_check,
    )

    monkeypatch.setattr(
        session_runner,
        "mark_session_failed",
        lambda session_uid, message: failed_sessions.append(
            (session_uid, message)
        ),
    )

    session_runner.execute_session("session-1", Event())

    assert check_count == 1
    assert failed_sessions == [
        (
            "session-1",
            "Website hostname resolves to a private or non-public IP",
        )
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

from types import SimpleNamespace


def make_process(
    pid,
    name="python.exe",
    create_time=1000.0,
    status="running",
    cpu_percent=10.0,
    memory_rss=1024,
    health_status="healthy",
    health_reasons=None,
):
    return SimpleNamespace(
        pid=pid,
        name=name,
        create_time=create_time,
        status=status,
        cpu_percent=cpu_percent,
        memory_rss=memory_rss,
        health_status=health_status,
        health_reasons=health_reasons or [],
    )
def test_compare_process_data_detects_new_process():
    previous = []
    current = [make_process(101)]

    events = session_runner.compare_process_data(
        previous,
        current,
        {},
    )

    assert len(events) == 1
    assert events[0]["event_type"] == "process_started"
    assert events[0]["pid"] == 101


def test_compare_process_data_detects_terminated_process():
    previous = [make_process(101)]
    current = []

    events = session_runner.compare_process_data(
        previous,
        current,
        {},
    )

    assert len(events) == 1
    assert events[0]["event_type"] == "process_terminated"
    assert events[0]["pid"] == 101


def test_incomplete_snapshots_do_not_create_false_start_or_termination_events():
    started_from_partial_baseline = session_runner.compare_process_data(
        [],
        [make_process(101)],
        {},
        previous_snapshot_complete=False,
    )
    terminated_from_partial_current = session_runner.compare_process_data(
        [make_process(101)],
        [],
        {},
        current_snapshot_complete=False,
    )

    assert started_from_partial_baseline == []
    assert terminated_from_partial_current == []

def test_compare_process_data_detects_resource_changes():
    previous = [
        make_process(101, cpu_percent=10.0, memory_rss=1024)
    ]
    current = [
        make_process(101, cpu_percent=25.0, memory_rss=2048)
    ]

    events = session_runner.compare_process_data(
        previous,
        current,
        {},
    )

    assert len(events) == 1
    assert events[0]["event_type"] == "process_changed"

    changes = events[0]["current_data"]["changes"]

    assert changes["cpu_percent"] == {
        "previous": 10.0,
        "current": 25.0,
    }
    assert changes["memory_rss"] == {
        "previous": 1024,
        "current": 2048,
    }


def test_compare_process_data_detects_health_changes():
    previous = [
        make_process(101, health_status="healthy")
    ]
    current = [
        make_process(
            101,
            health_status="warning",
            health_reasons=["High CPU usage"],
        )
    ]

    events = session_runner.compare_process_data(
        previous,
        current,
        {},
    )

    assert len(events) == 1
    assert events[0]["event_type"] == "process_changed"

    changes = events[0]["current_data"]["changes"]

    assert changes["health_status"]["current"] == "warning"
    assert changes["health_reasons"]["current"] == ["High CPU usage"]

def test_compare_process_data_respects_disabled_tracking_flags():
    previous = [
        make_process(101, cpu_percent=10.0, memory_rss=1024)
    ]
    current = [
        make_process(101, cpu_percent=25.0, memory_rss=2048),
        make_process(102),
    ]

    config = {
        "track_new_processes": False,
        "track_terminated_processes": False,
        "monitor_cpu": False,
        "monitor_memory": False,
        "monitor_health": False,
    }

    events = session_runner.compare_process_data(
        previous,
        current,
        config,
    )

    assert events == []


def test_compare_process_data_respects_disabled_new_process_tracking():
    events = session_runner.compare_process_data(
        [],
        [make_process(101)],
        {"track_new_processes": False},
    )

    assert events == []


def test_compare_process_data_respects_disabled_terminated_process_tracking():
    events = session_runner.compare_process_data(
        [make_process(101)],
        [],
        {"track_terminated_processes": False},
    )

    assert events == []


def test_compare_process_data_respects_disabled_cpu_monitoring():
    previous = [make_process(101, cpu_percent=10.0)]
    current = [make_process(101, cpu_percent=25.0)]

    events = session_runner.compare_process_data(
        previous,
        current,
        {"monitor_cpu": False},
    )

    assert events == []


def test_compare_process_data_respects_disabled_memory_monitoring():
    previous = [make_process(101, memory_rss=1024)]
    current = [make_process(101, memory_rss=2048)]

    events = session_runner.compare_process_data(
        previous,
        current,
        {"monitor_memory": False},
    )

    assert events == []


def test_compare_process_data_respects_disabled_health_monitoring():
    previous = [make_process(101, health_status="healthy")]
    current = [
        make_process(
            101,
            health_status="warning",
            health_reasons=["High CPU usage"],
        )
    ]

    events = session_runner.compare_process_data(
        previous,
        current,
        {"monitor_health": False},
    )

    assert events == []

def test_compare_process_data_detects_pid_reuse():
    previous = [
        make_process(101, create_time=1000.0)
    ]
    current = [
        make_process(101, create_time=2000.0)
    ]

    events = session_runner.compare_process_data(
        previous,
        current,
        {},
    )

    event_types = [event["event_type"] for event in events]

    assert event_types.count("process_started") == 1
    assert event_types.count("process_terminated") == 1

def test_execute_session_releases_lease_after_normal_exit(monkeypatch):
    heartbeat_stop_event = Event()
    lease_lost_event = Event()
    heartbeat_joined = []

    released = []
    executed = []

    class FakeThread:
        def join(self, timeout=None):
            heartbeat_joined.append(True)

    class FakeDB:
        def close(self):
            pass

    def fake_start_heartbeat(session_uid, worker_id, token):
        executed.append("heartbeat_started")
        return (
            heartbeat_stop_event,
            lease_lost_event,
            FakeThread(),
        )

    def fake_execute_body(
        session_uid,
        stop_event,
        worker_id,
        token,
        lease_event,
    ):
        executed.append("execution_started")
        assert lease_event is lease_lost_event

    def fake_release(db, session_uid, worker_id, token):
        released.append((session_uid, worker_id, token))
        return True

    monkeypatch.setattr(
        session_runner,
        "_start_lease_heartbeat",
        fake_start_heartbeat,
    )
    monkeypatch.setattr(
        session_runner,
        "_execute_session_body",
        fake_execute_body,
    )
    monkeypatch.setattr(
        session_runner,
        "SessionLocal",
        lambda: FakeDB(),
    )
    monkeypatch.setattr(
        session_runner,
        "release_session",
        fake_release,
    )

    session_runner.execute_session(
        "session-1",
        Event(),
        "worker-1",
        "token-1",
    )

    assert executed == ["heartbeat_started", "execution_started"]
    assert heartbeat_stop_event.is_set()
    assert heartbeat_joined == [True]
    assert released == [("session-1", "worker-1", "token-1")]


def test_execute_session_releases_lease_after_execution_error(monkeypatch):
    heartbeat_stop_event = Event()
    lease_lost_event = Event()
    released = []

    class FakeThread:
        def join(self, timeout=None):
            pass

    class FakeDB:
        def close(self):
            pass

    monkeypatch.setattr(
        session_runner,
        "_start_lease_heartbeat",
        lambda *args: (
            heartbeat_stop_event,
            lease_lost_event,
            FakeThread(),
        ),
    )

    def fake_execute_body(*args):
        raise RuntimeError("Simulated execution failure")

    monkeypatch.setattr(
        session_runner,
        "_execute_session_body",
        fake_execute_body,
    )
    monkeypatch.setattr(
        session_runner,
        "SessionLocal",
        lambda: FakeDB(),
    )
    monkeypatch.setattr(
        session_runner,
        "release_session",
        lambda db, uid, worker, token: released.append(
            (uid, worker, token)
        ),
    )

    try:
        session_runner.execute_session(
            "session-2",
            Event(),
            "worker-2",
            "token-2",
        )
        assert False, "Expected RuntimeError was not raised"
    except RuntimeError as error:
        assert str(error) == "Simulated execution failure"

    assert heartbeat_stop_event.is_set()
    assert released == [("session-2", "worker-2", "token-2")]


def test_lease_heartbeat_stops_when_renewal_fails(monkeypatch):
    class FakeEvent:
        def __init__(self):
            self.value = False

        def wait(self, timeout=None):
            return False

        def set(self):
            self.value = True

        def is_set(self):
            return self.value

    class FakeDB:
        def close(self):
            pass

    monkeypatch.setattr(session_runner, "Event", FakeEvent)
    monkeypatch.setattr(
        session_runner,
        "SessionLocal",
        lambda: FakeDB(),
    )
    monkeypatch.setattr(
        session_runner,
        "renew_lease",
        lambda *args: False,
    )

    stop_event, lease_lost_event, thread = (
        session_runner._start_lease_heartbeat(
            "session-3",
            "worker-3",
            "token-3",
        )
    )

    thread.join(timeout=2)

    assert not thread.is_alive()
    assert lease_lost_event.is_set()

    stop_event.set()
