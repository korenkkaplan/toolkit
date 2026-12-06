"""Local web entry point for the existing recording extractors."""
import json
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

from racer_team_toolkit.ui.connection_monitor import ConnectionMonitor

ROOT = Path(__file__).parent
LOCK = Lock()
worker = None
log_path = Path("/tmp/toolkit-export.log")


workspace = None


def question(kind, choices):
    """Publish one question atomically and wait for its validated browser answer."""
    path = Path(os.environ["TOOLKIT_QUESTION_DIR"]) / "question.json"
    payload = {"id": uuid4().hex, "kind": kind, "choices": list(choices)}
    staging = path.with_suffix(".tmp")
    staging.write_text(json.dumps(payload))
    staging.replace(path)
    answer = sys.stdin.readline()
    if not answer:
        raise SystemExit(2)
    index = json.loads(answer)
    if index is None:
        raise SystemExit(2)
    return payload["choices"][index]


def extract(mode, include_videos):
    from racer_team_toolkit.reff_extractor import custom_naming, time_adjustment_functions

    def choose_name(message, choices):
        return question("name", choices)

    def approve_correction():
        return question("clock", ["skip", "apply"]) == "apply"

    custom_naming.select_menu = choose_name
    time_adjustment_functions.ask_apply_time_corrections = approve_correction
    if mode == "device":
        from racer_team_toolkit.device_extractor.functions import extract_by_device
        extract_by_device(include_videos=include_videos)
    else:
        from racer_team_toolkit.reff_extractor.extraction import run_extraction
        run_extraction(include_videos=include_videos)


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, data, mime="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def local_host(self):
        return self.headers.get("Host") in {"localhost:8080", "127.0.0.1:8080"}

    def do_GET(self):
        if not self.local_host():
            return self.reply(403, {})
        if self.path == "/":
            return self.reply(200, (ROOT / "index.html").read_bytes(), "text/html; charset=utf-8")
        if self.path == "/reset/devices":
            from racer_team_toolkit.adb import get_connected_android_devices
            return self.reply(200, [{"serial": d.serial, "name": d.name} for d in get_connected_android_devices()])
        if self.path != "/state":
            return self.reply(404, {})
        snap = self.server.monitor.snapshot()
        with LOCK:
            code = worker.poll() if worker else None
            running = worker is not None and code is None
            path = Path(workspace.name) / "question.json" if workspace else None
            pending = json.loads(path.read_text()) if running and path and path.exists() else None
        self.reply(200, dict(devices=snap.android_names or [], error=snap.adb_error,
                             running=running, code=code, question=pending))

    def do_POST(self):
        global worker, workspace
        if not self.local_host() or self.headers.get("Origin") != "http://" + self.headers["Host"]:
            return self.reply(403, {})
        if self.path == "/answer":
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 512:
                    raise ValueError
                answer = json.loads(self.rfile.read(size))
                with LOCK:
                    path = Path(workspace.name) / "question.json" if workspace else None
                    if not path or not path.exists() or worker.poll() is not None:
                        return self.reply(409, {})
                    pending = json.loads(path.read_text())
                    if pending["id"] != answer["id"]:
                        return self.reply(409, {})
                    index = answer["index"]
                    if index is not None and (type(index) is not int or not 0 <= index < len(pending["choices"])):
                        raise ValueError
                    path.unlink()
                    worker.stdin.write((json.dumps(index) + "\n").encode())
                    worker.stdin.flush()
            except (KeyError, ValueError, TypeError, BrokenPipeError):
                return self.reply(400, {})
            return self.reply(200, {"ok": True})
        if self.path == "/reset":
            from racer_team_toolkit.adb import get_connected_android_devices
            from racer_team_toolkit.quick_reset.functions import reset_devices
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 8192:
                    raise ValueError
                plan = json.loads(self.rfile.read(size))
                if not isinstance(plan, dict) or not plan or any(
                    not isinstance(v, list) or not v or not set(v) <= {"reff","videos"} for v in plan.values()
                ):
                    raise ValueError
            except (ValueError, TypeError):
                return self.reply(400, {"error":"Invalid cleanup scope"})
            with LOCK:
                if worker and worker.poll() is None:
                    return self.reply(409, {"error":"Export in progress"})
                devices = [d for d in get_connected_android_devices() if d.serial in plan]
                if {d.serial for d in devices} != set(plan):
                    return self.reply(409, {"error":"Device selection changed"})
                results = reset_devices(devices, {k:set(v) for k,v in plan.items()})
                return self.reply(200, {"ok": all(r.succeeded for r in results)})
        if self.path != "/extract":
            return self.reply(404, {})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size < 256:
                raise ValueError
            opts = json.loads(self.rfile.read(size))
            mode, videos = opts["mode"], opts["videos"]
            zone = opts.get("timezone", "UTC")
            ZoneInfo(zone)
            if mode not in ("flight", "device") or type(videos) is not bool:
                raise ValueError
        except (KeyError, ValueError, TypeError, ZoneInfoNotFoundError):
            return self.reply(400, {"error":"Invalid export options"})
        with LOCK:
            if worker and worker.poll() is None:
                return self.reply(409, {"error":"An export is already running"})
            if not self.server.monitor.snapshot().android_names:
                return self.reply(409, {"error":"Attach an authorized Android device"})
            if workspace:
                workspace.cleanup()
            workspace = TemporaryDirectory()
            env = dict(os.environ, TZ=zone, TOOLKIT_QUESTION_DIR=workspace.name)
            with log_path.open("wb") as out:
                worker = subprocess.Popen([sys.executable, "-u", __file__, mode, str(int(videos))],
                                          stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.PIPE, env=env)
        self.reply(202, {"started":True})


if __name__ == "__main__":
    if len(sys.argv) == 3:
        extract(sys.argv[1], sys.argv[2] == "1")
    else:
        with ConnectionMonitor() as monitor:
            server = ThreadingHTTPServer((os.getenv("TOOLKIT_BIND", "127.0.0.1"), 8080), Handler)
            server.monitor = monitor
            server.serve_forever()
