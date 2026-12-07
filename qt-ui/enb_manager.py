"""Verified ENB archive package storage and legacy deployment diagnostics.

The current V1 UI and production launcher use enb_selection.py: packages are
selected for Wyrd-managed MO2 OverlayFS sessions and are never physically
applied to Skyrim. The older physical-deployment API remains as legacy code for
migration diagnostics and regression coverage; the current UI and production
launcher do not call it. ENB archives are user supplied and stored as opaque
files with SHA-256 hashes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Callable

from enb_archives import inspect_enb_archive, extract_enb_archive
from proton_runtime import managed_paths


MANAGED_PACKAGES = {
    "binaries": "Wyrd-ENB-Binaries",
    "setups": "Wyrd-ENB-Setups",
}
ENB_DLL_ALLOWLIST = {"d3d11.dll", "d3dcompiler_46e.dll"}
PROTECTED_DLL_NAMES = {"dxgi.dll", "d3dcompiler_47.dll"}
# Only these known ENBSeries-generated configuration files can be explicitly
# adopted on first Apply. Other pre-existing game files remain hard conflicts.
ENB_GENERATED_CONFIG_PATHS = {
    "enblocal.ini",
    "enbseries.ini",
    "enbseries/_locationweather.ini",
    "enbseries/_weatherlist.ini",
}
_SCHEMA = 1


class EnbManagerError(RuntimeError):
    """An ENB operation stopped because a safety or ownership check failed."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    descriptor = os.open(Path(path), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(descriptor, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_relative(raw: str) -> str:
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise EnbManagerError("The ENB package contains an invalid file path.")
    normalized = raw.replace("\\", "/")
    parts = normalized.split("/")
    if (
        normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized)
        or any(part in {"", ".", ".."} for part in parts)
        or any(":" in part or part.rstrip(" .") != part for part in parts)
        or any(ord(char) < 32 for char in normalized)
    ):
        raise EnbManagerError(f"Unsafe ENB package path: {raw!r}")
    return PurePosixPath(*parts).as_posix()


def _ensure_no_symlink_path(path: Path, *, create: bool = False) -> Path:
    absolute = Path(path).expanduser().absolute()
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current = current / part
        if current.is_symlink():
            raise EnbManagerError(f"Wyrd's ENB storage contains a symlink: {current}")
        if current.exists() and not current.is_dir():
            raise EnbManagerError(f"Wyrd's ENB storage path is not a directory: {current}")
        if create and not current.exists():
            current.mkdir()
    return absolute


def _enb_root(*, create: bool = False) -> Path:
    app_root = Path(managed_paths()["root"]).expanduser()
    _ensure_no_symlink_path(app_root, create=create)
    root = app_root / "enb"
    _ensure_no_symlink_path(root, create=create)
    return root


def _game_root(game_path: Path) -> Path:
    game = Path(game_path).expanduser()
    if game.is_symlink() or not game.is_dir():
        raise EnbManagerError("The detected Skyrim folder is missing or is a symlink.")
    resolved = game.resolve(strict=True)
    executable = resolved / "SkyrimSE.exe"
    if executable.is_symlink() or not executable.is_file():
        raise EnbManagerError("SkyrimSE.exe is missing or unsafe; ENB deployment is disabled.")
    return resolved


def _game_key(game: Path) -> str:
    return hashlib.sha256(str(game.resolve()).encode("utf-8")).hexdigest()[:24]


def _kind(kind: str) -> str:
    if kind not in MANAGED_PACKAGES:
        raise EnbManagerError("Unknown ENB manager type.")
    return kind


def _packages_root(kind: str, *, create: bool = False) -> Path:
    kind = _kind(kind)
    root = _enb_root(create=create) / kind / "packages"
    return _ensure_no_symlink_path(root, create=create)


def _game_state_root(game: Path, *, create: bool = False) -> Path:
    root = _enb_root(create=create) / "games" / _game_key(game)
    return _ensure_no_symlink_path(root, create=create)


def _active_path(game: Path, kind: str, *, create: bool = False) -> Path:
    return _game_state_root(game, create=create) / f"{_kind(kind)}.json"


def _adoption_path(game: Path, kind: str, adoption_id: str, *, create: bool = False) -> Path:
    if not re.fullmatch(r"[a-f0-9]{32}", str(adoption_id)):
        raise EnbManagerError("Invalid ENB adoption backup identifier.")
    root = _game_state_root(game, create=create) / "adoptions" / _kind(kind) / adoption_id
    return _ensure_no_symlink_path(root, create=create)


def _backup_adopted_files(
    game: Path, kind: str, paths: list[str], *, adoption_id: str | None = None,
) -> tuple[str, Path, dict]:
    adoption_id = adoption_id or uuid.uuid4().hex
    root = _adoption_path(game, kind, adoption_id, create=True)
    manifest_path = root / "adoption.json"
    manifest_files = {}
    if manifest_path.exists():
        if manifest_path.is_symlink() or not manifest_path.is_file():
            raise EnbManagerError("The original ENB config backup manifest is unsafe.")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise EnbManagerError(f"Could not read the original ENB config backup manifest: {error}") from error
        if (
            not isinstance(manifest, dict)
            or manifest.get("managed_by") != "Wyrd-ENB-Adoption"
            or manifest.get("schema") != _SCHEMA
            or manifest.get("kind") != kind
            or manifest.get("game_path") != str(game)
            or manifest.get("adoption_id") != adoption_id
            or not isinstance(manifest.get("files"), dict)
        ):
            raise EnbManagerError("The original ENB config backup manifest is invalid.")
        manifest_files = dict(manifest["files"])
    requested_files = {}
    created_paths = []
    manifest_written = False
    try:
        for relative in paths:
            source = _game_target(game, relative)
            if source.is_symlink() or not source.is_file():
                raise EnbManagerError(f"ENB-generated config is missing or unsafe: {relative}")
            destination = root.joinpath(*PurePosixPath(relative).parts)
            existing = manifest_files.get(relative)
            if existing:
                if destination.is_symlink() or not destination.is_file() or _sha256(destination) != existing.get("sha256"):
                    raise EnbManagerError(f"Saved original ENB config backup is missing or changed: {relative}")
                requested_files[relative] = {
                    "sha256": existing["sha256"], "size": destination.stat().st_size,
                }
                continue
            if destination.exists() or destination.is_symlink():
                raise EnbManagerError(f"An unrecorded file already exists in the ENB adoption backup: {relative}")
            destination.parent.mkdir(parents=True, exist_ok=True)
            source_fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
            destination_fd = os.open(destination, flags, 0o600)
            with os.fdopen(source_fd, "rb") as incoming, os.fdopen(destination_fd, "wb") as outgoing:
                shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
                outgoing.flush()
                os.fsync(outgoing.fileno())
            digest = _sha256(destination)
            if digest != _sha256(source):
                raise EnbManagerError(f"Could not verify original ENB config backup: {relative}")
            info = {"sha256": digest, "size": destination.stat().st_size}
            manifest_files[relative] = info
            requested_files[relative] = info
            created_paths.append(relative)
        _write_json_atomic(manifest_path, {
            "managed_by": "Wyrd-ENB-Adoption", "schema": _SCHEMA,
            "kind": kind, "game_path": str(game), "adoption_id": adoption_id,
            "files": manifest_files,
        })
        manifest_written = True
        return adoption_id, root, requested_files
    except BaseException:
        if not manifest_written:
            for relative in created_paths:
                root.joinpath(*PurePosixPath(relative).parts).unlink(missing_ok=True)
        raise


