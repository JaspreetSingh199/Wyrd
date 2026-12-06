"""Download and own a verified SKSE payload outside the physical Skyrim directory.

The payload is mounted over Skyrim only inside Wyrd's private launch namespace.
No SKSE loader, DLL or script is installed into the user's game directory.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from downgrade_preflight import inspect_downgrade_quiescence
from proton_runtime import managed_paths
from skse_catalog import SKSE_BUILDS
from skse_archive import (
    _copy_skse_file_verified,
    _download_archive,
    _ensure_virtual_storage_directory,
    _extract_payload,
    _game_root,
    _notify_progress,
    _sha256,
    _verify_staged_skse_layer,
    _write_json_atomic,
    detect_skyrim_distribution,
)
from skyrim_version import read_skyrim_runtime_version
from virtual_deployment import _load_verified_skse_virtual_layer, _safe_directory
from virtual_deployment_session import _acquire_session_lock


def _storage_paths(game: Path, *, create: bool) -> tuple[Path, Path]:
    data_root = Path(managed_paths()["root"]).expanduser()
    candidate = data_root.resolve(strict=False)
    if candidate == game or candidate in game.parents or game in candidate.parents:
        raise OSError("Wyrd SKSE storage overlaps the physical Skyrim game directory.")
    if create:
        root = _ensure_virtual_storage_directory(data_root)
    else:
        try:
            root = _safe_directory(data_root, "Wyrd storage root")
        except Exception as error:
            raise OSError(f"Wyrd SKSE storage is missing or unsafe: {error}") from error
    virtual_root = root / "virtual-deployment"
    games_root = virtual_root / "games"
    game_key = hashlib.sha256(str(game).encode("utf-8")).hexdigest()[:24]
    game_store = games_root / game_key
    layers_root = game_store / "layers"
    if create:
        for directory in (virtual_root, games_root, game_store, layers_root):
            _ensure_virtual_storage_directory(directory)
    else:
        try:
            for label, directory in (
                ("virtual-deployment root", virtual_root),
                ("virtual-deployment games directory", games_root),
                ("per-game SKSE storage", game_store),
                ("SKSE layers directory", layers_root),
            ):
                _safe_directory(directory, label)
        except Exception as error:
            raise OSError(f"Wyrd SKSE layer storage is missing or unsafe: {error}") from error
    return game_store, layers_root


def _result_from_layer(layer_dir: Path, game: Path, runtime: str, distribution: str, build: dict) -> dict:
    verified = _load_verified_skse_virtual_layer(layer_dir / "payload")
    manifest = json.loads((layer_dir / "layer.json").read_text(encoding="utf-8"))
    return {
        "ok": True,
        "state": "prepared",
        "layer_path": str((layer_dir / "payload").resolve(strict=True)),
        "layer_id": verified["layer_id"],
        "file_count": verified["file_count"],
        "runtime": runtime,
        "distribution": distribution,
        "skse_version": build["skse_version"],
        "archive_name": manifest.get("archive_name"),
        "archive_sha256": manifest.get("archive_sha256"),
        "already_prepared": True,
        "game_files_changed": False,
        "message": (
            f"Verified SKSE {build['skse_version']} is ready for Skyrim {runtime} "
            f"({verified['file_count']} files). It will be exposed only inside the launch overlay."
        ),
    }


def _removal_marker_path(game_store: Path) -> Path:
    return game_store / "skse-disabled.json"


def _read_removal_marker(game: Path, game_store: Path) -> dict | None:
    marker_path = _removal_marker_path(game_store)
    if marker_path.is_symlink():
        raise OSError("The SKSE removal marker is a symlink; refusing to trust it.")
    if not marker_path.exists():
        return None
    if not marker_path.is_file():
        raise OSError("The SKSE removal marker is not a regular file.")
    marker = json.loads(marker_path.read_text(encoding="utf-8"))
    if (
        not isinstance(marker, dict)
        or marker.get("schema") != 1
        or marker.get("managed_by") != "Wyrd-SKSE-VirtualLayer"
        or marker.get("state") != "removed"
        or marker.get("source_game_path") != str(game)
    ):
        raise OSError("The SKSE removal marker is invalid or belongs to a different game directory.")
    return marker


def _verified_layers_for_removal(game: Path, layers_root: Path) -> list[dict]:
    """Find every fully verified Wyrd SKSE layer belonging to this exact game."""
    layers = []
    for layer_dir in sorted(layers_root.iterdir(), key=lambda item: item.name):
        if not layer_dir.name.startswith("skse-"):
            continue
        if layer_dir.is_symlink() or not layer_dir.is_dir():
            raise OSError(f"An SKSE layer entry is unsafe: {layer_dir.name}.")
        manifest_path = layer_dir / "layer.json"
        if manifest_path.is_symlink() or not manifest_path.is_file():
            raise OSError(
                f"An SKSE layer entry cannot be verified because its manifest is missing: {layer_dir.name}."
            )
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise OSError(f"An SKSE layer manifest cannot be read: {layer_dir.name}: {error}") from error
        if not isinstance(manifest, dict):
            raise OSError(f"An SKSE layer manifest is invalid: {layer_dir.name}.")
        if manifest.get("source_game_path") != str(game):
            continue
        if manifest.get("managed_by") != "Wyrd-SKSE-VirtualLayer":
            raise OSError(f"An SKSE layer for this game is not owned by Wyrd: {layer_dir.name}.")
        payload = layer_dir / "payload"
        verified = _load_verified_skse_virtual_layer(payload)
        expected_name = f"skse-{verified['layer_id'][:24]}"
        if layer_dir.name != expected_name or manifest.get("layer_id") != verified["layer_id"]:
            raise OSError(f"The SKSE layer identity does not match its storage path: {layer_dir.name}.")
        layers.append({
            "directory": layer_dir,
            "layer_id": verified["layer_id"],
            "skse_version": verified["skse_version"],
            "files": verified["files"],
        })
    return layers


def _upper_cleanup_candidates(upper: Path, relative_files: set[str]) -> list[Path]:
    """Identify only SKSE-owned paths copied into Wyrd's persistent overlay upper."""
    if upper.is_symlink():
        raise OSError("Wyrd's virtual-deployment upper directory is a symlink.")
    if not upper.exists():
        return []
    safe_upper = _safe_directory(upper, "Wyrd virtual-deployment upper directory")
    candidates: set[Path] = set()
    for relative in sorted(relative_files):
        relative_path = PurePosixPath(relative)
        if (
            not relative
            or relative_path.is_absolute()
            or relative_path.as_posix() != relative
            or "\\" in relative
            or ":" in relative
            or any(part in {"", ".", ".."} for part in relative_path.parts)
        ):
            raise OSError(f"The SKSE layer contains an unsafe upper-layer cleanup path: {relative!r}.")
        parent = safe_upper
        for part in relative_path.parts[:-1]:
            parent = parent / part
            if parent.is_symlink():
                raise OSError(f"The virtual upper contains a symlink on an SKSE path: {relative}.")
            if parent.exists() and not parent.is_dir():
                raise OSError(f"The virtual upper contains a non-directory on an SKSE path: {relative}.")
        target = safe_upper.joinpath(*relative_path.parts)
        if target.is_symlink():
            raise OSError(f"The virtual upper contains a symlink for an SKSE file: {relative}.")
        if target.exists():
            if not target.is_file():
                raise OSError(f"The virtual upper contains a non-file for an SKSE path: {relative}.")
            target.resolve(strict=True).relative_to(safe_upper)
            candidates.add(target)

        # fuse-overlayfs may encode a whiteout as .wh.<name>. Remove only
        # the whiteout for a path owned by the verified SKSE payload.
        whiteout = target.with_name(f".wh.{target.name}")
        if whiteout.is_symlink():
            raise OSError(f"The virtual upper contains a symlinked SKSE whiteout: {whiteout.name}.")
        if whiteout.exists():
            info = whiteout.lstat()
            regular = stat.S_ISREG(info.st_mode)
            fuse_whiteout = stat.S_ISCHR(info.st_mode) and info.st_rdev == os.makedev(0, 0)
            if not (regular or fuse_whiteout):
                raise OSError(f"The virtual upper contains an unsafe SKSE whiteout: {whiteout.name}.")
            candidates.add(whiteout)
    return sorted(candidates, key=lambda item: (len(item.parts), str(item)), reverse=True)


