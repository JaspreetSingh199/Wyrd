"""Read-only preflight checks for safe Skyrim downgrade and restore operations."""
from __future__ import annotations

from pathlib import Path


_STEAM_NAMES = {"steam", "steamwebhelper", "steamservice"}
_GAME_NAMES = {
    "modorganizer.exe",
    "skyrimse.exe",
    "skyrimse",
    "skse64_loader.exe",
    "skse64.exe",
}
_BLOCKING_NAMES = _STEAM_NAMES | _GAME_NAMES


def inspect_downgrade_quiescence(
    proc_root: Path = Path("/proc"),
    *,
    require_steam_running: bool = False,
    allow_steam: bool = False,
    allow_mo2: bool = False,
) -> dict:
    """Read-only process scan.

    By default Steam, MO2 and Skyrim must all be closed (apply/restore).
    Set allow_steam=True for operations that do not modify Steam metadata or the
    installed game directory. For Steam Client depot downloads, set
    require_steam_running=True: Steam must be running while MO2 and Skyrim stay
    closed. No process is ever signalled.
    """
    root = Path(proc_root)
    if root.is_symlink() or not root.is_dir():
        return {
            "ok": False,
            "blockers": [],
            "message": "The Linux process table could not be inspected safely.",
        }

    blockers = []
    steam_processes = []
    try:
        entries = list(root.iterdir())
    except OSError as error:
        return {
            "ok": False,
            "blockers": [],
            "message": f"Could not inspect the Linux process table: {error}",
        }

    for entry in entries:
        if not entry.name.isdigit() or entry.is_symlink():
            continue
        pid = int(entry.name)
        try:
            stat_text = (entry / "stat").read_text(encoding="utf-8", errors="replace")
            fields = stat_text[stat_text.rfind(")") + 2:].split()
            state = fields[0] if fields else ""
            if state in {"Z", "X"} or not state:
                continue
            comm = (entry / "comm").read_text(
                encoding="utf-8", errors="replace"
            ).strip().casefold()
            raw_command = (entry / "cmdline").read_bytes()
        except OSError:
            continue

        argv = [
            part.decode("utf-8", errors="replace")
            for part in raw_command.split(bytes([0])) if part
        ]
        executable = ""
        if argv:
            executable = Path(argv[0].replace("\\", "/").strip('"')).name.casefold()
        matches = set()
        if comm in _BLOCKING_NAMES:
            matches.add(comm)
        if executable in _BLOCKING_NAMES:
            matches.add(executable)
        steam_matches = matches & _STEAM_NAMES
        if steam_matches:
            steam_processes.append({"pid": pid, "name": sorted(steam_matches)[0]})
            if require_steam_running or allow_steam:
                matches -= _STEAM_NAMES
        if allow_mo2:
            matches.discard("modorganizer.exe")
        if matches:
            blockers.append({"pid": pid, "name": sorted(matches)[0]})

    blockers.sort(key=lambda item: item["pid"])
    steam_processes.sort(key=lambda item: item["pid"])
    # A web helper alone is not proof that the Steam desktop client is
    # available to receive Console commands. Require the actual Steam process.
    steam_client_running = any(item["name"] == "steam" for item in steam_processes)
    if require_steam_running and not steam_client_running:
        return {
            "ok": False,
            "blockers": blockers,
            "steam_processes": steam_processes,
            "message": (
                "Open the Steam desktop client and sign in before downloading. "
                "Wyrd uses its existing session; it never asks for your password "
                "or Steam Guard code."
            ),
        }
    if blockers:
        names = ", ".join(f"{item['name']} (PID {item['pid']})" for item in blockers)
        if require_steam_running or allow_steam:
            required_to_close = "Skyrim" if allow_mo2 else "MO2 and Skyrim"
            message = (
                f"Close {required_to_close} before continuing. Wyrd will not terminate them. "
                f"Still running: {names}"
            )
        else:
            message = (
                "Close Steam, MO2 and Skyrim before continuing. Wyrd will not "
                f"terminate them for you. Still running: {names}"
            )
        return {
            "ok": False,
            "blockers": blockers,
            "steam_processes": steam_processes,
            "message": message,
        }
    return {
        "ok": True,
        "blockers": [],
        "steam_processes": steam_processes,
        "message": (
            "Steam is running and MO2/Skyrim are closed."
            if require_steam_running
            else (
                "Skyrim is closed; Steam and MO2 may remain open."
                if allow_steam and allow_mo2 else
                "MO2 and Skyrim are closed; Steam may remain open."
                if allow_steam else "No Steam, MO2 or Skyrim process was detected."
            )
        ),
    }
