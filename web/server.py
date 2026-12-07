"""Local web entry point for the existing recording extractors."""
import json
import hashlib
import html
from datetime import datetime
from urllib.parse import parse_qs, urlsplit, quote
import shutil
import os
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

from racer_team_toolkit.ui.connection_monitor import ConnectionMonitor

ROOT = Path(__file__).parent
LOCK = Lock()
worker = None
log_path = Path("/tmp/toolkit-export.log")


workspace = None
export_root = Path("/data/Desktop")
output_folder = None


def folder(value):
    path = (export_root / value).resolve()
    if not path.is_relative_to(export_root.resolve()) or not path.is_dir():
        raise ValueError("Invalid destination")
    return path


def report_transfer(device, kind, index, count, name, size, expected, speed, failed):
    key = hashlib.sha256((device.serial + kind).encode()).hexdigest()
    path = Path(os.environ["TOOLKIT_QUESTION_DIR"]) / ("progress-" + key + ".json")
    previous_failure = path.exists() and json.loads(path.read_text()).get("failed")
    data = dict(device=device.name, kind=kind, index=index, count=count, name=name,
                size=size, expected=expected, speed=speed, failed=bool(failed or previous_failure))
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data))
    temp.replace(path)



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

    from racer_team_toolkit.reff_extractor import transfer
    transfer.transfer_observer = report_transfer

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


def reserve_export_folder(destination, mode, videos, zone):
    prefix = "Reff"
    if mode == "device":
        prefix = "Reff_and_videos" if videos else "Reff_only"
    name = f"{prefix}_{datetime.now(ZoneInfo(zone)):%d-%m-%Y}"
    number = 1
    while True:
        candidate = destination / (name if number == 1 else f"{name}_{number}")
        try:
            candidate.mkdir()
            return candidate
        except FileExistsError:
            number += 1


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
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        if url.path == "/folders":
            try:
                base = folder(query.get("path", [""])[0])
                children = sorted(str(p.relative_to(export_root)) for p in base.iterdir()
                                  if p.is_dir() and not p.is_symlink() and not p.name.startswith("."))
                return self.reply(200, {"folders": children})
            except (ValueError, OSError):
                return self.reply(400, {})
        if url.path == "/output":
            if output_folder is None or not output_folder.is_dir():
                return self.reply(404, {})
            files = [str(p.relative_to(output_folder)) for p in output_folder.rglob("*")
                     if p.is_file() and not p.is_symlink() and not p.name.startswith(".")]
            wanted = query.get("file", [None])[0]
            if wanted is not None:
                if wanted not in files:
                    return self.reply(404, {})
                with (output_folder / wanted).open("rb") as stream:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(Path(wanted).name))
                    self.end_headers()
                    shutil.copyfileobj(stream, self.wfile)
                return
            links = "".join('<li><a href="?file=' + quote(f, safe="") + '">' + html.escape(f) + '</a></li>' for f in sorted(files))
            return self.reply(200, ("<!doctype html><meta charset=utf-8><title>Export folder</title><h1>"
                                    + html.escape(output_folder.name) + "</h1><ul>" + links + "</ul>").encode(), "text/html; charset=utf-8")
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
            transfers = [json.loads(p.read_text()) for p in sorted(Path(workspace.name).glob("progress-*.json"))] if workspace else []
            saved = getattr(worker, "saved_count", None) if worker else None
            if code is not None and saved is None and output_folder:
                saved = sum(1 for f in output_folder.rglob("*") if f.is_file() and not f.name.startswith("."))
                worker.saved_count = saved
        from racer_team_toolkit.config import DEVICE_TYPE_CONFIGS
        supported = {cfg.name for cfg in DEVICE_TYPE_CONFIGS.values()}
        sources = [name for name in snap.android_names or () if name in supported]
        self.reply(200, dict(sources=sources, transfers=transfers, saved=saved, output=str(output_folder.relative_to(export_root)) if output_folder else "", devices=snap.android_names or [], error=snap.adb_error,
                             running=running, job_id=getattr(worker, 'job_id', None),
                             code=2 if code == -signal.SIGTERM else code, question=pending))

    def do_POST(self):
        global worker, workspace, output_folder
        if not self.local_host() or self.headers.get("Origin") != "http://" + self.headers["Host"]:
            return self.reply(403, {})
        if self.path in ("/finder/choose", "/finder/open"):
            helper = HTTPConnection("127.0.0.1", 18756, timeout=300)
            try:
                helper.request("POST", self.path.removeprefix("/finder"),
                               headers={"Origin": self.headers["Origin"]})
                response = helper.getresponse()
                data = json.loads(response.read(8192))
                return self.reply(response.status, data)
            except (OSError, ValueError):
                return self.reply(503, {"error": "helper_offline"})
            finally:
                helper.close()
        if self.path == "/cancel":
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 512:
                    raise ValueError
                job_id = json.loads(self.rfile.read(size))["job_id"]
            except (ValueError, KeyError, TypeError):
                return self.reply(400, {})
            with LOCK:
                if not worker or worker.poll() is not None or worker.job_id != job_id:
                    return self.reply(409, {})
                try:
                    os.killpg(worker.pid, signal.SIGTERM)
                except ProcessLookupError:
                    return self.reply(409, {})
            return self.reply(202, {"cancelled": True})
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
            if not 0 < size <= 8192:
                raise ValueError
            opts = json.loads(self.rfile.read(size))
            mode, videos = opts["mode"], opts["videos"]
            action = opts.get("transfer", "copy")  # Older clients never opted into device deletion.
            if action not in ("copy", "move"):
                raise ValueError
            zone = opts.get("timezone", "UTC")
            destination = folder(opts.get("destination", ""))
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
            try:
                output_folder = reserve_export_folder(destination, mode, videos, zone)
            except OSError:
                return self.reply(400, {"error":"Destination is not writable"})
            env = dict(os.environ, RACER_TOOLKIT_STATUS="production" if action == "move" else "development",
                       TOOLKIT_WEB_MOVE="1" if action == "move" else "0", TOOLKIT_EXPORT_DIR=str(destination), TOOLKIT_RUN_FOLDER=str(output_folder), TZ=zone, TOOLKIT_QUESTION_DIR=workspace.name)
            with log_path.open("wb") as out:
                worker = subprocess.Popen([sys.executable, "-u", __file__, mode, str(int(videos))],
                                          stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.PIPE, env=env, start_new_session=True)
                worker.job_id = uuid4().hex
        self.reply(202, {"started":True})


if __name__ == "__main__":
    if len(sys.argv) == 3:
        extract(sys.argv[1], sys.argv[2] == "1")
        if (Path(os.environ["TOOLKIT_QUESTION_DIR"]) / "move-error").exists():
            raise SystemExit(1)
    else:
        with ConnectionMonitor() as monitor:
            server = ThreadingHTTPServer((os.getenv("TOOLKIT_BIND", "127.0.0.1"), 8080), Handler)
            server.monitor = monitor
            server.serve_forever()
