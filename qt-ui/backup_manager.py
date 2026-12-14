"""Central, read-only inventory and guarded cleanup for persistent Wyrd backups.

Restore is delegated to each backup owner's existing verified restore routine.
This module only inventories game, Steam manifest and ContentCatalog backups,
and deletes the two small recovery families only after revalidating ownership.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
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
    return results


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
                for item in discover_game_backups(game):
                    path = Path(item["path"]).expanduser()
                    if path.is_symlink() or not path.is_dir() or path.parent.resolve(strict=True) != game.parent.resolve(strict=True):
                        continue
                    results.append({
                        "kind": "game",
                        "label": "Skyrim installation",
                        "name": path.name,
                        "path": str(path.resolve(strict=True)),
                        "file_path": str(path.resolve(strict=True)),
                        "state": f"{item.get('kind', 'Wyrd game backup')} · Skyrim {item.get('version', 'unknown')}",
                        "version": item.get("version"),
                        "created_at": None,
                        "size_bytes": _path_size_without_following_links(path),
                        "modified_at": path.stat().st_mtime,
                        "can_restore": True,
                        "can_delete": True,
                    })
            except (OSError, RuntimeError, ValueError):
                pass
    if game is not None:
        results.extend(_manifest_inventory(game))
    results.extend(_catalog_inventory())
    return sorted(results, key=lambda item: float(item.get("modified_at") or 0), reverse=True)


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
