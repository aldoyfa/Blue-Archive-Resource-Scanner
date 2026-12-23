"""Linux desktop backend, against a fake Hyprland/ydotool."""

import json
import re
from subprocess import CompletedProcess

import pytest

from src.utils.device.desktop import linux_device
from src.utils.device.desktop.linux_device import LinuxDesktopDevice


class FakeDesktop:
    """Answers the command-line tools and tracks the pointer."""

    def __init__(self):
        self.window = {
            "title": "Blue Archive",
            "address": "0x1",
            "at": [100, 50],
            "size": [1280, 720],
        }
        self.cursor = (0, 0)
        self.events: list[tuple[str, tuple[int, int]]] = []
        self.moves: list[tuple[int, int]] = []
        self.lua = True

    def run(self, *command, check=True):
        code, out = 0, b""
        match command:
            case ("hyprctl", "clients", "-j"):
                out = json.dumps([{"title": "Other"}, self.window]).encode()
            case ("hyprctl", "cursorpos"):
                out = "{}, {}".format(*self.cursor).encode()
            case ("hyprctl", "dispatch", "movecursor", x, y):
                self.cursor = (int(x), int(y))
            case ("hyprctl", "dispatch", lua) if not self.lua:
                code, out = 1, b"error: unknown dispatcher"
            case ("hyprctl", "dispatch", lua) if "cursor.move" in lua:
                x, y = re.findall(r"=(-?\d+)", lua)
                self.cursor = (int(x), int(y))
            case ("ydotool", "mousemove", "-x", dx, "-y", dy):
                self.moves.append((int(dx), int(dy)))
                self.cursor = (self.cursor[0] + int(dx), self.cursor[1] + int(dy))
            case ("ydotool", "click", button):
                self.events.append((button, self.cursor))
        return CompletedProcess(command, code, out)


@pytest.fixture
def desktop(monkeypatch):
    fake = FakeDesktop()
    monkeypatch.setattr(linux_device, "_run", fake.run)
    monkeypatch.setattr(linux_device.shutil, "which", lambda tool: tool)
    monkeypatch.setattr(linux_device.time, "sleep", lambda _seconds: None)
    return fake


@pytest.fixture
def device(desktop):
    device = LinuxDesktopDevice()
    device.connect()
    return device


def test_tap_adds_the_window_position(desktop, device):
    device.tap(200, 100)
    assert desktop.events == [(linux_device.LEFT_CLICK, (300, 150))]


def test_tap_follows_a_resized_window(desktop, device):
    desktop.window["size"] = [1920, 1080]
    device.tap(200, 100)
    assert desktop.events == [(linux_device.LEFT_CLICK, (400, 200))]


def test_old_hyprland_uses_the_legacy_dispatcher(desktop, device):
    desktop.lua = False
    device.tap(200, 100)
    assert desktop.events == [(linux_device.LEFT_CLICK, (300, 150))]


def test_swipe_drags_in_small_real_moves(desktop, device):
    device.swipe(900, 600, 900, 200)
    assert desktop.events == [
        (linux_device.LEFT_DOWN, (1000, 650)),
        (linux_device.LEFT_UP, (1000, 250)),
    ]
    assert max(abs(dy) for _dx, dy in desktop.moves) <= linux_device.MAX_DRAG_STEP_PX


def test_swipe_releases_the_button_when_interrupted(desktop, device, monkeypatch):
    def fail(*_args):
        raise KeyboardInterrupt

    monkeypatch.setattr(device, "_step_towards", fail)
    with pytest.raises(KeyboardInterrupt):
        device.swipe(900, 600, 900, 200)
    assert desktop.events[-1][0] == linux_device.LEFT_UP


def test_missing_window_and_tools_are_explained(desktop, monkeypatch):
    desktop.window["title"] = "Something else"
    with pytest.raises(RuntimeError, match="'Blue Archive' not found"):
        LinuxDesktopDevice()

    monkeypatch.setattr(
        linux_device.shutil, "which", lambda tool: None if tool == "grim" else tool
    )
    with pytest.raises(RuntimeError, match="Not found: grim"):
        LinuxDesktopDevice()
