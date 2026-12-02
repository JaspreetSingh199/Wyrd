"""Safe staging, deployment and restore operations for Skyrim downgrades.

Steam Client downloading and UI confirmation are deliberately separate. This module
never starts Steam/Proton, modifies Steam settings or touches compatdata/saves.
"""
from __future__ import annotations

import hashlib
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from mo2_registry import _reject_symlinked_path_components
from skyrim_depot_catalog import STEAM_DEPOT_IDS, get_downgrade_target
from skyrim_version import read_skyrim_runtime_version


def _safe_directory(path: Path, label: str) -> Path:
    candidate = _reject_symlinked_path_components(Path(path), label)
    resolved = candidate.resolve(strict=True)
    if not resolved.is_dir():
        raise RuntimeError(f"The {label} directory is missing or invalid: {resolved}")
    return resolved


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _unique_sibling(game_directory: Path, label: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    base = game_directory.parent / f"{game_directory.name} (Wyrd {label} {stamp})"
    candidate = base
    suffix = 2
    while candidate.exists() or candidate.is_symlink():
        candidate = base.with_name(f"{base.name} ({suffix})")
        suffix += 1
    return candidate



_GIB = 1024 ** 3


def _format_size(byte_count: int) -> str:
    value = float(max(0, byte_count))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.2f} {unit}"
        value /= 1024
    return f"{value:.2f} TiB"


def _regular_file_bytes(directory: Path, *, skip_symlinks: bool, label: str) -> tuple[int, int]:
    """Count regular files without following symlinks."""
    total = 0
    count = 0
    try:
        for entry in directory.rglob("*"):
            if entry.is_symlink():
                if skip_symlinks:
                    continue
                raise RuntimeError(f"{label} contains a symlink: {entry}")
            if entry.is_dir():
                continue
            if not entry.is_file():
                raise RuntimeError(f"{label} contains a special filesystem entry: {entry}")
            metadata = entry.stat(follow_symlinks=False)
            total += metadata.st_size
            count += 1
    except OSError as error:
        raise RuntimeError(f"Could not inspect {label} storage usage: {error}") from error
    return total, count


def inspect_download_space(
    game_directory: Path,
    estimated_download_gb: int,
    *,
    safety_margin_ratio: float = 0.05,
    minimum_safety_margin_bytes: int = _GIB,
) -> dict:
    """Conservatively check room for Steam's depot download plus a full stage.

    The installed game size is used as a conservative staging-size proxy before
    Steam has downloaded the target depots. Once depots exist, the exact unique
    staged payload is measured again by inspect_staging_space().
    """
    if type(estimated_download_gb) is not int or estimated_download_gb <= 0:
        return {"ok": False, "message": "The target download-size estimate is invalid."}
    if not 0 <= safety_margin_ratio <= 0.5 or minimum_safety_margin_bytes < 0:
        return {"ok": False, "message": "The disk-space safety margin configuration is invalid."}

    try:
        game = _safe_directory(game_directory, "Skyrim game")
        if not (game / "SkyrimSE.exe").is_file():
            return {"ok": False, "message": "The detected Skyrim directory does not contain SkyrimSE.exe."}
        parent = _safe_directory(game.parent, "Skyrim game parent")
        if parent != game.parent.resolve(strict=True):
            return {"ok": False, "message": "The Skyrim game parent directory could not be verified safely."}
        game_bytes, game_files = _regular_file_bytes(
            game, skip_symlinks=False, label="the current Skyrim installation"
        )
        available = shutil.disk_usage(parent).free
    except (OSError, RuntimeError) as error:
        return {"ok": False, "message": str(error)}

    download_bytes = estimated_download_gb * _GIB
    combined = download_bytes + game_bytes
    margin = max(minimum_safety_margin_bytes, int(combined * safety_margin_ratio))
    required = combined + margin
    enough = available >= required
    return {
        "ok": enough,
        "download_estimate_bytes": download_bytes,
        "staging_proxy_bytes": game_bytes,
        "staging_proxy_file_count": game_files,
        "safety_margin_bytes": margin,
        "required_bytes": required,
        "available_bytes": available,
        "shortfall_bytes": max(0, required - available),
        "message": (
            "Disk-space preflight passed: approximately "
            f"{_format_size(download_bytes)} for Steam downloads, "
            f"{_format_size(game_bytes)} for the staged game, and "
            f"{_format_size(margin)} reserved. "
            f"{_format_size(available)} is currently free."
            if enough else
            "Not enough free space to safely download and stage Skyrim. "
            f"Estimated requirement: {_format_size(required)} "
            f"(download {_format_size(download_bytes)} + stage proxy "
            f"{_format_size(game_bytes)} + reserve {_format_size(margin)}); "
            f"available: {_format_size(available)}. Free at least "
            f"{_format_size(required - available)} before starting."
        ),
    }