def _clear_empty_upper_directories(upper: Path, removed_paths: list[Path]) -> None:
    """Remove only empty directories left behind by SKSE-owned upper files."""
    safe_upper = upper.resolve(strict=True)
    for item in removed_paths:
        parent = item.parent
        while parent != safe_upper and parent.is_relative_to(safe_upper):
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent


def inspect_skse_virtual_layer(game_path: Path) -> dict:
    """Read-only status for the Wyrd-owned, launch-only SKSE payload."""
    try:
        game = _game_root(game_path)
        runtime = read_skyrim_runtime_version(game)
        distribution = detect_skyrim_distribution(game)
        build = SKSE_BUILDS.get((distribution, runtime or ""))
        base = {
            "ok": False,
            "state": "not_prepared",
            "runtime": runtime,
            "distribution": distribution,
            "skse_version": build.get("skse_version") if build else None,
            "available_skse_version": build.get("skse_version") if build else None,
            "download_url": (build.get("download_url") or build.get("archive_url")) if build else None,
            "file_count": 0,
            "requires_archive": bool(build and not build.get("archive_url")),
            "rollback_available": False,
            "game_files_changed": False,
        }
        if not distribution:
            return {**base, "state": "unsupported_distribution",
                    "message": "Wyrd could not identify this as a supported Steam or GOG installation."}
        if not runtime:
            return {**base, "state": "runtime_unknown",
                    "message": "Wyrd could not read SkyrimSE.exe's runtime version."}
        if not build:
            return {**base, "state": "unsupported_runtime",
                    "message": f"No SKSE build is catalogued for {distribution.upper()} Skyrim {runtime}."}

        try:
            game_store, layers_root = _storage_paths(game, create=False)
        except OSError:
            return {**base, "message": f"Skyrim {runtime} is detected. SKSE {build['skse_version']} has not been prepared yet."}

        try:
            removed_marker = _read_removal_marker(game, game_store)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            return {**base, "state": "modified",
                    "message": f"The SKSE removal state could not be verified: {error}"}
        if removed_marker is not None:
            return {
                **base,
                "state": "disabled",
                "disabled_by_user": True,
                "removed_layer_ids": removed_marker.get("removed_layer_ids", []),
                "message": (
                    "SKSE was explicitly removed from Wyrd's virtual deployment. "
                    "It will stay disabled for future Wyrd launches until you prepare it again."
                ),
            }

        for layer_dir in sorted(layers_root.iterdir()):
            if not layer_dir.name.startswith("skse-"):
                continue
            if layer_dir.is_symlink() or not layer_dir.is_dir():
                return {**base, "state": "modified",
                        "message": f"An SKSE layer entry is unsafe: {layer_dir.name}. Wyrd will not use it."}
            manifest_path = layer_dir / "layer.json"
            if manifest_path.is_symlink() or not manifest_path.is_file():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if (
                manifest.get("source_game_path") != str(game)
                or manifest.get("game_runtime") != runtime
                or manifest.get("distribution") != distribution
                or manifest.get("skse_version") != build["skse_version"]
                # Older layers were copied from a physical Wyrd-managed
                # installation. The archive-first workflow must prove that
                # its own official archive was downloaded/selected and hashed.
                or not isinstance(manifest.get("archive_name"), str)
                or not manifest.get("archive_name")
                or not isinstance(manifest.get("archive_sha256"), str)
                or len(manifest.get("archive_sha256", "")) != 64
                or manifest.get("archive_sha256") != manifest.get("source_manifest_sha256")
                or any(
                    character not in "0123456789abcdef"
                    for character in manifest.get("archive_sha256", "")
                )
            ):
                continue
            try:
                return _result_from_layer(layer_dir, game, runtime, distribution, build)
            except Exception as error:
                return {**base, "state": "modified",
                        "message": f"The prepared SKSE layer failed integrity verification: {error}"}

        return {**base, "message": (
            f"Skyrim {runtime} is detected. Download and extract official SKSE "
            f"{build['skse_version']} to Wyrd storage before launching."
        )}
    except Exception as error:
        return {
            "ok": False, "state": "error", "runtime": None,
            "rollback_available": False, "game_files_changed": False,
            "message": f"Could not inspect the SKSE virtual layer safely: {error}",
        }




