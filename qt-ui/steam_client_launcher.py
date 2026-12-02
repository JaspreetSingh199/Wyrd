"""Launch Steam with CEF debugging, or open its Console if already running."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


STEAM_CONSOLE_URI = "steam://open/console"
STEAM_CEF_DEBUGGING_FLAG = "-cef-enable-debugging"
_STEAM_PROCESS_NAMES = {"steam"}


def steam_client_running(proc_root: Path = Path("/proc")) -> bool:
    """Return whether the Steam desktop client process is present.

    This is a read-only process-table scan. Steam Web Helper alone does not
    count as the desktop client. Unreadable individual process entries are
    ignored because processes may exit while the scan is running.
    """
    root = Path(proc_root)
    if root.is_symlink() or not root.is_dir():
        return False

    try:
        entries = list(root.iterdir())
    except OSError:
        return False

    for entry in entries:
        if not entry.name.isdigit() or entry.is_symlink():
            continue
        try:
            stat_text = (entry / "stat").read_text(encoding="utf-8", errors="replace")
            fields = stat_text[stat_text.rfind(")") + 2:].split()
            if not fields or fields[0] in {"Z", "X"}:
                continue
            comm = (entry / "comm").read_text(
                encoding="utf-8", errors="replace"
            ).strip().casefold()
            if comm in _STEAM_PROCESS_NAMES:
                return True
            argv = (entry / "cmdline").read_bytes().split(bytes([0]))
            executable = ""
            if argv and argv[0]:
                executable = Path(
                    argv[0].decode("utf-8", errors="replace").replace("\\", "/")
                ).name.casefold()
            if executable in _STEAM_PROCESS_NAMES:
                return True
        except OSError:
            continue
    return False


def launch_steam_client(proc_root: Path = Path("/proc")) -> dict:
    """Start Steam with CEF debugging if closed; open Console if already running.

    The CEF flag is a startup-only option. Wyrd never kills or restarts an
    existing Steam process to apply it. When Steam is already running, the
    Console URI is forwarded to that client and the user is told that CEF
    debugging may require a normal Steam exit followed by a Wyrd relaunch.
    Wyrd never passes credentials, reads Steam login data, or edits Steam config.
    """
    executable = shutil.which("steam")
    if not executable:
        raise RuntimeError(
            "The Steam launcher ('steam') was not found on PATH. "
            "Install Steam or launch it from your desktop menu, then try again."
        )

    already_running = steam_client_running(proc_root)
    arguments = (
        [executable, STEAM_CONSOLE_URI]
        if already_running
        else [executable, STEAM_CEF_DEBUGGING_FLAG]
    )
    try:
        process = subprocess.Popen(
            arguments,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as error:
        action = "open the Steam Console" if already_running else "start Steam"
        raise RuntimeError(f"Could not {action}: {error}") from error

    if already_running:
        message = (
            "Steam is already running. The Steam Console has been requested. "
            "The CEF debugging flag is startup-only and cannot be applied to this "
            "existing process. To use Wyrd's CEF diagnostics, exit Steam normally "
            "and start it again from Wyrd."
        )
        action = "open-console"
    else:
        message = (
            f"Steam launch requested with {STEAM_CEF_DEBUGGING_FLAG}. "
            "Sign in through the Steam client if needed; Wyrd will open its Console "
            "when the client is ready."
        )
        action = "launch"

    return {
        "ok": True,
        "action": action,
        "executable": executable,
        "pid": process.pid,
        "cef_debugging_requested": not already_running,
        "message": message,
    }
