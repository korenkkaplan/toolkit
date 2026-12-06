import platform
import shutil
import subprocess
from pathlib import Path

APP_NAME = "Toolkit"
SPEC_FILE = "racer-team-toolkit.spec"


def main() -> None:
    # 1. Build the executable using your .spec file
    subprocess.run(
        ["uv", "run", "pyinstaller", "--clean", "--noconfirm", SPEC_FILE],
        check=True,
    )

    # 2. Find the built file (.exe on Windows, no extension on macOS)
    ext = ".exe" if platform.system() == "Windows" else ""
    built_file = Path("dist") / f"{APP_NAME}{ext}"

    if not built_file.exists():
        raise FileNotFoundError(
            f"Could not find {built_file}. Make sure name='{APP_NAME}' is set in {SPEC_FILE}."
        )

    # 3. Copy directly to the Desktop
    desktop_dest = Path.home() / "Desktop" / built_file.name
    shutil.copy2(built_file, desktop_dest)
    print(f"Success! Saved to: {desktop_dest}")


if __name__ == "__main__":
    main()