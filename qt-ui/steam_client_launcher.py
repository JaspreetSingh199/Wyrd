"""Launch the user's installed Steam desktop client without handling credentials."""
from __future__ import annotations

import shutil
import subprocess


def launch_steam_client() -> dict:
    """Start Steam using the desktop command installed on the host.

    Calling the normal Steam launcher is safe when Steam is already running:
    Steam forwards the request to its existing client instance. Wyrd never
    passes credentials, reads Steam's login data, or modifies Steam config.
    """
    executable = shutil.which("steam")
    if not executable:
        raise RuntimeError(
            "The Steam launcher ('steam') was not found on PATH. "
            "Install Steam or launch it from your desktop menu, then try again."
        )

    try:
        process = subprocess.Popen(
            [executable],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as error:
        raise RuntimeError(f"Could not start the Steam desktop client: {error}") from error

    return {
        "ok": True,
        "executable": executable,
        "pid": process.pid,
        "message": "Steam launch requested. Sign in through the Steam client if needed.",
    }
