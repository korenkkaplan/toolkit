import io
from queue import Queue
from threading import Event, Thread

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from racer_team_toolkit.adb.device_detection import DeviceType, classify_device
from racer_team_toolkit.ui import connection_menu
from racer_team_toolkit.ui.connection_monitor import (
    ConnectionMonitor,
    ConnectionState,
    device_names,
    read_device_snapshot,
)
from racer_team_toolkit.ui.functions import create_menu


class TrackerStream:
    def __init__(self):
        self.chunks = Queue()
        self.buffer = b""
        self.ended = False

    def read(self, size):
        if not self.buffer and not self.ended:
            chunk = self.chunks.get(timeout=3)
            if chunk is None:
                self.ended = True
            else:
                self.buffer = chunk
        result, self.buffer = self.buffer[:size], self.buffer[size:]
        return result

    def close(self):
        pass


class FakeTracker:
    def __init__(self):
        self.stdout = TrackerStream()
        self.returncode = None
        self.terminated = Event()

    def send(self, payload):
        payload = payload.encode()
        self.stdout.chunks.put(f"{len(payload):04x}".encode() + payload)

    def finish(self):
        self.returncode = 0
        self.stdout.chunks.put(None)

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated.set()
        self.finish()

    def wait(self, timeout=None):
        return self.returncode


def test_state_changes_notify_but_identical_results_do_not():
    monitor = ConnectionMonitor()
    notifications = []
    monitor.set_notify(lambda: notifications.append(True))
    monitor._publish(android_names=("Tablet",))
    monitor._publish(android_names=("Tablet",))
    assert len(notifications) == 1
    monitor._publish(android_names=())
    assert len(notifications) == 2
    assert monitor.snapshot() == ConnectionState(android_names=())
    monitor.set_notify(None)
    monitor._publish(android_names=("ISR",))
    assert len(notifications) == 2


def test_live_redraw_keeps_keyboard_selection(monkeypatch):
    monitor = ConnectionMonitor()
    first_render = Event()
    changed_render = Event()
    errors = []
    with create_pipe_input() as pipe:
        with create_app_session(input=pipe, output=DummyOutput()):
            question = create_menu("Select a tool:", ["First", "Second"])

            def rendered(_):
                first_render.set()
                if monitor.snapshot().android_names == ("Tablet",):
                    changed_render.set()

            question.application.after_render += rendered
            monkeypatch.setattr(connection_menu, "create_menu", lambda *args: question)

            def operate():
                try:
                    assert first_render.wait(2)
                    pipe.send_text("\x1b[B")
                    monitor._publish(android_names=("Tablet",))
                    assert changed_render.wait(2)
                    pipe.send_text("\r")
                except BaseException as error:
                    errors.append(error)
                    pipe.send_text("\x03")

            operator = Thread(target=operate, daemon=True)
            operator.start()
            assert connection_menu.select_connected_menu(monitor, ["First", "Second"]) == "Second"
            operator.join(timeout=2)
            assert not errors
            assert monitor._notify is None


def test_header_shows_pending_connected_and_disconnected():
    def text(state):
        return "".join(fragment[1] for fragment in connection_menu.connection_header(state))

    assert text(ConnectionState()) == "● Android: Checking…"
    assert text(ConnectionState(android_names=("Tablet", "ISR"))) == "● Tablet   ● ISR"
    assert text(ConnectionState(android_names=())) == "● No Android devices"
    assert text(ConnectionState(adb_error=True)) == "● ADB unavailable"


def test_frame_parser_handles_fragmented_empty_and_consecutive_snapshots():
    stream = TrackerStream()
    payload = b"ABC\tdevice model:SM-X820\n"
    framed = f"{len(payload):04x}".encode() + payload + b"0000"
    for byte in framed:
        stream.chunks.put(bytes([byte]))
    assert read_device_snapshot(stream) == payload.decode()
    assert read_device_snapshot(stream) == ""
    with pytest.raises(EOFError):
        read_device_snapshot(io.BytesIO(b"0005ab"))
    with pytest.raises(ValueError):
        read_device_snapshot(io.BytesIO(b"oops"))


def test_device_metadata_handles_ready_unauthorized_and_offline():
    assert device_names(
        "A\tdevice product:test model:SM-X820 transport_id:1\n"
        "B\tdevice model:RCPad\nC\tunauthorized\nD\toffline\n"
    ) == ("Tablet", "ISR Controller", "C (unauthorized)", "D (offline)")
    assert device_names("") == ()


def test_dji_rc_plus_2_is_display_only():
    assert classify_device("DJI RC PLUS 2") is DeviceType.UNKNOWN
    assert classify_device("DJI RC PLUS") is DeviceType.RACER
    assert device_names("A\tdevice model:DJI_RC_PLUS_2\n") == ("DJI RC PLUS 2",)


def test_tracker_idle_uses_one_process_and_updates_on_events():
    tracker = FakeTracker()
    connected = Event()
    disconnected = Event()
    starts = []

    def factory():
        starts.append(True)
        return tracker

    monitor = ConnectionMonitor(tracker_factory=factory)

    def changed():
        if monitor.snapshot().android_names:
            connected.set()
        elif monitor.snapshot().android_names == ():
            disconnected.set()

    monitor.set_notify(changed)
    with monitor:
        tracker.send("A\tdevice model:SM-X820\n")
        assert connected.wait(1)
        tracker.send("")
        assert disconnected.wait(1)
        assert len(starts) == 1
    assert tracker.terminated.is_set()
    assert not monitor._thread.is_alive()


def test_tracker_restarts_on_eof_and_recovers_quietly(capsys):
    failed = FakeTracker()
    failed.finish()
    healthy = FakeTracker()
    healthy.send("A\tdevice model:SM-X820\n")
    trackers = iter([failed, healthy])
    unavailable = Event()
    recovered = Event()
    monitor = ConnectionMonitor(tracker_factory=lambda: next(trackers), restart_delay=0.01)

    def changed():
        if monitor.snapshot().adb_error:
            unavailable.set()
        elif monitor.snapshot().android_names:
            recovered.set()

    monitor.set_notify(changed)
    with monitor:
        assert unavailable.wait(1)
        assert recovered.wait(1)
    assert capsys.readouterr().out == ""
    assert healthy.terminated.is_set()


def test_real_tracker_subprocess_is_terminated_on_exit(monkeypatch):
    import subprocess
    import sys

    from racer_team_toolkit.ui import connection_monitor

    real_popen = subprocess.Popen
    children = []
    received = Event()
    monkeypatch.setattr(connection_monitor, "get_adb_executable", lambda: "test-adb")

    def spawn(command, **kwargs):
        assert command == ["test-adb", "track-devices", "-l"]
        child = real_popen(
            [
                sys.executable,
                "-u",
                "-c",
                "import sys,time; sys.stdout.buffer.write(b'0000'); "
                "sys.stdout.buffer.flush(); time.sleep(30)",
            ],
            **kwargs,
        )
        children.append(child)
        return child

    monkeypatch.setattr(connection_monitor.subprocess, "Popen", spawn)
    monitor = ConnectionMonitor()
    monitor.set_notify(received.set)
    with monitor:
        assert received.wait(2)
        assert monitor.snapshot().android_names == ()
        assert children[0].poll() is None
    assert children[0].poll() is not None
    assert not monitor._thread.is_alive()