_SINGLE_ARCHIVE_NAME = "skse-current.7z"
_SINGLE_ARCHIVE_METADATA = "skse-current.json"


def _copy_archive_to_staging(source: Path, destination: Path, maximum: int) -> str:
    """Copy a user-selected archive into Wyrd staging without following links."""
    source = Path(source).expanduser()
    if source.is_symlink() or not source.is_file():
        raise ValueError("Selected SKSE archive is missing, unsafe, or not a regular file.")
    source_fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    destination_fd = None
    digest = hashlib.sha256()
    total = 0
    try:
        metadata = os.fstat(source_fd)
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError("Selected SKSE archive is not a regular file.")
        if metadata.st_size > maximum:
            raise ValueError("Selected SKSE archive exceeds the 200 MiB safety limit.")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        destination_fd = os.open(destination, flags, 0o600)
        with os.fdopen(source_fd, "rb") as input_stream:
            source_fd = -1
            with os.fdopen(destination_fd, "wb") as output_stream:
                destination_fd = None
                for chunk in iter(lambda: input_stream.read(1024 * 1024), b""):
                    total += len(chunk)
                    if total > maximum:
                        raise ValueError("Selected SKSE archive exceeds the 200 MiB safety limit.")
                    output_stream.write(chunk)
                    digest.update(chunk)
                output_stream.flush()
                os.fsync(output_stream.fileno())
        return digest.hexdigest()
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    finally:
        if source_fd >= 0:
            os.close(source_fd)
        if destination_fd is not None:
            os.close(destination_fd)