def inspect_download_space_volumes(
    game_directory: Path,
    estimated_download_gb: int,
    download_volumes: tuple[Path, ...] | list[Path],
    *,
    safety_margin_ratio: float = 0.05,
    minimum_safety_margin_bytes: int = _GIB,
) -> dict:
    """Check download and stage capacity on every known filesystem.

    The depot download estimate is reserved on each distinct candidate cache
    filesystem because discovery may locate the cache on any of those volumes.
    The staging proxy is reserved only on the game filesystem. Unknown/unmounted
    candidate volumes fail closed instead of being silently ignored.
    """
    base = inspect_download_space(
        game_directory,
        estimated_download_gb,
        safety_margin_ratio=safety_margin_ratio,
        minimum_safety_margin_bytes=minimum_safety_margin_bytes,
    )
    if not base.get("ok"):
        return base
    if not download_volumes:
        return {
            "ok": False,
            "message": "Wyrd could not identify any Steam depot-cache filesystem to check. Download is blocked.",
        }

    download_bytes = base["download_estimate_bytes"]
    margin = max(minimum_safety_margin_bytes, int(download_bytes * safety_margin_ratio))
    checked: dict[str, dict] = {}
    try:
        for value in download_volumes:
            candidate = Path(value).expanduser()
            safe = _safe_directory(candidate, "Steam depot-cache filesystem")
            usage = shutil.disk_usage(safe)
            checked[str(safe)] = {
                "available_bytes": usage.free,
                "required_bytes": download_bytes + margin,
                "shortfall_bytes": max(0, download_bytes + margin - usage.free),
                "ok": usage.free >= download_bytes + margin,
            }
    except (OSError, RuntimeError) as error:
        return {"ok": False, "message": f"Could not safely inspect a Steam depot-cache filesystem: {error}"}

    failed = [
        f"{path}: {_format_size(item['available_bytes'])} free; "
        f"{_format_size(item['required_bytes'])} required"
        for path, item in checked.items()
        if not item["ok"]
    ]
    enough = not failed
    return {
        **base,
        "ok": enough,
        "download_volumes": checked,
        "message": (
            base["message"]
            + " Steam depot-cache volume checks passed for "
            + ", ".join(sorted(checked))
            if enough else
            "Steam depot-cache disk-space preflight failed. "
            + "; ".join(failed)
            + ". Free space on the listed volume(s) before downloading."
        ),
    }


