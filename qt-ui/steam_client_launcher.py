"""Launch Steam, or open its Console when the desktop client is already running."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


STEAM_CONSOLE_URI = "steam://open/console"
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
    """Start Steam if closed; open the Steam Console if already running.

    When Steam is already running, passing the Console URI to its normal
    desktop launcher forwards navigation to that active client instance.
    Wyrd never passes credentials, reads Steam login data, or edits Steam config.
    """
    executable = shutil.which("steam")
    if not executable:
        raise RuntimeError(
            "The Steam launcher ('steam') was not found on PATH. "
            "Install Steam or launch it from your desktop menu, then try again."
        )

    already_running = steam_client_running(proc_root)
    arguments = [executable, STEAM_CONSOLE_URI] if already_running else [executable]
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
        message = "Steam is already running. The Steam Console has been requested."
        action = "open-console"
    else:
        message = (
            "Steam launch requested. Sign in through the Steam client if needed, "
            "then click Open Steam again to go straight to its Console."
        )
        action = "launch"

    return {
        "ok": True,
        "action": action,
        "executable": executable,
        "pid": process.pid,
        "message": message,
    }
