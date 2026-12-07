"""Run on macOS alongside the Docker toolkit: python3 web/finder_helper.py."""
import json
import os
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(os.getenv("TOOLKIT_EXPORT_ROOT", str(Path.home() / "Desktop"))).resolve()
ORIGINS = {"http://localhost:8080", "http://127.0.0.1:8080"}
PICK = """on run argv
set base to (POSIX file (item 1 of argv)) as alias
activate
return POSIX path of (choose folder with prompt "Choose an export destination" default location base)
end run"""


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, data):
        self.send_response(status)
        origin = self.headers.get("Origin")
        if origin in ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_GET(self):
        if self.path == "/health" and self.headers.get("Host") == "127.0.0.1:18756":
            return self.reply(200, {"service": "toolkit-finder", "pid": os.getpid()})
        return self.reply(404, {})

    def do_POST(self):
        origin = self.headers.get("Origin")
        if origin not in ORIGINS or self.headers.get("Host") != "127.0.0.1:18756":
            return self.reply(403, {})
        try:
            if self.path == "/choose":
                result = subprocess.run(["/usr/bin/osascript", "-", str(ROOT)], input=PICK,
                                        capture_output=True, text=True)
                if result.returncode:
                    if "(-128)" in result.stderr:
                        return self.reply(200, {"cancelled": True})
                    return self.reply(500, {"error": "picker", "detail": result.stderr.strip()[:500]})
                chosen = Path(result.stdout.rstrip("\n")).resolve()
                if not chosen.is_relative_to(ROOT):
                    return self.reply(400, {"error": "outside"})
                return self.reply(200, {"path": "" if chosen == ROOT else str(chosen.relative_to(ROOT))})
            if self.path == "/open":
                with urlopen(origin + "/state", timeout=5) as response:
                    state = json.load(response)
                if state["running"] or not state["output"] or not state["saved"]:
                    return self.reply(409, {"error": "unavailable"})
                path = (ROOT / state["output"]).resolve()
                if not path.is_relative_to(ROOT) or not path.is_dir():
                    return self.reply(404, {"error": "unavailable"})
                subprocess.run(["/usr/bin/open", "-a", "Finder", str(path)], check=True)
                return self.reply(200, {"ok": True})
            self.reply(404, {})
        except (OSError, ValueError, subprocess.SubprocessError, KeyError):
            self.reply(500, {"error": "unavailable"})


if __name__ == "__main__":
    print("Toolkit Finder helper ready. Leave this terminal open.", flush=True)
    ThreadingHTTPServer(("127.0.0.1", 18756), Handler).serve_forever()