def _restore_adopted_files(
    game: Path, kind: str, adoption_id: str, files: dict,
    *, remove_existing: set[str] | None = None,
) -> list[str]:
    root = _adoption_path(game, kind, adoption_id)
    restored = []
    remove_existing = remove_existing or set()
    for relative, info in files.items():
        backup = root.joinpath(*PurePosixPath(relative).parts)
        if backup.is_symlink() or not backup.is_file() or _sha256(backup) != info["sha256"]:
            raise EnbManagerError(f"Original ENB config backup is missing or changed: {relative}")
        target = _game_target(game, relative, create_parents=True)
        if target.exists():
            if target.is_file() and not target.is_symlink() and _sha256(target) == info["sha256"]:
                restored.append(relative)
                continue
            raise EnbManagerError(
                f"Refusing to overwrite a changed or recreated file while restoring original ENB config: {relative}"
            )
        _copy_to_target(backup, target)
        if _sha256(target) != info["sha256"]:
            raise EnbManagerError(f"Restored ENB config failed verification: {relative}")
        restored.append(relative)
    return restored


def _write_json_atomic(path: Path, payload: dict) -> None:
    if path.is_symlink():
        raise EnbManagerError(f"Refusing to replace a symlink: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(temporary, flags, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _package_path(kind: str, package_id: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{32}", str(package_id)):
        raise EnbManagerError("Invalid ENB package identifier.")
    return _packages_root(kind) / package_id


def _load_package(kind: str, package_id: str, *, verify: bool = True) -> dict:
    root = _package_path(kind, package_id)
    if root.is_symlink() or not root.is_dir():
        raise EnbManagerError("The selected ENB package is missing or unsafe.")
    record_path = root / "package.json"
    if record_path.is_symlink() or not record_path.is_file():
        raise EnbManagerError("The ENB package ownership record is missing or unsafe.")
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise EnbManagerError(f"Could not read the ENB package record: {error}") from error
    if (
        not isinstance(record, dict)
        or record.get("managed_by") != MANAGED_PACKAGES[kind]
        or record.get("schema") != _SCHEMA
        or record.get("package_id") != package_id
        or record.get("kind") != kind
        or not isinstance(record.get("files"), dict)
        or not record["files"]
    ):
        raise EnbManagerError("The ENB package ownership record is invalid.")
    validated = {}
    payload = root / "payload"
    if payload.is_symlink() or not payload.is_dir():
        raise EnbManagerError("The ENB package payload is missing or unsafe.")
    for raw, info in record["files"].items():
        relative = _safe_relative(raw)
        if (
            not isinstance(info, dict)
            or not re.fullmatch(r"[0-9a-f]{64}", str(info.get("sha256", "")))
            or not isinstance(info.get("size"), int)
            or info["size"] < 0
        ):
            raise EnbManagerError(f"Invalid ownership record for {relative}.")
        if kind == "binaries":
            if "/" in relative or relative.casefold() not in ENB_DLL_ALLOWLIST:
                raise EnbManagerError(f"Unexpected ENB binary target: {relative}")
        elif relative.casefold().endswith(".dll"):
            raise EnbManagerError("Complete ENB setup packages may not own DLL files.")
        target = payload.joinpath(*PurePosixPath(relative).parts)
        if target.is_symlink() or not target.is_file():
            raise EnbManagerError(f"An ENB package file is missing or unsafe: {relative}")
        if verify and (_sha256(target) != info["sha256"] or target.stat().st_size != info["size"]):
            raise EnbManagerError(f"An imported ENB package file was changed: {relative}")
        if relative.casefold() in {item.casefold() for item in validated}:
            raise EnbManagerError(f"Case-colliding ENB package path: {relative}")
        validated[relative] = dict(info)
    expected_files = {"package.json"}
    expected_directories = {"payload"}
    for relative in validated:
        expected_files.add("payload/" + relative)
        parts = PurePosixPath(relative).parts
        for index in range(1, len(parts)):
            expected_directories.add("payload/" + "/".join(parts[:index]))
    for directory, subdirs, filenames in os.walk(root, topdown=True, followlinks=False):
        current = Path(directory)
        for name in list(subdirs):
            item = current / name
            relative = item.relative_to(root).as_posix()
            if item.is_symlink() or relative not in expected_directories:
                raise EnbManagerError(f"Untracked or unsafe directory in ENB package: {relative}")
        for name in filenames:
            item = current / name
            relative = item.relative_to(root).as_posix()
            if item.is_symlink() or relative not in expected_files or not item.is_file():
                raise EnbManagerError(f"Untracked or unsafe file in ENB package: {relative}")
    record["files"] = validated
    return record


def _read_active_record(game: Path, kind: str) -> dict | None:
    path = _active_path(game, kind)
    if path.is_symlink():
        raise EnbManagerError("Wyrd's ENB active-state record is a symlink.")
    if not path.exists():
        return None
    if not path.is_file():
        raise EnbManagerError("Wyrd's ENB active-state record is not a regular file.")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise EnbManagerError(f"Could not read Wyrd's ENB active-state record: {error}") from error
    if (
        not isinstance(record, dict)
        or record.get("managed_by") != "Wyrd-ENB-Active"
        or record.get("schema") != _SCHEMA
        or record.get("kind") != kind
        or record.get("game_path") != str(game)
        or not re.fullmatch(r"[a-f0-9]{32}", str(record.get("package_id", "")))
        or not isinstance(record.get("files"), dict)
        or not record["files"]
    ):
        raise EnbManagerError("Wyrd's ENB active-state record is invalid; no files were changed.")
    return record


def _validated_adopted_active_files(game: Path, kind: str, record: dict) -> tuple[dict, str | None]:
    adopted_raw = record.get("adopted_files", {})
    adoption_id = record.get("adoption_id")
    if adopted_raw:
        if (
            kind != "setups"
            or not isinstance(adopted_raw, dict)
            or not re.fullmatch(r"[a-f0-9]{32}", str(adoption_id or ""))
        ):
            raise EnbManagerError("The ENB original-config adoption record is invalid.")
        adoption_root = _adoption_path(game, kind, adoption_id)
        adopted_files = {}
        for raw, info in adopted_raw.items():
            relative = _safe_relative(raw)
            if (
                relative not in ENB_GENERATED_CONFIG_PATHS
                or not isinstance(info, dict)
                or not re.fullmatch(r"[0-9a-f]{64}", str(info.get("sha256", "")))
            ):
                raise EnbManagerError(f"Invalid adopted ENB config ownership for {relative}.")
            backup = adoption_root.joinpath(*PurePosixPath(relative).parts)
            if backup.is_symlink() or not backup.is_file() or _sha256(backup) != info["sha256"]:
                raise EnbManagerError(f"Original ENB config backup is missing or changed: {relative}")
            adopted_files[relative] = {"sha256": info["sha256"], "size": backup.stat().st_size}
        return adopted_files, adoption_id
    return {}, None