def _read_single_archive_cache(
    downloads: Path, build: dict, runtime: str, distribution: str
) -> dict | None:
    """Return the one cached archive only when its build identity and hash match."""
    archive = downloads / _SINGLE_ARCHIVE_NAME
    metadata_path = downloads / _SINGLE_ARCHIVE_METADATA
    if archive.is_symlink() or metadata_path.is_symlink():
        raise OSError("The SKSE single-archive cache contains a symlink; refusing to use it.")
    if not archive.exists() or not metadata_path.exists():
        return None
    if not archive.is_file() or not metadata_path.is_file():
        raise OSError("The SKSE single-archive cache contains an unexpected file type.")
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(metadata, dict) or metadata.get("schema") != 1:
        return None
    if (
        metadata.get("managed_by") != "Wyrd-SKSE-ArchiveCache"
        or metadata.get("distribution") != distribution
        or metadata.get("runtime") != runtime
        or metadata.get("skse_version") != str(build.get("skse_version"))
        or (
            build.get("archive_name") is not None
            and metadata.get("archive_name") != build.get("archive_name")
        )
        or (
            build.get("archive_name") is None
            and (
                not isinstance(metadata.get("archive_name"), str)
                or not metadata.get("archive_name")
                or Path(metadata["archive_name"]).name != metadata["archive_name"]
            )
        )
    ):
        return None
    expected_hash = metadata.get("archive_sha256")
    if (
        not isinstance(expected_hash, str)
        or len(expected_hash) != 64
        or any(character not in "0123456789abcdef" for character in expected_hash)
    ):
        return None
    actual_hash = _sha256(archive)
    if actual_hash != expected_hash:
        return None
    return {
        "path": archive,
        "archive_name": metadata["archive_name"],
        "archive_sha256": actual_hash,
    }


def _legacy_single_archive_candidate(downloads: Path, archive_name: str) -> Path | None:
    """Find a safe legacy filename from pre-single-slot Wyrd SKSE caches."""
    if not archive_name or Path(archive_name).name != archive_name:
        return None
    candidate = downloads / archive_name
    if candidate.is_symlink():
        raise OSError(f"Legacy SKSE archive cache is a symlink: {candidate.name}.")
    if not candidate.exists():
        return None
    if not candidate.is_file():
        raise OSError(f"Legacy SKSE archive cache is not a regular file: {candidate.name}.")
    return candidate


def _commit_single_archive_cache(
    downloads: Path,
    archive: Path,
    *,
    archive_is_current: bool,
    archive_name: str,
    archive_hash: str,
    build: dict,
    runtime: str,
    distribution: str,
) -> Path:
    """Atomically retain exactly one Wyrd-owned SKSE archive for this game."""
    cache_path = downloads / _SINGLE_ARCHIVE_NAME
    metadata_path = downloads / _SINGLE_ARCHIVE_METADATA
    if cache_path.is_symlink() or metadata_path.is_symlink():
        raise OSError("The SKSE single-archive cache path is a symlink; refusing to replace it.")
    if cache_path.exists() and not cache_path.is_file():
        raise OSError("The SKSE single-archive cache path is not a regular file.")
    if metadata_path.exists() and not metadata_path.is_file():
        raise OSError("The SKSE archive metadata path is not a regular file.")

    source = Path(archive)
    if not archive_is_current:
        if source.is_symlink() or not source.is_file():
            raise OSError("The verified SKSE archive staging file is missing or unsafe.")
        try:
            source.resolve(strict=True).relative_to(downloads.resolve(strict=True))
        except (OSError, ValueError, RuntimeError) as error:
            raise OSError("The SKSE archive staging file is outside Wyrd's game-specific cache.") from error
        if source == cache_path:
            raise OSError("The new SKSE archive staging path unexpectedly matches the active cache path.")

    archive_backup = None
    metadata_backup = None
    if not archive_is_current and cache_path.exists():
        archive_backup = downloads / f".skse-current.{uuid.uuid4().hex}.previous"
    if metadata_path.exists():
        metadata_backup = downloads / f".skse-current-metadata.{uuid.uuid4().hex}.previous"

    # Move old cache state aside so a failed archive/metadata replacement can
    # restore the exact previous files. The backups are removed only after the
    # new archive and metadata are both committed and legacy cleanup succeeds.
    try:
        if archive_backup is not None:
            os.replace(cache_path, archive_backup)
        if metadata_backup is not None:
            os.replace(metadata_path, metadata_backup)
    except Exception:
        if archive_backup is not None and archive_backup.exists() and not cache_path.exists():
            os.replace(archive_backup, cache_path)
        raise

    metadata = {
        "schema": 1,
        "managed_by": "Wyrd-SKSE-ArchiveCache",
        "distribution": distribution,
        "runtime": runtime,
        "skse_version": str(build["skse_version"]),
        "archive_name": archive_name,
        "archive_sha256": archive_hash,
    }
    try:
        if not archive_is_current:
            os.replace(source, cache_path)
        _write_json_atomic(metadata_path, metadata)

        # Remove only legacy archive names that this branch previously created.
        # Unknown files and symlinks are deliberately left untouched.
        legacy_names = {
            item.get("archive_name")
            for item in SKSE_BUILDS.values()
            if isinstance(item.get("archive_name"), str) and item.get("archive_name")
        }
        for legacy_name in legacy_names:
            legacy = downloads / legacy_name
            if legacy == cache_path or legacy.is_symlink() or not legacy.exists():
                continue
            if legacy.is_file():
                legacy.unlink()
    except Exception:
        rollback_errors = []
        if not archive_is_current and cache_path.exists():
            try:
                if not source.exists():
                    os.replace(cache_path, source)
                else:
                    cache_path.unlink()
            except OSError as error:
                rollback_errors.append(f"Could not return the new archive to staging: {error}")
        if archive_backup is not None and archive_backup.exists():
            try:
                if cache_path.exists():
                    cache_path.unlink()
                os.replace(archive_backup, cache_path)
            except OSError as error:
                rollback_errors.append(f"Could not restore the previous archive cache: {error}")
        if metadata_path.exists():
            try:
                metadata_path.unlink()
            except OSError as error:
                rollback_errors.append(f"Could not remove the incomplete archive metadata: {error}")
        if metadata_backup is not None and metadata_backup.exists():
            try:
                os.replace(metadata_backup, metadata_path)
            except OSError as error:
                rollback_errors.append(f"Could not restore the previous archive metadata: {error}")
        if rollback_errors:
            raise OSError(
                "SKSE archive cache update failed and rollback needs attention: "
                + "; ".join(rollback_errors)
            )
        raise

    if archive_backup is not None:
        archive_backup.unlink(missing_ok=True)
    if metadata_backup is not None:
        metadata_backup.unlink(missing_ok=True)
    return cache_path


