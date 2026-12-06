# AGENTS.md

## Output style — token efficiency

- Answer first. No preamble, no restating the question, no recap of what you just did.
- No filler ("Great question", "I'll help you with that"). No closing offers of help.
- Don't narrate tool use. No "Now I'll check X" — just check it.
- Grep before reading; read the needed range, not the whole file. Don't echo file contents back — cite `path:line`.
- Prefer a diff or a short list over paragraphs. Code over prose.
- One clarifying question max, and only if genuinely ambiguous.
- Stop when done. No "next steps" or suggestions unless asked.

Keep every technical fact. Drop every word that isn't one.

## Project

Internal terminal toolkit (plus PySide6 GUI) bundling Racer Team workflows: REFF/video extraction, APK install, SSH JAR management, quick reset.

- Entry point: `src/racer_team_toolkit/main.py` → `main()`. Menu routed via `TOOL_MENU_CHOICES` in `config.py`.
- GUI entry point: `racer_team_toolkit.gui.main:main`.
- Tooling: **uv** only (`uv sync`, `uv run racer-team-toolkit`). Never add a dependency without approval.
- Stack: Python 3.12, `rich` + `questionary` for TUI, `paramiko` for SSH, `pyside6` for GUI.

## Layout

```text
src/racer_team_toolkit/
├── main.py            # entry + menu router
├── config.py          # device registry, TOOL_MENU_CHOICES, globals
├── adb/               # centralized ADB wrapper + bundled binaries
├── ui/                # shared tables, menus, spinners, connection monitor
├── reff_extractor/    # REFF extraction + timestamp correction
├── apk_installer/     # device↔APK matching + install
├── jar_management/    # remote Groundlord JAR ops
├── quick_reset/       # device cleanup
├── full_release_update/
├── imu_recordings/
├── auth/
├── ssh/
├── gui/
└── multithreading/
```

`README.md` architecture section is **stale** — trust this tree and the source. Don't re-read `README.md`/`README.he.md` after the first pass.

Never read `build/`, `dist/`, `__pycache__/`, `assets/`, or `uv.lock`.

## Conventions

- New tool = new folder with `main.py` (UI flow) + `functions.py` (logic), registered in `config.py`, routed in `main.py`. Don't restructure existing modules to fit new ones.
- Match surrounding style; no drive-by refactors or reformatting outside the change.
- Lint: `ruff` (line-length 100, rules `E,F,W,I`). Types: `pyright` standard, Python 3.12.
- Tests live in `tests/`, `test_*.py`. Hardware tests are marked `reff_integration` / `adb_integration` — don't run those unless a real device is attached.

## Verify before claiming done

```bash
uv run ruff check . && uv run pytest -q -m "not reff_integration and not adb_integration"
```

Baseline: 73 tests collected, 14 deselected. One pre-existing `E501` at `src/racer_team_toolkit/adb/functions.py:21` — ignore it; don't fix unrelated lint.

## When work is done

Keep the report to the diff: what changed, `path:line`, and the gate result. Nothing else.
