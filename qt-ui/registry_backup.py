"""Verified snapshots of the existing Skyrim Steam Proton registry hives.

Only the AppID 489830 compatdata prefix is eligible. Snapshots live in Wyrd's
own data directory; restore is explicit and first snapshots the current hives.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from proton_runtime import managed_paths, _steam_root_for_game
from steam_prefix import steam_compat_prefix, APP_ID

_HIVES = ("user.reg", "system.reg", "userdef.reg")
_SCHEMA = 1


def _prefix_for_game(game_directory: Path) -> Path:
    game = Path(game_directory).expanduser()
    if game.is_symlink() or not (game / "SkyrimSE.exe").is_file():
        raise RuntimeError("Detected Skyrim directory is missing or unsafe.")
    steam_root = _steam_root_for_game(game.resolve(strict=True), Path.home())
    prefix = steam_compat_prefix(steam_root)
    if prefix.is_symlink() or prefix.name != APP_ID or prefix.parent.name != "compatdata":
        raise RuntimeError("Registry backup is restricted to the existing Skyrim AppID 489830 prefix.")
    if not (prefix / "pfx").is_dir() or (prefix / "pfx").is_symlink():
        raise RuntimeError("The existing Skyrim Proton prefix is missing or unsafe.")
    return prefix.resolve(strict=True)


def _managed_backup_root() -> Path:
    root = managed_paths()["root"]
    if root.is_symlink():
        raise RuntimeError("Wyrd data root is symlinked; registry backup storage is unsafe.")
    target = root / "registry-backups"
    target.mkdir(parents=True, exist_ok=True)
    if target.is_symlink() or not target.is_dir():
        raise RuntimeError("Wyrd registry backup storage is unsafe.")
    target.resolve(strict=True).relative_to(root.resolve(strict=True))
    return target.resolve(strict=True)


def _digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def create_registry_backup(game_directory: Path, *, purpose: str = "manual") -> dict:
    prefix = _prefix_for_game(game_directory)
    registry = prefix / "pfx"
    existing = []
    for name in _HIVES:
        source = registry / name
        if source.is_symlink():
            raise RuntimeError(f"Refusing symlinked registry hive: {source}")
        if source.exists():
            if not source.is_file():
                raise RuntimeError(f"Registry hive is not a regular file: {source}")
            existing.append(source)
    if not existing:
        raise RuntimeError("No Wine registry hives were found in the existing Skyrim prefix.")
    root = _managed_backup_root()
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = root / f"{timestamp}-{uuid.uuid4().hex[:8]}"
    target.mkdir(mode=0o700)
    try:
        files = {}
        for source in existing:
            destination = target / source.name
            shutil.copy2(source, destination)
            files[source.name] = {
                "sha256": _digest(destination),
                "size_bytes": destination.stat().st_size,
                "mode": destination.stat().st_mode & 0o777,
            }
        metadata = {
            "schema_version": _SCHEMA,
            "managed_by": "Wyrd",
            "kind": "skyrim-proton-registry",
            "app_id": APP_ID,
            "prefix_path": str(prefix),
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "purpose": str(purpose),
            "files": files,
        }
        meta = target / "backup.json"
        meta.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        return {"ok": True, "path": str(target), "file_count": len(files), "message": f"Backed up {len(files)} registry hive(s)."}
    except Exception:
        shutil.rmtree(target, ignore_errors=True)
        raise


def discover_registry_backups(game_directory: Path) -> list[dict]:
    prefix = _prefix_for_game(game_directory)
    root = _managed_backup_root()
    results = []
    for candidate in sorted(root.iterdir(), key=lambda p: p.name, reverse=True):
        if candidate.is_symlink() or not candidate.is_dir():
            continue
        meta = candidate / "backup.json"
        if meta.is_symlink() or not meta.is_file():
            continue
        try:
            record = json.loads(meta.read_text(encoding="utf-8"))
            files = record.get("files")
            valid = (
                record.get("schema_version") == _SCHEMA
                and record.get("managed_by") == "Wyrd"
                and record.get("kind") == "skyrim-proton-registry"
                and record.get("app_id") == APP_ID
                and Path(record.get("prefix_path", "")).resolve(strict=False) == prefix
                and isinstance(files, dict) and bool(files)
                and set(files).issubset(set(_HIVES))
            )
            total = meta.stat().st_size
            for name, info in files.items():
                payload = candidate / name
                if payload.is_symlink() or not payload.is_file():
                    valid = False
                    break
                digest = _digest(payload)
                if digest != info.get("sha256") or payload.stat().st_size != info.get("size_bytes"):
                    valid = False
                    break
                total += payload.stat().st_size
            if not valid:
                continue
            modified = candidate.stat().st_mtime
            results.append({
                "kind": "registry",
                "label": "Proton registry",
                "name": candidate.name,
                "path": str(candidate.resolve(strict=True)),
                "folder_path": str(candidate.resolve(strict=True)),
                "state": f"Verified SHA-256 · {len(files)} hive(s) · AppID {APP_ID}",
                "created_at": record.get("created_at"),
                "size_bytes": total,
                "modified_at": modified,
                "can_restore": True,
                "can_delete": False,
                "prefix_path": str(prefix),
            })
        except (OSError, ValueError, TypeError, RuntimeError):
            continue
    return results


def delete_registry_backup(game_directory: Path, backup_directory: Path) -> dict:
    """Delete one ownership- and hash-verified Wyrd Proton registry snapshot."""
    prefix = _prefix_for_game(game_directory)
    root = _managed_backup_root()
    candidate = Path(backup_directory).expanduser()
    if candidate.is_symlink() or not candidate.is_dir():
        raise RuntimeError("Selected registry backup is missing or unsafe.")
    resolved = candidate.resolve(strict=True)
    if resolved.parent != root:
        raise RuntimeError("Selected registry backup is outside Wyrd registry storage.")
    item = next((entry for entry in discover_registry_backups(game_directory) if Path(entry["path"]) == resolved), None)
    if item is None:
        raise RuntimeError("Registry backup failed ownership or SHA-256 verification.")
    metadata = json.loads((resolved / "backup.json").read_text(encoding="utf-8"))
    if Path(metadata.get("prefix_path", "")).resolve(strict=False) != prefix:
        raise RuntimeError("Registry backup belongs to a different Proton prefix.")
    size = sum(p.stat().st_size for p in resolved.iterdir() if p.is_file() and not p.is_symlink())
    shutil.rmtree(resolved)
    return {"ok": True, "removed_path": str(resolved), "reclaimed_bytes": size}

def restore_registry_backup(game_directory: Path, backup_directory: Path) -> dict:
    prefix = _prefix_for_game(game_directory)
    root = _managed_backup_root()
    candidate = Path(backup_directory).expanduser()
    if candidate.is_symlink() or not candidate.is_dir():
        raise RuntimeError("Selected registry backup is missing or unsafe.")
    resolved = candidate.resolve(strict=True)
    if resolved.parent != root:
        raise RuntimeError("Selected registry backup is outside Wyrd's registry backup storage.")
    entries = discover_registry_backups(game_directory)
    item = next((entry for entry in entries if Path(entry["path"]) == resolved), None)
    if item is None:
        raise RuntimeError("Registry backup failed ownership or SHA-256 verification.")
    metadata = json.loads((resolved / "backup.json").read_text(encoding="utf-8"))
    if Path(metadata["prefix_path"]).resolve(strict=False) != prefix:
        raise RuntimeError("Registry backup belongs to a different Proton prefix.")
    safety = create_registry_backup(game_directory, purpose="pre-restore safety snapshot")
    try:
        registry = prefix / "pfx"
        for name, info in metadata["files"].items():
            source = resolved / name
            if source.is_symlink() or _digest(source) != info["sha256"]:
                raise RuntimeError(f"Registry backup changed during restore: {name}")
            destination = registry / name
            if destination.is_symlink():
                raise RuntimeError(f"Refusing symlinked live registry hive: {destination}")
            fd, temporary = tempfile.mkstemp(prefix=f".wyrd-{name}-", dir=str(registry))
            try:
                with os.fdopen(fd, "wb") as handle, source.open("rb") as input_handle:
                    shutil.copyfileobj(input_handle, handle)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(temporary, int(info.get("mode", 0o600)) & 0o777)
                os.replace(temporary, destination)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
            if _digest(destination) != info["sha256"]:
                raise RuntimeError(f"Restored registry hive failed SHA-256 verification: {name}")
    except Exception as restore_error:
        rollback_errors = []
        try:
            safety_directory = Path(safety["path"])
            safety_metadata = json.loads((safety_directory / "backup.json").read_text(encoding="utf-8"))
            for name, info in safety_metadata["files"].items():
                source = safety_directory / name
                destination = registry / name
                if source.is_symlink() or _digest(source) != info["sha256"] or destination.is_symlink():
                    raise RuntimeError(f"Safety snapshot validation failed for {name}.")
                fd, temporary = tempfile.mkstemp(prefix=f".wyrd-rollback-{name}-", dir=str(registry))
                try:
                    with os.fdopen(fd, "wb") as handle, source.open("rb") as input_handle:
                        shutil.copyfileobj(input_handle, handle)
                        handle.flush()
                        os.fsync(handle.fileno())
                    os.chmod(temporary, int(info.get("mode", 0o600)) & 0o777)
                    os.replace(temporary, destination)
                finally:
                    if os.path.exists(temporary):
                        os.unlink(temporary)
                if _digest(destination) != info["sha256"]:
                    raise RuntimeError(f"Safety rollback verification failed for {name}.")
        except Exception as rollback_error:
            rollback_errors.append(str(rollback_error))
        detail = f"Registry restore failed: {restore_error}. Pre-restore snapshot: {safety['path']}."
        if rollback_errors:
            detail += " Automatic rollback also needs attention: " + "; ".join(rollback_errors)
        else:
            detail += " The pre-restore registry snapshot was restored and verified."
        raise RuntimeError(detail) from restore_error
    return {"ok": True, "message": f"Restored verified registry hives. Pre-restore safety snapshot: {safety['path']}", "safety_backup": safety["path"]}
