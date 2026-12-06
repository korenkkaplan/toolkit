"""Transfer today's recordings directly into folders named for each device."""

import os
from contextlib import ExitStack
from datetime import datetime
from errno import EEXIST, ENOTEMPTY
from pathlib import Path
from re import escape, fullmatch

from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TransferSpeedColumn,
)

from racer_team_toolkit.adb import get_connected_android_devices
from racer_team_toolkit.config import DESKTOP_PATH
from racer_team_toolkit.reff_extractor.time_adjustment_functions import (
    validate_device_times_before_extraction,
)
from racer_team_toolkit.reff_extractor.transfer import pull_reff_files, pull_videos
from racer_team_toolkit.ui.functions import console

DEVICE_SERIAL_FILE = ".device-serial"


def extract_by_device(*, include_videos: bool) -> None:
    """Use the existing transfer rules with separate destinations per device."""

    connected_devices = get_connected_android_devices()
    if not connected_devices:
        console.print("[yellow]No supported Android devices are connected.[/yellow]")
        return

    devices = validate_device_times_before_extraction(connected_devices)
    if not devices:
        console.print("[yellow]No devices with valid file timestamps remain.[/yellow]")
        return

    folder_prefix = "Reff_and_videos" if include_videos else "Reff_only"
    default_folder = Path(DESKTOP_PATH) / f"{folder_prefix}_{datetime.now():%d-%m-%Y}"
    output_dir = Path(os.environ.get("TOOLKIT_RUN_FOLDER", default_folder))
    with ExitStack() as cleanup, Progress(
        SpinnerColumn(),
        TextColumn("{task.fields[device]}"),
        TextColumn("{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        console=console,
    ) as progress:
        cleanup.callback(remove_empty_directory, output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        for device in sorted(devices, key=lambda device: (device.name, device.serial)):
            device_dir = get_device_output_dir(output_dir, device.name, device.serial)
            reff_dir = device_dir / "REFF"
            cleanup.callback(remove_empty_device_directory, device_dir)
            cleanup.callback(remove_empty_directory, reff_dir)
            reff_dir.mkdir(parents=True, exist_ok=True)
            reff_task = progress.add_task("REFF: Scanning", device=device_dir.name, total=None)
            reff_count = pull_reff_files(
                device, progress, reff_task, destination_dir=str(reff_dir)
            )
            progress.update(
                reff_task, total=1, completed=1, description=f"REFF: {reff_count} files"
            )

            if include_videos:
                videos_dir = device_dir / "Videos"
                cleanup.callback(remove_empty_directory, videos_dir)
                videos_dir.mkdir(parents=True, exist_ok=True)
                video_task = progress.add_task(
                    "Videos: Scanning", device=device_dir.name, total=None
                )
                video_count = pull_videos(
                    device, progress, video_task, destination_dir=str(videos_dir)
                )
                progress.update(
                    video_task, total=1, completed=1, description=f"Videos: {video_count} files"
                )

    if output_dir.is_dir():
        console.print(f"Output folder: {output_dir}", markup=False)
    else:
        console.print("No files were extracted.")


def get_device_output_dir(output_dir: Path, device_name: str, serial: str) -> Path:
    """Reuse this serial's folder or reserve the next available name."""

    folder_pattern = rf"{escape(device_name)}(?:_[1-9]\d*)?"
    for directory in output_dir.iterdir():
        if not fullmatch(folder_pattern, directory.name) or directory.is_symlink():
            continue
        if not directory.is_dir():
            continue
        try:
            stored_serial = (directory / DEVICE_SERIAL_FILE).read_text(encoding="utf-8")
        except FileNotFoundError:
            continue
        if stored_serial == serial:
            return directory

    suffix = 0
    while True:
        label = f"{device_name}_{suffix}" if suffix else device_name
        directory = output_dir / label
        try:
            directory.mkdir()
        except FileExistsError:
            suffix += 1
            continue
        try:
            (directory / DEVICE_SERIAL_FILE).write_text(serial, encoding="utf-8")
        except OSError:
            remove_empty_directory(directory)
            raise
        return directory


def remove_empty_device_directory(directory: Path) -> None:
    """Remove the serial marker when the device has no exported files."""

    serial_file = directory / DEVICE_SERIAL_FILE
    try:
        if any(path != serial_file for path in directory.iterdir()):
            return
        serial_file.unlink(missing_ok=True)
    except FileNotFoundError:
        return
    remove_empty_directory(directory)


def remove_empty_directory(directory: Path) -> None:
    """Remove an empty extraction folder while preserving any existing files."""

    try:
        directory.rmdir()
    except FileNotFoundError:
        pass
    except OSError as error:
        if error.errno not in (EEXIST, ENOTEMPTY):
            console.print(f"Could not clean up {directory}: {error}", style="yellow", markup=False)
