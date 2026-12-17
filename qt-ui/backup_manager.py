"""Central, read-only inventory and guarded cleanup for persistent Wyrd backups.

Restore is delegated to each backup owner's existing verified restore routine.
This module only inventories game, Steam manifest and ContentCatalog backups,
and deletes the two small recovery families only after revalidating ownership.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from proton_runtime import managed_paths


def _safe_managed_directory(path: Path, label: str) -> Path | None:
    path = Path(path).expanduser()
    for component in (path, *path.parents):
        if component.is_symlink():
            raise RuntimeError(f"{label} contains a symlink: {component}")
    if not path.exists():
        return None
    if not path.is_dir():
        raise RuntimeError(f"{label} is not a directory: {path}")
    return path.resolve(strict=True)


def _path_size_without_following_links(root: Path) -> int:
    total = 0
    for current, directory_names, file_names in os.walk(root, topdown=True, followlinks=False):
        current_path = Path(current)
        safe_directories = []
        for name in directory_names:
            entry = current_path / name
            if entry.is_symlink():
                continue
            if entry.is_dir():
                safe_directories.append(name)
        directory_names[:] = safe_directories
        for name in file_names:
            entry = current_path / name
            try:
                info = entry.lstat()
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode):
                total += info.st_size
    return total


def _is_active_manifest_backup(backup_directory: Path) -> bool:
    try:
        from depotdownloader import list_managed_jobs
        jobs = list_managed_jobs()
    except (OSError, RuntimeError, ValueError):
        # If Wyrd cannot inspect job ownership, fail closed and do not permit deletion.
        return True
    expected = backup_directory.resolve(strict=True)
    for job in jobs:
        record = job.get("record") if isinstance(job, dict) else None
        protection = record.get("steam_manifest_protection") if isinstance(record, dict) else None
        if not isinstance(protection, dict) or not protection.get("active"):
            continue
        value = protection.get("backup_directory")
        if value:
            try:
                if Path(str(value)).expanduser().resolve(strict=True) == expected:
                    return True
            except (OSError, RuntimeError):
                return True
    return False


def _manifest_inventory(game: Path) -> list[dict]:
    root = managed_paths()["root"] / "downgrader" / "manifest-backups"
    resolved_root = _safe_managed_directory(root, "Steam manifest backup storage")
    if resolved_root is None:
        return []
    expected_manifest = game.parent.parent / "appmanifest_489830.acf"
    results = []
    for candidate in sorted(resolved_root.iterdir(), key=lambda item: item.name.casefold(), reverse=True):
        if candidate.is_symlink() or not candidate.is_dir():
            continue
        metadata_file = candidate / "backup.json"
        backup_file = candidate / "appmanifest_489830.acf"
        valid = False
        created_at = None
        state = "Needs attention"
        can_restore = False
        can_delete = False
        try:
            if metadata_file.is_symlink() or backup_file.is_symlink():
                raise RuntimeError("Backup contains a symlink.")
            metadata = json.loads(metadata_file.read_text(encoding="utf-8"))
            digest = hashlib.sha256(backup_file.read_bytes()).hexdigest()
            valid = (
                isinstance(metadata, dict)
                and metadata.get("schema_version") == 1
                and metadata.get("app_id") == "489830"
                and Path(str(metadata.get("manifest_path", ""))).resolve(strict=False)
                    == expected_manifest.resolve(strict=False)
                and metadata.get("original_sha256") == digest
                and backup_file.is_file()
            )
            if not valid:
                raise RuntimeError("Backup metadata or SHA-256 verification failed.")
            created_at = metadata.get("created_at")
            active = _is_active_manifest_backup(candidate)
            try:
                live_mode = stat.S_IMODE(expected_manifest.stat(follow_symlinks=False).st_mode)
            except OSError:
                live_mode = 0
            possibly_protected = bool(live_mode & 0o222 == 0)
            can_restore = True
            can_delete = not active and not possibly_protected
            state = (
                "Required by active update protection" if active else
                "Protection state uncertain; deletion disabled" if possibly_protected else
                "Verified original manifest"
            )
        except (OSError, ValueError, RuntimeError, TypeError):
            pass
        results.append({
            "kind": "manifest",
            "label": "Steam manifest",
            "name": "Original appmanifest_489830.acf",
            "path": str(candidate.resolve(strict=True)),
            "file_path": str(backup_file),
            "state": state,
            "created_at": created_at,
            "size_bytes": _path_size_without_following_links(candidate),
            "modified_at": candidate.stat().st_mtime,
            "can_restore": can_restore,
            "can_delete": can_delete,
        })
    return results


def _catalog_inventory() -> list[dict]:
    root = managed_paths()["root"] / "downgrader" / "content-catalog-recovery"
    resolved_root = _safe_managed_directory(root, "ContentCatalog recovery storage")
    if resolved_root is None:
        return []
    results = []
    for candidate in sorted(resolved_root.iterdir(), key=lambda item: item.name.casefold(), reverse=True):
        if candidate.is_symlink() or not candidate.is_dir():
            continue
        journal = candidate / "transaction.json"
        backup = candidate / "ContentCatalog.txt.original"
        valid = False
        created_at = None
        state = "Needs attention"
        can_restore = False
        can_delete = False
        try:
            if journal.is_symlink() or backup.is_symlink():
                raise RuntimeError("Recovery transaction contains a symlink.")
            metadata = json.loads(journal.read_text(encoding="utf-8"))
            digest = hashlib.sha256(backup.read_bytes()).hexdigest()
            valid = (
                isinstance(metadata, dict)
                and metadata.get("schema_version") == 1
                and Path(str(metadata.get("backup_path", ""))).resolve(strict=False)
                    == backup.resolve(strict=False)
                and metadata.get("sha256") == digest
                and backup.is_file()
            )
            if not valid:
                raise RuntimeError("Recovery journal or SHA-256 verification failed.")
            created_at = metadata.get("created_at")
            status = metadata.get("status")
            if status in {"prepared", "deactivated"}:
                state, can_restore = "Original catalog awaiting restore", True
            elif status == "restored":
                state, can_delete = "Restored; recovery copy can be removed", True
            else:
                state = f"Protected transaction state: {status or 'unknown'}"
        except (OSError, ValueError, RuntimeError, TypeError):
            pass
        results.append({
            "kind": "catalog",
            "label": "ContentCatalog",
            "name": "ContentCatalog.txt.original",
            "path": str(candidate.resolve(strict=True)),
            "file_path": str(backup),
            "state": state,
            "created_at": created_at,
            "size_bytes": _path_size_without_following_links(candidate),
            "modified_at": candidate.stat().st_mtime,
            "can_restore": can_restore,
            "can_delete": can_delete,
        })
    for candidate in sorted(resolved_root.iterdir(), key=lambda item: item.name.casefold(), reverse=True):
        if (
            candidate.is_symlink()
            or not candidate.is_file()
            or not re.fullmatch(r"regenerated-\d{8}T\d{12}Z\.txt", candidate.name)
        ):
            continue
        results.append({
            "kind": "catalog_displaced",
            "label": "ContentCatalog",
            "name": candidate.name,
            "path": str(candidate.resolve(strict=True)),
            "folder_path": str(resolved_root),
            "state": "Displaced regenerated catalog · inspect before deleting",
            "created_at": None,
            "size_bytes": candidate.stat().st_size,
            "modified_at": candidate.stat().st_mtime,
            "can_restore": False,
            "can_delete": True,
        })
    return results




def create_mo2_profile_modlist_backup(profile_directory: Path, prefix_root: Path, modlist_file: Path, original_bytes: bytes) -> Path:
    """Create a durable, byte-for-byte backup of a verified profile modlist."""
    profile = Path(profile_directory).expanduser()
    prefix = Path(prefix_root).expanduser()
    modlist = Path(modlist_file).expanduser()
    if profile.is_symlink() or not profile.is_dir() or prefix.is_symlink() or not prefix.is_dir():
        raise RuntimeError("The selected MO2 profile or Proton prefix is missing or unsafe.")
    resolved_profile = profile.resolve(strict=True)
    resolved_prefix = prefix.resolve(strict=True)
    try:
        resolved_profile.relative_to(resolved_prefix)
    except ValueError as error:
        raise RuntimeError("The selected MO2 profile is outside Skyrim's verified Proton prefix.") from error
    if modlist.is_symlink() or not modlist.is_file() or modlist.parent.resolve(strict=True) != resolved_profile or modlist.name != "modlist.txt":
        raise RuntimeError("The selected profile modlist is missing, symlinked or outside its profile.")
    current = modlist.read_bytes()
    if current != original_bytes:
        raise RuntimeError("The profile modlist changed before its backup could be created; refusing a stale backup.")
    digest = hashlib.sha256(original_bytes).hexdigest()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = resolved_profile / f"modlist.txt.wyrd-pandora-backup-{stamp}-{digest[:10]}"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(str(backup), flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(original_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        if backup.read_bytes() != original_bytes:
            raise RuntimeError("MO2 profile backup failed byte-for-byte verification.")
    except Exception:
        backup.unlink(missing_ok=True)
        raise
    return backup


def _mo2_profile_backup_inventory(game: Path) -> list[dict]:
    """Inventory Wyrd-created Pandora profile modlist backups in the Skyrim prefix."""
    try:
        from proton_runtime import _steam_root_for_game
        from steam_prefix import steam_compat_prefix
        steam_root = _steam_root_for_game(game, Path.home())
        prefix = steam_compat_prefix(steam_root)
        if prefix.is_symlink() or not prefix.is_dir():
            return []
        prefix = prefix.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return []
    pattern = re.compile(r"modlist\.txt\.wyrd-pandora-backup-(\d{8}T\d{12}Z)(?:-([a-f0-9]{10}))?$")
    results = []
    for current, directory_names, file_names in os.walk(prefix, topdown=True, followlinks=False):
        parent = Path(current)
        directory_names[:] = [name for name in directory_names if not (parent / name).is_symlink()]
        for name in file_names:
            match = pattern.fullmatch(name)
            if not match:
                continue
            candidate = parent / name
            try:
                info = candidate.lstat()
                if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
                    continue
                resolved = candidate.resolve(strict=True)
                digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
                embedded = match.group(2)
                verified = embedded is not None and digest[:10] == embedded
                results.append({
                    "kind": "mo2_profile",
                    "label": "MO2 profile modlist",
                    "name": name,
                    "path": str(resolved),
                    "folder_path": str(parent.resolve(strict=True)),
                    "profile_path": str(parent.resolve(strict=True)),
                    "modlist_path": str((parent / "modlist.txt").resolve(strict=False)),
                    "state": "Verified profile backup" if verified else "Legacy profile backup · timestamp only" if embedded is None else "Backup hash mismatch · protected",
                    "created_at": match.group(1),
                    "size_bytes": info.st_size,
                    "modified_at": info.st_mtime,
                    "can_restore": bool(verified) and not (parent / "modlist.txt").is_symlink(),
                    "can_delete": bool(verified),
                })
            except (OSError, RuntimeError):
                continue
    return results



def _require_mo2_backup_quiescence() -> None:
    """Refuse MO2 backup mutations unless Steam, MO2 and Skyrim are stopped."""
    from downgrade_preflight import inspect_downgrade_quiescence
    state = inspect_downgrade_quiescence()
    if not state.get("ok"):
        raise RuntimeError(
            state.get(
                "message",
                "Steam, MO2 and Skyrim must be closed before changing MO2 backups.",
            )
        )


def restore_mo2_profile_modlist_backup(game_directory: Path, backup_file: Path) -> dict:
    """Restore one verified profile modlist, preserving the current file first."""
    game = Path(game_directory).expanduser()
    if game.is_symlink() or not game.is_dir():
        raise RuntimeError("The detected Skyrim installation is missing or unsafe.")
    from proton_runtime import _steam_root_for_game
    from steam_prefix import steam_compat_prefix
    prefix = steam_compat_prefix(_steam_root_for_game(game, Path.home()))
    if prefix.is_symlink() or not prefix.is_dir():
        raise RuntimeError("Skyrim's existing Proton prefix is missing or unsafe.")
    prefix = prefix.resolve(strict=True)
    candidate = Path(backup_file).expanduser()
    if candidate.is_symlink() or not candidate.is_file():
        raise RuntimeError("The selected MO2 profile backup is missing or unsafe.")
    resolved = candidate.resolve(strict=True)
    match = re.fullmatch(r"modlist\.txt\.wyrd-pandora-backup-(\d{8}T\d{12}Z)(?:-([a-f0-9]{10}))?", resolved.name)
    if not match or resolved.parent.is_symlink():
        raise RuntimeError("The selected file is not a recognized Wyrd MO2 profile backup.")
    if match.group(2) is None:
        raise RuntimeError("Legacy MO2 profile backups have no embedded SHA-256 and are protected from restore.")
    try:
        resolved.parent.relative_to(prefix)
    except ValueError as error:
        raise RuntimeError("The selected profile backup is outside Skyrim's existing Proton prefix.") from error
    payload = resolved.read_bytes()
    if match.group(2) and hashlib.sha256(payload).hexdigest()[:10] != match.group(2):
        raise RuntimeError("The selected profile backup failed its SHA-256 check.")
    modlist = resolved.parent / "modlist.txt"
    if modlist.is_symlink() or not modlist.is_file():
        raise RuntimeError("The profile's current modlist is missing or unsafe.")
    current = modlist.read_bytes()
    _require_mo2_backup_quiescence()
    safety = create_mo2_profile_modlist_backup(resolved.parent, prefix, modlist, current)
    safety_payload = safety.read_bytes()
    fd, temporary_name = tempfile.mkstemp(prefix=".wyrd-modlist-restore-", dir=str(resolved.parent))
    try:
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_name, modlist)
            if modlist.read_bytes() != payload:
                raise RuntimeError("Restored MO2 profile modlist failed byte-for-byte verification.")
        except Exception as error:
            rollback_fd, rollback_name = tempfile.mkstemp(
                prefix=".wyrd-modlist-rollback-", dir=str(resolved.parent)
            )
            try:
                with os.fdopen(rollback_fd, "wb") as handle:
                    handle.write(safety_payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(rollback_name, modlist)
                if modlist.read_bytes() != safety_payload:
                    raise RuntimeError("Automatic rollback did not pass byte-for-byte verification.")
            except Exception as rollback_error:
                raise RuntimeError(
                    "MO2 profile restore failed and automatic rollback could not be verified. "
                    f"The safety backup was retained at {safety}. "
                    f"Restore error: {error}; rollback error: {rollback_error}"
                ) from rollback_error
            finally:
                if os.path.exists(rollback_name):
                    os.unlink(rollback_name)
            raise RuntimeError(
                "MO2 profile restore failed; the previous modlist was restored and verified. "
                f"Safety backup retained at {safety}."
            ) from error
    finally:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)
    return {"ok": True, "restored_path": str(modlist), "safety_backup": str(safety)}


def delete_mo2_profile_modlist_backup(game_directory: Path, backup_file: Path) -> dict:
    """Delete one verified Wyrd profile modlist backup inside Skyrim's prefix."""
    game = Path(game_directory).expanduser()
    if game.is_symlink() or not game.is_dir():
        raise RuntimeError("The detected Skyrim installation is missing or unsafe.")
    from proton_runtime import _steam_root_for_game
    from steam_prefix import steam_compat_prefix
    prefix = steam_compat_prefix(_steam_root_for_game(game, Path.home()))
    if prefix.is_symlink() or not prefix.is_dir():
        raise RuntimeError("Skyrim's existing Proton prefix is missing or unsafe.")
    prefix = prefix.resolve(strict=True)
    candidate = Path(backup_file).expanduser()
    if candidate.is_symlink() or not candidate.is_file():
        raise RuntimeError("The selected MO2 profile backup is missing or unsafe.")
    resolved = candidate.resolve(strict=True)
    match = re.fullmatch(r"modlist\.txt\.wyrd-pandora-backup-(\d{8}T\d{12}Z)(?:-([a-f0-9]{10}))?", resolved.name)
    if not match:
        raise RuntimeError("The selected file is not a recognized Wyrd MO2 profile backup.")
    if match.group(2) is None:
        raise RuntimeError("Legacy MO2 profile backups have no embedded SHA-256 and are protected from deletion.")
    try:
        resolved.parent.relative_to(prefix)
    except ValueError as error:
        raise RuntimeError("The selected profile backup is outside Skyrim's existing Proton prefix.") from error
    if match.group(2) and hashlib.sha256(resolved.read_bytes()).hexdigest()[:10] != match.group(2):
        raise RuntimeError("The selected profile backup failed its SHA-256 check.")
    reclaimed = resolved.stat().st_size
    _require_mo2_backup_quiescence()
    resolved.unlink()
    return {"ok": True, "removed_path": str(resolved), "reclaimed_bytes": reclaimed}


