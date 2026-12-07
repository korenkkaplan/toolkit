"""Install or refresh the toolkit's per-user macOS Finder service."""
import json
import os
import plistlib
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

LABEL = "com.racerteam.toolkit.finder"
domain = f"gui/{os.getuid()}"
service = f"{domain}/{LABEL}"
home = Path.home()
support = home / "Library/Application Support/Racer Team Toolkit"
support.mkdir(parents=True, exist_ok=True)
script = support / "finder_helper.py"
source = (Path(__file__).resolve().parents[1] / "web/finder_helper.py").read_bytes()
plist = home / "Library/LaunchAgents" / (LABEL + ".plist")
plist.parent.mkdir(parents=True, exist_ok=True)
config = plistlib.dumps({
    "Label": LABEL, "ProgramArguments": [sys.executable, str(script)],
    "RunAtLoad": True, "KeepAlive": True, "LimitLoadToSessionType": "Aqua",
    "EnvironmentVariables": {"TOOLKIT_EXPORT_ROOT": str(Path(os.getenv("TOOLKIT_EXPORT_ROOT", home / "Desktop")).expanduser().resolve())},
    "StandardErrorPath": str(home / "Library/Logs/RacerToolkitFinder.log"),
})
changed = not script.exists() or script.read_bytes() != source or not plist.exists() or plist.read_bytes() != config
loaded = subprocess.run(["launchctl", "print", service], capture_output=True).returncode == 0
if changed and loaded:
    subprocess.run(["launchctl", "bootout", service], check=True)
    loaded = False
if changed:
    script.write_bytes(source)
    plist.write_bytes(config)
if not loaded:
    subprocess.run(["launchctl", "bootstrap", domain, str(plist)], check=True)
opener = build_opener(ProxyHandler({}))
for attempt in range(30):
    try:
        with opener.open("http://127.0.0.1:18756/health", timeout=1) as response:
            health = json.load(response)
            if health.get("service") == "toolkit-finder" and health.get("pid"):
                print("Finder service ready.")
                break
    except (OSError, ValueError):
        pass
    time.sleep(0.2)
else:
    sys.exit("Finder service could not start. Check ~/Library/Logs/RacerToolkitFinder.log.")
