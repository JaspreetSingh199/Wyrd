"""Targeted Linux window-decoration management for Wyrd-launched Proton tools.

Only Pandora X11/XWayland clients whose owning process belongs to the selected Proton
prefix are modified. MO2 and Skyrim windows are never targeted. Native Wayland
clients cannot be decorated by a foreign client and are left untouched.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import subprocess
import time
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QObject, QTimer

_TARGETS = {
    "pandora behaviour engine+.exe": "Pandora",
}
_KWIN_APPLIED_WINDOWS: set[tuple[str, str, int]] = set()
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


def _read_process(pid: int) -> tuple[str, str, int | None]:
    proc = Path("/proc") / str(pid)
    try:
        environ = (proc / "environ").read_bytes().split(b"\0")
        cmdline = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode(
            "utf-8", errors="replace"
        ).casefold()
        stat = (proc / "stat").read_text(encoding="ascii")
        tail = stat[stat.rfind(")") + 2:].split()
        parent_pid = int(tail[1]) if len(tail) > 1 else None
    except (OSError, ProcessLookupError, ValueError, IndexError):
        return "", "", None
    compat_data = next((
        item.split(b"=", 1)[1].decode("utf-8", errors="replace")
        for item in environ if item.startswith(b"STEAM_COMPAT_DATA_PATH=")
    ), "")
    return cmdline, compat_data, parent_pid


def _process_belongs_to_prefix(pid: int, prefix: Path) -> tuple[bool, str]:
    """Match the window PID or a bounded ancestor to Pandora in this prefix."""
    expected = os.path.realpath(str(prefix.resolve(strict=False)))
    current = pid
    visited: set[int] = set()
    for _depth in range(12):
        if current <= 1 or current in visited:
            break
        visited.add(current)
        cmdline, compat_data, parent_pid = _read_process(current)
        if not cmdline:
            break
        if compat_data and os.path.realpath(compat_data) == expected:
            for executable, label in _TARGETS.items():
                if executable in cmdline:
                    return True, label
        if parent_pid is None:
            break
        current = parent_pid
    return False, ""


def _window_pid(window_id: str, env: dict | None = None) -> int | None:
    match = _PID.search(_xprop(["-id", window_id, "_NET_WM_PID"], env))
    return int(match.group(1)) if match else None


def _window_diagnostics(window_id: str, env: dict | None = None) -> dict:
    """Read identifying X properties for diagnostics without changing a window."""
    output = _xprop([
        "-id", window_id, "_NET_WM_PID", "WM_CLASS",
        "_NET_WM_NAME", "_MOTIF_WM_HINTS",
    ], env)
    return {"window": window_id, "properties": output.strip()}


def _kwin_qdbus_command() -> str | None:
    for candidate in ("qdbus6", "qdbus-qt6", "qdbus"):
        found = shutil.which(candidate)
        if found:
            return found
    return None


def _apply_kwin_no_border(pid: int, caption: str) -> dict:
    """Remove Pandora frame while preserving its complete pre-decoration client geometry."""
    qdbus = _kwin_qdbus_command()
    if not qdbus:
        return {"ok": False, "message": "No qdbus client is available."}
    script = (
        "var targetPid = " + str(pid) + ";\n"
        + "var targetCaption = " + json.dumps(caption) + ";\n"
        + "var matches = workspace.windowList().filter(function(win) {\n"
        + "    return win.pid === targetPid && win.caption.indexOf(targetCaption) !== -1;\n"
        + "});\n"
        + "if (matches.length === 1) {\n"
        + "    var target = matches[0];\n"
        + "    var contentGeometry = target.clientGeometry;\n"
        + "    target.noBorder = true;\n"
        + "    target.frameGeometry = contentGeometry;\n"
        + "    print('WYRD_PANDORA_BORDERLESS pid=' + targetPid + ' noBorder=' + target.noBorder + ' geometry=' + target.frameGeometry);\n"
        + "} else {\n"
        + "    print('WYRD_PANDORA_BORDERLESS target-mismatch pid=' + targetPid + ' matches=' + matches.length);\n"
        + "}\n"
    )
    path = None
    script_id = None
    plugin_name = f"wyrd-pandora-borderless-{pid}"
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".js",
                                         prefix="wyrd-pandora-kwin-", delete=False) as handle:
            handle.write(script)
            path = handle.name
        os.chmod(path, 0o600)
        loaded = subprocess.run(
            [qdbus, "org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting.loadScript",
             path, plugin_name],
            capture_output=True, text=True, timeout=5, check=False,
        )
        if loaded.returncode != 0:
            return {"ok": False, "message": "KWin refused its script: " + (loaded.stderr.strip() or loaded.stdout.strip())}
        try:
            script_id = int(loaded.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {"ok": False, "message": "KWin returned an invalid script ID: " + loaded.stdout.strip()}
        run = subprocess.run(
            [qdbus, "org.kde.KWin", f"/Scripting/Script{script_id}", "org.kde.kwin.Script.run"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        if run.returncode != 0:
            return {"ok": False, "message": "KWin script could not run: " + (run.stderr.strip() or run.stdout.strip())}
        return {"ok": True, "method": "kwin-no-border",
                "message": f"KWin no-border action requested for Pandora PID {pid}."}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "message": f"KWin window-management request failed: {exc}"}
    finally:
        if script_id is not None:
            try:
                subprocess.run(
                    [qdbus, "org.kde.KWin", "/Scripting",
                     "org.kde.kwin.Scripting.unloadScript", plugin_name],
                    capture_output=True, text=True, timeout=3, check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                pass
        if path:
            try:
                Path(path).unlink()
            except OSError:
                pass

def apply_proton_tool_window_decorations(prefix_root: Path | str) -> dict:
    """Remove decorations from verified Pandora X11/XWayland windows only."""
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
    display = env.get("DISPLAY", "")
    active_window_ids = set(windows)
    for cached in tuple(_KWIN_APPLIED_WINDOWS):
        if cached[0] == display and cached[1] not in active_window_ids:
            _KWIN_APPLIED_WINDOWS.discard(cached)
    changed: list[dict] = []
    diagnostics: list[dict] = []
    for window_id in windows:
        # Capture Pandora-named X11 clients even when Wine reports a helper PID
        # that cannot yet be traced back to the Windows executable.
        window_info = _window_diagnostics(window_id, env)
        properties = window_info["properties"]
        pid = _window_pid(window_id, env)
        belongs, label = _process_belongs_to_prefix(pid, prefix) if pid is not None else (False, "")
        if "pandora" in properties.casefold() or belongs:
            diagnostics.append(window_info)
        if not belongs:
            continue
        # KDE owns decoration policy; use its scripting API rather than the
        # Motif hint that xprop accepted but KWin ignored on the test machine.
        if "kde" in os.environ.get("XDG_CURRENT_DESKTOP", "").casefold():
            cache_key = (display, window_id, pid)
            if cache_key in _KWIN_APPLIED_WINDOWS:
                continue
            kwin_result = _apply_kwin_no_border(pid, "Pandora Behaviour Engine")
            if kwin_result.get("ok"):
                _KWIN_APPLIED_WINDOWS.add(cache_key)
                changed.append({"window": window_id, "pid": pid, "application": label,
                                "method": "kwin-no-border"})
            else:
                window_info["decoration_error"] = kwin_result.get(
                    "message", "KWin rejected the request."
                )
            continue
        result = subprocess.run(
            ["xprop", "-id", window_id, "-f", "_MOTIF_WM_HINTS", "32c",
             "-set", "_MOTIF_WM_HINTS", "2, 0, 0, 0, 0"],
            capture_output=True, text=True, timeout=2, check=False, env=env,
        )
        if result.returncode == 0:
            changed.append({"window": window_id, "pid": pid, "application": label,
                            "method": "motif-hint"})
    return {
        "ok": True, "changed": len(changed), "windows": changed,
        "diagnostics": diagnostics,
        "message": "Applied Pandora-only window decoration policy." if changed else "No verified Pandora windows found yet.",
    }


class ProtonToolWindowDecorationWatcher(QObject):
    """Watch the selected prefix and remove decorations from Pandora windows only."""

    def __init__(self, prefix_root: Path | str, owner=None) -> None:
        super().__init__()
        self.owner = owner
        self.prefix = Path(prefix_root).expanduser()
        self.timer = QTimer(self)
        self.timer.setInterval(900)
        self.timer.timeout.connect(self._tick)
        self._last_target_seen = time.monotonic()
        self._watch_deadline = 0.0
        self._last_log_key = None
        self._logged_window_diagnostics: set[str] = set()

    def start(self) -> None:
        if QCoreApplication.instance() is None:
            return
        self._last_target_seen = time.monotonic()
        # MO2 can take several seconds to hand off to Wine and create Pandora's
        # X11 window. Keep discovery alive even when Wine's helper PID cannot
        # yet be associated with the Windows executable.
        self._watch_deadline = time.monotonic() + 90.0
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
            cmdline, compat_data, _parent_pid = _read_process(int(process.name))
            if not cmdline or not compat_data:
                continue
            if os.path.realpath(compat_data) != os.path.realpath(str(self.prefix.resolve(strict=False))):
                continue
            # Keep the Pandora-only window watcher alive for the lifetime of
            # MO2, because Pandora is normally started later from MO2's Run menu.
            if "modorganizer.exe" in cmdline or any(executable in cmdline for executable in _TARGETS):
                return True
        return False

    def _tick(self) -> None:
        result = apply_proton_tool_window_decorations(self.prefix)
        windows = result.get("windows", [])
        diagnostics = result.get("diagnostics", [])
        logger = getattr(self.owner, "_log", None)
        if callable(logger):
            for item in diagnostics:
                window_id = item["window"]
                if window_id not in self._logged_window_diagnostics:
                    self._logged_window_diagnostics.add(window_id)
                    logger("Pandora window candidate " + window_id + ": " + item["properties"].replace("\\n", " | "))
                    if item.get("decoration_error"):
                        logger("Pandora KWin decoration request failed: " + item["decoration_error"])
        if windows:
            self._last_target_seen = time.monotonic()
            key = tuple((item["window"], item["application"]) for item in windows)
            if key != self._last_log_key:
                self._last_log_key = key
                if callable(logger):
                    logger("KWin accepted Pandora-only no-border requests for " + ", ".join(
                        item["window"] for item in windows
                    ) + ".")
                    for item in result.get("diagnostics", []):
                        logger("Pandora X11 window diagnostics: " + item["properties"].replace("\n", " | "))
        elif self._target_process_alive():
            # Keep watching while the Pandora process is alive so late-created
            # windows receive the same Pandora-only decoration policy.
            self._last_target_seen = time.monotonic()
        elif time.monotonic() > self._watch_deadline and time.monotonic() - self._last_target_seen > 15:
            self.timer.stop()


def start_proton_tool_window_decoration_watch(owner, prefix_root: Path | str) -> ProtonToolWindowDecorationWatcher:
    """Start or reuse the Pandora-only decoration watcher on an owner."""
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
