"""Reversible ContentCatalog deactivation for Skyrim AppID 489830.

The original catalog is retained byte-for-byte in Wyrd recovery storage. The
active file is moved aside only after a verified backup and durable journal.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
from datetime import datetime, timezone
from pathlib import Path

from proton_runtime import managed_paths


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path: Path, payload: dict) -> None:
    temporary = path.with_name(path.name + ".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _recovery_root() -> Path:
    root = managed_paths()["root"]
    if root.is_symlink():
        raise RuntimeError("Wyrd data root is symlinked; catalog recovery storage is unsafe.")
    recovery = root / "downgrader" / "content-catalog-recovery"
    recovery.mkdir(mode=0o700, parents=True, exist_ok=True)
    if recovery.is_symlink() or not recovery.is_dir():
        raise RuntimeError("ContentCatalog recovery directory is unsafe.")
    return recovery


def inspect_catalog(path: Path) -> dict:
    path = Path(path).expanduser()
    if path.is_symlink():
        raise RuntimeError("ContentCatalog.txt is a symlink; refusing to manage it.")
    if not path.exists():
        return {"found": False, "path": str(path)}
    if not path.is_file():
        raise RuntimeError("ContentCatalog.txt is not a regular file.")
    sample = path.read_bytes()[:1024 * 1024].decode("utf-8-sig", errors="replace")
    return {
        "found": True, "path": str(path), "sha256": _sha256(path),
        "size_bytes": path.stat().st_size,
        "new_format": "achievementsafe" in sample.casefold(),
        "mode": stat.S_IMODE(path.stat().st_mode),
    }


def deactivate_catalog(path: Path) -> dict:
    """Back up, hash-verify, journal, then rename the active catalog aside."""
    path = Path(path).expanduser()
    info = inspect_catalog(path)
    if not info["found"]:
        return {"ok": True, "found": False, "message": "No active ContentCatalog.txt was found."}
    recovery = _recovery_root()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    transaction = recovery / stamp
    transaction.mkdir(mode=0o700)
    backup = transaction / "ContentCatalog.txt.original"
    inactive = path.with_name(f"ContentCatalog.txt.wyrd-disabled-{stamp}")
    try:
        shutil.copy2(path, backup, follow_symlinks=False)
        if _sha256(backup) != info["sha256"]:
            raise RuntimeError("The catalog backup failed SHA-256 verification.")
        metadata = {
            "schema_version": 1, "original_path": str(path), "inactive_path": str(inactive),
            "backup_path": str(backup), "sha256": info["sha256"],
            "mode": info["mode"], "size_bytes": info["size_bytes"],
            "created_at": datetime.now(timezone.utc).isoformat(), "status": "prepared",
        }
        journal = transaction / "transaction.json"
        _write_json(journal, metadata)
        if path.is_symlink() or not path.is_file() or _sha256(path) != info["sha256"]:
            raise RuntimeError("ContentCatalog changed after backup; deactivation was cancelled.")
        path.rename(inactive)
        metadata["status"] = "deactivated"
        metadata["deactivated_at"] = datetime.now(timezone.utc).isoformat()
        _write_json(journal, metadata)
        return {"ok": True, "found": True, "backup_path": str(backup),
                "inactive_path": str(inactive), "sha256": info["sha256"],
                "message": "ContentCatalog backed up, hash-verified and deactivated. Restore is available in Wyrd."}
    except BaseException:
        # If the rename happened but journaling failed, restore the original path.
        if inactive.exists() and not path.exists():
            inactive.rename(path)
        raise


def restore_catalog(recovery_transaction: Path) -> dict:
    transaction = Path(recovery_transaction).expanduser()
    if transaction.is_symlink() or not transaction.is_dir():
        raise RuntimeError("Selected ContentCatalog recovery transaction is missing or unsafe.")
    journal = transaction / "transaction.json"
    if journal.is_symlink() or not journal.is_file():
        raise RuntimeError("ContentCatalog recovery journal is missing or unsafe.")
    data = json.loads(journal.read_text(encoding="utf-8"))
    if data.get("schema_version") != 1 or data.get("status") not in {"deactivated", "prepared"}:
        raise RuntimeError("This ContentCatalog transaction is not in a restorable state.")
    original = Path(data["original_path"])
    inactive = Path(data["inactive_path"])
    backup = Path(data["backup_path"])
    if original.is_symlink() or inactive.is_symlink() or backup.is_symlink():
        raise RuntimeError("A ContentCatalog recovery path became symlinked.")
    if not backup.is_file() or _sha256(backup) != data.get("sha256"):
        raise RuntimeError("The preserved ContentCatalog backup failed hash verification.")
    source = inactive if inactive.is_file() else backup
    if inactive.is_file() and _sha256(inactive) != data.get("sha256"):
        raise RuntimeError("The inactive original catalog no longer matches its recorded hash.")
    displaced = None
    if original.exists():
        if not original.is_file():
            raise RuntimeError("A non-file now occupies the original ContentCatalog path.")
        recovery = _recovery_root()
        displaced = recovery / f"regenerated-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}.txt"
        original.rename(displaced)
    original.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, original, follow_symlinks=False)
    if _sha256(original) != data["sha256"]:
        original.unlink(missing_ok=True)
        if displaced and displaced.exists():
            displaced.rename(original)
        raise RuntimeError("Restored ContentCatalog failed hash verification.")
    os.chmod(original, int(data["mode"]))
    data["status"] = "restored"
    data["restored_at"] = datetime.now(timezone.utc).isoformat()
    if displaced:
        data["displaced_regenerated_catalog"] = str(displaced)
    _write_json(journal, data)
    return {"ok": True, "path": str(original), "sha256": data["sha256"],
            "displaced_catalog": str(displaced) if displaced else None,
            "message": "Original ContentCatalog restored and SHA-256 verified."}


def latest_recovery_transaction() -> Path | None:
    root = _recovery_root()
    candidates = []
    for item in root.iterdir():
        if item.is_symlink() or not item.is_dir():
            continue
        journal = item / "transaction.json"
        if journal.is_symlink() or not journal.is_file():
            continue
        try:
            data = json.loads(journal.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if data.get("status") in {"deactivated", "prepared"}:
            candidates.append(item)
    return max(candidates, key=lambda item: item.name) if candidates else None
