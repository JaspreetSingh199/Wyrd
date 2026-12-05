"""Wyrd-owned DepotDownloader job lifecycle and payload validation.

Steam authentication and depot transfer are delegated to the pinned upstream
DepotDownloader executable. This module owns only Wyrd job metadata and strict
validation of the resulting per-depot trees.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from proton_runtime import managed_paths
from skyrim_depot_catalog import STEAM_APP_ID, STEAM_DEPOT_IDS, get_downgrade_target

PARTIAL_SUFFIXES = (".part", ".partial", ".download", ".tmp")
TOOL_VERSION = "3.4.0"


def _raise_walk_error(error: OSError) -> None:
    raise error


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_json_atomic(path: Path, payload: dict) -> None:
    temporary = path.with_name(path.name + ".tmp")
    fd = os.open(
        temporary,
        os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0),
        0o600,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def write_job_record(job_directory: Path, payload: dict) -> None:
    job = _safe_job_directory(job_directory)
    record = dict(payload)
    record["updated_at"] = _utc_now()
    _write_json_atomic(job / "job.json", record)


def _safe_job_root(create: bool = False) -> Path:
    root = managed_paths()["root"]
    if root.is_symlink():
        raise RuntimeError("Wyrd data root is a symlink; refusing to create a downgrader job.")
    downgrader = root / "downgrader"
    jobs = downgrader / "jobs"
    for path in (downgrader, jobs):
        if path.is_symlink():
            raise RuntimeError(f"Wyrd job path is symlinked: {path}")
        if create:
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.exists() and not path.is_dir():
            raise RuntimeError(f"Wyrd job path is not a directory: {path}")
    if create:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        downgrader.mkdir(mode=0o700, exist_ok=True)
        jobs.mkdir(mode=0o700, exist_ok=True)
    resolved_jobs = jobs.resolve(strict=create)
    resolved_root = root.resolve(strict=create)
    try:
        resolved_jobs.relative_to(resolved_root)
    except ValueError as error:
        raise RuntimeError("Wyrd job storage resolves outside the Wyrd data directory.") from error
    return resolved_jobs


def _safe_job_directory(path: Path) -> Path:
    candidate = Path(path).expanduser()
    if candidate.is_symlink():
        raise RuntimeError("The selected Wyrd job directory is a symlink.")
    root = _safe_job_root(create=False)
    resolved = candidate.resolve(strict=True)
    try:
        resolved.relative_to(root)
    except ValueError as error:
        raise RuntimeError("The selected job is outside Wyrd's managed jobs directory.") from error
    if not resolved.is_dir():
        raise RuntimeError("The selected Wyrd job path is not a directory.")
    return resolved


def create_download_job(target_key: str) -> tuple[Path, dict]:
    target = get_downgrade_target(target_key)
    jobs_root = _safe_job_root(create=True)
    required = int(target.estimated_download_gb * (1024 ** 3) * 1.25)
    available = shutil.disk_usage(jobs_root).free
    if available < required:
        raise RuntimeError(
            f"Not enough free space for the estimated {target.estimated_download_gb} GB depot download "
            f"plus reserve. Available: {available // (1024 ** 3)} GiB; "
            f"required: {required // (1024 ** 3)} GiB."
        )

    job_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:10]
    job_directory = jobs_root / job_id
    job_directory.mkdir(mode=0o700, parents=False, exist_ok=False)
    record = {
        "schema_version": 1,
        "job_id": job_id,
        "status": "preparing",
        "app_id": STEAM_APP_ID,
        "target_key": target.key,
        "target_executable_version": target.executable_version,
        "depots": [
            {"depot_id": depot, "manifest_id": manifest}
            for depot, manifest in target.manifests
        ],
        "depotdownloader_version": TOOL_VERSION,
        "workspace_relative_output_roots": [],
        "remember_session_requested": False,
        "authenticated": False,
        "created_at": _utc_now(),
        "updated_at": _utc_now(),
    }
    write_job_record(job_directory, record)
    return job_directory, record


def read_job_record(job_directory: Path) -> dict:
    job = _safe_job_directory(job_directory)
    path = job / "job.json"
    if path.is_symlink() or not path.is_file():
        raise RuntimeError("The selected job does not contain a regular Wyrd job record.")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise RuntimeError(f"Could not read Wyrd job metadata: {error}") from error
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise RuntimeError("The Wyrd job record has an unsupported format.")
    if payload.get("app_id") != STEAM_APP_ID:
        raise RuntimeError("The selected job does not belong to Skyrim Special Edition.")
    get_downgrade_target(str(payload.get("target_key", "")))
    return payload


def _scan_tree(root: Path, *, payload: bool) -> tuple[int, int]:
    """Reject unsafe entries and count regular payload files/bytes.

    DepotDownloader's .DepotDownloader directory is validated but excluded from
    the game payload. It contains upstream resume/manifest metadata, not Skyrim
    files, and must never be copied into the installed game.
    """
    file_count = 0
    total_bytes = 0
    for current, directory_names, file_names in os.walk(
        root, topdown=True, followlinks=False, onerror=_raise_walk_error
    ):
        current_path = Path(current)
        for name in list(directory_names):
            item = current_path / name
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                raise RuntimeError(f"Unsafe directory entry in DepotDownloader output: {item}")
        for name in file_names:
            item = current_path / name
            relative = item.relative_to(root)
            if relative.is_absolute() or ".." in relative.parts:
                raise RuntimeError(f"Unsafe path in DepotDownloader output: {relative}")
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
                raise RuntimeError(f"Unsupported filesystem entry in DepotDownloader output: {item}")
            if info.st_nlink != 1:
                raise RuntimeError(f"Hard-linked output file is not accepted: {item}")
            under_metadata = bool(relative.parts and relative.parts[0] == ".DepotDownloader")
            if under_metadata:
                continue
            if not payload:
                continue
            if item.name.lower().endswith(PARTIAL_SUFFIXES):
                raise RuntimeError(f"Incomplete download artifact remains: {item}")
            file_count += 1
            total_bytes += info.st_size
    return file_count, total_bytes


def validate_downloaded_depots(job_directory: Path, downloader_output: str) -> dict:
    """Validate the three complete, separate DepotDownloader output roots."""
    job = _safe_job_directory(job_directory)
    depots_root = job / "depots"
    if depots_root.is_symlink() or not depots_root.is_dir():
        raise RuntimeError("DepotDownloader did not create the expected depots directory.")

    expected = set(STEAM_DEPOT_IDS)
    children = {item.name: item for item in depots_root.iterdir()}
    unexpected = set(children) - expected - {".DepotDownloader"}
    missing = expected - set(children)
    if unexpected or missing:
        raise RuntimeError(
            "Depot output layout mismatch. "
            f"Missing depots: {sorted(missing)}; unexpected entries: {sorted(unexpected)}."
        )

    metadata_root = children.get(".DepotDownloader")
    if metadata_root is not None:
        if metadata_root.is_symlink() or not metadata_root.is_dir():
            raise RuntimeError("DepotDownloader metadata root is unsafe.")
        _scan_tree(metadata_root, payload=False)

    output_roots: dict[str, Path] = {}
    total_files = 0
    total_bytes = 0
    for depot_id in STEAM_DEPOT_IDS:
        depot_parent = children[depot_id]
        if depot_parent.is_symlink() or not depot_parent.is_dir():
            raise RuntimeError(f"Depot {depot_id} output directory is unsafe.")
        candidates = list(depot_parent.iterdir())
        depot_metadata = next(
            (item for item in candidates if item.name == ".DepotDownloader"),
            None,
        )
        if depot_metadata is not None:
            if depot_metadata.is_symlink() or not depot_metadata.is_dir():
                raise RuntimeError(f"Depot {depot_id} metadata directory is unsafe.")
            _scan_tree(depot_metadata, payload=False)
        build_roots = [
            item for item in candidates
            if item.name != ".DepotDownloader" and item.is_dir() and not item.is_symlink()
        ]
        unexpected_items = [
            item.name for item in candidates
            if item.name != ".DepotDownloader" and item not in build_roots
        ]
        if len(build_roots) != 1 or unexpected_items:
            raise RuntimeError(
                f"Depot {depot_id} must have exactly one default app-build output root; "
                f"found {len(build_roots)} roots and unexpected entries {unexpected_items}."
            )
        build_root = build_roots[0]
        if build_root.is_symlink() or not build_root.name.isdigit():
            raise RuntimeError(
                f"Depot {depot_id} output root must be a real numeric Steam app-build directory."
            )
        metadata = build_root / ".DepotDownloader"
        if metadata.exists() or metadata.is_symlink():
            if metadata.is_symlink() or not metadata.is_dir():
                raise RuntimeError(f"Depot {depot_id} metadata directory is unsafe.")
            _scan_tree(metadata, payload=False)

        count, size = _scan_tree(build_root, payload=True)
        if count == 0 or size == 0:
            raise RuntimeError(f"Depot {depot_id} contains no downloaded payload files.")
        total_files += count
        total_bytes += size
        output_roots[depot_id] = build_root

    import re
    matches = re.findall(r"Total downloaded:\s*([0-9,]+)\s+bytes", downloader_output, flags=re.IGNORECASE)
    if not matches:
        raise RuntimeError("DepotDownloader did not report a final downloaded-byte total.")
    downloaded_bytes = int(matches[-1].replace(",", ""))
    if downloaded_bytes <= 0:
        raise RuntimeError("DepotDownloader reported zero downloaded bytes; no complete payload was accepted.")

    return {
        "ok": True,
        "output_roots": {key: str(value) for key, value in output_roots.items()},
        "payload_file_count": total_files,
        "payload_size_bytes": total_bytes,
        "downloader_downloaded_bytes": downloaded_bytes,
    }


def update_job_after_download(job_directory: Path, result: dict) -> None:
    record = read_job_record(job_directory)
    record.update({
        "status": "downloaded",
        "workspace_relative_output_roots": {
            key: Path(value).relative_to(_safe_job_directory(job_directory)).as_posix()
            for key, value in result["output_roots"].items()
        },
        "payload_file_count": int(result["payload_file_count"]),
        "payload_size_bytes": int(result["payload_size_bytes"]),
        "downloader_downloaded_bytes": int(result["downloader_downloaded_bytes"]),
        "download_completed_at": _utc_now(),
        "stage_directory": "",
        "backup_directory": "",
    })
    write_job_record(job_directory, record)


def get_output_roots(job_directory: Path) -> dict[str, Path]:
    job = _safe_job_directory(job_directory)
    record = read_job_record(job)
    roots = record.get("workspace_relative_output_roots")
    if not isinstance(roots, dict) or set(roots) != set(STEAM_DEPOT_IDS):
        raise RuntimeError("The job does not contain all three validated depot roots.")
    result = {}
    for depot_id in STEAM_DEPOT_IDS:
        relative = Path(str(roots[depot_id]))
        if relative.is_absolute() or ".." in relative.parts:
            raise RuntimeError("A saved depot output path escapes the Wyrd job workspace.")
        candidate = job / relative
        if candidate.is_symlink() or not candidate.is_dir():
            raise RuntimeError(f"Validated depot {depot_id} output is no longer available.")
        if any(
            parent.is_symlink()
            for parent in (job / "depots", candidate.parent, candidate)
        ):
            raise RuntimeError(f"Depot {depot_id} output path became symlinked.")
        resolved = candidate.resolve(strict=True)
        try:
            resolved.relative_to(job)
        except ValueError as error:
            raise RuntimeError(f"Depot {depot_id} output escaped the Wyrd job.") from error
        result[depot_id] = resolved
    return result


def inspect_saved_download(job_directory: Path) -> dict:
    """Revalidate a completed saved download without starting DepotDownloader."""
    job = _safe_job_directory(job_directory)
    record = read_job_record(job)
    if record.get("status") not in {"downloaded", "staged", "applied"}:
        raise RuntimeError(
            f"Saved job is not marked as a completed download (status: {record.get('status', 'unknown')})."
        )
    roots = get_output_roots(job)
    synthetic_output = f"Total downloaded: {int(record.get('downloader_downloaded_bytes', 0))} bytes"
    validation = validate_downloaded_depots(job, synthetic_output)
    validated_roots = {
        depot_id: Path(path).resolve(strict=True)
        for depot_id, path in validation["output_roots"].items()
    }
    if validated_roots != {
        depot_id: path.resolve(strict=True)
        for depot_id, path in roots.items()
    }:
        raise RuntimeError("The saved depot output paths no longer match the completed-download record.")
    if (
        int(validation["payload_file_count"]) != int(record.get("payload_file_count", -1))
        or int(validation["payload_size_bytes"]) != int(record.get("payload_size_bytes", -1))
    ):
        raise RuntimeError(
            "The saved depot payload no longer matches its completed-download record."
        )
    stage_path = Path(str(record.get("stage_directory", ""))) if record.get("stage_directory") else None
    stage_ready = False
    if record.get("status") == "staged":
        if (
            stage_path is None
            or stage_path.is_symlink()
            or not stage_path.is_dir()
            or not (stage_path / "SkyrimSE.exe").is_file()
        ):
            raise RuntimeError("The job says it is staged, but its verified staging directory is missing.")
        from skyrim_version import read_skyrim_runtime_version
        staged_version = read_skyrim_runtime_version(stage_path)
        if staged_version != str(record.get("target_executable_version", "")):
            raise RuntimeError(
                "The saved install stage no longer matches its recorded target executable version."
            )
        stage_ready = True
    return {
        "ok": True,
        "target_key": str(record["target_key"]),
        "file_count": int(validation["payload_file_count"]),
        "size_bytes": int(validation["payload_size_bytes"]),
        "stage_ready": stage_ready,
        "job_directory": str(job),
        "message": (
            f"Skyrim {record['target_key']} is already downloaded and validated: "
            f"{validation['payload_file_count']:,} files "
            f"({int(validation['payload_size_bytes']) / (1024 ** 3):.2f} GiB). "
            + (
                "Its install stage is also ready."
                if stage_ready
                else (
                    "The previous stage was consumed by Apply; these depots remain reusable. "
                    "Ready to rebuild the install folder."
                    if record.get("status") == "applied"
                    else "Ready to prepare the install folder."
                )
            )
        ),
    }


def discover_reusable_download(target_key: str) -> tuple[Path, dict] | None:
    """Find a fully validated depot cache for this exact pinned target manifest set."""
    target = get_downgrade_target(str(target_key))
    expected_depots = [
        {"depot_id": str(depot), "manifest_id": str(manifest)}
        for depot, manifest in target.manifests
    ]
    jobs_root = _safe_job_root(create=False)
    if not jobs_root.is_dir():
        return None
    candidates = sorted(
        (item for item in jobs_root.iterdir() if item.is_dir() and not item.is_symlink()),
        key=lambda item: item.name,
        reverse=True,
    )
    for candidate in candidates:
        try:
            record = read_job_record(candidate)
            if record.get("status") not in {"downloaded", "staged", "applied"}:
                continue
            if record.get("target_key") != target.key or record.get("depots") != expected_depots:
                continue
            return candidate, inspect_saved_download(candidate)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError):
            continue
    return None


def discover_latest_completed_job() -> Path | None:
    """Find the newest completed, structurally valid Wyrd Skyrim download job."""
    jobs_root = _safe_job_root(create=False)
    if not jobs_root.is_dir():
        return None
    candidates = sorted(
        (item for item in jobs_root.iterdir() if item.is_dir() and not item.is_symlink()),
        key=lambda item: item.name,
        reverse=True,
    )
    for candidate in candidates:
        try:
            record = read_job_record(candidate)
            if record.get("status") in {"downloaded", "staged", "applied"}:
                inspect_saved_download(candidate)
                return candidate
        except (OSError, RuntimeError, ValueError, KeyError, TypeError):
            continue
    return None


def discover_game_backups(game_directory: Path) -> list[dict]:
    game = Path(game_directory).expanduser()
    if game.is_symlink() or not game.is_dir():
        return []
    from skyrim_version import read_skyrim_runtime_version

    results = []
    candidates = {
        item
        for pattern in (
            f"{game.name} (Wyrd backup *",
            f"{game.name} (Wyrd pre-Apply backup *",
            f"{game.name} (Wyrd before-restore-*",
        )
        for item in game.parent.glob(pattern)
    }
    for candidate in candidates:
        if candidate.is_symlink() or not candidate.is_dir():
            continue
        try:
            version = read_skyrim_runtime_version(candidate)
        except (OSError, RuntimeError):
            continue
        if version:
            kind = (
                "Pre-Apply snapshot"
                if candidate.name.startswith(f"{game.name} (Wyrd pre-Apply backup ")
                else "Pre-restore retained installation"
                if candidate.name.startswith(f"{game.name} (Wyrd before-restore-")
                else "Apply rollback backup"
            )
            results.append({
                "path": str(candidate),
                "version": version,
                "kind": kind,
            })
    return sorted(
        results,
        key=lambda item: (Path(item["path"]).stat().st_mtime_ns, item["path"]),
        reverse=True,
    )


def _tree_size_bytes(root: Path) -> int:
    """Return regular-file bytes without following links."""
    total = 0
    for current, directory_names, file_names in os.walk(
        root, topdown=True, followlinks=False, onerror=_raise_walk_error
    ):
        current_path = Path(current)
        for name in list(directory_names):
            item = current_path / name
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                raise RuntimeError(f"Unsafe entry in Wyrd-managed job data: {item}")
        for name in file_names:
            item = current_path / name
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise RuntimeError(f"Unsafe file in Wyrd-managed job data: {item}")
            total += info.st_size
    return total


def list_managed_jobs() -> list[dict]:
    """List job history and separately account for depot and staging storage."""
    root = _safe_job_root(create=False)
    if not root.is_dir():
        return []
    results = []
    for directory in sorted(root.iterdir(), key=lambda item: item.name, reverse=True):
        if directory.is_symlink() or not directory.is_dir():
            continue
        try:
            record = read_job_record(directory)
            depots = directory / "depots"
            if depots.exists() or depots.is_symlink():
                if depots.is_symlink() or not depots.is_dir():
                    raise RuntimeError("Depot folder is not a safe directory.")
                depot_bytes = _tree_size_bytes(depots)
            else:
                depot_bytes = 0
            stage_value = str(record.get("stage_directory", "")).strip()
            stage = Path(stage_value).expanduser() if stage_value else None
            stage_bytes = 0
            if stage is not None and (stage.exists() or stage.is_symlink()):
                if stage.is_symlink() or not stage.is_dir():
                    raise RuntimeError("Staging folder is not a safe directory.")
                if not stage.name.startswith(".Skyrim Special Edition.wyrd-stage-"):
                    raise RuntimeError("Staging path does not match Wyrd's owned stage naming.")
                if not (stage / "SkyrimSE.exe").is_file():
                    raise RuntimeError("Staging folder is missing SkyrimSE.exe.")
                stage_bytes = _tree_size_bytes(stage)
            results.append({
                "job_directory": str(directory.resolve(strict=True)),
                "job_id": str(record.get("job_id", directory.name)),
                "target_key": str(record.get("target_key", "unknown")),
                "status": str(record.get("status", "unknown")),
                "depot_bytes": depot_bytes,
                "stage_bytes": stage_bytes,
                "has_depots": depot_bytes > 0,
                "has_stage": stage_bytes > 0,
                "record": record,
            })
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
            results.append({
                "job_directory": str(directory.resolve(strict=True)),
                "job_id": directory.name,
                "target_key": "unknown",
                "status": "needs attention",
                "depot_bytes": 0,
                "stage_bytes": 0,
                "has_depots": False,
                "has_stage": False,
                "error": str(error),
            })
    return results


def cleanup_managed_job(job_directory: Path, *, delete_depots: bool, delete_stage: bool) -> dict:
    """Delete only selected job-owned payload folders; retain job history and backups."""
    if not delete_depots and not delete_stage:
        raise ValueError("Select depot files, staging files, or both.")
    job = _safe_job_directory(job_directory)
    record = read_job_record(job)
    if record.get("status") in {
        "preparing", "authenticating", "downloading", "staging",
        "backing_up", "applying", "restoring",
    }:
        raise RuntimeError("This job is active. Wait for its operation to finish before cleanup.")

    removed: list[str] = []
    reclaimed = 0
    if delete_depots:
        depot_root = job / "depots"
        if depot_root.exists() or depot_root.is_symlink():
            if depot_root.is_symlink() or not depot_root.is_dir():
                raise RuntimeError("Depot folder is unsafe; nothing was deleted.")
            size = _tree_size_bytes(depot_root)
            shutil.rmtree(depot_root)
            reclaimed += size
            removed.append("depot files")
        record["workspace_relative_output_roots"] = {}
        record["payload_file_count"] = 0
        record["payload_size_bytes"] = 0
        record["downloader_downloaded_bytes"] = 0

    if delete_stage:
        stage_value = str(record.get("stage_directory", "")).strip()
        if stage_value:
            stage = Path(stage_value).expanduser()
            if stage.is_symlink() or not stage.is_dir():
                if stage.exists() or stage.is_symlink():
                    raise RuntimeError("Staging folder is unsafe; refusing to delete it.")
            else:
                if not stage.name.startswith(".Skyrim Special Edition.wyrd-stage-"):
                    raise RuntimeError("Staging path is not a recognized Wyrd-owned stage.")
                if not (stage / "SkyrimSE.exe").is_file():
                    raise RuntimeError("Staging folder is missing SkyrimSE.exe; refusing cleanup.")
                size = _tree_size_bytes(stage)
                shutil.rmtree(stage)
                reclaimed += size
                removed.append("staging folder")
        record["stage_directory"] = ""
        for key in (
            "staged_file_count", "staged_size_bytes", "stage_source_game_version",
            "stage_source_game_sha256", "stage_creation_club_manifest_sha256",
            "staged_creation_club_file_count", "staged_creation_club_plugin_count",
            "staged_creation_club_size_bytes", "staged_creation_club_conflict_count",
            "staged_creation_club_conflicts",
        ):
            record.pop(key, None)

    depot_exists = (job / "depots").is_dir() and not (job / "depots").is_symlink()
    stage_value = str(record.get("stage_directory", "")).strip()
    stage_exists = bool(stage_value and Path(stage_value).is_dir() and not Path(stage_value).is_symlink())
    if depot_exists and stage_exists:
        record["status"] = "staged"
    elif depot_exists:
        record["status"] = "downloaded"
    elif stage_exists:
        record["status"] = "staged"
    else:
        record["status"] = "cleaned"
    record["cleanup_history"] = list(record.get("cleanup_history", [])) + [{
        "at": _utc_now(),
        "deleted": removed,
        "reclaimed_bytes": reclaimed,
    }]
    write_job_record(job, record)
    return {
        "message": (
            "Removed " + (", ".join(removed) if removed else "no payload folders") +
            f". Reclaimed approximately {reclaimed / (1024 ** 3):.2f} GiB. Job history and recovery backups were retained."
        ),
        "reclaimed_bytes": reclaimed,
        "status": record["status"],
    }