def _consolidate_existing_layer_archive_cache(
    downloads: Path,
    existing: dict,
    build: dict,
    runtime: str,
    distribution: str,
) -> bool:
    """Normalize the one-slot cache around a prepared layer, preferring its exact source archive."""
    archive_name = existing.get("archive_name")
    archive_hash = existing.get("archive_sha256")
    if (
        not isinstance(archive_name, str)
        or not archive_name
        or Path(archive_name).name != archive_name
        or not isinstance(archive_hash, str)
        or len(archive_hash) != 64
        or any(character not in "0123456789abcdef" for character in archive_hash)
    ):
        return False

    cache_path = downloads / _SINGLE_ARCHIVE_NAME
    if cache_path.is_symlink():
        raise OSError("The SKSE single-archive cache is a symlink; refusing to consolidate it.")
    if cache_path.exists() and not cache_path.is_file():
        raise OSError("The SKSE single-archive cache is not a regular file.")

    if cache_path.is_file() and _sha256(cache_path) == archive_hash:
        _commit_single_archive_cache(
            downloads, cache_path, archive_is_current=True,
            archive_name=archive_name, archive_hash=archive_hash,
            build=build, runtime=runtime, distribution=distribution,
        )
        return True

    legacy = _legacy_single_archive_candidate(downloads, archive_name)
    if legacy is not None and _sha256(legacy) == archive_hash:
        _commit_single_archive_cache(
            downloads, legacy, archive_is_current=False,
            archive_name=archive_name, archive_hash=archive_hash,
            build=build, runtime=runtime, distribution=distribution,
        )
        return True

    # The older implementation did not copy manually selected archives into
    # Wyrd storage. If the active layer's exact archive is therefore absent,
    # keep at most one of the known old official downloads. Prefer an existing
    # single-slot file; otherwise retain the most recently modified known
    # official archive with its own catalog identity for a future version match.
    legacy_candidates = []
    for (candidate_distribution, candidate_runtime), candidate_build in SKSE_BUILDS.items():
        candidate_name = candidate_build.get("archive_name")
        if not isinstance(candidate_name, str) or not candidate_name:
            continue
        candidate_path = downloads / candidate_name
        if candidate_path.is_symlink():
            raise OSError(f"Legacy SKSE archive cache is a symlink: {candidate_path.name}.")
        if candidate_path.exists():
            if not candidate_path.is_file():
                raise OSError(f"Legacy SKSE archive cache is not a regular file: {candidate_path.name}.")
            legacy_candidates.append((
                candidate_path.stat().st_mtime_ns,
                candidate_path,
                candidate_build,
                candidate_runtime,
                candidate_distribution,
            ))

    if cache_path.is_file():
        for _mtime, candidate_path, _build, _runtime, _distribution in legacy_candidates:
            candidate_path.unlink()
        return False

    work_root = _ensure_virtual_storage_directory(downloads.parent / "work")
    for _mtime, candidate_path, candidate_build, candidate_runtime, candidate_distribution in sorted(
        legacy_candidates, key=lambda item: item[0], reverse=True
    ):
        candidate_hash = _sha256(candidate_path)
        candidate_extract_root = None
        try:
            _extracted, candidate_extract_root = _extract_payload(
                candidate_path, candidate_build, work_root,
            )
            if _sha256(candidate_path) != candidate_hash:
                continue
        except Exception:
            continue
        finally:
            if (
                candidate_extract_root is not None
                and candidate_extract_root.exists()
                and not candidate_extract_root.is_symlink()
            ):
                shutil.rmtree(candidate_extract_root, ignore_errors=True)
        _commit_single_archive_cache(
            downloads, candidate_path, archive_is_current=False,
            archive_name=candidate_path.name, archive_hash=candidate_hash,
            build=candidate_build, runtime=candidate_runtime,
            distribution=candidate_distribution,
        )
        return True
    return False


