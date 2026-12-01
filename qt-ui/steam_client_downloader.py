"""Steam-client-assisted download planning and read-only depot discovery.

Wyrd never authenticates with Steam or handles credentials. The signed-in Steam
client downloads the pinned depots after the user runs one copied console command
at a time. Steam owns the resulting content directories; this module never
creates, deletes, renames or writes inside them.
"""
from __future__ import annotations

from pathlib import Path

from mo2_registry import _reject_symlinked_path_components
from skyrim_depot_catalog import STEAM_APP_ID, STEAM_DEPOT_IDS, get_downgrade_target


STEAM_CONSOLE_URIS = ("steam://open/console", "steam://nav/console")


def steam_console_commands(target_key: str) -> tuple[dict, ...]:
    """Build the exact, ordered Steam Console commands for one pinned target."""
    target = get_downgrade_target(target_key)
    return tuple(
        {
            "depot_id": depot_id,
            "manifest_id": manifest_id,
            "command": f"download_depot {STEAM_APP_ID} {depot_id} {manifest_id}",
        }
        for depot_id, manifest_id in target.manifests
    )


def _steam_roots(game_directory: Path, home: Path | None = None) -> tuple[Path, ...]:
    game = Path(game_directory).expanduser()
    if game.is_symlink():
        raise RuntimeError("The detected Skyrim directory is a symlink; refusing depot discovery.")
    try:
        game = game.resolve(strict=True)
    except OSError as error:
        raise RuntimeError(f"Could not resolve the Skyrim directory: {error}") from error
    if not game.is_dir() or len(game.parents) < 3:
        raise RuntimeError("The detected Skyrim path does not have a recognizable Steam library layout.")

    user_home = Path(home).expanduser() if home is not None else Path.home()
    candidates = [
        game.parents[2],
        user_home / ".local" / "share" / "Steam",
        user_home / ".steam" / "steam",
        user_home / ".steam" / "root",
        user_home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
    ]
    roots = []
    seen = set()
    for candidate in candidates:
        try:
            resolved = candidate.resolve(strict=False)
        except OSError:
            continue
        key = str(resolved)
        if key not in seen:
            roots.append(resolved)
            seen.add(key)
    return tuple(roots)


def steam_client_content_root_candidates(
    game_directory: Path,
    home: Path | None = None,
) -> tuple[Path, ...]:
    """Return common Linux Steam Client depot-cache locations without creating them."""
    roots = _steam_roots(game_directory, home)
    candidates = []
    seen = set()
    for root in roots:
        for candidate in (
            root / "steamapps" / "content" / f"app_{STEAM_APP_ID}",
            root / "ubuntu12_32" / "steamapps" / "content" / f"app_{STEAM_APP_ID}",
        ):
            key = str(candidate)
            if key not in seen:
                candidates.append(candidate)
                seen.add(key)
    return tuple(candidates)