def _load_active(game: Path, kind: str) -> dict | None:
    record = _read_active_record(game, kind)
    if record is None:
        return None
    files = {}
    seen = set()
    for raw, info in record["files"].items():
        relative = _safe_relative(raw)
        if relative.casefold() in seen:
            raise EnbManagerError(f"Case-colliding active ENB ownership path: {relative}")
        seen.add(relative.casefold())
        if (
            not isinstance(info, dict)
            or not re.fullmatch(r"[0-9a-f]{64}", str(info.get("sha256", "")))
        ):
            raise EnbManagerError(f"Invalid active ENB ownership record for {relative}.")
        target = _game_target(game, relative)
        if target.is_symlink() or not target.is_file():
            raise EnbManagerError(
                f"Wyrd-managed ENB file is missing or unsafe: {relative}"
            )
        current_hash = _sha256(target)
        runtime_mutable = (
            kind == "setups"
            and relative.casefold() in {item.casefold() for item in ENB_GENERATED_CONFIG_PATHS}
        )
        if current_hash != info["sha256"] and not runtime_mutable:
            raise EnbManagerError(
                f"Wyrd-managed ENB file is missing or changed outside Wyrd: {relative}"
            )
        # ENBSeries legitimately rewrites these four config files while
        # initialising and running. Re-baseline their current hash for the
        # next Wyrd transaction; all other assets remain strictly immutable.
        files[relative] = {"sha256": current_hash, "size": target.stat().st_size}
    adopted_files, adoption_id = _validated_adopted_active_files(game, kind, record)
    record["files"] = files
    record["adopted_files"] = adopted_files
    record["adoption_id"] = adoption_id
    return record


def _diagnose_active_state(game: Path, kind: str) -> dict:
    """Inspect active ownership without hiding otherwise-valid package inventory."""
    try:
        active = _load_active(game, kind)
    except Exception as active_error:
        try:
            record = _read_active_record(game, kind)
        except Exception as record_error:
            return {
                "status": "attention", "package_id": None, "file_count": 0,
                "recoverable": False, "missing_files": [], "changed_files": [],
                "unsafe_files": [], "state_record_path": str(_active_path(game, kind)),
                "message": str(record_error),
            }
        if record is None:
            return {
                "status": "inactive", "package_id": None, "file_count": 0,
                "recoverable": False, "missing_files": [], "changed_files": [],
                "unsafe_files": [], "state_record_path": str(_active_path(game, kind)),
            "message": "No ENB package is active.",
            }

        missing, changed, unsafe = [], [], []
        seen = set()
        for raw, info in record["files"].items():
            try:
                relative = _safe_relative(raw)
                if relative.casefold() in seen:
                    unsafe.append(relative)
                    continue
                seen.add(relative.casefold())
                if (
                    not isinstance(info, dict)
                    or not re.fullmatch(r"[0-9a-f]{64}", str(info.get("sha256", "")))
                ):
                    unsafe.append(relative)
                    continue
                target = _game_target(game, relative)
                if target.is_symlink():
                    unsafe.append(relative)
                elif not target.exists():
                    missing.append(relative)
                elif not target.is_file():
                    unsafe.append(relative)
                else:
                    current_hash = _sha256(target)
                    runtime_mutable = (
                        kind == "setups"
                        and relative.casefold() in {item.casefold() for item in ENB_GENERATED_CONFIG_PATHS}
                    )
                    if current_hash != info["sha256"] and not runtime_mutable:
                        changed.append(relative)
            except Exception:
                unsafe.append(str(raw))

        if not record["files"]:
            unsafe.append("<empty active file inventory>")
        try:
            _validated_adopted_active_files(game, kind, record)
        except Exception as adoption_error:
            unsafe.append(str(adoption_error))

        package_id = record.get("package_id")
        file_count = len(record["files"])
        all_missing = bool(file_count) and len(missing) == file_count
        recoverable = all_missing and not changed and not unsafe
        if recoverable:
            message = (
                f"Stale Wyrd ENB active state: all {file_count} recorded game files are missing. "
                "Clear Stale State to archive the old ownership record; packages and backups will be kept. "
                f"State record: {_active_path(game, kind)}"
            )
            status = "stale_missing"
        else:
            details = []
            if missing:
                details.append(f"{len(missing)} missing")
            if changed:
                details.append(f"{len(changed)} changed outside Wyrd")
            if unsafe:
                details.append(f"{len(unsafe)} unsafe or unverifiable")
            detail = ", ".join(details) or str(active_error)
            message = (
                f"ENB active ownership needs attention ({detail}). "
                "Automatic clearing is disabled because one or more recorded files may still need protection."
            )
            status = "attention"
        return {
            "status": status, "package_id": package_id, "file_count": file_count,
            "recoverable": recoverable, "missing_files": missing,
            "changed_files": changed, "unsafe_files": unsafe,
            "state_record_path": str(_active_path(game, kind)),
            "message": message,
        }

    if active is None:
        return {
            "status": "inactive", "package_id": None, "file_count": 0,
            "recoverable": False, "missing_files": [], "changed_files": [],
            "unsafe_files": [], "message": "No ENB package is active.",
        }
    return {
        "status": "active", "package_id": active.get("package_id"),
        "file_count": len(active["files"]), "recoverable": False,
        "missing_files": [], "changed_files": [], "unsafe_files": [],
        "state_record_path": str(_active_path(game, kind)),
        "message": f"{len(active['files'])} active ENB file(s) verified.",
    }


