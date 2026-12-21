import psutil
from local_agent.app.constants import MAX_PROCESSES_PER_SNAPSHOT
from local_agent.monitoring.process_monitor import (
    ProcessSnapshot,
    collect_process_snapshot,
)


class FakeProcess:
    def __init__(
        self,
        pid: int,
        name: str,
        cpu_percent: float = 2.5,
        memory_rss: int = 1024,
    ):
        self.pid = pid
        self._name = name
        self._cpu_percent = cpu_percent
        self._memory_rss = memory_rss

    def oneshot(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def name(self):
        return self._name

    def status(self):
        return "running"

    def cpu_percent(self, interval=None):
        return self._cpu_percent

    def memory_info(self):
        return type("MemoryInfo", (), {"rss": self._memory_rss})()

    def create_time(self):
        return 1234567890.0


def test_collect_process_snapshot(monkeypatch):
    fake_process = FakeProcess(pid=1234, name="example")

    monkeypatch.setattr(
        psutil,
        "process_iter",
        lambda *args: [fake_process],
    )

    result = collect_process_snapshot()

    assert len(result) == 1
    assert result[0] == {
        "pid": 1234,
        "name": "example",
        "status": "running",
        "cpu_percent": 2.5,
        "memory_rss": 1024,
        "create_time": 1234567890.0,
    }


def test_collect_process_snapshot_skips_inaccessible_processes(monkeypatch):
    class InaccessibleProcess:
        def __init__(self, pid, error):
            self.pid = pid
            self.error = error

        def oneshot(self):
            raise self.error

    inaccessible_processes = [
        FakeProcess(pid=103, name="accessible"),
        InaccessibleProcess(100, psutil.NoSuchProcess(100)),
        InaccessibleProcess(101, psutil.AccessDenied(101)),
        InaccessibleProcess(102, psutil.ZombieProcess(102)),
    ]

    monkeypatch.setattr(
        psutil,
        "process_iter",
        lambda *args: inaccessible_processes,
    )

    result = collect_process_snapshot()

    assert [process["pid"] for process in result] == [103]
    assert result.is_complete is False
    assert result.skipped_process_count == 3


def test_collect_process_snapshot_returns_list():
    result = collect_process_snapshot()

    assert isinstance(result, list)

    if result:
        expected_keys = {
            "pid",
            "name",
            "status",
            "cpu_percent",
            "memory_rss",
            "create_time",
        }
        assert expected_keys.issubset(result[0].keys())

def test_collect_process_snapshot_skips_pid_zero(monkeypatch):
    system_idle_process = FakeProcess(pid=0, name="System Idle Process")
    valid_process = FakeProcess(pid=1234, name="example")

    monkeypatch.setattr(
        psutil,
        "process_iter",
        lambda *args: [system_idle_process, valid_process],
    )

    result = collect_process_snapshot()

    assert len(result) == 1
    assert result[0]["pid"] == 1234


def test_empty_process_collection_is_complete(monkeypatch):
    monkeypatch.setattr(psutil, "process_iter", lambda *args: [])

    result = collect_process_snapshot()

    assert result == []
    assert result.is_complete is True
    assert result.observed_process_count == 0


def test_process_iterator_failure_returns_partial_collection(monkeypatch):
    def failing_process_iter():
        yield FakeProcess(pid=10, name="visible")
        raise OSError("process enumeration interrupted")

    monkeypatch.setattr(psutil, "process_iter", failing_process_iter)

    result = collect_process_snapshot()

    assert [process["pid"] for process in result] == [10]
    assert result.is_complete is False
    assert result.skipped_process_count == 0


def test_exact_backend_limit_is_complete(monkeypatch):
    processes = [
        FakeProcess(pid=index + 1, name=f"process-{index}")
        for index in range(MAX_PROCESSES_PER_SNAPSHOT)
    ]
    monkeypatch.setattr(psutil, "process_iter", lambda *args: processes)

    result = collect_process_snapshot()

    assert len(result) == MAX_PROCESSES_PER_SNAPSHOT
    assert result.observed_process_count == MAX_PROCESSES_PER_SNAPSHOT
    assert result.truncated_process_count == 0
    assert result.is_complete is True


def test_over_limit_selection_is_prioritized_and_deterministic(monkeypatch):
    processes = [
        FakeProcess(
            pid=index + 1,
            name=f"process-{index}",
            cpu_percent=float(index),
            memory_rss=index * 1024,
        )
        for index in range(MAX_PROCESSES_PER_SNAPSHOT + 5)
    ]
    monkeypatch.setattr(psutil, "process_iter", lambda *args: processes)

    first = collect_process_snapshot()
    second = collect_process_snapshot()
    selected_pids = [process["pid"] for process in first]

    assert len(first) == MAX_PROCESSES_PER_SNAPSHOT
    assert first.observed_process_count == MAX_PROCESSES_PER_SNAPSHOT + 5
    assert first.truncated_process_count == 5
    assert first.is_complete is False
    assert selected_pids == [process["pid"] for process in second]
    assert selected_pids == list(
        range(MAX_PROCESSES_PER_SNAPSHOT + 5, 5, -1)
    )


def test_process_snapshot_remains_list_compatible():
    snapshot = ProcessSnapshot(
        [{"pid": 1234}],
        observed_process_count=1,
        skipped_process_count=0,
    )

    assert isinstance(snapshot, list)
    assert snapshot[0]["pid"] == 1234
