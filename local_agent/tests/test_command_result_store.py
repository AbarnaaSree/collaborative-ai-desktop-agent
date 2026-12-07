
from local_agent.app.command_result_store import CommandResultStore


def test_command_result_survives_store_restart(tmp_path):
    database = tmp_path / "commands.sqlite3"

    first_store = CommandResultStore(database)
    assert first_store.begin_command("command-1") is True

    first_store.save_result(
        "command-1",
        "succeeded",
        "Process stopped successfully.",
    )

    second_store = CommandResultStore(database)

    assert second_store.get_pending_results() == [
        {
            "command_uid": "command-1",
            "status": "succeeded",
            "result_message": "Process stopped successfully.",
        }
    ]


def test_duplicate_command_is_not_started_again(tmp_path):
    store = CommandResultStore(tmp_path / "commands.sqlite3")

    assert store.begin_command("command-2") is True
    assert store.begin_command("command-2") is False


def test_interrupted_command_is_not_reexecuted(tmp_path):
    database = tmp_path / "commands.sqlite3"

    first_store = CommandResultStore(database)
    first_store.begin_command("command-3")

    restarted_store = CommandResultStore(database)
    restarted_store.recover_interrupted_commands()

    assert restarted_store.begin_command("command-3") is False

    results = restarted_store.get_pending_results()

    assert len(results) == 1
    assert results[0]["status"] == "failed"
    assert "could not be confirmed safely" in results[0]["result_message"]


def test_acknowledged_result_is_removed(tmp_path):
    store = CommandResultStore(tmp_path / "commands.sqlite3")

    store.begin_command("command-4")
    store.save_result("command-4", "failed", "Access denied.")

    store.acknowledge_result("command-4")

    assert store.get_pending_results() == []