def inspect_staging_space(
    game_directory: Path,
    depot_directories: dict[str, Path],
    *,
    safety_margin_ratio: float = 0.05,
    minimum_safety_margin_bytes: int = _GIB,
) -> dict:
    """Hash and size the exact unique depot payload before allocating a stage."""
    try:
        game = _safe_directory(game_directory, "Skyrim game")
        if set(depot_directories) != set(STEAM_DEPOT_IDS):
            return {
                "ok": False,
                "message": "A complete staging preflight requires all three Skyrim depots.",
            }
        if not 0 <= safety_margin_ratio <= 0.5 or minimum_safety_margin_bytes < 0:
            return {"ok": False, "message": "The staging safety margin configuration is invalid."}

        sources = {
            depot_id: _safe_directory(depot_directories[depot_id], f"Steam depot {depot_id}")
            for depot_id in STEAM_DEPOT_IDS
        }
        unique_files: dict[str, tuple[str, int]] = {}
        for depot_id in STEAM_DEPOT_IDS:
            source_root = sources[depot_id]
            for source in sorted(source_root.rglob("*")):
                if source.is_symlink():
                    raise RuntimeError(f"Depot {depot_id} contains a symlink: {source}")
                if source.is_dir():
                    continue
                if not source.is_file():
                    raise RuntimeError(f"Depot {depot_id} contains a special filesystem entry: {source}")
                relative = source.relative_to(source_root)
                if relative.is_absolute() or ".." in relative.parts:
                    raise RuntimeError(f"Depot {depot_id} contains an unsafe path: {relative}")
                key = relative.as_posix()
                size = source.stat(follow_symlinks=False).st_size
                digest = _sha256(source)
                prior = unique_files.get(key)
                if prior is not None and prior[0] != digest:
                    raise RuntimeError(
                        f"Steam depots contain conflicting files at {key}; "
                        "the installed game was not changed."
                    )
                unique_files[key] = (digest, size)

        stage_bytes = sum(size for _digest, size in unique_files.values())
        available = shutil.disk_usage(game.parent).free
    except (OSError, RuntimeError) as error:
        return {"ok": False, "message": str(error)}

    margin = max(minimum_safety_margin_bytes, int(stage_bytes * safety_margin_ratio))
    required = stage_bytes + margin
    enough = available >= required
    return {
        "ok": enough,
        "stage_bytes": stage_bytes,
        "file_count": len(unique_files),
        "safety_margin_bytes": margin,
        "required_bytes": required,
        "available_bytes": available,
        "shortfall_bytes": max(0, required - available),
        "message": (
            f"Staging disk-space preflight passed: {_format_size(stage_bytes)} "
            f"for {len(unique_files):,} unique files, plus {_format_size(margin)} reserve; "
            f"{_format_size(available)} is free on the staging filesystem."
            if enough else
            "Not enough free space to create the verified staging directory. "
            f"Required: {_format_size(required)} "
            f"({_format_size(stage_bytes)} staged payload + {_format_size(margin)} reserve); "
            f"available: {_format_size(available)}. Free at least "
            f"{_format_size(required - available)} before staging."
        ),
    }


def preview_backup_directory(game_directory: Path) -> Path:
    """Return the exact unused sibling path that the apply confirmation will show."""
    game = _safe_directory(game_directory, "Skyrim game")
    return _unique_sibling(game, "backup")