def _mo2_ini_backup_inventory(game: Path) -> list[dict]:
    """List hash-verified MO2 INI backups created by Wyrd's MO2 workflows.

    The search is bounded to Skyrim's existing AppID 489830 prefix. Backups
    remain protected from restore; verified Wyrd-owned copies may be deleted
    only through the separately revalidating deletion workflow.
    """
    try:
        from proton_runtime import _steam_root_for_game
        from steam_prefix import steam_compat_prefix
        steam_root = _steam_root_for_game(game, Path.home())
        prefix = steam_compat_prefix(steam_root)
        if prefix.is_symlink() or not prefix.is_dir():
            return []
        prefix = prefix.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return []

    pattern = re.compile(
        r"ModOrganizer\.ini\.wyrd-backup-(\d{8}T\d{12}Z)(?:-([a-f0-9]{10}))?$"
    )
    results = []
    for current, directory_names, file_names in os.walk(prefix, topdown=True, followlinks=False):
        parent = Path(current)
        directory_names[:] = [
            name for name in directory_names
            if not (parent / name).is_symlink()
        ]
        for name in file_names:
            match = pattern.fullmatch(name)
            if not match:
                continue
            candidate = parent / name
            try:
                info = candidate.lstat()
                if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
                    continue
                digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
                embedded_digest = match.group(2)
                if embedded_digest is None:
                    state = "Legacy timestamp-only MO2 INI backup · protected"
                elif digest[:10] != embedded_digest:
                    state = "Backup hash mismatch; protected"
                else:
                    state = "Verified byte-for-byte MO2 INI backup · protected"
                results.append({
                    "kind": "mo2_ini",
                    "label": "MO2 configuration",
                    "name": name,
                    "path": str(candidate.resolve(strict=True)),
                    "folder_path": str(parent.resolve(strict=True)),
                    "config_path": str(candidate.with_name("ModOrganizer.ini")),
                    "state": state,
                    "created_at": match.group(1),
                    "size_bytes": info.st_size,
                    "modified_at": info.st_mtime,
                    "can_restore": False,
                    "can_delete": embedded_digest is not None and digest[:10] == embedded_digest,
                })
            except (OSError, RuntimeError):
                continue
    return results



