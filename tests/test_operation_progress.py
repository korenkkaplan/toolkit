"""Persistent timers, ordered rows, and quiet background rendering."""

from io import StringIO
from threading import get_ident

import pytest
from rich.console import Console

from racer_team_toolkit.ssh import functions as ssh_functions
from racer_team_toolkit.ui.operation_progress import (
    OperationTable,
    OperationUpdate,
    apk_status_update,
    run_with_operation_table,
)


def test_timer_spans_steps_and_freezes_only_on_final_result():
    table = OperationTable("Updates", [("apk:T", "APK", "Tablet"), ("apk:I", "APK", "ISR")])
    table.update(OperationUpdate("apk:T", "Checking", timestamp=10))
    table.update(OperationUpdate("apk:I", "Uploading", timestamp=11))
    table.update(OperationUpdate("apk:T", "Installing", timestamp=13))
    table.update(OperationUpdate("apk:T", "✓ Permissions granted", timestamp=16))
    assert table.rows["apk:T"].started == 10
    assert table.rows["apk:T"].finished is None
    table.update(OperationUpdate("apk:T", "Completed", "success", timestamp=19))
    table.update(OperationUpdate("apk:T", "Stale event", timestamp=22))
    stream = StringIO()
    Console(file=stream, width=90).print(table.render(now=30))
    assert "00:00:09" in stream.getvalue()
    assert "00:00:19" in stream.getvalue()
    assert list(table.rows) == ["apk:T", "apk:I"]
    assert table.rows["apk:T"].message == "Completed"
    assert apk_status_update("T", "✓ Permissions granted").state == "running"
    assert apk_status_update("T", "✓ Completed with warnings").state == "warning"


@pytest.mark.parametrize("terminal", [False, True])
def test_only_calling_thread_renders_and_non_tty_has_one_snapshot(monkeypatch, terminal):
    caller = get_ident()
    stream = StringIO()
    console = Console(file=stream, force_terminal=terminal, width=85)
    original = console.print

    def checked_print(*args, **kwargs):
        assert get_ident() == caller
        return original(*args, **kwargs)

    monkeypatch.setattr(console, "print", checked_print)

    def operation(report):
        assert get_ident() != caller
        report(OperationUpdate("apk:I", "Step 50%"))
        report(OperationUpdate("apk:T", "Installing"))
        report(OperationUpdate("apk:I", "Completed", "success"))
        report(OperationUpdate("apk:T", "Completed", "success"))
        return 42

    assert (
        run_with_operation_table(
            "Install Progress",
            [("apk:T", "APK", "Tablet"), ("apk:I", "APK", "ISR")],
            operation,
            console,
        )
        == 42
    )
    if not terminal:
        assert stream.getvalue().count("Install Progress") == 1
        assert stream.getvalue().index("Tablet") < stream.getvalue().index("ISR")
        assert "Step 50%" not in stream.getvalue()


def test_ssh_error_is_sent_to_callback(capsys):
    messages = []
    assert ssh_functions.connect_to_server(password=None, status_callback=messages.append) is None
    assert "SSH_PASSWORD" in messages[0]
    assert capsys.readouterr().out == ""