def prepare_staging_directory(
    game_directory: Path,
    depot_directories: dict[str, Path],
    target_key: str,
) -> dict:
    """Build and verify a clean target game directory beside the current install.

    Every supported depot must be supplied. Duplicate relative paths are
    accepted only when their contents are byte-identical. Symlinks and special
    files are rejected. A failed preparation removes only its Wyrd-owned stage.
    """
    target = get_downgrade_target(target_key)
    game = _safe_directory(game_directory, "Skyrim game")
    if game.name in {"", ".", ".."} or not (game / "SkyrimSE.exe").is_file():
        raise RuntimeError("The detected Skyrim directory does not contain SkyrimSE.exe.")

    if set(depot_directories) != set(STEAM_DEPOT_IDS):
        raise RuntimeError(
            "A complete Skyrim downgrade requires depot directories "
            + ", ".join(STEAM_DEPOT_IDS) + ". No staging was created."
        )

    sources = {
        depot_id: _safe_directory(depot_directories[depot_id], f"Steam depot {depot_id}")
        for depot_id in STEAM_DEPOT_IDS
    }
    # Recheck immediately before allocating a stage. The earlier scan shown
    # to the user is advisory because Steam/other applications may consume space.
    space = inspect_staging_space(game, sources)
    if not space.get("ok"):
        raise RuntimeError(space.get("message", "Staging disk-space preflight failed."))
    stage = Path(tempfile.mkdtemp(
        prefix=f".{game.name}.wyrd-stage-",
        dir=str(game.parent),
    ))
    copied: dict[str, tuple[str, int]] = {}
    total_bytes = 0

    try:
        for depot_id in STEAM_DEPOT_IDS:
            source_root = sources[depot_id]
            for source in sorted(source_root.rglob("*")):
                if source.is_symlink():
                    raise RuntimeError(
                        f"Depot {depot_id} contains a symlink; refusing to stage it: {source}"
                    )
                if source.is_dir():
                    continue
                if not source.is_file():
                    raise RuntimeError(
                        f"Depot {depot_id} contains an unsupported filesystem entry: {source}"
                    )

                relative = source.relative_to(source_root)
                if relative.is_absolute() or ".." in relative.parts:
                    raise RuntimeError(f"Depot {depot_id} contains an unsafe path: {relative}")
                relative_key = relative.as_posix()
                source_hash = _sha256(source)
                source_size = source.stat(follow_symlinks=False).st_size
                previous = copied.get(relative_key)
                if previous is not None:
                    if previous != (source_hash, source_size):
                        raise RuntimeError(
                            f"Steam depots contain conflicting files at {relative_key}; "
                            "the game was not changed."
                        )
                    continue

                destination = stage / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
                staged_hash = _sha256(destination)
                source_hash_after_copy = _sha256(source)
                if staged_hash != source_hash or source_hash_after_copy != source_hash:
                    raise RuntimeError(
                        f"Depot file changed during copying or failed verification: {relative_key}"
                    )
                copied[relative_key] = (source_hash, source_size)
                total_bytes += source_size
        staged_version = read_skyrim_runtime_version(stage)
        if staged_version != target.executable_version:
            raise RuntimeError(
                f"Staged Skyrim executable reports {staged_version or 'an unknown version'}, "
                f"not the requested {target.executable_version}. The installed game was not changed."
            )
        return {
            "ok": True,
            "stage_directory": str(stage),
            "target_version": target.executable_version,
            "file_count": len(copied),
            "size_bytes": total_bytes,
            "available_bytes_before_staging": space["available_bytes"],
            "safety_margin_bytes": space["safety_margin_bytes"],
            "required_bytes": space["required_bytes"],
            "message": (
                f"Verified staging directory for Skyrim {target.executable_version}. "
                f"Copied {len(copied):,} unique files ({_format_size(total_bytes)}); "
                f"disk-space preflight reserved {_format_size(space['safety_margin_bytes'])}."
            ),
        }
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def apply_staged_downgrade(
    game_directory: Path,
    stage_directory: Path,
    target_key: str,
    *,
    confirmed: bool = False,
    backup_directory: Path | None = None,
) -> dict:
    """Atomically replace the game directory with a verified stage and retain backup."""
    if not confirmed:
        raise RuntimeError("Applying a Skyrim downgrade requires explicit user confirmation.")

    target = get_downgrade_target(target_key)
    game = _safe_directory(game_directory, "Skyrim game")
    stage = _safe_directory(stage_directory, "Wyrd staging")
    if stage.parent != game.parent:
        raise RuntimeError("The staging directory must be beside the installed game directory.")
    if not stage.name.startswith(f".{game.name}.wyrd-stage-"):
        raise RuntimeError("The selected staging directory is not a Wyrd-owned Skyrim stage.")
    if stage.stat().st_dev != game.parent.stat().st_dev:
        raise RuntimeError("The staging directory and game directory must be on the same filesystem.")

    staged_version = read_skyrim_runtime_version(stage)
    if staged_version != target.executable_version:
        raise RuntimeError(
            f"Staged executable version mismatch: expected {target.executable_version}, "
            f"found {staged_version or 'unknown'}."
        )
    prior_version = read_skyrim_runtime_version(game)
    if not prior_version:
        raise RuntimeError("The currently installed Skyrim executable version could not be verified.")

    backup = (
        Path(backup_directory).expanduser()
        if backup_directory is not None
        else _unique_sibling(game, "backup")
    )
    if backup.parent.resolve(strict=True) != game.parent.resolve(strict=True):
        raise RuntimeError("The backup destination must be beside the installed game directory.")
    if not backup.name.startswith(f"{game.name} (Wyrd backup "):
        raise RuntimeError("The backup destination is not a recognized Wyrd backup path.")
    if backup.exists() or backup.is_symlink():
        raise RuntimeError("The planned backup destination already exists; no game files were changed.")
    # The preview and apply are separated by user interaction. Fail closed if
    # the destination appeared or became a symlink before the directory swap.
    try:
        if backup.parent.resolve(strict=True) != game.parent.resolve(strict=True):
            raise RuntimeError("The backup destination parent changed before apply.")
        if backup.exists() or backup.is_symlink():
            raise RuntimeError("The planned backup destination is no longer available.")
    except OSError as error:
        raise RuntimeError(f"Could not revalidate backup destination: {error}") from error
    try:
        game.rename(backup)
        stage.rename(game)
    except OSError as error:
        if not game.exists() and backup.is_dir():
            try:
                backup.rename(game)
            except OSError as rollback_error:
                raise RuntimeError(
                    f"Downgrade swap failed ({error}) and automatic rollback also failed "
                    f"({rollback_error}). The original game remains at {backup}."
                ) from rollback_error
        raise RuntimeError(
            f"Could not install the staged Skyrim directory; original game was restored: {error}"
        ) from error

    installed_version = read_skyrim_runtime_version(game)
    if installed_version != target.executable_version:
        failed = _unique_sibling(game, "failed-downgrade")
        try:
            game.rename(failed)
            backup.rename(game)
        except OSError as rollback_error:
            raise RuntimeError(
                f"Installed version verification failed and rollback needs manual attention. "
                f"Original backup: {backup}; failed install: {failed if failed.exists() else game}. "
                f"Rollback error: {rollback_error}"
            ) from rollback_error
        raise RuntimeError(
            f"Installed executable reports {installed_version or 'unknown'}, not "
            f"{target.executable_version}. The original game was restored."
        )

    return {
        "ok": True,
        "game_directory": str(game),
        "prior_version": prior_version,
        "installed_version": installed_version,
        "backup_directory": str(backup),
        "message": (
            f"Skyrim {installed_version} installed. The original {prior_version} game "
            f"was retained at {backup}."
        ),
    }


