"""Targeted Linux window-decoration management for Wyrd-launched Proton tools.

Only X11/XWayland clients whose owning process belongs to the selected Proton
prefix and whose command line identifies MO2 or Pandora are modified. Native
Wayland clients cannot be decorated by a foreign client and are left untouched.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QObject, QTimer

_TARGETS = {
    "modorganizer.exe": "Mod Organizer",
    "pandora behaviour engine+.exe": "Pandora",
}
_WINDOW_IDS = re.compile(r"0x[0-9a-fA-F]+")
_PID = re.compile(r"_NET_WM_PID\(CARDINAL\)\s*=\s*(\d+)")


def _xprop(args: list[str], env: dict | None = None) -> str:
    result = subprocess.run(
        ["xprop", *args], capture_output=True, text=True, timeout=2,
        check=False, env=env,
    )
    if result.returncode != 0:
        return ""
    return result.stdout


def _process_belongs_to_prefix(pid: int, prefix: Path) -> tuple[bool, str]:
    proc = Path("/proc") / str(pid)
    try:
        environ = (proc / "environ").read_bytes().split(b"\0")
        cmdline = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode(
            "utf-8", errors="replace"
        ).casefold()
    except (OSError, ProcessLookupError):
        return False, ""
    expected = str(prefix.resolve(strict=False))
    prefix_values = []
    for item in environ:
        if item.startswith(b"STEAM_COMPAT_DATA_PATH="):
            prefix_values.append(item.split(b"=", 1)[1].decode("utf-8", errors="replace"))
    belongs = any(
        os.path.realpath(value) == expected for value in prefix_values
    )
    if not belongs:
        return False, cmdline
    for executable, label in _TARGETS.items():
        if executable in cmdline:
            return True, label
    return False, cmdline


def _window_pid(window_id: str, env: dict | None = None) -> int | None:
    match = _PID.search(_xprop(["-id", window_id, "_NET_WM_PID"], env))
    return int(match.group(1)) if match else None


def apply_proton_tool_window_decorations(prefix_root: Path | str) -> dict:
    """Remove decorations from verified MO2/Pandora X11 or XWayland windows."""
    prefix = Path(prefix_root).expanduser()
    if not prefix.is_dir() or prefix.is_symlink():
        return {"ok": False, "changed": 0, "message": "Selected Proton prefix is unavailable or unsafe."}
    if not os.environ.get("DISPLAY"):
        return {
            "ok": False, "changed": 0,
            "message": "No X11/XWayland display is available; native Wayland windows cannot be modified externally.",
        }
    if shutil.which("xprop") is None:
        return {"ok": False, "changed": 0, "message": "xprop is unavailable."}

    env = os.environ.copy()
    root_clients = _xprop(["-root", "_NET_CLIENT_LIST"], env)
    windows = _WINDOW_IDS.findall(root_clients)
    changed: list[dict] = []
    for window_id in windows:
        pid = _window_pid(window_id, env)
        if pid is None:
            continue
        belongs, label = _process_belongs_to_prefix(pid, prefix)
        if not belongs:
            continue
        result = subprocess.run(
            ["xprop", "-id", window_id, "-f", "_MOTIF_WM_HINTS", "32c",
             "-set", "_MOTIF_WM_HINTS", "2, 0, 0, 0, 0"],
            capture_output=True, text=True, timeout=2, check=False, env=env,
        )
        if result.returncode == 0:
            changed.append({"window": window_id, "pid": pid, "application": label})
    return {
        "ok": True, "changed": len(changed), "windows": changed,
        "message": "Applied borderless window hints." if changed else "No verified MO2/Pandora windows found yet.",
    }


class ProtonToolWindowDecorationWatcher(QObject):
    """Watch the selected prefix and remove decorations as MO2/Pandora windows appear."""

    def __init__(self, prefix_root: Path | str, owner=None) -> None:
        super().__init__()
        self.owner = owner
        self.prefix = Path(prefix_root).expanduser()
        self.timer = QTimer(self)
        self.timer.setInterval(900)
        self.timer.timeout.connect(self._tick)
        self._last_target_seen = time.monotonic()
        self._last_log_key = None

    def start(self) -> None:
        if QCoreApplication.instance() is None:
            return
        self._last_target_seen = time.monotonic()
        if not self.timer.isActive():
            self.timer.start()
        self._tick()

    def stop(self) -> None:
        self.timer.stop()

    def _target_process_alive(self) -> bool:
        try:
            processes = Path("/proc").iterdir()
        except OSError:
            return False
        for process in processes:
            if not process.name.isdigit():
                continue
            belongs, _label = _process_belongs_to_prefix(int(process.name), self.prefix)
            if belongs:
                return True
        return False

    def _tick(self) -> None:
        result = apply_proton_tool_window_decorations(self.prefix)
        windows = result.get("windows", [])
        if windows:
            self._last_target_seen = time.monotonic()
            key = tuple((item["window"], item["application"]) for item in windows)
            if key != self._last_log_key:
                self._last_log_key = key
                logger = getattr(self.owner, "_log", None)
                if callable(logger):
                    logger("Removed Linux window decorations from " + ", ".join(
                        sorted({item["application"] for item in windows})
                    ) + ".")
        elif self._target_process_alive():
            # Keep watching while MO2 is open so Pandora can be decorated even
            # when it is launched much later from MO2's executable list.
            self._last_target_seen = time.monotonic()
        elif time.monotonic() - self._last_target_seen > 15:
            self.timer.stop()


def start_proton_tool_window_decoration_watch(owner, prefix_root: Path | str) -> ProtonToolWindowDecorationWatcher:
    """Start or reuse the shared MO2/Pandora decoration watcher on an owner."""
    prefix = Path(prefix_root).expanduser()
    watcher = getattr(owner, "_proton_tool_window_watcher", None)
    if watcher is not None and watcher.prefix != prefix:
        watcher.stop()
        watcher.deleteLater()
        watcher = None
    if watcher is None:
        watcher = ProtonToolWindowDecorationWatcher(prefix, owner)
        owner._proton_tool_window_watcher = watcher
    watcher.start()
    return watcher
