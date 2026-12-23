import sys

from src.core.config import AppSettings, TargetPlatform
from src.utils.device.adb.adb_device import ADBDevice
from src.utils.device.interfaces import DeviceController
from src.utils.log import get_logger

logger = get_logger("device")


def create_device(settings: AppSettings) -> DeviceController:
    platform_ = settings.target_platform
    if isinstance(platform_, TargetPlatform):
        platform_ = platform_.value

    if platform_ == TargetPlatform.DESKTOP.value:
        # Imported lazily on purpose: each backend depends on OS-specific modules
        # (pywin32 / windows-capture, hyprctl), so a module-level import here would
        # make even ADB mode fail to start on other platforms.
        if sys.platform == "win32":
            from src.utils.device.desktop.desktop_device import DesktopDevice

            logger.info("Desktop mode selected.")
            return DesktopDevice()
        if sys.platform == "linux":
            from src.utils.device.desktop.linux_device import LinuxDesktopDevice

            logger.info("Desktop mode selected (Linux/Hyprland).")
            return LinuxDesktopDevice()
        raise ValueError(
            "Desktop mode is only supported on Windows and Linux (Hyprland). "
            "On this OS, use an emulator or device over ADB instead."
        )
    if platform_ in (TargetPlatform.EMULATOR.value, TargetPlatform.DEVICE.value):
        if not settings.adb_serial:
            raise ValueError(
                "adb_serial is empty - re-run the wizard with -e / --edit."
            )
        logger.info(f"ADB target: {settings.adb_serial}")
        return ADBDevice(serial=settings.adb_serial)
    raise ValueError(f"Unknown target_platform: {settings.target_platform!r}")
