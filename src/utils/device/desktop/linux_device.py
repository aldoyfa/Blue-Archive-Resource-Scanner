"""Linux desktop backend for the Blue Archive Steam (Proton) client.

Hyprland only for now: window geometry comes from ``hyprctl``, screenshots from
``grim`` and input from ``hyprctl dispatch movecursor`` + ``ydotool`` clicks.
The Proton window is an XWayland client, but Hyprland reports it in the same
global logical coordinate space as native windows, so no X11 tooling is needed.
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
from src.utils.log import get_logger

logger = get_logger("device")

# ydotool click codes: 0x40 = left down, 0x80 = left up, 0xC0 = full click.
_LEFT_DOWN, _LEFT_UP, _LEFT_CLICK = "0x40", "0x80", "0xC0"


def _env() -> dict[str, str]:
    env = os.environ.copy()
    # ydotool defaults to /tmp/.ydotool_socket; the systemd user unit uses XDG_RUNTIME_DIR.
    sock = os.path.join(env.get("XDG_RUNTIME_DIR", ""), ".ydotool_socket")
    if "YDOTOOL_SOCKET" not in env and os.path.exists(sock):
        env["YDOTOOL_SOCKET"] = sock
    return env


def _run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, check=True, env=_env(), **kw)


def _dispatch(lua: str, legacy: list[str]) -> None:
    """Hyprland >= 0.55 takes Lua dispatch expressions; older versions the legacy form."""
    r = subprocess.run(
        ["hyprctl", "dispatch", lua], check=False, capture_output=True, env=_env()
    )
    if r.returncode == 0 and b"error" not in r.stdout.lower():
        return
    _run(["hyprctl", "dispatch", *legacy])


class LinuxWindowManager:
    def __init__(self, window_name: str):
        for tool in ("hyprctl", "grim", "ydotool"):
            if shutil.which(tool) is None:
                raise RuntimeError(
                    f"'{tool}' not found. The Linux desktop backend needs "
                    "Hyprland (hyprctl), grim and ydotool (with ydotoold running)."
                )
        self.window_name = window_name
        self._address: str | None = None
        self._find_window()
        self.focus()

    def _find_window(self) -> dict:
        clients = json.loads(_run(["hyprctl", "clients", "-j"]).stdout)
        for c in clients:
            if c.get("mapped", True) and c.get("title") == self.window_name:
                self._address = c["address"]
                return c
        raise RuntimeError(
            f"Window '{self.window_name}' not found. Start Blue Archive from Steam first."
        )

    def focus(self) -> None:
        _dispatch(
            f"hl.dsp.focus({{window='address:{self._address}'}})",
            ["focuswindow", f"address:{self._address}"],
        )

    def get_client_region(self) -> Region:
        c = self._find_window()
        (x, y), (w, h) = c["at"], c["size"]
        if w <= 0 or h <= 0:
            raise RuntimeError(f"'{self.window_name}' has no visible area.")
        return Region(x=x, y=y, width=w, height=h)

    def get_screenshot(self) -> np.ndarray:
        r = self.get_client_region()
        # -s 1 keeps the output in logical pixels regardless of monitor scale.
        png = _run(
            ["grim", "-s", "1", "-g", f"{r.x},{r.y} {r.width}x{r.height}", "-t", "png", "-"]
        ).stdout
        img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError("grim returned an undecodable image.")
        return img


class LinuxDesktopDevice(DeviceController):
    def __init__(self, window_name: str = "Blue Archive"):
        self.wm = LinuxWindowManager(window_name)
        self._transform: ScriptTransform | None = None
        self._size: tuple[int, int] | None = None

    @property
    def transform(self) -> ScriptTransform:
        if self._transform is None:
            raise RuntimeError("LinuxDesktopDevice is not connected: call connect() first")
        # Asked every time: the mapping follows the window when it is resized.
        return self._refresh_transform()

    def _refresh_transform(self) -> ScriptTransform:
        client = self.wm.get_client_region()
        size = (client.width, client.height)
        if self._transform is None or size != self._size:
            self._transform = ScriptTransform.for_screen(Size(*size))
            self._size = size
        return self._transform

    def connect(self, _retries=0):
        self._refresh_transform()
        return True

    def capture_screenshot(self):
        run_control.check()
        return self.wm.get_screenshot()

    @staticmethod
    def _move(x: int, y: int) -> None:
        _dispatch(
            f"hl.dsp.cursor.move({{x={int(x)},y={int(y)}}})",
            ["movecursor", str(int(x)), str(int(y))],
        )

    @staticmethod
    def _cursor() -> tuple[int, int]:
        out = _run(["hyprctl", "cursorpos"]).stdout.decode().split(",")
        return int(out[0]), int(out[1])

    @staticmethod
    def _rel(dx: int, dy: int) -> None:
        _run(["ydotool", "mousemove", "-x", str(dx), "-y", str(dy)])

    @staticmethod
    def _button(code: str) -> None:
        _run(["ydotool", "click", code])

    def _to_screen(self, x, y) -> tuple[int, int]:
        dx, dy = self.transform.to_device(x, y)
        c = self.wm.get_client_region()
        return c.x + dx, c.y + dy

    def tap(self, x, y, _duration_ms=100):
        run_control.check()
        self._move(*self._to_screen(x, y))
        self._button(_LEFT_CLICK)
        return True

    def swipe(self, x1, y1, x2, y2, duration_ms=500):
        run_control.check()
        sx, sy = self._to_screen(x1, y1)
        ex, ey = self._to_screen(x2, y2)
        # Warping the cursor (hyprctl) sends no motion events, and Unity ignores a
        # drag made of warps. Warp to the start, then drag with real relative
        # motion from ydotool. Pointer acceleration makes relative moves
        # inaccurate, so each step is corrected against the real cursor position.
        dist = max(abs(ex - sx), abs(ey - sy))
        steps = max(5, dist // 12)
        delay = duration_ms / 1000 / steps
        self._move(sx, sy)
        time.sleep(0.1)
        self._rel(1, 0)  # make the game register the pointer at the start point
        self._rel(-1, 0)
        time.sleep(0.1)
        self._button(_LEFT_DOWN)
        time.sleep(0.2)
        try:
            for i in range(1, steps + 1):
                tx = sx + (ex - sx) * i / steps
                ty = sy + (ey - sy) * i / steps
                cx, cy = self._cursor()
                self._rel(
                    max(-15, min(15, round(tx - cx))), max(-15, min(15, round(ty - cy)))
                )
                time.sleep(delay)
            time.sleep(0.3)  # hold still so the release carries no fling
        finally:
            self._button(_LEFT_UP)
        return True