def _validate_mo2_profile_settings_backup(game_directory: Path, backup_file: Path) -> tuple[Path, Path, bytes]:
    """Validate one hashed Pandora profile settings backup and its exact profile owner."""
    game = Path(game_directory).expanduser()
    if game.is_symlink() or not game.is_dir():
        raise RuntimeError("The detected Skyrim installation is missing or unsafe.")
    from proton_runtime import _steam_root_for_game
    from steam_prefix import steam_compat_prefix
    prefix = steam_compat_prefix(_steam_root_for_game(game.resolve(strict=True), Path.home()))
    if prefix.is_symlink() or not prefix.is_dir():
        raise RuntimeError("Skyrim's existing AppID 489830 Proton prefix is missing or unsafe.")
    resolved_prefix = prefix.resolve(strict=True)
    if resolved_prefix.name != "489830" or resolved_prefix.parent.name != "compatdata":
        raise RuntimeError("Refusing to restore outside the existing Steam AppID 489830 compatdata prefix.")
    candidate = Path(backup_file).expanduser()
    if candidate.is_symlink() or not candidate.is_file():
        raise RuntimeError("The selected MO2 profile settings backup is missing or unsafe.")
    resolved = candidate.resolve(strict=True)
    match = re.fullmatch(
        r"settings\.ini\.wyrd-output-backup-(\d{8}T\d{12}Z)-([a-f0-9]{10})",
        resolved.name,
    )
    if not match or not stat.S_ISREG(resolved.lstat().st_mode):
        raise RuntimeError("The selected file is not a recognized hashed Wyrd profile settings backup.")
    if resolved.parent.is_symlink() or not resolved.parent.is_dir():
        raise RuntimeError("The selected MO2 profile directory is missing or unsafe.")
    cursor = candidate.parent
    while cursor != resolved_prefix and resolved_prefix in cursor.parents:
        if cursor.is_symlink():
            raise RuntimeError("The selected MO2 profile path contains a symlink.")
        cursor = cursor.parent
    if cursor != resolved_prefix or candidate.parent.resolve(strict=True) != resolved.parent:
        raise RuntimeError("The selected MO2 profile path is outside the prefix or contains an unsafe path component.")
    if not resolved.parent.resolve(strict=True).is_relative_to(resolved_prefix):
        raise RuntimeError("The selected profile settings backup is outside Skyrim's existing Proton prefix.")
    modlist = resolved.parent / "modlist.txt"
    if modlist.is_symlink() or not modlist.is_file():
        raise RuntimeError("The backup is not beside a regular MO2 profile modlist.")
    settings = resolved.parent / "settings.ini"
    if settings.is_symlink() or (settings.exists() and not settings.is_file()):
        raise RuntimeError("The live profile settings.ini is unsafe.")
    payload = resolved.read_bytes()
    if hashlib.sha256(payload).hexdigest()[:10] != match.group(2):
        raise RuntimeError("The selected profile settings backup failed its SHA-256 check.")
    return resolved, settings, payload


