"""Background polling of connected Android devices."""

from PySide6.QtCore import QObject, QThread, QTimer, Signal

from racer_team_toolkit.adb.functions import (
    get_connected_android_devices,
)
from racer_team_toolkit.config import AndroidDevice


class DeviceDetectionWorker(QObject):
    """Detect Android devices without blocking the GUI."""

    finished = Signal(list)
    failed = Signal(str)

    def run(self) -> None:
        """Detect connected Android devices."""

        try:
            self.finished.emit(get_connected_android_devices())

        except Exception as error:
            self.failed.emit(str(error))


class DevicePoller(QObject):
    """Poll connected devices and report only real changes."""

    devices_changed = Signal(list)
    detection_failed = Signal(str)

    def __init__(
        self,
        parent: QObject | None = None,
        interval_ms: int = 3000,
    ) -> None:
        super().__init__(parent)

        self._thread: QThread | None = None
        self._worker: DeviceDetectionWorker | None = None
        self._last_serials: tuple[str, ...] | None = None
        self._last_error: str | None = None

        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.refresh_now)

    def start(self) -> None:
        """Start periodic detection and check devices immediately."""

        if not self._timer.isActive():
            self._timer.start()

        self.refresh_now()

    def stop(self) -> None:
        """Stop periodic detection."""

        self._timer.stop()

    def refresh_now(self) -> None:
        """Detect devices now unless a detection is already running."""

        if self._thread is not None and self._thread.isRunning():
            return

        self._thread = QThread()
        self._worker = DeviceDetectionWorker()

        self._worker.moveToThread(self._thread)

        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._devices_detected)
        self._worker.failed.connect(self._failed)
        self._worker.finished.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup_thread)

        self._thread.start()

    def _devices_detected(
        self,
        devices: list[AndroidDevice],
    ) -> None:
        """Emit the device list only when the connected serials change."""

        serials = tuple(device.serial for device in devices)

        if serials == self._last_serials:
            return

        self._last_serials = serials
        self._last_error = None

        self.devices_changed.emit(devices)

    def _failed(
        self,
        message: str,
    ) -> None:
        """Emit detection errors once, not on every poll."""

        if message == self._last_error:
            return

        self._last_error = message
        self._last_serials = None

        self.detection_failed.emit(message)

    def _cleanup_thread(self) -> None:
        """Release the finished worker thread."""

        self._worker = None
        self._thread = None
