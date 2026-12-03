"""Safe staging, deployment and restore operations for Skyrim downgrades.

Downloader output is treated as untrusted input. This module owns only the
Wyrd staging directory and explicit game-folder swap; it never touches
Steam settings, compatdata or saves.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import stat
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



def _raise_game_walk_error(error: OSError) -> None:
    raise error


def _update_tree_digest(
    digest: "hashlib._Hash",
    relative_path: str,
    entry_type: bytes,
    payload: bytes,
) -> None:
    """Hash a typed filesystem entry with length-delimited fields."""
    encoded_path = os.fsencode(relative_path)
    digest.update(len(encoded_path).to_bytes(8, "big"))
    digest.update(encoded_path)
    digest.update(entry_type)
    digest.update(len(payload).to_bytes(8, "big"))
    digest.update(payload)


def _game_tree_digest(root: Path) -> tuple[str, int, int, int]:
    """Hash regular files, directories and symlinks without following links.

    Dangling and valid symlinks are included as link entries. Their target text
    is hashed, not opened. Sockets, devices, FIFOs and hard-linked regular
    files remain rejected.
    """
    root = _safe_directory(root, "Skyrim backup source")
    digest = hashlib.sha256()
    file_count = 0
    symlink_count = 0
    total_bytes = 0

    for current, directory_names, file_names in os.walk(
        root, topdown=True, followlinks=False, onerror=_raise_game_walk_error
    ):
        current_path = Path(current)
        directory_names.sort()
        file_names.sort()

        for name in directory_names:
            item = current_path / name
            relative = item.relative_to(root).as_posix()
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode):
                target = os.fsencode(os.readlink(item))
                mode = (info.st_mode & 0o7777).to_bytes(4, "big")
                _update_tree_digest(digest, relative, b"SYMLINK", mode + target)
                symlink_count += 1
                total_bytes += info.st_size
                continue
            if not stat.S_ISDIR(info.st_mode):
                raise RuntimeError(
                    f"Unsupported directory entry in Skyrim backup source: {item}"
                )
            mode = (info.st_mode & 0o7777).to_bytes(4, "big")
            _update_tree_digest(digest, relative, b"DIRECTORY", mode)

        for name in file_names:
            item = current_path / name
            relative = item.relative_to(root).as_posix()
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode):
                target = os.fsencode(os.readlink(item))
                mode = (info.st_mode & 0o7777).to_bytes(4, "big")
                _update_tree_digest(digest, relative, b"SYMLINK", mode + target)
                symlink_count += 1
                total_bytes += info.st_size
                continue
            if not stat.S_ISREG(info.st_mode):
                raise RuntimeError(
                    f"Unsupported file entry in Skyrim backup source: {item}"
                )
            if info.st_nlink != 1:
                raise RuntimeError(
                    f"Hard-linked game file is not accepted in a backup: {item}"
                )
            mode = (info.st_mode & 0o7777).to_bytes(4, "big")
            file_hash = bytes.fromhex(_sha256(item))
            payload = mode + info.st_size.to_bytes(8, "big") + file_hash
            _update_tree_digest(digest, relative, b"FILE", payload)
            file_count += 1
            total_bytes += info.st_size

    if file_count == 0:
        raise RuntimeError("The Skyrim backup source contains no regular files.")
    return digest.hexdigest(), file_count, symlink_count, total_bytes


def create_verified_game_backup(game_directory: Path) -> dict:
    """Copy the installed Skyrim directory to a separate, verified Wyrd backup.

    This is an explicit pre-Apply snapshot. Apply still performs its own atomic
    directory move as the immediate rollback/backup during installation.
    """
    game = _safe_directory(game_directory, "Skyrim game")
    if not (game / "SkyrimSE.exe").is_file():
        raise RuntimeError("The installed Skyrim directory does not contain SkyrimSE.exe.")
    version = read_skyrim_runtime_version(game)
    if not version:
        raise RuntimeError("The installed Skyrim executable version could not be verified.")

    source_digest, source_files, source_symlinks, source_bytes = _game_tree_digest(game)
    content_snapshot = _creation_club_inventory(game)
    safety_margin = max(_GIB, int(source_bytes * 0.05))
    available = shutil.disk_usage(game.parent).free
    required = source_bytes + safety_margin
    if available < required:
        raise RuntimeError(
            f"Not enough free space for a complete Skyrim backup. "
            f"Required: {_format_size(required)}; available: {_format_size(available)}."
        )

    backup = _unique_sibling(game, "pre-Apply backup")
    temporary = Path(tempfile.mkdtemp(
        prefix=f".{game.name}.wyrd-backup-",
        dir=str(game.parent),
    ))
    try:
        shutil.rmtree(temporary)
        shutil.copytree(game, temporary, copy_function=shutil.copy2, symlinks=True)
        copied_digest, copied_files, copied_symlinks, copied_bytes = _game_tree_digest(temporary)
        source_digest_after, source_files_after, source_symlinks_after, source_bytes_after = _game_tree_digest(game)
        if (
            copied_digest != source_digest
            or copied_files != source_files
            or copied_symlinks != source_symlinks
            or copied_bytes != source_bytes
            or source_digest_after != source_digest
            or source_files_after != source_files
            or source_symlinks_after != source_symlinks
            or source_bytes_after != source_bytes
        ):
            raise RuntimeError(
                "The installed game or backup copy changed during backup verification. "
                "The incomplete backup will be removed."
            )
        backup_version = read_skyrim_runtime_version(temporary)
        backup_content_snapshot = _creation_club_inventory(temporary)
        if backup_content_snapshot["sha256"] != content_snapshot["sha256"]:
            raise RuntimeError("Creation Club content changed during backup verification.")
        if backup_version != version:
            raise RuntimeError(
                f"Backup executable version mismatch: expected {version}, "
                f"found {backup_version or 'unknown'}."
            )
        temporary.rename(backup)
        return {
            "ok": True,
            "backup_directory": str(backup),
            "backup_version": version,
            "file_count": copied_files,
            "symlink_count": copied_symlinks,
            "size_bytes": copied_bytes,
            "sha256": copied_digest,
            "creation_club_manifest_sha256": backup_content_snapshot["sha256"],
            "creation_club_file_count": backup_content_snapshot["file_count"],
            "creation_club_plugin_count": backup_content_snapshot["plugin_count"],
            "message": (
                f"Verified backup of Skyrim {version}: {copied_files:,} files and "
                f"{copied_symlinks:,} symbolic links "
                f"({_format_size(copied_bytes)}) at {backup}."
            ),
        }
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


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
            depot_id: _safe_directory(depot_directories[depot_id], f"download depot {depot_id}")
            for depot_id in STEAM_DEPOT_IDS
        }
        content_snapshot = _creation_club_inventory(game)
        unique_files: dict[str, tuple[str, int]] = {}
        for depot_id in STEAM_DEPOT_IDS:
            source_root = sources[depot_id]
            for source in sorted(source_root.rglob("*")):
                if source.is_symlink():
                    raise RuntimeError(f"Depot {depot_id} contains a symlink: {source}")
                relative = source.relative_to(source_root)
                if relative.is_absolute() or ".." in relative.parts:
                    raise RuntimeError(f"Depot {depot_id} contains an unsafe path: {relative}")
                if source.is_dir():
                    continue
                if not source.is_file():
                    raise RuntimeError(f"Depot {depot_id} contains a special filesystem entry: {source}")
                # DepotDownloader's own manifests/resume metadata is not game
                # content. It is validated by the adapter and excluded from
                # both the stage-space estimate and the deployed game tree.
                if relative.parts and relative.parts[0] == ".DepotDownloader":
                    continue
                key = relative.as_posix()
                size = source.stat(follow_symlinks=False).st_size
                digest = _sha256(source)
                prior = unique_files.get(key)
                if prior is not None and prior[0] != digest:
                    raise RuntimeError(
                        f"Downloaded depots contain conflicting files at {key}; "
                        "the installed game was not changed."
                    )
                unique_files[key] = (digest, size)

        stage_bytes = sum(size for _digest, size in unique_files.values()) + content_snapshot["size_bytes"]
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
        "creation_club_file_count": content_snapshot["file_count"],
        "creation_club_size_bytes": content_snapshot["size_bytes"],
        "creation_club_manifest_sha256": content_snapshot["sha256"],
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
    source_version = read_skyrim_runtime_version(game)
    if not source_version:
        raise RuntimeError("The installed Skyrim executable version could not be verified before staging.")
    source_game_digest, _source_files, _source_links, _source_bytes = _game_tree_digest(game)
    content_snapshot = _creation_club_inventory(game)

    if set(depot_directories) != set(STEAM_DEPOT_IDS):
        raise RuntimeError(
            "A complete Skyrim downgrade requires downloaded depot directories "
            + ", ".join(STEAM_DEPOT_IDS) + ". No staging was created."
        )

    sources = {
        depot_id: _safe_directory(depot_directories[depot_id], f"download depot {depot_id}")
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
                relative = source.relative_to(source_root)
                if relative.is_absolute() or ".." in relative.parts:
                    raise RuntimeError(f"Depot {depot_id} contains an unsafe path: {relative}")
                if source.is_dir():
                    continue
                if not source.is_file():
                    raise RuntimeError(
                        f"Depot {depot_id} contains an unsupported filesystem entry: {source}"
                    )
                # This is DepotDownloader bookkeeping, not a Skyrim payload.
                # The download adapter independently checks this tree for
                # symlinks and special files before staging is offered.
                if relative.parts and relative.parts[0] == ".DepotDownloader":
                    continue
                relative_key = relative.as_posix()
                source_hash = _sha256(source)
                source_size = source.stat(follow_symlinks=False).st_size
                previous = copied.get(relative_key)
                if previous is not None:
                    if previous != (source_hash, source_size):
                        raise RuntimeError(
                            f"Downloaded depots contain conflicting files at {relative_key}; "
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
        # Preserve the installed Creation Club payload. Steam depot files remain
        # authoritative for the base game, but existing cc*-named files take
        # precedence where a depot includes a same-path Creation Club asset.
        cc_conflicts = 0
        for item in content_snapshot["files"]:
            relative = item["relative"]
            relative_key = relative.as_posix()
            destination = stage / relative
            previous = copied.get(relative_key)
            if previous is not None and previous[0] != item["sha256"]:
                cc_conflicts += 1
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item["source"], destination)
            staged_hash = _sha256(destination)
            source_hash_after_copy = _sha256(item["source"])
            if staged_hash != item["sha256"] or source_hash_after_copy != item["sha256"]:
                raise RuntimeError(
                    f"Creation Club file changed during copying or failed verification: {relative_key}"
                )
            if previous is not None:
                total_bytes -= previous[1]
            copied[relative_key] = (item["sha256"], item["size_bytes"])
            total_bytes += item["size_bytes"]

        if content_snapshot["ccc"] is not None:
            item = content_snapshot["ccc"]
            destination = stage / "Skyrim.ccc"
            shutil.copy2(item["source"], destination)
            if _sha256(destination) != item["sha256"] or _sha256(item["source"]) != item["sha256"]:
                raise RuntimeError("Skyrim.ccc changed during copying or failed verification.")
            previous = copied.get("Skyrim.ccc")
            if previous is not None:
                total_bytes -= previous[1]
            copied["Skyrim.ccc"] = (item["sha256"], item["size_bytes"])
            total_bytes += item["size_bytes"]
            _validate_ccc_plugins(stage, content_snapshot["ccc_entries"])

        current_content_snapshot = _creation_club_inventory(game)
        current_game_digest, _current_files, _current_links, _current_bytes = _game_tree_digest(game)
        if current_content_snapshot["sha256"] != content_snapshot["sha256"]:
            raise RuntimeError("Creation Club content changed while staging; the stage was discarded.")
        if current_game_digest != source_game_digest:
            raise RuntimeError("The installed Skyrim folder changed while staging; the stage was discarded.")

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
            "source_game_version": source_version,
            "source_game_sha256": source_game_digest,
            "creation_club_manifest_sha256": content_snapshot["sha256"],
            "creation_club_file_count": content_snapshot["file_count"],
            "creation_club_plugin_count": content_snapshot["plugin_count"],
            "creation_club_size_bytes": content_snapshot["size_bytes"],
            "creation_club_conflict_count": cc_conflicts,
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
    expected_source_game_sha256: str | None = None,
    expected_creation_club_manifest_sha256: str | None = None,
    expected_source_version: str | None = None,
    allow_new_content_catalog: bool = False,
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
    if expected_source_version and prior_version != expected_source_version:
        raise RuntimeError(
            f"The installed Skyrim version changed after staging: expected source {expected_source_version}, "
            f"found {prior_version}. Re-stage against the current installation."
        )
    if expected_source_game_sha256:
        current_digest, _files, _links, _bytes = _game_tree_digest(game)
        if current_digest != expected_source_game_sha256:
            raise RuntimeError(
                "The installed Skyrim files changed after staging/backup (for example, Steam may have "
                "replaced or repaired the game). Apply was blocked. Re-stage the current installation "
                "and create a new verified backup."
            )
    if expected_creation_club_manifest_sha256:
        current_content = _creation_club_inventory(game)
        if current_content["sha256"] != expected_creation_club_manifest_sha256:
            raise RuntimeError(
                "The installed Creation Club files or Skyrim.ccc changed after staging. "
                "Apply was blocked; stage and back up the current installation again."
            )
    catalog = inspect_skyrim_content_catalog(game)
    if catalog.get("new_format") and not allow_new_content_catalog:
        raise RuntimeError(
            "A post-1.7 ContentCatalog.txt was detected in the AppID 489830 Proton prefix. "
            "It may crash older Skyrim runtimes. Wyrd does not modify the prefix; inspect or "
            "explicitly acknowledge this warning before applying. "
            f"File: {catalog.get('path')}"
        )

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
    recognized_prefixes = (
        f"{game.name} (Wyrd backup ",
        f"{game.name} (Wyrd pre-Apply backup ",
    )
    if not backup.name.startswith(recognized_prefixes):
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