def restore_mo2_profile_settings_backup(game_directory: Path, backup_file: Path) -> dict:
    """Restore one verified profile settings.ini, preserving current bytes first."""
    resolved, settings, payload = _validate_mo2_profile_settings_backup(game_directory, backup_file)
    profile = resolved.parent.resolve(strict=True)
    current = settings.read_bytes() if settings.exists() else None
    _require_mo2_backup_quiescence()
    # Recheck both the selected recovery bytes and live settings after the
    # process scan, immediately before creating recovery state or replacing files.
    if settings.is_symlink() or (settings.exists() and not settings.is_file()):
        raise RuntimeError("The live profile settings.ini became unsafe before restore.")
    live_now = settings.read_bytes() if settings.exists() else None
    if live_now != current:
        raise RuntimeError("The live profile settings.ini changed during restore preflight; preserving the newer state.")
    if resolved.is_symlink() or not resolved.is_file():
        raise RuntimeError("The selected profile settings backup changed or disappeared during restore preflight.")
    if hashlib.sha256(resolved.read_bytes()).hexdigest()[:10] != resolved.name.rsplit("-", 1)[-1]:
        raise RuntimeError("The selected profile settings backup changed during restore preflight.")
    safety = None
    if current is not None:
        from mo2_profile_output import _create_verified_output_settings_backup
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        safety = _create_verified_output_settings_backup(settings, current, stamp)
    fd, temporary = tempfile.mkstemp(prefix=".wyrd-settings-restore-", dir=str(profile))
    try:
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, settings)
            if settings.read_bytes() != payload:
                raise RuntimeError("Restored MO2 profile settings failed byte-for-byte verification.")
        except Exception as error:
            try:
                if settings.is_symlink() or (settings.exists() and not settings.is_file()):
                    raise RuntimeError("The live settings.ini became unsafe after the failed restore.")
                live_failed = settings.read_bytes() if settings.exists() else None
                if live_failed == current:
                    raise RuntimeError(
                        "The restore failed before changing settings.ini; the previous file remains intact."
                    ) from error
                if live_failed != payload:
                    raise RuntimeError("The live settings.ini changed after the failed restore; preserving the newer file.")
                if current is None:
                    settings.unlink()
                    if settings.exists():
                        raise RuntimeError("Could not remove the settings.ini created by failed restore.")
                else:
                    rollback_fd, rollback_name = tempfile.mkstemp(
                        prefix=".wyrd-settings-rollback-", dir=str(profile)
                    )
                    try:
                        with os.fdopen(rollback_fd, "wb") as handle:
                            handle.write(current)
                            handle.flush()
                            os.fsync(handle.fileno())
                        os.replace(rollback_name, settings)
                    finally:
                        if os.path.exists(rollback_name):
                            os.unlink(rollback_name)
                    if settings.read_bytes() != current:
                        raise RuntimeError("Automatic settings.ini rollback failed byte-for-byte verification.")
            except Exception as rollback_error:
                raise RuntimeError(
                    "MO2 profile settings restore failed; rollback was not applied or could not be verified. "
                    f"Safety backup: {safety or 'No prior settings.ini existed'}. "
                    f"Restore error: {error}; recovery detail: {rollback_error}"
                ) from rollback_error
            raise RuntimeError(
                "MO2 profile settings restore failed; the previous settings.ini was restored and verified. "
                f"Safety backup: {safety or 'No prior settings.ini existed'}."
            ) from error
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return {
        "ok": True, "restored_path": str(settings),
        "safety_backup": str(safety) if safety else None,
        "source_backup": str(resolved),
    }


def delete_mo2_profile_settings_backup(game_directory: Path, backup_file: Path) -> dict:
    """Delete one hash-verified profile settings backup after process quiescence."""
    resolved, _settings, payload = _validate_mo2_profile_settings_backup(game_directory, backup_file)
    _require_mo2_backup_quiescence()
    if resolved.is_symlink() or not resolved.is_file():
        raise RuntimeError("The selected profile settings backup changed or disappeared before deletion.")
    if hashlib.sha256(resolved.read_bytes()).hexdigest()[:10] != resolved.name.rsplit("-", 1)[-1]:
        raise RuntimeError("The selected profile settings backup changed before deletion.")
    size = len(payload)
    resolved.unlink()
    return {"ok": True, "removed_path": str(resolved), "reclaimed_bytes": size}


