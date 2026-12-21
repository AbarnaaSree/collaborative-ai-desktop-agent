import heapq

import psutil

from local_agent.app.constants import MAX_PROCESSES_PER_SNAPSHOT


class ProcessSnapshot(list[dict]):
    """List-compatible process data with collection completeness metadata."""

    def __init__(
        self,
        processes: list[dict],
        *,
        observed_process_count: int,
        skipped_process_count: int,
        enumeration_failed: bool = False,
    ):
        super().__init__(processes)
        self.observed_process_count = observed_process_count
        self.skipped_process_count = skipped_process_count
        self.truncated_process_count = max(
            0, observed_process_count - len(processes)
        )
        self.is_complete = (
            skipped_process_count == 0
            and self.truncated_process_count == 0
            and not enumeration_failed
        )


def _priority(process: dict) -> tuple[float, int, int]:
    """Rank by CPU use, then resident memory, then lower PID for stable ties."""
    return (
        process["cpu_percent"],
        process["memory_rss"],
        -process["pid"],
    )


def collect_process_snapshot() -> ProcessSnapshot:
    """Collect up to 2,000 accessible processes.

    If the system has more accessible processes than fit in one backend request,
    retain the processes using the most CPU, then RSS memory, with PID as the
    deterministic tie-breaker. The returned list carries metadata indicating
    skipped or truncated process data.
    """
    selected: list[tuple[tuple[float, int, int], dict]] = []
    observed_process_count = 0
    skipped_process_count = 0
    enumeration_failed = False

    try:
        process_iterator = psutil.process_iter()
    except Exception:
        return ProcessSnapshot(
            [],
            observed_process_count=0,
            skipped_process_count=0,
            enumeration_failed=True,
        )

    try:
        for process in process_iterator:
            try:
                pid = getattr(process, "pid", 0)
                if pid <= 0:
                    continue

                with process.oneshot():
                    memory_info = process.memory_info()
                    process_data = {
                        "pid": pid,
                        "name": process.name() or "Unknown",
                        "status": process.status() or "unknown",
                        "cpu_percent": process.cpu_percent(interval=None),
                        "memory_rss": memory_info.rss if memory_info else 0,
                        "create_time": process.create_time(),
                    }

                observed_process_count += 1
                item = (_priority(process_data), process_data)
                if len(selected) < MAX_PROCESSES_PER_SNAPSHOT:
                    heapq.heappush(selected, item)
                elif item[0] > selected[0][0]:
                    heapq.heapreplace(selected, item)

            except (
                psutil.NoSuchProcess,
                psutil.AccessDenied,
                psutil.ZombieProcess,
            ):
                skipped_process_count += 1
            except Exception:
                skipped_process_count += 1
    except Exception:
        enumeration_failed = True

    processes = [item[1] for item in selected]
    processes.sort(
        key=lambda process: (
            -process["cpu_percent"],
            -process["memory_rss"],
            process["pid"],
        )
    )
    return ProcessSnapshot(
        processes,
        observed_process_count=observed_process_count,
        skipped_process_count=skipped_process_count,
        enumeration_failed=enumeration_failed,
    )
