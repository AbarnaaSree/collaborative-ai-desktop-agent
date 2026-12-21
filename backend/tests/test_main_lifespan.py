import asyncio
from contextlib import nullcontext

import pytest

from app.main import app, lifespan
from app import main


def test_lifespan_restores_sessions_and_stops_workers(monkeypatch):
    started_sessions = []
    shutdown_calls = []

    async def fake_monitor_agents():
        await asyncio.Event().wait()

    monkeypatch.setattr(
        main,
        "monitor_agents",
        fake_monitor_agents,
    )

    monkeypatch.setattr(
        main,
        "get_running_monitor_sessions",
        lambda: [
            "website-session-1",
            "process-session-1",
        ],
    )

    monkeypatch.setattr(
        main.session_worker_manager,
        "start",
        lambda session_uid: started_sessions.append(session_uid),
    )

    monkeypatch.setattr(
        main.session_worker_manager,
        "stop_all_and_wait",
        lambda timeout: shutdown_calls.append(("stopped", timeout)),
    )

    async def run_lifespan():
        async with lifespan(app):
            # Startup recovery should have started both sessions.
            assert started_sessions == [
                "website-session-1",
                "process-session-1",
            ]

        # Shutdown should clean up the workers.
        assert shutdown_calls[0][0] == "stopped"

    asyncio.run(run_lifespan())

def test_lifespan_starts_no_workers_when_no_sessions_exist(monkeypatch):
    started_sessions = []
    shutdown_calls = []

    async def fake_monitor_agents():
        await asyncio.Event().wait()

    monkeypatch.setattr(
        main,
        "monitor_agents",
        fake_monitor_agents,
    )

    monkeypatch.setattr(
        main,
        "get_running_monitor_sessions",
        lambda: [],
    )

    monkeypatch.setattr(
        main.session_worker_manager,
        "start",
        lambda session_uid: started_sessions.append(session_uid),
    )

    monkeypatch.setattr(
        main.session_worker_manager,
        "stop_all_and_wait",
        lambda timeout: shutdown_calls.append(("stopped", timeout)),
    )

    async def run_lifespan():
        async with lifespan(app):
            assert started_sessions == []

        assert shutdown_calls[0][0] == "stopped"

    asyncio.run(run_lifespan())

def test_lifespan_continues_recovery_when_one_worker_fails(monkeypatch):
    started_sessions = []
    shutdown_calls = []

    async def fake_monitor_agents():
        await asyncio.Event().wait()

    def fake_start(session_uid):
        if session_uid == "session-1":
            raise RuntimeError("Worker startup failed")

        started_sessions.append(session_uid)

    monkeypatch.setattr(main, "monitor_agents", fake_monitor_agents)

    monkeypatch.setattr(
        main,
        "get_running_monitor_sessions",
        lambda: ["session-1", "session-2"],
    )

    monkeypatch.setattr(
        main.session_worker_manager,
        "start",
        fake_start,
    )

    monkeypatch.setattr(
        main.session_worker_manager,
        "stop_all_and_wait",
        lambda timeout: shutdown_calls.append(("stopped", timeout)),
    )

    async def run_lifespan():
        async with lifespan(app):
            assert started_sessions == ["session-2"]

        assert shutdown_calls[0][0] == "stopped"

    asyncio.run(run_lifespan())


def test_lifespan_startup_failure_cleans_created_tasks_and_workers(monkeypatch):
    monitor_started = asyncio.Event()
    monitor_stopped = asyncio.Event()
    shutdown_calls = []

    async def fake_monitor_agents():
        monitor_started.set()
        try:
            await asyncio.Event().wait()
        finally:
            monitor_stopped.set()

    async def failed_initial_recovery():
        await asyncio.sleep(0)
        assert monitor_started.is_set()
        raise RuntimeError("initial recovery failed")

    monkeypatch.setattr(main, "monitor_agents", fake_monitor_agents)
    monkeypatch.setattr(main, "SessionLocal", lambda: nullcontext(object()))
    monkeypatch.setattr(main, "seed_capabilities", lambda db: None)
    monkeypatch.setattr(
        main,
        "recover_running_sessions_once",
        failed_initial_recovery,
    )
    monkeypatch.setattr(
        main.session_worker_manager,
        "stop_all_and_wait",
        lambda timeout: shutdown_calls.append(timeout),
    )

    async def run_lifespan():
        with pytest.raises(RuntimeError, match="initial recovery failed"):
            async with lifespan(app):
                pytest.fail("startup should fail before lifespan yields")

        assert monitor_stopped.is_set()
        assert shutdown_calls
        assert app.state.startup_complete is False

    asyncio.run(run_lifespan())
