"""Transfer today's recordings directly into folders named for each device."""

from contextlib import ExitStack
from datetime import datetime
from errno import EEXIST, ENOTEMPTY
from pathlib import Path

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
    output_dir = Path(DESKTOP_PATH) / f"{folder_prefix}_{datetime.now():%d-%m-%Y}"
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
        for device in devices:
            device_dir = output_dir / device.name
            reff_dir = device_dir / "REFF"
            cleanup.callback(remove_empty_directory, device_dir)
            cleanup.callback(remove_empty_directory, reff_dir)
            reff_dir.mkdir(parents=True, exist_ok=True)
            reff_task = progress.add_task("REFF: Scanning", device=device.name, total=None)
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
                video_task = progress.add_task("Videos: Scanning", device=device.name, total=None)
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


def remove_empty_directory(directory: Path) -> None:
    """Remove an empty extraction folder while preserving any existing files."""

    try:
        directory.rmdir()
    except FileNotFoundError:
        pass
    except OSError as error:
        if error.errno not in (EEXIST, ENOTEMPTY):
            console.print(f"Could not clean up {directory}: {error}", style="yellow", markup=False)