def _mo2_profile_output_backup_inventory(game: Path) -> list[dict]:
    """Inventory Pandora output-routing settings backups as protected profile data."""
    try:
        from proton_runtime import _steam_root_for_game
        from steam_prefix import steam_compat_prefix
        steam_root = _steam_root_for_game(game, Path.home())
        prefix = steam_compat_prefix(steam_root)
        if prefix.is_symlink() or not prefix.is_dir():
            return []
        prefix = prefix.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return []

    pattern = re.compile(
        r"settings\.ini\.wyrd-output-backup-(\d{8}T\d{12}Z)(?:-([a-f0-9]{10}))?$"
    )
    results = []
    for current, directory_names, file_names in os.walk(prefix, topdown=True, followlinks=False):
        parent = Path(current)
        directory_names[:] = [
            name for name in directory_names
            if not (parent / name).is_symlink()
        ]
        for name in file_names:
            match = pattern.fullmatch(name)
            if not match:
                continue
            candidate = parent / name
            try:
                info = candidate.lstat()
                if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
                    continue
                profile_modlist = parent / "modlist.txt"
                if profile_modlist.is_symlink() or not profile_modlist.is_file():
                    continue
                digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
                embedded = match.group(2)
                if embedded is None:
                    state = "Legacy profile settings backup · timestamp only · protected"
                elif digest[:10] != embedded:
                    state = "Profile settings backup hash mismatch · protected"
                else:
                    state = "Verified profile settings backup · restorable and deletable when MO2 is closed"
                results.append({
                    "kind": "mo2_profile_settings",
                    "label": "MO2 profile settings",
                    "name": name,
                    "path": str(candidate.resolve(strict=True)),
                    "folder_path": str(parent.resolve(strict=True)),
                    "profile_path": str(parent.resolve(strict=True)),
                    "settings_path": str((parent / "settings.ini").resolve(strict=False)),
                    "state": state,
                    "created_at": match.group(1),
                    "size_bytes": info.st_size,
                    "modified_at": info.st_mtime,
                    "can_restore": embedded is not None and digest[:10] == embedded,
                    "can_delete": embedded is not None and digest[:10] == embedded,
                })
            except (OSError, RuntimeError):
                continue
    return results


def delete_mo2_ini_backup(game_directory: Path, backup_file: Path) -> dict:
    """Delete one hash-verified Wyrd MO2 INI backup inside Skyrim's prefix."""
    game = Path(game_directory).expanduser()
    if game.is_symlink() or not game.is_dir():
        raise RuntimeError("Detected Skyrim installation is missing or unsafe.")
    from proton_runtime import _steam_root_for_game
    from steam_prefix import steam_compat_prefix
    prefix = steam_compat_prefix(_steam_root_for_game(game.resolve(strict=True), Path.home()))
    if prefix.is_symlink() or not prefix.is_dir() or prefix.resolve(strict=True).name != "489830":
        raise RuntimeError("Existing Skyrim AppID 489830 prefix is missing or unsafe.")
    candidate = Path(backup_file).expanduser()
    if candidate.is_symlink() or not candidate.is_file():
        raise RuntimeError("Selected MO2 INI backup is missing or unsafe.")
    resolved = candidate.resolve(strict=True)
    resolved_prefix = prefix.resolve(strict=True)
    if not resolved.is_relative_to(resolved_prefix):
        raise RuntimeError("Selected MO2 INI backup is outside Skyrim's Proton prefix.")
    # A correctly named/hash-matching file elsewhere in the prefix is not
    # sufficient ownership evidence: Wyrd creates these beside ModOrganizer.ini.
    config_path = resolved.with_name("ModOrganizer.ini")
    if config_path.is_symlink() or not config_path.is_file():
        raise RuntimeError("MO2 INI backup is not beside a regular ModOrganizer.ini.")
    if not config_path.resolve(strict=True).is_relative_to(resolved_prefix):
        raise RuntimeError("MO2 configuration is outside Skyrim's Proton prefix.")
    match = re.fullmatch(r"ModOrganizer\.ini\.wyrd-backup-(\d{8}T\d{12}Z)-([a-f0-9]{10})", resolved.name)
    if not match or not stat.S_ISREG(resolved.lstat().st_mode):
        raise RuntimeError("Selected file is not a recognized Wyrd MO2 INI backup.")
    digest = hashlib.sha256(resolved.read_bytes()).hexdigest()
    if digest[:10] != match.group(2):
        raise RuntimeError("MO2 INI backup failed its filename SHA-256 check.")
    size = resolved.stat().st_size
    _require_mo2_backup_quiescence()
    resolved.unlink()
    return {"ok": True, "removed_path": str(resolved), "reclaimed_bytes": size}

def delete_displaced_catalog_backup(backup_file: Path) -> dict:
    """Delete only a direct Wyrd-owned regenerated ContentCatalog recovery file."""
    root = _safe_managed_directory(
        managed_paths()["root"] / "downgrader" / "content-catalog-recovery",
        "ContentCatalog recovery storage",
    )
    if root is None:
        raise RuntimeError("ContentCatalog recovery storage is missing.")
    candidate = Path(backup_file).expanduser()
    if candidate.is_symlink() or not candidate.is_file():
        raise RuntimeError("The displaced ContentCatalog backup is missing or unsafe.")
    resolved = candidate.resolve(strict=True)
    if resolved.parent != root or not re.fullmatch(r"regenerated-\d{8}T\d{12}Z\.txt", resolved.name):
        raise RuntimeError("The selected file is not a recognized displaced Wyrd ContentCatalog backup.")
    reclaimed = resolved.stat().st_size
    resolved.unlink()
    return {"ok": True, "removed_path": str(resolved), "reclaimed_bytes": reclaimed}


def _compiler_inventory(*, allow_restore: bool) -> list[dict]:
    root = managed_paths()["root"] / "reshade" / "maintenance"
    maintenance = _safe_managed_directory(root, "ReShade maintenance storage")
    if maintenance is None:
        return []
    backup_root = maintenance / "backups"
    resolved_backup_root = _safe_managed_directory(backup_root, "ReShade compiler backup storage")
    if resolved_backup_root is None:
        return []
    manifest_path = maintenance / "skyrim-489830-d3dcompiler47.json"
    manifest = None
    manifest_valid = not manifest_path.exists() and not manifest_path.is_symlink()
    if manifest_path.exists() or manifest_path.is_symlink():
        try:
            if manifest_path.is_symlink() or not manifest_path.is_file():
                raise RuntimeError("Compiler ownership manifest is unsafe.")
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest_valid = (
                isinstance(manifest, dict)
                and manifest.get("schema_version") == 1
                and manifest.get("app_id") == "489830"
                and manifest.get("managed_by") == "Wyrd"
            )
        except (OSError, ValueError, RuntimeError):
            manifest = None
            manifest_valid = False

    referenced = None
    results = []
    original = manifest.get("original", {}) if isinstance(manifest, dict) and manifest_valid else {}
    backup_value = original.get("backup_path") if isinstance(original, dict) else None
    if backup_value:
        try:
            referenced = Path(str(backup_value)).expanduser()
            if referenced.is_symlink() or referenced.parent.resolve(strict=True) != resolved_backup_root:
                raise RuntimeError("Compiler backup path is outside Wyrd's managed backup folder.")
            expected_hash = original.get("sha256")
            valid = referenced.is_file() and isinstance(expected_hash, str) and hashlib.sha256(referenced.read_bytes()).hexdigest() == expected_hash
        except (OSError, RuntimeError, ValueError):
            valid = False
        results.append({
            "kind": "compiler",
            "label": "ReShade compiler",
            "name": "Previous d3dcompiler_47.dll",
            "path": str(referenced) if referenced else str(backup_root),
            "folder_path": str(resolved_backup_root),
            "state": "Verified rollback copy" if valid else "Needs attention; rollback copy unavailable",
            "created_at": manifest.get("installed_at"),
            "size_bytes": referenced.stat().st_size if valid else 0,
            "modified_at": referenced.stat().st_mtime if valid else manifest_path.stat().st_mtime,
            "can_restore": bool(valid and allow_restore),
            "can_delete": False,
            "manifest_valid": manifest_valid,
        })

    for candidate in sorted(resolved_backup_root.iterdir(), key=lambda item: item.name.casefold(), reverse=True):
        if candidate.is_symlink() or not candidate.is_file():
            continue
        if not re.fullmatch(r"d3dcompiler_47-[a-f0-9]{12}\.dll", candidate.name):
            continue
        if referenced is not None and candidate.resolve(strict=True) == referenced.resolve(strict=False):
            continue
        # An unreadable ownership manifest makes it impossible to prove that
        # this file is not still required for rollback, so retain it.
        orphan = manifest_valid and (referenced is None or not referenced.exists())
        results.append({
            "kind": "compiler_orphan",
            "label": "ReShade compiler",
            "name": candidate.name,
            "path": str(candidate.resolve(strict=True)),
            "folder_path": str(resolved_backup_root),
            "state": "Unreferenced rollback copy" if orphan else "Ownership state uncertain; protected",
            "created_at": None,
            "size_bytes": candidate.stat().st_size,
            "modified_at": candidate.stat().st_mtime,
            "can_restore": False,
            "can_delete": bool(orphan),
        })
    return results