def restore_game_backup(
    game_directory: Path,
    backup_directory: Path,
    *,
    expected_version: str | None = None,
    confirmed: bool = False,
) -> dict:
    """Restore a Wyrd-created full game backup, retaining the currently installed version."""
    if not confirmed:
        raise RuntimeError("Restoring a Skyrim backup requires explicit user confirmation.")

    game = _safe_directory(game_directory, "current Skyrim game")
    backup = _safe_directory(backup_directory, "Wyrd Skyrim backup")
    if backup.parent != game.parent:
        raise RuntimeError("The backup must be beside the installed Skyrim directory.")
    if not backup.name.startswith(f"{game.name} (Wyrd backup "):
        raise RuntimeError("The selected directory is not a recognized Wyrd Skyrim backup.")

    backup_version = read_skyrim_runtime_version(backup)
    if not backup_version:
        raise RuntimeError("The backup's Skyrim executable version could not be verified.")
    if expected_version and backup_version != expected_version:
        raise RuntimeError(
            f"Backup version mismatch: expected {expected_version}, found {backup_version}."
        )
    current_version = read_skyrim_runtime_version(game)
    if not current_version:
        raise RuntimeError("The currently installed Skyrim executable version could not be verified.")

    retained = _unique_sibling(game, f"before-restore-{current_version}")
    if retained.parent.resolve(strict=True) != game.parent.resolve(strict=True):
        raise RuntimeError("The retained-game destination must be beside the installed game directory.")
    if retained.exists() or retained.is_symlink():
        raise RuntimeError("The retained-game destination already exists; no files were changed.")
    try:
        if retained.exists() or retained.is_symlink():
            raise RuntimeError("The retained-game destination is no longer available.")
        game.rename(retained)
        backup.rename(game)
    except OSError as error:
        if not game.exists() and retained.is_dir():
            try:
                retained.rename(game)
            except OSError as rollback_error:
                raise RuntimeError(
                    f"Restore failed ({error}) and rollback failed ({rollback_error}). "
                    f"The current game remains at {retained}; backup remains at {backup}."
                ) from rollback_error
        raise RuntimeError(f"Could not restore the backup; current game was restored: {error}") from error

    restored_version = read_skyrim_runtime_version(game)
    if restored_version != backup_version:
        failed = _unique_sibling(game, "failed-restore")
        try:
            game.rename(failed)
            retained.rename(game)
            failed.rename(backup)
        except OSError as rollback_error:
            raise RuntimeError(
                f"Restored version verification failed and rollback needs manual attention. "
                f"Current game: {retained}; backup: {failed if failed.exists() else backup}. "
                f"Rollback error: {rollback_error}"
            ) from rollback_error
        raise RuntimeError(
            f"Restored executable reports {restored_version or 'unknown'}, not {backup_version}. "
            "The pre-restore game was put back."
        )

    return {
        "ok": True,
        "game_directory": str(game),
        "restored_version": restored_version,
        "retained_current_directory": str(retained),
        "message": (
            f"Restored Skyrim {restored_version}. The previously installed {current_version} "
            f"game was retained at {retained}."
        ),
    }
