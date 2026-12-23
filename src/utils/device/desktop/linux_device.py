"""Desktop backend for the Blue Archive Steam (Proton) client on Linux.

Hyprland only: ``hyprctl`` supplies the window geometry and places the cursor,
``grim`` takes the screenshots and ``ydotool`` sends clicks and drags. The game
is an XWayland window, but Hyprland reports it in the same coordinates as
native ones, so no X11 tools are needed.
"""

import json
import os
import shutil
import subprocess
import time

import cv2
import numpy as np

from src.core.area import Region, Size
from src.core.run_control import run_control
from src.core.script_transform import ScriptTransform
from src.utils.device.interfaces import DeviceController

REQUIRED_TOOLS = ("hyprctl", "grim", "ydotool")

# ydotool codes for the left mouse button.
LEFT_DOWN, LEFT_UP, LEFT_CLICK = "0x40", "0x80", "0xC0"

# A drag is a series of small moves: their average and largest size in pixels.
DRAG_STEP_PX = 12
MAX_DRAG_STEP_PX = 15
MIN_DRAG_STEPS = 5
# Holding still before the release keeps the list from flinging onwards.
DRAG_SETTLE_S = 0.3


def _tool_env() -> dict[str, str]:
    """Environment that lets ydotool find the socket of its user service."""
    env = os.environ.copy()
    socket = os.path.join(env.get("XDG_RUNTIME_DIR", ""), ".ydotool_socket")
    if "YDOTOOL_SOCKET" not in env and os.path.exists(socket):
        env["YDOTOOL_SOCKET"] = socket
    return env


def _run(*command: str, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(command, capture_output=True, check=check, env=_tool_env())


def _dispatch(lua: str, *legacy: str) -> None:
    """Run a Hyprland dispatcher: Lua syntax first, then the pre-0.55 one."""
    result = _run("hyprctl", "dispatch", lua, check=False)
    if result.returncode != 0 or b"error" in result.stdout.lower():
        _run("hyprctl", "dispatch", *legacy)


class LinuxWindowManager:
    """Finds, focuses and captures the game window."""

    def __init__(self, window_name: str):
        missing = [tool for tool in REQUIRED_TOOLS if shutil.which(tool) is None]
        if missing:
            raise RuntimeError(
                f"Not found: {', '.join(missing)}. Desktop mode on Linux needs "
                "Hyprland, grim and ydotool (with ydotoold running)."
            )
        self.window_name = window_name
        self._transform: ScriptTransform | None = None
        self._transform_size: tuple[int, int] | None = None
        self._focus()

    def _find_window(self) -> dict:
        for client in json.loads(_run("hyprctl", "clients", "-j").stdout):
            if client.get("mapped", True) and client.get("title") == self.window_name:
                return client
        raise RuntimeError(f"Window '{self.window_name}' not found.")

    def _focus(self) -> None:
        window = f"address:{self._find_window()['address']}"
        _dispatch(f"hl.dsp.focus({{window='{window}'}})", "focuswindow", window)

    def get_client_region(self) -> Region:
        window = self._find_window()
        (x, y), (width, height) = window["at"], window["size"]
        if width <= 0 or height <= 0:
            raise RuntimeError(f"'{self.window_name}' has no visible area.")
        return Region(x=x, y=y, width=width, height=height)

    def get_transform(self) -> ScriptTransform:
        """Script mapping for the window, rebuilt when its size changes."""
        region = self.get_client_region()
        size = (region.width, region.height)
        if self._transform is None or self._transform_size != size:
            self._transform = ScriptTransform.for_screen(Size(*size))
            self._transform_size = size
        return self._transform

    def get_screenshot(self) -> np.ndarray:
        region = self.get_client_region()
        geometry = f"{region.x},{region.y} {region.width}x{region.height}"
        # Scale 1 keeps the image in window pixels, whatever the monitor scale.
        png = _run("grim", "-s", "1", "-g", geometry, "-t", "png", "-").stdout
        image = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError("grim returned an image that cannot be read.")
        return image


class LinuxDesktopDevice(DeviceController):
    def __init__(self, window_name: str = "Blue Archive"):
        self.wm = LinuxWindowManager(window_name)
        self._connected = False

    @property
    def transform(self) -> ScriptTransform:
        if not self._connected:
            raise RuntimeError(
                "LinuxDesktopDevice is not connected: call connect() first"
            )
        # Asked every time: the mapping follows the window when it is resized.
        return self.wm.get_transform()

    def connect(self, _retries=0):
        self.wm.get_transform()  # fails early if the window has no usable area
        self._connected = True
        return True

    def capture_screenshot(self):
        run_control.check()
        return self.wm.get_screenshot()

    def tap(self, x, y, _duration_ms=100):
        run_control.check()
        self._warp(*self._to_monitor(x, y))
        self._button(LEFT_CLICK)
        return True

    def swipe(self, x1, y1, x2, y2, duration_ms=500):
        """Drag with real pointer motion.

        Placing the cursor with hyprctl sends no motion events, and the game
        ignores a drag made that way. So hyprctl only sets the start point and
        ydotool does the dragging. Pointer acceleration makes its relative
        moves inexact, so every step is measured from the actual cursor.
        """
        run_control.check()
        start_x, start_y = self._to_monitor(x1, y1)
        end_x, end_y = self._to_monitor(x2, y2)
        distance = max(abs(end_x - start_x), abs(end_y - start_y))
        steps = max(MIN_DRAG_STEPS, distance // DRAG_STEP_PX)

        self._warp(start_x, start_y)
        time.sleep(0.1)
        # A nudge makes the game notice the pointer at the start point.
        self._move_by(1, 0)
        self._move_by(-1, 0)
        time.sleep(0.1)

        self._button(LEFT_DOWN)
        try:
            time.sleep(0.2)
            for step in range(1, steps + 1):
                progress = step / steps
                self._step_towards(
                    start_x + (end_x - start_x) * progress,
                    start_y + (end_y - start_y) * progress,
                )
                time.sleep(duration_ms / 1000 / steps)
            time.sleep(DRAG_SETTLE_S)
        finally:
            self._button(LEFT_UP)
        return True

    def _to_monitor(self, x, y) -> tuple[int, int]:
        """Script point to a position on the monitor."""
        device_x, device_y = self.transform.to_device(x, y)
        window = self.wm.get_client_region()
        return window.x + device_x, window.y + device_y

    def _step_towards(self, x: float, y: float) -> None:
        cursor_x, cursor_y = self._cursor()

        def limit(delta: float) -> int:
            return max(-MAX_DRAG_STEP_PX, min(MAX_DRAG_STEP_PX, round(delta)))

        self._move_by(limit(x - cursor_x), limit(y - cursor_y))

    @staticmethod
    def _warp(x: int, y: int) -> None:
        _dispatch(f"hl.dsp.cursor.move({{x={x},y={y}}})", "movecursor", str(x), str(y))

    @staticmethod
    def _cursor() -> tuple[int, int]:
        x, y = _run("hyprctl", "cursorpos").stdout.decode().split(",")
        return int(x), int(y)

    @staticmethod
    def _move_by(dx: int, dy: int) -> None:
        _run("ydotool", "mousemove", "-x", str(dx), "-y", str(dy))

    @staticmethod
    def _button(code: str) -> None:
        _run("ydotool", "click", code)