def _enb_inventory(game: Path) -> list[dict]:
    try:
        from enb_manager import _package_path, inspect_enb_manager
        inventory = inspect_enb_manager(game)
    except (OSError, RuntimeError, ValueError):
        return []
    results = []
    for package in inventory.get("packages", []):
        if package.get("active"):
            continue
        package_id = package.get("package_id")
        if not isinstance(package_id, str) or not re.fullmatch(r"[a-f0-9]{32}", package_id):
            continue
        try:
            path = _package_path(game, package_id)
            if path.is_symlink() or not path.is_dir():
                continue
            state = package.get("state", "needs_attention")
            results.append({
                "kind": "enb_revision",
                "label": "Inactive ENB revision",
                "name": str(package.get("name") or package_id),
                "path": str(path.resolve(strict=True)),
                "folder_path": str(path.resolve(strict=True)),
                "package_id": package_id,
                "package_type": package.get("package_type"),
                "state": "Retained inactive library revision" if state == "verified" else "Needs attention; removal disabled",
                "created_at": package.get("created_at"),
                "size_bytes": int(package.get("total_size", 0)),
                "modified_at": path.stat().st_mtime,
                "can_restore": False,
                "can_delete": state == "verified",
            })
        except (OSError, RuntimeError, ValueError):
            continue
    return results


def _enb_state_archive_inventory(game: Path) -> list[dict]:
    key = hashlib.sha256(str(game.resolve(strict=True)).encode("utf-8")).hexdigest()[:32]
    root = managed_paths()["root"] / "enb-v1" / "games" / key / "recovery" / "activation"
    resolved = _safe_managed_directory(root, "ENB activation recovery storage")
    if resolved is None:
        return []
    results = []
    for candidate in sorted(resolved.iterdir(), key=lambda item: item.name.casefold(), reverse=True):
        if candidate.is_symlink() or not candidate.is_file() or not re.fullmatch(r"activation-[a-f0-9]{32}\.json\.corrupt", candidate.name):
            continue
        results.append({
            "kind": "enb_state",
            "label": "ENB state archive",
            "name": candidate.name,
            "path": str(candidate.resolve(strict=True)),
            "folder_path": str(resolved),
            "state": "Archived corrupt activation manifest; no automatic restore",
            "created_at": None,
            "size_bytes": candidate.stat().st_size,
            "modified_at": candidate.stat().st_mtime,
            "can_restore": False,
            "can_delete": True,
        })
    return results


def _active_pre_apply_backup_paths() -> set[str] | None:
    """Return backups still required by a staged job; None means inspection failed."""
    try:
        from depotdownloader import list_managed_jobs
        jobs = list_managed_jobs()
    except (OSError, RuntimeError, ValueError):
        return None
    protected: set[str] = set()
    for job in jobs:
        record = job.get("record") if isinstance(job, dict) else None
        if not isinstance(record, dict) or record.get("status") != "staged":
            continue
        backup = record.get("pre_apply_backup")
        value = backup.get("directory") if isinstance(backup, dict) else None
        if not value:
            continue
        try:
            protected.add(str(Path(str(value)).expanduser().resolve(strict=False)))
        except (OSError, RuntimeError, ValueError):
            # An unreadable backup reference makes the record's target
            # uncertain; the inventory will conservatively protect all game
            # backups when the managed-job scan itself cannot be trusted.
            return None
    return protected


def game_backup_deletion_block_reason(backup_directory: Path) -> str | None:
    """Revalidate that a game backup is not required by a staged install job."""
    protected = _active_pre_apply_backup_paths()
    if protected is None:
        return "Wyrd could not verify saved job references. Game-backup deletion is disabled."
    candidate = Path(backup_directory).expanduser()
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        return f"The selected Skyrim backup is no longer available: {error}"
    if str(resolved) in protected:
        return "This verified pre-Apply backup is still required by a staged Skyrim version switch."
    return None


def _wine_theme_registry_inventory(game: Path) -> list[dict]:
    """List verified Wine theme/decorations registry snapshots from AppID 489830.

    These backups live beside user.reg in the existing Proton prefix, unlike
    Wyrd's managed registry snapshot archives. They are inventory-only here:
    restoration is delegated to wine_theme's guarded, operation-specific path.
    """
    try:
        from proton_runtime import _steam_root_for_game
        from steam_prefix import steam_compat_prefix
        from wine_theme import _is_valid_wine_registry_backup

        steam_root = _steam_root_for_game(game, Path.home())
        prefix = steam_compat_prefix(steam_root)
        if prefix.is_symlink() or not prefix.is_dir():
            return []
        prefix = prefix.resolve(strict=True)
        pfx = prefix / "pfx"
        if pfx.is_symlink() or not pfx.is_dir():
            return []
        pfx = pfx.resolve(strict=True)
        if pfx.parent != prefix or prefix.name != "489830":
            return []
    except (OSError, RuntimeError, ValueError):
        return []

    patterns = (
        ("user.reg.wyrd-theme-backup-*", "wine_theme_registry", "Wine title-bar colours"),
        ("user.reg.wyrd-decorations-backup-*", "wine_decoration_registry", "Wine decorations"),
        ("user.reg.wyrd-mo2-appearance-backup-*", "wine_mo2_registry", "MO2 Wine appearance"),
    )
    results = []
    for pattern, kind, label in patterns:
        for candidate in pfx.glob(pattern):
            try:
                if candidate.is_symlink() or not _is_valid_wine_registry_backup(candidate):
                    continue
                if Path(str(candidate) + ".restored").exists():
                    continue
                info = candidate.stat()
                results.append({
                    "kind": kind,
                    "label": label,
                    "name": candidate.name,
                    "path": str(candidate.resolve(strict=True)),
                    "folder_path": str(pfx),
                    "state": "Verified Wine registry snapshot · protected; restore through Wine theme workflow",
                    "created_at": candidate.name.rsplit("-", 1)[-1],
                    "size_bytes": info.st_size,
                    "modified_at": info.st_mtime,
                    "can_restore": True,
                    "can_delete": True,
                })
            except (OSError, RuntimeError, ValueError):
                continue
    return results