def inspect_steam_client_depots(
    game_directory: Path,
    target_key: str,
    content_root: Path | None = None,
) -> dict:
    """Read-only validation of the three Steam-client depot directories.

    Steam Console does not expose its terminal output to Wyrd. The user must
    confirm all three "Depot download complete" messages and close Steam before
    invoking this check. This function then requires one unambiguous content
    root, all three non-empty depot folders, and regular files only. The staging
    transaction performs the authoritative executable-version verification.
    """
    target = get_downgrade_target(target_key)
    candidates = (
        (Path(content_root).expanduser(),)
        if content_root is not None
        else steam_client_content_root_candidates(game_directory)
    )
    existing_roots = []
    for candidate in candidates:
        if candidate.is_symlink():
            return {
                "ok": False,
                "state": "failed",
                "message": f"Steam depot content path is a symlink: {candidate}",
            }
        if not candidate.exists():
            continue
        try:
            safe = _reject_symlinked_path_components(candidate, "Steam Client depot content")
        except RuntimeError as error:
            return {"ok": False, "state": "failed", "message": str(error)}
        if not safe.is_dir():
            return {
                "ok": False,
                "state": "failed",
                "message": f"Steam depot content path is not a directory: {safe}",
            }
        if any((safe / f"depot_{depot_id}").exists() for depot_id in STEAM_DEPOT_IDS):
            existing_roots.append(safe.resolve(strict=True))

    unique_roots = {str(path): path for path in existing_roots}
    if not unique_roots:
        searched = "\n".join(str(path) for path in candidates)
        return {
            "ok": False,
            "state": "missing",
            "message": (
                "No Steam Client depot output was found. Run all three copied commands, "
                "wait for each completion message, and close Steam before verifying. "
                "Searched:\n" + searched
            ),
        }
    if len(unique_roots) != 1:
        return {
            "ok": False,
            "state": "ambiguous",
            "message": (
                "Steam depot output exists in more than one candidate location. "
                "Wyrd will not combine or guess between Steam-owned folders:\n"
                + "\n".join(sorted(unique_roots))
            ),
        }

    root = next(iter(unique_roots.values()))
    directories = {}
    missing = []
    for depot_id in STEAM_DEPOT_IDS:
        depot = root / f"depot_{depot_id}"
        if depot.is_symlink():
            return {
                "ok": False,
                "state": "failed",
                "message": f"Steam depot {depot_id} is a symlink: {depot}",
            }
        if not depot.exists():
            missing.append(depot_id)
            continue
        try:
            safe_depot = _reject_symlinked_path_components(depot, f"Steam depot {depot_id}")
        except RuntimeError as error:
            return {"ok": False, "state": "failed", "message": str(error)}
        if not safe_depot.is_dir():
            return {
                "ok": False,
                "state": "failed",
                "message": f"Steam depot {depot_id} is not a directory: {safe_depot}",
            }

        file_count = 0
        for entry in safe_depot.rglob("*"):
            if entry.is_symlink():
                return {
                    "ok": False,
                    "state": "failed",
                    "message": f"Steam depot {depot_id} contains a symlink: {entry}",
                }
            if entry.is_dir():
                continue
            if not entry.is_file():
                return {
                    "ok": False,
                    "state": "failed",
                    "message": f"Steam depot {depot_id} contains a special file: {entry}",
                }
            file_count += 1
        if file_count == 0:
            missing.append(depot_id)
            continue
        directories[depot_id] = str(safe_depot)

    if missing:
        return {
            "ok": False,
            "state": "incomplete",
            "message": (
                "Steam depot output is incomplete or empty for: "
                + ", ".join(missing)
                + ". No game files have been changed."
            ),
            "missing_depots": missing,
            "content_root": str(root),
        }

    return {
        "ok": True,
        "state": "complete",
        "content_root": str(root),
        "depot_directories": directories,
        "target_version": target.executable_version,
        "message": (
            "All three Steam Client depot folders are present and readable. "
            "Wyrd will now build a separate staging directory and verify SkyrimSE.exe."
        ),
    }


def initial_steam_depot_progress(
    target_key: str,
    *,
    first_command_copied: bool = False,
) -> dict:
    """Create ordered per-depot copy/completion state for a target runtime."""
    commands = steam_console_commands(target_key)
    return {
        item["depot_id"]: {
            "copied": bool(first_command_copied and index == 0),
            "complete": False,
        }
        for index, item in enumerate(commands)
    }


def validate_steam_depot_progress(
    target_key: str,
    progress: dict | None = None,
    *,
    legacy_commands_copied: int | None = None,
) -> dict:
    """Validate per-depot state, or migrate the previous sequential counter.

    A later depot cannot be copied until the previous depot is confirmed
    complete. Legacy sessions are migrated conservatively: every command
    before the last copied command was confirmed complete by the old workflow.
    """
    commands = steam_console_commands(target_key)
    depot_ids = [item["depot_id"] for item in commands]

    if progress is None:
        if type(legacy_commands_copied) is not int or not 1 <= legacy_commands_copied <= len(depot_ids):
            raise ValueError("Saved depot progress is missing or invalid.")
        progress = {
            depot_id: {
                "copied": index < legacy_commands_copied,
                "complete": index < legacy_commands_copied - 1,
            }
            for index, depot_id in enumerate(depot_ids)
        }

    if not isinstance(progress, dict) or set(progress) != set(depot_ids):
        raise ValueError("Saved depot progress does not match the selected target.")

    normalized = {}
    previous_complete = True
    for depot_id in depot_ids:
        item = progress.get(depot_id)
        if (
            not isinstance(item, dict)
            or type(item.get("copied")) is not bool
            or type(item.get("complete")) is not bool
        ):
            raise ValueError(f"Saved progress for depot {depot_id} is invalid.")
        copied = item["copied"]
        complete = item["complete"]
        if complete and not copied:
            raise ValueError(f"Depot {depot_id} cannot be complete before its command is copied.")
        if copied and not previous_complete:
            raise ValueError(
                f"Depot {depot_id} cannot be copied until the previous depot is confirmed complete."
            )
        if complete and not previous_complete:
            raise ValueError(
                f"Depot {depot_id} cannot be completed until the previous depot is confirmed complete."
            )
        normalized[depot_id] = {"copied": copied, "complete": complete}
        previous_complete = complete

    return normalized
