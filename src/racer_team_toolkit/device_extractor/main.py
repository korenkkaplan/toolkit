"""Menu for device-based REFF and video extraction."""

from racer_team_toolkit.config import DEVICE_EXTRACTOR_MENU_LABEL, REFF_EXTRACTOR_CHOICES
from racer_team_toolkit.device_extractor.functions import extract_by_device
from racer_team_toolkit.ui.functions import pause, print_header, select_menu


def main() -> None:
    choice = select_menu("Select an option:", REFF_EXTRACTOR_CHOICES)
    reff_only, reff_and_videos, _ = REFF_EXTRACTOR_CHOICES
    if choice not in (reff_only, reff_and_videos):
        return

    print_header(DEVICE_EXTRACTOR_MENU_LABEL)
    extract_by_device(include_videos=choice == reff_and_videos)
    pause("Press Enter to return to the main menu...")