def clear_stale_enb_active_state(game_path: Path, kind: str) -> dict:
    """Archive and clear an active pointer only when every owned game file is absent."""
    kind = _kind(kind)
    game = _game_root(game_path)
    active_path = _active_path(game, kind)
    state = _diagnose_active_state(game, kind)
    if state.get("status") != "stale_missing" or not state.get("recoverable"):
        raise EnbManagerError(
            state.get("message", "The ENB active state is not safe to clear.")
        )

    if active_path.is_symlink() or not active_path.is_file():
        raise EnbManagerError("The ENB active-state record changed before recovery; no files were changed.")
    original_stat = active_path.stat()
    original_bytes = active_path.read_bytes()
    try:
        record = json.loads(original_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise EnbManagerError("The ENB active-state record changed or became unreadable; no files were changed.") from error

    # Re-run every target and backup check immediately before archiving. The
    # action intentionally never deletes game files, package payloads or backups.
    confirmed = _diagnose_active_state(game, kind)
    if confirmed.get("status") != "stale_missing" or not confirmed.get("recoverable"):
        raise EnbManagerError(
            confirmed.get("message", "The ENB active state changed during recovery; no files were changed.")
        )

    recovery_root = _game_state_root(game, create=True) / "recovery" / "stale-active"
    _ensure_no_symlink_path(recovery_root, create=True)
    archive_path = recovery_root / f"{kind}-{uuid.uuid4().hex}.json"
    _write_json_atomic(archive_path, record)

    try:
        current_stat = active_path.stat()
        if (
            active_path.is_symlink()
            or current_stat.st_dev != original_stat.st_dev
            or current_stat.st_ino != original_stat.st_ino
            or active_path.read_bytes() != original_bytes
        ):
            raise EnbManagerError(
                "The ENB active-state record changed during recovery. Its archived copy was retained and nothing was cleared."
            )
        confirmed = _diagnose_active_state(game, kind)
        if confirmed.get("status") != "stale_missing" or not confirmed.get("recoverable"):
            raise EnbManagerError(
                confirmed.get("message", "The ENB active state changed during recovery.")
            )
        active_path.unlink()
    except BaseException:
        # The archive is intentionally retained on an interrupted operation;
        # it is a recovery copy, not a package or game-file deletion.
        raise

    if active_path.exists() or active_path.is_symlink():
        raise EnbManagerError(
            f"The stale ENB active-state record still exists after recovery: {active_path}"
        )
    post_state = _diagnose_active_state(game, kind)
    if post_state.get("status") != "inactive":
        raise EnbManagerError(
            "The ENB active-state record was recreated or could not be verified after recovery: "
            + post_state.get("message", str(active_path))
        )
    return {
        "ok": True, "kind": kind, "package_id": record.get("package_id"),
        "archive_path": str(archive_path),
        "state_record_path": str(active_path),
        "post_recovery_state": post_state.get("status"),
        "message": (
            "Cleared the stale ENB active pointer and archived its ownership record. "
            "Verified the setup is now inactive. No Skyrim files, imported packages, "
            "snapshots or original-config backups were deleted.\n"
            f"State record: {active_path}"
        ),
    }

def _game_target(game: Path, relative: str, *, create_parents: bool = False) -> Path:
    relative = _safe_relative(relative)
    target = game
    parts = PurePosixPath(relative).parts
    for index, part in enumerate(parts):
        parent = target
        if parent.is_dir():
            try:
                for candidate in parent.iterdir():
                    if candidate.name.casefold() == part.casefold() and candidate.name != part:
                        raise EnbManagerError(
                            f"Case-insensitive Windows path collision at {candidate.name!r} for {part!r}."
                        )
            except OSError as error:
                raise EnbManagerError(f"Could not inspect ENB destination parent: {parent}: {error}") from error
        target = parent / part
        final = index == len(parts) - 1
        if target.is_symlink():
            raise EnbManagerError(f"Skyrim target contains a symlink; refusing: {target}")
        if target.exists() and not final and not target.is_dir():
            raise EnbManagerError(f"Skyrim target parent is not a directory: {target}")
        if create_parents and not final and not target.exists():
            target.mkdir()
    try:
        target.resolve(strict=False).relative_to(game.resolve(strict=True))
    except (OSError, ValueError, RuntimeError) as error:
        raise EnbManagerError(f"ENB target escapes the Skyrim folder: {relative}") from error
    return target


def inspect_enb_manager(game_path: Path, kind: str) -> dict:
    """Read-only package inventory plus a separately diagnosed active deployment."""
    kind = _kind(kind)
    try:
        game = _game_root(game_path)
        root = _packages_root(kind)
        packages = []
        if root.exists():
            for entry in sorted(root.iterdir(), key=lambda item: item.name.casefold()):
                if entry.is_symlink() or not entry.is_dir():
                    continue
                try:
                    record = _load_package(kind, entry.name)
                    packages.append({
                        "package_id": record["package_id"],
                        "name": record.get("name", "Unnamed ENB package"),
                        "created_at": record.get("created_at", ""),
                        "file_count": len(record["files"]),
                        "total_size": sum(item["size"] for item in record["files"].values()),
                        "package_type": record.get("package_type", "component"),
                        "components": record.get("profile", {}).get("components", []),
                        "state": "verified",
                    })
                except (EnbManagerError, OSError, ValueError) as error:
                    packages.append({
                        "package_id": entry.name, "name": entry.name,
                        "file_count": 0, "total_size": 0,
                        "state": "needs_attention", "message": str(error),
                    })
        active_state = _diagnose_active_state(game, kind)
        active_id = active_state.get("package_id") if active_state.get("status") == "active" else None
        active_count = active_state.get("file_count", 0) if active_id else 0
        return {
            "ok": True, "kind": kind, "packages": packages,
            "active_package_id": active_id,
            "active_file_count": active_count,
            "active_state": active_state,
            "message": (
                f"{sum(item.get('state') == 'verified' for item in packages)} verified package(s); "
                f"{active_count} active file(s)."
            ),
        }
    except Exception as error:
        return {
            "ok": False, "kind": kind, "packages": [],
            "active_package_id": None, "active_file_count": 0,
            "active_state": {
                "status": "attention", "package_id": None, "file_count": 0,
                "recoverable": False, "missing_files": [], "changed_files": [],
                "unsafe_files": [], "state_record_path": str(_active_path(Path(game_path).expanduser(), kind)),
                "message": str(error),
            },
            "message": f"ENB package inventory stopped safely: {error}",
        }

def inspect_enb_library(game_path: Path, kind: str) -> dict:
    """List verified packages without consulting legacy physical deployment state."""
    kind = _kind(kind)
    try:
        game = _game_root(game_path)
        root = _packages_root(kind)
        packages = []
        if root.exists():
            for entry in sorted(root.iterdir(), key=lambda item: item.name.casefold()):
                if entry.is_symlink() or not entry.is_dir():
                    continue
                try:
                    record = _load_package(kind, entry.name, verify=True)
                    packages.append({
                        "package_id": record["package_id"],
                        "name": record.get("name", "Unnamed ENB package"),
                        "created_at": record.get("created_at", ""),
                        "file_count": len(record["files"]),
                        "total_size": sum(item["size"] for item in record["files"].values()),
                        "package_type": record.get("package_type", "component"),
                        "components": record.get("profile", {}).get("components", []),
                        "state": "verified",
                    })
                except (EnbManagerError, OSError, ValueError) as error:
                    packages.append({
                        "package_id": entry.name,
                        "name": entry.name,
                        "file_count": 0,
                        "total_size": 0,
                        "state": "needs_attention",
                        "message": str(error),
                    })
        return {
            "ok": True,
            "kind": kind,
            "game_path": str(game),
            "packages": packages,
            "message": f"{sum(item.get('state') == 'verified' for item in packages)} verified package(s).",
        }
    except Exception as error:
        return {
            "ok": False, "kind": kind, "packages": [],
            "message": f"ENB package library could not be inspected safely: {error}",
        }


def import_enb_archive(
    game_path: Path,
    archive_path: Path,
    kind: str,
    *,
    display_name: str | None = None,
    selected_paths: list[str] | None = None,
    destination_root: str | None = None,
    expected_archive_sha256: str | None = None,
    progress_callback: Callable[[str], None] | None = None,
) -> dict:
    """Import a user-selected archive into Wyrd's local package library only."""
    kind = _kind(kind)
    game = _game_root(game_path)
    archive = Path(archive_path).expanduser()
    inspection = inspect_enb_archive(archive)
    archive_sha256 = _sha256(Path(inspection["archive_path"]))
    if expected_archive_sha256 is not None and archive_sha256 != expected_archive_sha256:
        raise EnbManagerError(
            "The selected archive changed after preview. Inspect it again before importing."
        )
    files = [entry for entry in inspection["entries"] if not entry["directory"]]
    ignored_dlls = []
    if kind == "binaries":
        if selected_paths is None:
            selected = [
                item for item in files
                if PurePosixPath(item["path"]).name.casefold() in ENB_DLL_ALLOWLIST
            ]
        else:
            requested = set(selected_paths)
            selected = [item for item in files if item["path"] in requested]
            if {item["path"] for item in selected} != requested:
                raise EnbManagerError("One or more selected DLL entries are missing from the archive.")
        if not selected:
            raise EnbManagerError(
                "No supported ENB DLLs were found. Manage ENB File accepts d3d11.dll and "
                "d3dcompiler_46e.dll; ReShade's dxgi.dll is kept separate."
            )
        selected_names = {item["path"] for item in selected}
        ignored_dlls = [item["path"] for item in files if item["path"] not in selected_names]
        targets = [PurePosixPath(item["path"]).name.casefold() for item in selected]
        if any(name.casefold() not in ENB_DLL_ALLOWLIST for name in targets):
            raise EnbManagerError("Only the ENB d3d11.dll and d3dcompiler_46e.dll are accepted here.")
        if len({name.casefold() for name in targets}) != len(targets):
            raise EnbManagerError("The archive contains duplicate ENB DLL basenames.")
    else:
        if selected_paths is None:
            selected = [item for item in files if not item["path"].casefold().endswith(".dll")]
            ignored_dlls = [item["path"] for item in files if item["path"].casefold().endswith(".dll")]
        else:
            requested = set(selected_paths)
            selected = [item for item in files if item["path"] in requested]
            if {item["path"] for item in selected} != requested:
                raise EnbManagerError("One or more selected setup entries are missing from the archive.")
            if any(item["path"].casefold().endswith(".dll") for item in selected):
                raise EnbManagerError("ENB DLLs must be imported through Manage ENB File.")
        ignored_dlls = [
            item["path"] for item in files
            if item["path"].casefold().endswith(".dll")
        ]
        if not selected:
            raise EnbManagerError("The archive contains no non-DLL files for a complete ENB setup.")
        # The archive browser supplies the selected setup root so its folder
        # appears as the game root after import. Validate that every chosen
        # entry is beneath that folder before stripping it.
        strip_root = _safe_relative(destination_root) if destination_root else None
        if strip_root:
            root_parts = PurePosixPath(strip_root).parts
            if not all(
                len(PurePosixPath(item["path"]).parts) > len(root_parts)
                and PurePosixPath(item["path"]).parts[:len(root_parts)] == root_parts
                for item in selected
            ):
                raise EnbManagerError("The selected destination root is not a common parent of the chosen files.")
        else:
            # Keep the legacy behavior for API callers that do not use the
            # archive browser: strip one common wrapper folder where possible.
            first_components = {PurePosixPath(item["path"]).parts[0] for item in selected}
            if len(first_components) == 1 and all(
                len(PurePosixPath(item["path"]).parts) > 1 for item in selected
            ):
                strip_root = next(iter(first_components))
        targets = [
            PurePosixPath(item["path"]).relative_to(strip_root).as_posix()
            if strip_root else item["path"]
            for item in selected
        ]
        if any(not target or target == "." for target in targets):
            raise EnbManagerError("The selected ENB setup folder does not contain installable files.")
        if len({target.casefold() for target in targets}) != len(targets):
            raise EnbManagerError("The selected ENB setup contains duplicate target paths.")

    package_id = uuid.uuid4().hex
    package_root = _packages_root(kind, create=True)
    temporary_root = package_root / f".{package_id}.importing"
    final_root = package_root / package_id
    if temporary_root.exists() or temporary_root.is_symlink() or final_root.exists():
        raise EnbManagerError("A package staging path already exists.")
    temporary_root.mkdir(mode=0o700)
    payload = temporary_root / "payload"
    try:
        extraction = extract_enb_archive(
            archive, payload, [item["path"] for item in selected],
            progress_callback=progress_callback,
        )
        for entry, target_relative in zip(selected, targets):
            source = payload.joinpath(*PurePosixPath(entry["path"]).parts)
            target = payload.joinpath(*PurePosixPath(target_relative).parts)
            if source != target:
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists() or target.is_symlink():
                    raise EnbManagerError(f"Two archive entries map to the same target: {target_relative}")
                os.replace(source, target)
        # Remove only empty source directories left after a wrapper-root strip.
        # Flattened DLL basenames and single-root setup imports can both
        # leave empty source wrapper directories behind. Remove only empty
        # directories created by extraction, bottom-up; never remove payload.
        for directory, _subdirs, _filenames in os.walk(payload, topdown=False, followlinks=False):
            current = Path(directory)
            if current == payload:
                continue
            try:
                current.rmdir()
            except OSError:
                # Retain any directory that still contains a staged file.
                pass
        if _sha256(archive) != archive_sha256:
            raise EnbManagerError(
                "The selected archive changed while it was being imported. The staged package was discarded."
            )
        file_records = {}
        for target_relative in targets:
            target = payload.joinpath(*PurePosixPath(target_relative).parts)
            if target.is_symlink() or not target.is_file():
                raise EnbManagerError(f"An imported package file is missing or unsafe: {target_relative}")
            file_records[target_relative] = {
                "sha256": _sha256(target), "size": target.stat().st_size,
            }
        name = (display_name or archive.stem).strip()[:100] or "ENB package"
        record = {
            "managed_by": MANAGED_PACKAGES[kind], "schema": _SCHEMA,
            "package_id": package_id, "kind": kind, "name": name,
            "created_at": _utc_now(), "archive_name": archive.name,
            "archive_sha256": archive_sha256, "files": file_records,
            "ignored_dlls": ignored_dlls, "package_type": "component",
        }
        _write_json_atomic(temporary_root / "package.json", record)
        os.replace(temporary_root, final_root)
    except BaseException:
        shutil.rmtree(temporary_root, ignore_errors=True)
        raise
    return {
        "ok": True, "package_id": package_id, "name": name, "kind": kind,
        "file_count": len(file_records), "total_size": sum(item["size"] for item in file_records.values()),
        "ignored_dlls": ignored_dlls,
        "message": (
            f"Imported {len(file_records)} file(s) into the Wyrd {kind} library."
            + (f" {len(ignored_dlls)} DLL file(s) were excluded; import those through Manage ENB File." if ignored_dlls else "")
        ),
    }


def preview_enb_profile(
    game_path: Path, name: str, base_package_id: str,
    overlay_package_ids: list[str] | None = None,
) -> dict:
    """Resolve a base component plus ordered overlays without writing files.

    Components are imported setup packages. Later overlays win path conflicts;
    every conflict and its winning component is returned for explicit review.
    """
    _game_root(game_path)
    profile_name = str(name or "").strip()
    if not profile_name or len(profile_name) > 100:
        raise EnbManagerError("Profile names must contain between 1 and 100 characters.")
    overlays = list(overlay_package_ids or [])
    component_ids = [base_package_id, *overlays]
    if not base_package_id or len(set(component_ids)) != len(component_ids):
        raise EnbManagerError("Choose one base component and do not add the same component twice.")
    components = []
    entries_by_path: dict[str, list[dict]] = {}
    casing_by_key: dict[str, str] = {}
    for order, package_id in enumerate(component_ids):
        record = _load_package("setups", package_id)
        if record.get("package_type") == "profile" or record.get("profile"):
            raise EnbManagerError("Saved profiles cannot be used as source components. Choose imported components.")
        components.append({
            "package_id": package_id,
            "name": record.get("name", "Unnamed component"),
            "role": "base" if order == 0 else "overlay",
            "order": order,
            "file_count": len(record["files"]),
            "total_size": sum(info["size"] for info in record["files"].values()),
        })
        for relative, info in record["files"].items():
            key = relative.casefold()
            previous = casing_by_key.setdefault(key, relative)
            if previous != relative:
                raise EnbManagerError(
                    f"Components use different path casing for the same destination: {previous} vs {relative}."
                )
            entries_by_path.setdefault(relative, []).append({
                "package_id": package_id,
                "component_name": record.get("name", "Unnamed component"),
                "order": order,
                "sha256": info["sha256"],
                "size": info["size"],
            })
    conflicts = []
    resolved = {}
    for relative, sources in sorted(entries_by_path.items(), key=lambda item: item[0].casefold()):
        winner = sources[-1]
        resolved[relative] = {
            "package_id": winner["package_id"],
            "component_name": winner["component_name"],
            "sha256": winner["sha256"],
            "size": winner["size"],
        }
        if len(sources) > 1:
            conflicts.append({
                "path": relative,
                "sources": [
                    {"package_id": item["package_id"], "component_name": item["component_name"]}
                    for item in sources
                ],
                "winner_package_id": winner["package_id"],
                "winner_component_name": winner["component_name"],
                "resolution": "later overlay wins",
            })
    return {
        "ok": True,
        "name": profile_name,
        "base_package_id": base_package_id,
        "overlay_package_ids": overlays,
        "components": components,
        "conflicts": conflicts,
        "resolved_files": resolved,
        "file_count": len(resolved),
        "total_size": sum(item["size"] for item in resolved.values()),
        "message": (
            f"Profile contains {len(components)} component(s), {len(resolved)} resolved file(s), "
            f"and {len(conflicts)} file conflict(s)."
        ),
    }


def create_enb_profile(
    game_path: Path, name: str, base_package_id: str,
    overlay_package_ids: list[str] | None = None,
) -> dict:
    """Materialise a reproducible profile package from imported components."""
    game = _game_root(game_path)
    plan = preview_enb_profile(game, name, base_package_id, overlay_package_ids)
    package_id = uuid.uuid4().hex
    package_root = _packages_root("setups", create=True)
    temporary_root = package_root / f".{package_id}.profile"
    final_root = package_root / package_id
    if temporary_root.exists() or temporary_root.is_symlink() or final_root.exists():
        raise EnbManagerError("A profile staging path already exists.")
    temporary_root.mkdir(mode=0o700)
    payload = temporary_root / "payload"
    payload.mkdir(mode=0o700)
    file_records = {}
    file_origins = {}
    try:
        for relative, info in plan["resolved_files"].items():
            source_root = _package_path("setups", info["package_id"]) / "payload"
            source = source_root.joinpath(*PurePosixPath(relative).parts)
            if source.is_symlink() or not source.is_file() or _sha256(source) != info["sha256"]:
                raise EnbManagerError(
                    f"Source component changed while creating the profile: {relative}"
                )
            destination = payload.joinpath(*PurePosixPath(relative).parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            source_fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
            destination_fd = os.open(destination, flags, 0o600)
            with os.fdopen(source_fd, "rb") as incoming, os.fdopen(destination_fd, "wb") as outgoing:
                shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
                outgoing.flush()
                os.fsync(outgoing.fileno())
            digest = _sha256(destination)
            if digest != info["sha256"]:
                raise EnbManagerError(f"Profile staging failed hash verification: {relative}")
            file_records[relative] = {"sha256": digest, "size": destination.stat().st_size}
            file_origins[relative] = {
                "package_id": info["package_id"],
                "component_name": info["component_name"],
                "source_path": relative,
            }
        profile_data = {
            "schema": 1,
            "components": plan["components"],
            "conflicts": plan["conflicts"],
            "file_origins": file_origins,
            "resolution": "base then ordered overlays; later overlay wins",
        }
        record = {
            "managed_by": MANAGED_PACKAGES["setups"], "schema": _SCHEMA,
            "package_id": package_id, "kind": "setups",
            "package_type": "profile", "name": plan["name"],
            "created_at": _utc_now(), "files": file_records,
            "ignored_dlls": [], "profile": profile_data,
        }
        _write_json_atomic(temporary_root / "package.json", record)
        os.replace(temporary_root, final_root)
    except BaseException:
        shutil.rmtree(temporary_root, ignore_errors=True)
        raise
    return {
        "ok": True, "package_id": package_id, "name": plan["name"],
        "kind": "setups", "package_type": "profile",
        "file_count": len(file_records), "total_size": plan["total_size"],
        "conflict_count": len(plan["conflicts"]),
        "message": (
            f"Created profile {plan['name']} from {len(plan['components'])} component(s), "
            f"resolving {len(plan['conflicts'])} file conflict(s)."
        ),
    }


def _copy_to_target(
    source: Path, target: Path, *, replace_hash: str | None = None,
) -> None:
    """Install one file without overwriting a path that appeared unexpectedly."""
    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.wyrdtmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(temporary, flags, 0o600)
    try:
        source_fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(source_fd, "rb") as incoming, os.fdopen(descriptor, "wb") as outgoing:
            shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
            outgoing.flush()
            os.fsync(outgoing.fileno())
        if replace_hash is None:
            # link() is exclusive: a file created after preflight is never
            # silently replaced by this operation.
            os.link(temporary, target, follow_symlinks=False)
            temporary.unlink()
        else:
            if target.is_symlink() or not target.is_file() or _sha256(target) != replace_hash:
                raise EnbManagerError(f"An active ENB target changed before replacement: {target.name}")
            os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _snapshot_active(game: Path, kind: str, active: dict | None) -> tuple[str, Path]:
    state = _game_state_root(game, create=True)
    snapshot_id = uuid.uuid4().hex
    backup_root = state / "backups" / kind / snapshot_id
    _ensure_no_symlink_path(backup_root, create=True)
    previous_files = {}
    try:
        if active:
            for relative, info in active["files"].items():
                source = _game_target(game, relative)
                destination = backup_root.joinpath(*PurePosixPath(relative).parts)
                destination.parent.mkdir(parents=True, exist_ok=True)
                source_fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
                destination_fd = os.open(destination, flags, 0o600)
                with os.fdopen(source_fd, "rb") as incoming, os.fdopen(destination_fd, "wb") as outgoing:
                    shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
                    outgoing.flush()
                    os.fsync(outgoing.fileno())
                if _sha256(destination) != info["sha256"]:
                    raise EnbManagerError(f"Could not verify backup of active ENB file: {relative}")
                previous_files[relative] = dict(info)
        _write_json_atomic(backup_root / "previous.json", {
            "managed_by": "Wyrd-ENB-Snapshot", "schema": _SCHEMA,
            "kind": kind, "game_path": str(game), "snapshot_id": snapshot_id,
            "previous_active": active, "files": previous_files,
        })
        return snapshot_id, backup_root
    except BaseException:
        shutil.rmtree(backup_root, ignore_errors=True)
        raise


def _apply_package(
    game_path: Path, kind: str, package_id: str | None,
    *, adopt_generated_files: bool = False,
) -> dict:
    kind = _kind(kind)
    game = _game_root(game_path)
    package = _load_package(kind, package_id) if package_id else None
    active = _load_active(game, kind)
    old_files = active["files"] if active else {}
    new_files = package["files"] if package else {}
    package_payload = _package_path(kind, package_id) / "payload" if package_id else None
    adopted_files = dict(active.get("adopted_files", {})) if active else {}
    adoption_id = active.get("adoption_id") if active else None
    old_keys = {path.casefold(): path for path in old_files}
    new_keys = {path.casefold(): path for path in new_files}
    if len(old_keys) != len(old_files) or len(new_keys) != len(new_files):
        raise EnbManagerError("ENB ownership contains case-colliding file paths.")
    for relative in old_files:
        _game_target(game, relative)
    adoption_candidates = []
    for relative in new_files:
        target = _game_target(game, relative)
        owner_path = old_keys.get(relative.casefold())
        if target.exists() and owner_path is None:
            if kind == "setups" and relative in ENB_GENERATED_CONFIG_PATHS and relative not in adopted_files:
                adoption_candidates.append(relative)
            else:
                raise EnbManagerError(
                    f"An unmanaged file already exists at the ENB target: {relative}. It was left untouched."
                )
        if owner_path is not None and owner_path != relative:
            raise EnbManagerError(f"ENB target path casing changed outside Wyrd: {relative}")
    if adoption_candidates and not adopt_generated_files:
        raise EnbManagerError(
            "ENBSeries-generated configuration files need explicit adoption before Apply."
        )
    adoption_created = False
    adoption_root = None
    newly_adopted = {}
    if adoption_candidates:
        adoption_created = adoption_id is None
        adoption_id, adoption_root, newly_adopted = _backup_adopted_files(
            game, kind, adoption_candidates, adoption_id=adoption_id,
        )
        adopted_files.update(newly_adopted)
    try:
        snapshot_id, backup_root = _snapshot_active(game, kind, active)
    except BaseException:
        if adoption_created and adoption_root is not None:
            shutil.rmtree(adoption_root, ignore_errors=True)
        raise
    active_path = _active_path(game, kind, create=True)
    new_written = []
    removed_old = []
    restored_originals = []
    created_directories = []
    created_directory_keys = set()
    try:
        # Remove files belonging only to the old package. Their exact contents
        # are already in the recovery snapshot and their hashes were checked.
        for relative, info in old_files.items():
            if relative.casefold() in new_keys:
                continue
            target = _game_target(game, relative)
            if _sha256(target) != info["sha256"]:
                raise EnbManagerError(f"An active ENB file changed before replacement: {relative}")
            target.unlink()
            removed_old.append(relative)
        for relative, info in new_files.items():
            cursor = game
            for part in PurePosixPath(relative).parts[:-1]:
                cursor = cursor / part
                if cursor.is_symlink():
                    raise EnbManagerError(f"ENB destination parent is a symlink: {cursor}")
                if cursor.exists() and not cursor.is_dir():
                    raise EnbManagerError(f"ENB destination parent is not a directory: {cursor}")
                if not cursor.exists() and str(cursor) not in created_directory_keys:
                    created_directories.append(cursor)
                    created_directory_keys.add(str(cursor))
            target = _game_target(game, relative, create_parents=True)
            old_info = old_files.get(relative)
            if target.exists() and old_info is None and relative not in adoption_candidates:
                raise EnbManagerError(f"An unmanaged file appeared at the ENB target: {relative}")
            source = package_payload.joinpath(*PurePosixPath(relative).parts)
            if source.is_symlink() or not source.is_file() or _sha256(source) != info["sha256"]:
                raise EnbManagerError(f"Imported ENB package changed during Apply: {relative}")
            replace_info = old_info or (adopted_files.get(relative) if relative in adoption_candidates else None)
            _copy_to_target(
                source, target,
                replace_hash=replace_info["sha256"] if replace_info is not None else None,
            )
            new_written.append(relative)
            if _sha256(target) != info["sha256"]:
                raise EnbManagerError(f"Installed ENB file failed hash verification: {relative}")
        if package is None:
            if adoption_id and adopted_files:
                restored_originals = _restore_adopted_files(
                    game, kind, adoption_id, adopted_files,
                    remove_existing=set(old_files),
                )
            active_path.unlink(missing_ok=True)
        else:
            active_record = {
                "managed_by": "Wyrd-ENB-Active", "schema": _SCHEMA,
                "kind": kind, "game_path": str(game),
                "package_id": package_id, "applied_at": _utc_now(),
                "snapshot_id": snapshot_id, "files": new_files,
                "adoption_id": adoption_id, "adopted_files": adopted_files,
            }
            _write_json_atomic(active_path, active_record)
    except BaseException as error:
        rollback_errors = []
        for relative in reversed(new_written):
            try:
                target = _game_target(game, relative)
                expected = new_files[relative]["sha256"]
                if target.is_file() and not target.is_symlink() and _sha256(target) == expected:
                    target.unlink()
            except Exception as rollback_error:
                rollback_errors.append(str(rollback_error))
        for relative in reversed(restored_originals):
            try:
                target = _game_target(game, relative)
                expected = adopted_files[relative]["sha256"]
                if target.is_file() and not target.is_symlink() and _sha256(target) == expected:
                    target.unlink()
            except Exception as rollback_error:
                rollback_errors.append(str(rollback_error))
        if active:
            for relative, info in old_files.items():
                try:
                    backup = backup_root.joinpath(*PurePosixPath(relative).parts)
                    target = _game_target(game, relative, create_parents=True)
                    if not backup.is_file() or _sha256(backup) != info["sha256"]:
                        raise EnbManagerError(f"Recovery copy is missing or changed: {relative}")
                    if target.exists():
                        expected_new = new_files.get(relative, {}).get("sha256")
                        current_hash = _sha256(target) if target.is_file() and not target.is_symlink() else None
                        if current_hash not in {info["sha256"], expected_new}:
                            raise EnbManagerError(f"Refusing to overwrite a changed file during rollback: {relative}")
                        if current_hash == info["sha256"]:
                            continue
                        target.unlink()
                    _copy_to_target(backup, target)
                except Exception as rollback_error:
                    rollback_errors.append(str(rollback_error))
        else:
            active_path.unlink(missing_ok=True)
        if newly_adopted and adoption_id and adoption_root is not None:
            for relative, info in newly_adopted.items():
                try:
                    target = _game_target(game, relative, create_parents=True)
                    original = adoption_root.joinpath(*PurePosixPath(relative).parts)
                    if target.exists():
                        current_hash = _sha256(target) if target.is_file() and not target.is_symlink() else None
                        if current_hash == info["sha256"]:
                            continue
                        expected_new = new_files.get(relative, {}).get("sha256")
                        if current_hash != expected_new:
                            raise EnbManagerError(
                                f"Refusing to overwrite a changed file while restoring adoption rollback: {relative}"
                            )
                        target.unlink()
                    _copy_to_target(original, target)
                except Exception as rollback_error:
                    rollback_errors.append(str(rollback_error))
            if adoption_created and not rollback_errors:
                shutil.rmtree(adoption_root, ignore_errors=True)
        for directory in reversed(created_directories):
            try:
                directory.rmdir()
            except OSError:
                pass
        detail = f"Apply failed and rollback was attempted: {error}"
        if rollback_errors:
            detail += " Rollback needs attention: " + "; ".join(rollback_errors[:4])
        raise EnbManagerError(detail) from error
    return {
        "ok": True, "kind": kind, "package_id": package_id,
        "file_count": len(new_files), "snapshot_id": snapshot_id,
        "message": (
            f"Applied {package.get('name', 'ENB package') if package else 'no package'} "
            f"({len(new_files)} file(s)). A recovery snapshot was retained."
        ),
    }


def apply_enb_package(
    game_path: Path, kind: str, package_id: str,
    *, adopt_generated_files: bool = False,
) -> dict:
    return _apply_package(
        game_path, kind, package_id,
        adopt_generated_files=adopt_generated_files,
    )


def deactivate_enb_package(game_path: Path, kind: str) -> dict:
    active = inspect_enb_manager(game_path, kind)
    if not active.get("ok"):
        raise EnbManagerError(active.get("message", "Could not inspect active ENB state."))
    active_state = active.get("active_state") or {
        "status": "active" if active.get("active_package_id") else "inactive",
    }
    if active_state.get("status") not in {"inactive", "active"}:
        raise EnbManagerError(
            active_state.get("message", "The active ENB ownership needs attention; no files were changed.")
        )
    if active_state.get("status") == "inactive":
        return {"ok": True, "message": "No Wyrd-managed ENB package is active."}
    return _apply_package(game_path, kind, None)


def delete_enb_package(game_path: Path, kind: str, package_id: str) -> dict:
    kind = _kind(kind)
    game = _game_root(game_path)
    record = _load_package(kind, package_id)
    active = _load_active(game, kind)
    if active and active.get("package_id") == package_id:
        raise EnbManagerError("This ENB package is active. Deactivate it before deleting the saved package.")
    # Keep source components while a saved profile still references them;
    # profiles are reproducible snapshots, but retain provenance for later Sync.
    if kind == "setups":
        packages_root = _packages_root("setups")
        if packages_root.exists():
            for other in packages_root.iterdir():
                if other.is_symlink() or not other.is_dir() or other.name == package_id:
                    continue
                try:
                    other_record = _load_package("setups", other.name)
                except EnbManagerError:
                    continue
                profile = other_record.get("profile", {})
                if any(
                    component.get("package_id") == package_id
                    for component in profile.get("components", [])
                ):
                    raise EnbManagerError(
                        f"This component is used by profile {other_record.get('name', other.name)}. "
                        "Delete that profile before deleting the component."
                    )
    root = _package_path(kind, package_id)
    # _load_package verifies every payload hash before this ownership-scoped deletion.
    shutil.rmtree(root)
    return {"ok": True, "message": f"Deleted {record.get('name', 'ENB package')} from the Wyrd library."}


def inspect_enb_archive_for_manager(
    archive_path: Path, kind: str, *, root_prefix: str | None = None,
    include_archive_root: bool = False, selected_paths: list[str] | None = None,
    destination_root: str | None = None,
) -> dict:
    """Return an import preview without extracting or changing any files."""
    kind = _kind(kind)
    inspection = inspect_enb_archive(Path(archive_path))
    inspection["archive_sha256"] = _sha256(Path(inspection["archive_path"]))
    files = [item for item in inspection["entries"] if not item["directory"]]
    if kind == "binaries":
        eligible = [
            item for item in files
            if PurePosixPath(item["path"]).name.casefold() in ENB_DLL_ALLOWLIST
        ]
        if selected_paths is None:
            selected = eligible
        else:
            requested = set(selected_paths)
            selected = [item for item in eligible if item["path"] in requested]
            if {item["path"] for item in selected} != requested:
                raise EnbManagerError("One or more selected ENB DLL entries are missing or unsupported.")
        skipped = [item["path"] for item in files if item not in selected]
        if not selected:
            raise EnbManagerError(
                "No supported ENB DLLs were found. Expected d3d11.dll and/or d3dcompiler_46e.dll."
            )
        destinations = [PurePosixPath(item["path"]).name.casefold() for item in selected]
    else:
        setup_files = [item for item in files if not item["path"].casefold().endswith(".dll")]
        skipped = [item["path"] for item in files if item["path"].casefold().endswith(".dll")]
        if not setup_files:
            raise EnbManagerError("The archive contains no non-DLL files for a complete ENB setup.")
        root_options = sorted({
            PurePosixPath(item["path"]).parts[0]
            for item in setup_files
            if len(PurePosixPath(item["path"]).parts) > 1
        }, key=str.casefold)
        strip_root = None
        if selected_paths is not None:
            requested = set(selected_paths)
            selected = [item for item in setup_files if item["path"] in requested]
            if {item["path"] for item in selected} != requested:
                raise EnbManagerError("One or more selected setup entries are missing or unsupported.")
        elif include_archive_root:
            # The user explicitly selected the whole setup; preserve every
            # archive-relative folder and file path.
            selected = setup_files
        elif root_prefix is not None:
            strip_root = _safe_relative(root_prefix)
            if "/" in strip_root or strip_root not in root_options:
                raise EnbManagerError("The selected ENB setup root is not a folder in this archive.")
            selected = [
                item for item in setup_files
                if item["path"].startswith(strip_root + "/")
            ]
            if not selected:
                raise EnbManagerError("The selected ENB setup folder contains no installable files.")
        elif len(root_options) == 1 and all(
            item["path"].startswith(root_options[0] + "/") for item in setup_files
        ):
            strip_root = root_options[0]
            selected = setup_files
        else:
            selected = setup_files
        if destination_root is not None:
            selected_root = _safe_relative(destination_root)
            root_parts = PurePosixPath(selected_root).parts
            if not all(
                len(PurePosixPath(item["path"]).parts) > len(root_parts)
                and PurePosixPath(item["path"]).parts[:len(root_parts)] == root_parts
                for item in selected
            ):
                raise EnbManagerError("The selected destination root is not a common parent of the chosen files.")
            strip_root = selected_root
        destinations = [
            PurePosixPath(item["path"]).relative_to(strip_root).as_posix()
            if strip_root else item["path"]
            for item in selected
        ]
    result = {
        **inspection, "kind": kind,
        "selected_files": [item["path"] for item in selected],
        "destinations": destinations,
        "ignored_files": skipped,
        "selected_count": len(selected),
        "selected_size": sum(item["size"] for item in selected),
        "compression_warnings": [
            {
                "path": item["path"],
                "ratio": item.get("compression_ratio"),
                "expanded_size": item["size"],
                "packed_size": item.get("packed_size", 0),
            }
            for item in selected if item.get("compression_warning")
        ],
    }
    if kind == "setups":
        result["root_options"] = root_options
        result["requires_root_selection"] = bool(
            root_prefix is None and not include_archive_root and root_options and not (
                len(root_options) == 1
                and all(
                    item["path"].startswith(root_options[0] + "/")
                    for item in setup_files
                )
            )
        )
        result["selected_root"] = strip_root
        result["includes_archive_root"] = include_archive_root
        result["destination_root"] = destination_root
    return result

def preview_enb_apply_plan(game_path: Path, kind: str, package_id: str) -> dict:
    """Read-only destination/collision plan shown before a package is applied."""
    kind = _kind(kind)
    game = _game_root(game_path)
    package = _load_package(kind, package_id)
    active = _load_active(game, kind)
    old = active["files"] if active else {}
    old_by_fold = {path.casefold(): path for path in old}
    targets = []
    conflicts = []
    for relative, info in package["files"].items():
        try:
            target = _game_target(game, relative)
            current_owner = old_by_fold.get(relative.casefold())
            adoptable = (
                kind == "setups" and target.exists() and current_owner is None
                and relative in ENB_GENERATED_CONFIG_PATHS
                and relative not in (active or {}).get("adopted_files", {})
            )
            if target.exists() and current_owner is None and not adoptable:
                conflicts.append(f"{relative} already exists and is not owned by this ENB manager")
            elif current_owner is not None and current_owner != relative:
                conflicts.append(f"{relative} conflicts with the casing of an active Wyrd-owned path")
            targets.append({
                "path": relative, "size": info["size"],
                "action": (
                    "back up original ENBSeries config and adopt" if adoptable else
                    "replace Wyrd-managed file" if current_owner else "create new file"
                ),
                "adopt_original": adoptable,
            })
        except (OSError, EnbManagerError) as error:
            conflicts.append(f"{relative}: {error}")
    for relative in old:
        if relative.casefold() not in {path.casefold() for path in package["files"]}:
            targets.append({"path": relative, "size": old[relative]["size"], "action": "remove previous Wyrd-managed file"})
    return {
        "ok": not conflicts, "kind": kind, "package_id": package_id,
        "package_name": package.get("name", "ENB package"),
        "active_package_id": active.get("package_id") if active else None,
        "targets": targets,
        "adoption_candidates": [item["path"] for item in targets if item.get("adopt_original")],
        "conflicts": conflicts,
        "message": (
            f"{len(targets)} target operation(s) are ready."
            if not conflicts else
            "Apply is blocked by existing or unsafe target paths. No files were changed."
        ),
    }