def delete_wine_theme_registry_backup(game_directory: Path, backup_file: Path) -> dict:
    """Delete one verified, unused Wyrd Wine registry snapshot from AppID 489830."""
    game = Path(game_directory).expanduser()
    if game.is_symlink() or not game.is_dir():
        raise RuntimeError("The detected Skyrim installation is missing or unsafe.")
    game = game.resolve(strict=True)
    from proton_runtime import _steam_root_for_game
    from steam_prefix import steam_compat_prefix
    from wine_theme import _is_valid_wine_registry_backup

    steam_root = _steam_root_for_game(game, Path.home())
    prefix = steam_compat_prefix(steam_root)
    if prefix.is_symlink() or not prefix.is_dir():
        raise RuntimeError("The existing Skyrim AppID 489830 Proton prefix is missing or unsafe.")
    prefix = prefix.resolve(strict=True)
    if prefix.name != "489830":
        raise RuntimeError("Refusing to delete outside Skyrim AppID 489830.")
    pfx = prefix / "pfx"
    if pfx.is_symlink() or not pfx.is_dir():
        raise RuntimeError("The existing Skyrim Proton prefix directory is missing or unsafe.")
    pfx = pfx.resolve(strict=True)
    if pfx.parent != prefix:
        raise RuntimeError("The Wine registry backup directory is outside the validated prefix.")

    candidate = Path(backup_file).expanduser()
    if candidate.is_symlink() or not candidate.is_file():
        raise RuntimeError("The selected Wine registry backup is missing or unsafe.")
    resolved = candidate.resolve(strict=True)
    if resolved.parent != pfx or not _is_valid_wine_registry_backup(resolved):
        raise RuntimeError("The selected file is not a valid Wine registry backup in Skyrim's existing prefix.")
    allowed = {
        "user.reg.wyrd-theme-backup-",
        "user.reg.wyrd-decorations-backup-",
        "user.reg.wyrd-mo2-appearance-backup-",
    }
    if not any(resolved.name.startswith(prefix_name) for prefix_name in allowed):
        raise RuntimeError("The selected Wine registry backup is not a recognized Wyrd recovery copy.")
    if Path(str(resolved) + ".restored").exists():
        raise RuntimeError("This Wine registry backup has already been restored and is not eligible for deletion here.")
    if not _is_valid_wine_registry_backup(resolved):
        raise RuntimeError("Wine registry backup failed header validation.")
    reclaimed = resolved.stat().st_size
    resolved.unlink()
    return {"ok": True, "removed_path": str(resolved), "reclaimed_bytes": reclaimed}


def discover_wyrd_backups(game_directory: Path | None) -> list[dict]:
    """Build the central backup inventory without creating or changing storage."""
    results: list[dict] = []
    game = None
    if game_directory:
        candidate = Path(game_directory).expanduser()
        if not candidate.is_symlink() and candidate.is_dir():
            game = candidate.resolve(strict=True)
            try:
                from depotdownloader import discover_game_backups
                protected_paths = _active_pre_apply_backup_paths()
                for item in discover_game_backups(game):
                    path = Path(item["path"]).expanduser()
                    if path.is_symlink() or not path.is_dir() or path.parent.resolve(strict=True) != game.parent.resolve(strict=True):
                        continue
                    resolved_path = path.resolve(strict=True)
                    is_protected = (
                        protected_paths is None or str(resolved_path) in protected_paths
                    )
                    state = f"{item.get('kind', 'Wyrd game backup')} · Skyrim {item.get('version', 'unknown')}"
                    if protected_paths is None:
                        state += " · job references unavailable; protected"
                    elif is_protected:
                        state += " · required by staged version switch"
                    results.append({
                        "kind": "game",
                        "label": "Skyrim installation",
                        "name": path.name,
                        "path": str(resolved_path),
                        "file_path": str(resolved_path),
                        "state": state,
                        "version": item.get("version"),
                        "created_at": None,
                        "size_bytes": _path_size_without_following_links(path),
                        "modified_at": path.stat().st_mtime,
                        "can_restore": True,
                        "can_delete": not is_protected,
                    })
            except (OSError, RuntimeError, ValueError):
                pass
    if game is not None:
        try:
            from registry_backup import discover_registry_backups
            results.extend(discover_registry_backups(game))
        except (OSError, RuntimeError, ValueError):
            pass
        results.extend(_wine_theme_registry_inventory(game))
        results.extend(_manifest_inventory(game))
        results.extend(_enb_inventory(game))
        results.extend(_enb_state_archive_inventory(game))
        results.extend(_mo2_ini_backup_inventory(game))
        results.extend(_mo2_profile_output_backup_inventory(game))
    if game is not None:
        results.extend(_mo2_profile_backup_inventory(game))
    results.extend(_compiler_inventory(allow_restore=game is not None))
    results.extend(_catalog_inventory())
    return sorted(results, key=lambda item: float(item.get("modified_at") or 0), reverse=True)


