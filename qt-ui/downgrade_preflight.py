"""Read-only preflight checks for a safe full Skyrim game-folder replacement."""
from __future__ import annotations

import os
from pathlib import Path


_BLOCKING_NAMES = {
    "steam",
    "steamwebhelper",
    "steamservice",
    "modorganizer.exe",
    "skyrimse.exe",
    "skyrimse",
    "skse64_loader.exe",
    "skse64.exe",
}


def inspect_downgrade_quiescence(proc_root: Path = Path("/proc")) -> dict:
    """Require Steam, MO2 and Skyrim to be closed before a full game-folder swap.

    This is a read-only host process scan. It never stops, signals or restarts
    processes. Unreadable process-table roots fail closed.
    """
    root = Path(proc_root)
    if root.is_symlink() or not root.is_dir():
        return {
            "ok": False,
            "blockers": [],
            "message": "The Linux process table could not be inspected safely.",
        }

    blockers = []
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
            # Processes that exit during the scan or are outside this user's
            # visibility are not treated as a match. The target names are
            # checked using both comm and the executable argument below.
            continue

        argv = [
            part.decode("utf-8", errors="replace")
            for part in raw_command.split(bytes([0])) if part
        ]
        executable = ""
        if argv:
            executable = Path(
                argv[0].replace("\\", "/").strip('"')
            ).name.casefold()
        matches = set()
        if comm in _BLOCKING_NAMES:
            matches.add(comm)
        if executable in _BLOCKING_NAMES:
            matches.add(executable)
        if matches:
            blockers.append({
                "pid": pid,
                "name": sorted(matches)[0],
            })

    blockers.sort(key=lambda item: item["pid"])
    if blockers:
        names = ", ".join(f"{item['name']} (PID {item['pid']})" for item in blockers)
        return {
            "ok": False,
            "blockers": blockers,
            "message": (
                "Close Steam, MO2 and Skyrim before continuing. Wyrd will not "
                f"terminate them for you. Still running: {names}"
            ),
        }
    return {
        "ok": True,
        "blockers": [],
        "message": "No Steam, MO2 or Skyrim process was detected.",
    }