def prepare_skse_virtual_layer(
    game_path: Path,
    archive_path: Path | None = None,
    progress_callback=None,
    *,
    explicit: bool = False,
) -> dict:
    """Prepare verified SKSE using one reusable archive cache per Skyrim install."""
    extract_root: Path | None = None
    temporary_layer: Path | None = None
    temporary_archive: Path | None = None
    try:
        _notify_progress(progress_callback, "Checking Skyrim runtime and store…")
        game = _game_root(game_path)
        runtime = read_skyrim_runtime_version(game)
        distribution = detect_skyrim_distribution(game)
        build = SKSE_BUILDS.get((distribution, runtime or ""))
        if not distribution:
            raise ValueError("Could not identify Steam or GOG metadata. No store-specific SKSE package was selected.")
        if not runtime:
            raise ValueError("Could not read SkyrimSE.exe's runtime version.")
        if not build:
            raise ValueError(f"No catalogued SKSE build supports {distribution.upper()} Skyrim {runtime}.")
        existing = inspect_skse_virtual_layer(game)
        if existing.get("state") == "disabled" and not explicit:
            return {
                **existing,
                "ok": False,
                "game_files_changed": False,
                "message": (
                    "SKSE was explicitly removed and will not be recreated automatically. "
                    "Use Download && Extract SKSE to prepare it again."
                ),
            }
        if existing.get("ok") and archive_path is None:
            # A previously prepared layer remains usable even if its archive
            # was not retained. When its exact source archive is still present
            # under an old versioned filename, migrate it and prune other
            # known legacy SKSE archive copies without re-extracting the layer.
            try:
                game_store, _layers_root = _storage_paths(game, create=False)
                downloads = _ensure_virtual_storage_directory(game_store / "downloads")
                _consolidate_existing_layer_archive_cache(
                    downloads, existing, build, runtime, distribution,
                )
            except Exception as cache_error:
                existing = {
                    **existing,
                    "archive_cache_message": (
                        "The prepared SKSE layer is valid, but its single-archive cache "
                        f"could not be normalized: {cache_error}"
                    ),
                }
            return {**existing, "already_prepared": True}
        if existing.get("state") == "modified":
            return {**existing, "ok": False, "game_files_changed": False}

        quiescence = inspect_downgrade_quiescence(allow_steam=True)
        if not quiescence.get("ok"):
            return {
                "ok": False, "game_files_changed": False,
                "message": quiescence.get("message", "Close MO2 and Skyrim before preparing SKSE."),
            }

        game_store, layers_root = _storage_paths(game, create=True)
        downloads = game_store / "downloads"
        work_root = game_store / "work"
        for directory in (downloads, work_root):
            _ensure_virtual_storage_directory(directory)

        supplied_archive = Path(archive_path).expanduser() if archive_path is not None else None
        archive_is_current = False
        archive_was_reused = False

        if supplied_archive is not None:
            if supplied_archive.is_symlink() or not supplied_archive.is_file():
                raise ValueError("Selected SKSE archive is missing, unsafe, or not a regular file.")
            archive_name = supplied_archive.name
            temporary_archive = downloads / f".skse-import-{uuid.uuid4().hex}.part"
            _notify_progress(progress_callback, "Copying the selected archive into Wyrd's single-slot cache staging…")
            archive_hash = _copy_archive_to_staging(
                supplied_archive, temporary_archive, 200 * 1024 * 1024,
            )
            archive = temporary_archive
        else:
            archive_name = build.get("archive_name")
            archive_url = build.get("archive_url")
            cached = _read_single_archive_cache(downloads, build, runtime, distribution)
            if cached is not None:
                archive = cached["path"]
                archive_name = cached["archive_name"]
                archive_hash = cached["archive_sha256"]
                archive_is_current = True
                archive_was_reused = True
                _notify_progress(progress_callback, "Reusing the verified cached SKSE archive…")
            else:
                if archive_name:
                    legacy = _legacy_single_archive_candidate(downloads, archive_name)
                else:
                    legacy = None
                if legacy is not None:
                    archive = legacy
                    archive_hash = _sha256(archive)
                    archive_was_reused = True
                    _notify_progress(progress_callback, "Migrating the existing SKSE archive into the single-slot cache…")
                elif archive_url:
                    temporary_archive = downloads / f".skse-download-{uuid.uuid4().hex}.part"
                    archive = temporary_archive
                    archive_hash = _download_archive(
                        archive_url, archive, int(build.get("archive_max_bytes", 5 * 1024 * 1024)),
                        progress_callback=progress_callback,
                    )
                else:
                    return {
                        "ok": False, "state": "archive_required",
                        "runtime": runtime, "distribution": distribution,
                        "skse_version": build["skse_version"],
                        "download_url": build.get("download_url"),
                        "requires_archive": True, "game_files_changed": False,
                        "message": (
                            f"SKSE {build['skse_version']} matches Skyrim {runtime}, but no matching archive "
                            "is cached. Download the matching archive and select it in Wyrd."
                        ),
                    }

        extracted_payload, extract_root = _extract_payload(
            archive, build, work_root, progress_callback=progress_callback,
        )
        if _sha256(archive) != archive_hash:
            raise OSError("The SKSE archive changed between verification and extraction.")
        expected_files = {}
        for relative, source in sorted(extracted_payload.items()):
            if source.is_symlink() or not source.is_file():
                raise OSError(f"Extracted SKSE file is missing or unsafe: {relative}")
            expected_files[relative] = {
                "sha256": _sha256(source),
                "size": source.stat().st_size,
            }

        fingerprint = {
            "game_path": str(game),
            "game_runtime": runtime,
            "distribution": distribution,
            "skse_version": str(build["skse_version"]),
            "source_manifest_sha256": archive_hash,
            "files": expected_files,
        }
        layer_id = hashlib.sha256(
            json.dumps(fingerprint, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        layer_dir = layers_root / f"skse-{layer_id[:24]}"
        if layer_dir.exists() or layer_dir.is_symlink():
            if layer_dir.is_symlink() or not layer_dir.is_dir():
                raise OSError("An existing SKSE layer path is unsafe; refusing to overwrite it.")
            existing_manifest_path = layer_dir / "layer.json"
            if existing_manifest_path.is_symlink() or not existing_manifest_path.is_file():
                raise OSError("An existing SKSE layer has no safe archive-provenance manifest.")
            existing_manifest = json.loads(existing_manifest_path.read_text(encoding="utf-8"))
            if (
                existing_manifest.get("archive_name") != archive_name
                or existing_manifest.get("archive_sha256") != archive_hash
                or existing_manifest.get("source_manifest_sha256") != archive_hash
            ):
                raise OSError("An existing SKSE layer does not match the verified source archive; refusing to reuse it.")
            _verify_staged_skse_layer(layer_dir, expected_files, layer_id)
            _commit_single_archive_cache(
                downloads, archive, archive_is_current=archive_is_current,
                archive_name=archive_name, archive_hash=archive_hash,
                build=build, runtime=runtime, distribution=distribution,
            )
            if explicit:
                marker_path = _removal_marker_path(game_store)
                if marker_path.is_symlink():
                    raise OSError("The SKSE removal marker is a symlink; refusing to clear it.")
                marker_path.unlink(missing_ok=True)
            result = _result_from_layer(layer_dir, game, runtime, distribution, build)
            result["archive_cache_reused"] = archive_was_reused
            result["archive_cache_path"] = str(downloads / _SINGLE_ARCHIVE_NAME)
            return result

        temporary_layer = Path(tempfile.mkdtemp(prefix=".skse-layer-", dir=layers_root))
        payload_root = temporary_layer / "payload"
        payload_root.mkdir()
        for relative, source in sorted(extracted_payload.items()):
            record = expected_files[relative]
            destination = payload_root.joinpath(*Path(relative).parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            _copy_skse_file_verified(source, destination, record)

        layer_manifest = {
            "schema": 1,
            "managed_by": "Wyrd-SKSE-VirtualLayer",
            "layer_id": layer_id,
            "source_game_path": str(game),
            "source_manifest_sha256": archive_hash,
            "game_runtime": runtime,
            "distribution": distribution,
            "skse_version": build["skse_version"],
            "archive_name": archive_name,
            "archive_sha256": archive_hash,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "files": expected_files,
        }
        _write_json_atomic(temporary_layer / "layer.json", layer_manifest)
        _verify_staged_skse_layer(temporary_layer, expected_files, layer_id)
        if layer_dir.exists() or layer_dir.is_symlink():
            raise OSError("The SKSE layer appeared during preparation; refusing to overwrite it.")
        os.replace(temporary_layer, layer_dir)
        temporary_layer = None
        verified = _load_verified_skse_virtual_layer(layer_dir / "payload")
        try:
            _commit_single_archive_cache(
                downloads, archive, archive_is_current=archive_is_current,
                archive_name=archive_name, archive_hash=archive_hash,
                build=build, runtime=runtime, distribution=distribution,
            )
        except Exception:
            # Do not leave a newly-created deployable layer when its matching
            # single-slot archive could not be committed. The previous cache
            # copy remains intact and a retry can safely prepare again.
            if not layer_dir.is_symlink() and layer_dir.is_dir():
                shutil.rmtree(layer_dir)
            raise
        if not archive_is_current:
            temporary_archive = None
            archive_is_current = True
        if explicit:
            marker_path = _removal_marker_path(game_store)
            if marker_path.is_symlink():
                raise OSError("The SKSE removal marker is a symlink; refusing to clear it.")
            marker_path.unlink(missing_ok=True)
        source_description = "Reused the cached" if archive_was_reused else "Prepared from the verified"
        return {
            "ok": True, "state": "prepared",
            "layer_path": str((layer_dir / "payload").resolve(strict=True)),
            "layer_id": verified["layer_id"],
            "file_count": verified["file_count"],
            "runtime": runtime, "distribution": distribution,
            "skse_version": build["skse_version"],
            "already_prepared": False, "game_files_changed": False,
            "archive_cache_reused": archive_was_reused,
            "archive_cache_path": str(downloads / _SINGLE_ARCHIVE_NAME),
            "message": (
                f"{source_description} SKSE {build['skse_version']} archive for Skyrim {runtime}; "
                f"verified and staged {verified['file_count']} files. "
                "Wyrd keeps one archive per Skyrim installation and replaces it only after a new archive passes validation. "
                "Nothing was written to the physical Skyrim directory."
            ),
        }
    except Exception as error:
        return {
            "ok": False, "state": "error",
            "message": f"Could not prepare the SKSE virtual layer safely: {error}",
            "game_files_changed": False,
        }
    finally:
        if extract_root is not None and extract_root.exists() and not extract_root.is_symlink():
            shutil.rmtree(extract_root, ignore_errors=True)
        if temporary_layer is not None and temporary_layer.exists() and not temporary_layer.is_symlink():
            shutil.rmtree(temporary_layer, ignore_errors=True)
        if temporary_archive is not None and temporary_archive.exists() and not temporary_archive.is_symlink():
            temporary_archive.unlink(missing_ok=True)


def remove_skse_virtual_layer(game_path: Path) -> dict:
    """Remove all verified Wyrd SKSE layers for this game and disable auto-restore."""
    lock_fd = None
    try:
        game = _game_root(game_path)
        quiescence = inspect_downgrade_quiescence(allow_steam=True)
        if not quiescence.get("ok"):
            return {
                "ok": False,
                "game_files_changed": False,
                "message": quiescence.get(
                    "message", "Close MO2 and Skyrim before removing the SKSE layer."
                ),
            }

        game_store, layers_root = _storage_paths(game, create=False)
        # The supervisor holds this exact lock from before mounting FUSE until
        # after every process in the private namespace exits. The process scan
        # above is useful UX; this lock closes the race and proves no overlay
        # session still has the payload mounted.
        lock_fd = _acquire_session_lock(game_store / "active-session.lock")

        layers = _verified_layers_for_removal(game, layers_root)
        existing_marker = _read_removal_marker(game, game_store)
        if not layers and existing_marker is None:
            return {
                "ok": False,
                "game_files_changed": False,
                "message": "No verified Wyrd SKSE layer was found; nothing was removed.",
            }

        all_relative_files = {
            relative
            for layer in layers
            for relative in layer["files"]
        }
        upper = game_store / "upper"
        upper_candidates = _upper_cleanup_candidates(upper, all_relative_files)

        # A shared OverlayFS upper survives lower-layer removal. Remove only
        # paths proven to belong to these SKSE payloads; unrelated upper data
        # (including future ReShade/ENB content) is left untouched.
        for layer in layers:
            shutil.rmtree(layer["directory"])
        for path in upper_candidates:
            path.unlink()
        if upper.exists() and upper_candidates:
            _clear_empty_upper_directories(upper, upper_candidates)

        marker_payload = {
            "schema": 1,
            "managed_by": "Wyrd-SKSE-VirtualLayer",
            "state": "removed",
            "source_game_path": str(game),
            "removed_at": datetime.now(timezone.utc).isoformat(),
            "removed_layer_ids": [layer["layer_id"] for layer in layers],
            "removed_file_paths": sorted(all_relative_files),
        }
        _write_json_atomic(_removal_marker_path(game_store), marker_payload)

        versions = sorted({layer["skse_version"] for layer in layers})
        version_text = ", ".join(versions) if versions else "previously removed SKSE"
        return {
            "ok": True,
            "state": "disabled",
            "game_files_changed": False,
            "removed_layer_count": len(layers),
            "removed_upper_file_count": len(upper_candidates),
            "message": (
                f"Removed {len(layers)} verified Wyrd SKSE layer(s) ({version_text}) and "
                f"cleared {len(upper_candidates)} SKSE-owned writable overlay file(s). "
                "SKSE is now disabled for Wyrd launches until you explicitly prepare it again. "
                "The downloaded archive cache is retained. The physical Skyrim directory, "
                "Steam prefix and saves were not changed."
            ),
        }
    except Exception as error:
        message = str(error)
        if "already active" in message.lower():
            message = (
                "A Wyrd virtual game session is still active. Close MO2 and Skyrim normally, "
                "then remove the SKSE layer again."
            )
        return {
            "ok": False,
            "game_files_changed": False,
            "message": f"Could not remove the SKSE virtual layer safely: {message}",
        }
    finally:
        if lock_fd is not None:
            os.close(lock_fd)