def delete_orphaned_compiler_backup(backup_file: Path) -> dict:
    candidate = Path(backup_file).expanduser()
    root = managed_paths()["root"] / "reshade" / "maintenance"
    maintenance = _safe_managed_directory(root, "ReShade maintenance storage")
    if maintenance is None:
        raise RuntimeError("ReShade maintenance storage is missing.")
    backup_root = _safe_managed_directory(maintenance / "backups", "ReShade compiler backup storage")
    if backup_root is None:
        raise RuntimeError("ReShade compiler backup storage is missing.")
    if candidate.is_symlink() or not candidate.is_file():
        raise RuntimeError("The selected compiler backup is missing or symlinked.")
    resolved = candidate.resolve(strict=True)
    if resolved.parent != backup_root or not re.fullmatch(r"d3dcompiler_47-[a-f0-9]{12}\.dll", resolved.name):
        raise RuntimeError("The selected file is not a recognized Wyrd compiler backup.")
    manifest_path = maintenance / "skyrim-489830-d3dcompiler47.json"
    if manifest_path.is_symlink():
        raise RuntimeError("Compiler ownership manifest is symlinked; backup deletion is blocked.")
    if manifest_path.exists():
        if not manifest_path.is_file():
            raise RuntimeError("Compiler ownership manifest is unsafe; backup deletion is blocked.")
        try:
            metadata = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise RuntimeError("Compiler ownership manifest is unreadable; backup deletion is blocked.") from error
        if (
            not isinstance(metadata, dict)
            or metadata.get("schema_version") != 1
            or metadata.get("app_id") != "489830"
            or metadata.get("managed_by") != "Wyrd"
        ):
            raise RuntimeError("Compiler ownership manifest is invalid; backup deletion is blocked.")
        original = metadata.get("original", {})
        referenced = original.get("backup_path") if isinstance(original, dict) else None
        if referenced and Path(str(referenced)).expanduser().resolve(strict=False) == resolved:
            raise RuntimeError("This compiler backup is still required by ReShade's rollback record.")
    reclaimed = resolved.stat().st_size
    resolved.unlink()
    return {"ok": True, "removed_path": str(resolved), "reclaimed_bytes": reclaimed}


def delete_enb_revision(game_directory: Path, package_id: str) -> dict:
    from enb_manager import remove_enb_package
    return remove_enb_package(Path(game_directory), package_id)


def delete_enb_state_archive(game_directory: Path, archive_file: Path) -> dict:
    game = Path(game_directory).expanduser()
    if game.is_symlink() or not game.is_dir():
        raise RuntimeError("The detected Skyrim installation is missing or unsafe.")
    game = game.resolve(strict=True)
    key = hashlib.sha256(str(game).encode("utf-8")).hexdigest()[:32]
    root = managed_paths()["root"] / "enb-v1" / "games" / key / "recovery" / "activation"
    resolved_root = _safe_managed_directory(root, "ENB activation recovery storage")
    if resolved_root is None:
        raise RuntimeError("ENB activation recovery storage is missing.")
    candidate = Path(archive_file).expanduser()
    if candidate.is_symlink() or not candidate.is_file():
        raise RuntimeError("The selected ENB activation archive is missing or unsafe.")
    resolved = candidate.resolve(strict=True)
    if resolved.parent != resolved_root or not re.fullmatch(r"activation-[a-f0-9]{32}\.json\.corrupt", resolved.name):
        raise RuntimeError("The selected file is not a recognized Wyrd ENB activation archive.")
    reclaimed = resolved.stat().st_size
    resolved.unlink()
    return {"ok": True, "removed_path": str(resolved), "reclaimed_bytes": reclaimed}


def delete_manifest_backup(game_directory: Path, backup_directory: Path) -> dict:
    """Delete only a verified, inactive original-manifest backup under Wyrd storage."""
    game = Path(game_directory).expanduser()
    if game.is_symlink() or not game.is_dir():
        raise RuntimeError("The detected Skyrim installation is missing or unsafe.")
    game = game.resolve(strict=True)
    root = _safe_managed_directory(
        managed_paths()["root"] / "downgrader" / "manifest-backups",
        "Steam manifest backup storage",
    )
    if root is None:
        raise RuntimeError("Wyrd's Steam manifest backup storage is missing.")
    candidate = Path(backup_directory).expanduser()
    if candidate.is_symlink() or not candidate.is_dir():
        raise RuntimeError("The selected Steam manifest backup is missing or symlinked.")
    resolved = candidate.resolve(strict=True)
    if resolved.parent != root:
        raise RuntimeError("The selected manifest backup is not a direct child of Wyrd's backup storage.")
    if _is_active_manifest_backup(resolved):
        raise RuntimeError("This manifest backup is still required by active Steam update protection.")
    manifest = game.parent.parent / "appmanifest_489830.acf"
    try:
        if stat.S_IMODE(manifest.stat(follow_symlinks=False).st_mode) & 0o222 == 0:
            raise RuntimeError("Steam's live appmanifest is read-only; Wyrd cannot prove update protection is inactive.")
    except OSError as error:
        raise RuntimeError(f"Could not verify the live Steam appmanifest before deleting its backup: {error}") from error
    metadata_file = resolved / "backup.json"
    backup_file = resolved / manifest.name
    if metadata_file.is_symlink() or backup_file.is_symlink() or not metadata_file.is_file() or not backup_file.is_file():
        raise RuntimeError("The selected manifest backup is incomplete or unsafe.")
    metadata = json.loads(metadata_file.read_text(encoding="utf-8"))
    digest = hashlib.sha256(backup_file.read_bytes()).hexdigest()
    if (
        metadata.get("schema_version") != 1
        or metadata.get("app_id") != "489830"
        or Path(str(metadata.get("manifest_path", ""))).resolve(strict=False) != manifest.resolve(strict=False)
        or metadata.get("original_sha256") != digest
    ):
        raise RuntimeError("The selected manifest backup failed metadata or SHA-256 verification.")
    reclaimed = _path_size_without_following_links(resolved)
    shutil.rmtree(resolved)
    return {"ok": True, "removed_path": str(resolved), "reclaimed_bytes": reclaimed}


def delete_restored_catalog_backup(transaction_directory: Path) -> dict:
    """Delete only a verified ContentCatalog transaction already marked restored."""
    root = _safe_managed_directory(
        managed_paths()["root"] / "downgrader" / "content-catalog-recovery",
        "ContentCatalog recovery storage",
    )
    if root is None:
        raise RuntimeError("Wyrd's ContentCatalog recovery storage is missing.")
    candidate = Path(transaction_directory).expanduser()
    if candidate.is_symlink() or not candidate.is_dir():
        raise RuntimeError("The selected ContentCatalog recovery transaction is missing or unsafe.")
    resolved = candidate.resolve(strict=True)
    if resolved.parent != root:
        raise RuntimeError("The selected ContentCatalog transaction is outside Wyrd's recovery storage.")
    journal = resolved / "transaction.json"
    backup = resolved / "ContentCatalog.txt.original"
    if journal.is_symlink() or backup.is_symlink() or not journal.is_file() or not backup.is_file():
        raise RuntimeError("The ContentCatalog recovery transaction is incomplete or unsafe.")
    metadata = json.loads(journal.read_text(encoding="utf-8"))
    digest = hashlib.sha256(backup.read_bytes()).hexdigest()
    if (
        metadata.get("schema_version") != 1
        or metadata.get("status") != "restored"
        or Path(str(metadata.get("backup_path", ""))).resolve(strict=False) != backup.resolve(strict=False)
        or metadata.get("sha256") != digest
    ):
        raise RuntimeError("Only a fully restored and hash-verified ContentCatalog recovery copy can be deleted.")
    reclaimed = _path_size_without_following_links(resolved)
    shutil.rmtree(resolved)
    return {"ok": True, "removed_path": str(resolved), "reclaimed_bytes": reclaimed}
