"""Safe, runtime-aware SKSE64 installation for Skyrim Special Edition.

Wyrd installs only the official SKSE loader/DLL files and compiled SKSE base
scripts. It does not manage third-party SKSE plugins or touch the Proton prefix.
The official SKSE archive has no publisher-provided SHA-256 digest, so the
installer verifies the HTTPS source, 7z archive CRCs, x64 PE payloads, and the
runtime-specific DLL filename before writing anything.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.request import Request, urlopen
from urllib.parse import urlparse
from typing import Callable

from proton_runtime import managed_paths
from downgrade_preflight import inspect_downgrade_quiescence
from skse_catalog import SKSE_BUILDS
from skyrim_version import read_skyrim_runtime_version


def detect_skyrim_distribution(game_path: Path) -> str | None:
    """Identify Steam or GOG from store-owned metadata without guessing.

    Steam's AppID manifest is outside the game directory in steamapps/.
    GOG's installer metadata is expected beside the game executable. A copied
    game folder without either marker remains unknown and cannot be installed
    against a store-specific SKSE package.
    """
    game = Path(game_path).expanduser()
    steam_manifest = game.parent.parent / "appmanifest_489830.acf"
    if steam_manifest.is_file() and not steam_manifest.is_symlink():
        try:
            manifest_text = steam_manifest.read_text(encoding="utf-8", errors="replace")
            if re.search(r'"appid"\s+"489830"', manifest_text):
                return "steam"
        except OSError:
            pass

    try:
        for marker in game.glob("goggame-*.info"):
            if marker.is_symlink() or not marker.is_file():
                continue
            try:
                metadata = json.loads(marker.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            searchable = json.dumps(metadata, ensure_ascii=False).casefold()
            if "skyrim" in searchable and ("elder scrolls" in searchable or "special edition" in searchable):
                return "gog"
    except OSError:
        pass
    return None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json_atomic(path: Path, payload: dict) -> None:
    if path.is_symlink():
        raise OSError(f"Refusing to write through a symlink: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(temporary, flags, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _game_root(game_path: Path) -> Path:
    game = Path(game_path).expanduser()
    if game.is_symlink() or not game.is_dir():
        raise ValueError("The detected Skyrim folder is missing or is a symlink.")
    resolved = game.resolve(strict=True)
    executable = resolved / "SkyrimSE.exe"
    if executable.is_symlink() or not executable.is_file():
        raise ValueError("SkyrimSE.exe is missing or unsafe.")
    return resolved


def _state_root(game: Path, *, create: bool = False) -> Path:
    key = hashlib.sha256(str(game.resolve()).encode("utf-8")).hexdigest()[:20]
    data_root = managed_paths()["root"]
    skse_root = data_root / "skse"
    root = skse_root / key
    if data_root.is_symlink() or skse_root.is_symlink() or root.is_symlink():
        raise OSError("Wyrd's SKSE state directory contains a symlink.")
    if create:
        root.mkdir(parents=True, exist_ok=True)
    return root


def _manifest_path(game: Path) -> Path:
    return _state_root(game) / "manifest.json"


def _load_manifest(game: Path) -> dict | None:
    path = _manifest_path(game)
    if path.is_symlink():
        raise OSError("Wyrd's SKSE manifest is a symlink.")
    if not path.exists():
        return None
    if not path.is_file():
        raise OSError("Wyrd's SKSE manifest is not a regular file.")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("managed_by") != "Wyrd-SKSE":
        raise ValueError("Wyrd's SKSE manifest is invalid; no files were changed.")
    files = payload.get("files")
    if not isinstance(files, dict):
        raise ValueError("Wyrd's SKSE file record is invalid.")
    return payload


def _safe_relative(raw: str) -> Path:
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise ValueError("Invalid SKSE manifest path.")
    normalized = raw.replace("\\", "/")
    posix = PurePosixPath(normalized)
    if posix.is_absolute() or any(part in {"", ".", ".."} for part in posix.parts):
        raise ValueError(f"Unsafe SKSE relative path: {raw!r}")
    if re.match(r"^[A-Za-z]:", normalized):
        raise ValueError(f"Drive-qualified SKSE path is not allowed: {raw!r}")
    parts = tuple(part.casefold() for part in posix.parts)
    is_loader = parts == ("skse64_loader.exe",)
    is_root_dll = (
        len(parts) == 1 and parts[0].startswith("skse64_")
        and parts[0].endswith(".dll")
    )
    is_script = (
        len(parts) >= 3 and parts[0] == "data" and parts[1] == "scripts"
        and parts[-1].endswith(".pex")
    )
    if not (is_loader or is_root_dll or is_script):
        raise ValueError(f"Path is outside Wyrd's SKSE payload allowlist: {raw!r}")
    return Path(*posix.parts)


def _target_path(game: Path, relative: str, create_parents: bool = False) -> Path:
    rel = _safe_relative(relative)
    current = game
    for index, part in enumerate(rel.parts):
        current = current / part
        final = index == len(rel.parts) - 1
        if current.is_symlink():
            raise OSError(f"SKSE target contains a symlink; refusing: {current}")
        if current.exists() and not final and not current.is_dir():
            raise OSError(f"SKSE target parent is not a directory: {current}")
        if create_parents and not final and not current.exists():
            current.mkdir()
    try:
        current.resolve(strict=False).relative_to(game.resolve(strict=True))
    except (OSError, ValueError, RuntimeError):
        raise OSError(f"SKSE target escapes the Skyrim folder: {relative}")
    return current


def _read_manifest_files(game: Path, manifest: dict) -> dict[str, dict]:
    files = manifest.get("files", {})
    if not isinstance(files, dict) or not files:
        raise ValueError("SKSE manifest contains no managed files.")
    validated: dict[str, dict] = {}
    for raw, info in files.items():
        rel = _safe_relative(raw).as_posix()
        if not isinstance(info, dict) or not re.fullmatch(r"[0-9a-f]{64}", str(info.get("sha256", ""))):
            raise ValueError(f"Invalid ownership record for {rel}.")
        target = _target_path(game, rel)
        if target.is_symlink() or not target.is_file():
            raise OSError(f"Wyrd-managed SKSE file is missing or unsafe: {rel}")
        if _sha256(target) != info["sha256"]:
            raise OSError(f"Wyrd-managed SKSE file was changed outside Wyrd: {rel}")
        validated[rel] = dict(info)
    return validated



def _ensure_virtual_storage_directory(path: Path) -> Path:
    """Create one Wyrd storage directory while rejecting symlinked components."""
    absolute = Path(path).expanduser().absolute()
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current = current / part
        if current.is_symlink():
            raise OSError(f"Wyrd virtual-deployment storage contains a symlink: {current}")
        if current.exists() and not current.is_dir():
            raise OSError(f"Wyrd virtual-deployment storage path is not a directory: {current}")
        if not current.exists():
            current.mkdir()
    return absolute.resolve(strict=True)


def _verify_staged_skse_layer(layer_dir: Path, expected_files: dict[str, dict], layer_id: str) -> dict:
    """Verify every staged SKSE file and reject unrecorded/unsafe entries."""
    manifest_path = layer_dir / "layer.json"
    payload_dir = layer_dir / "payload"
    if (
        layer_dir.is_symlink() or not layer_dir.is_dir()
        or manifest_path.is_symlink() or not manifest_path.is_file()
        or payload_dir.is_symlink() or not payload_dir.is_dir()
    ):
        raise OSError("Existing SKSE virtual layer is missing its safe payload or layer manifest.")
    if {item.name for item in layer_dir.iterdir()} != {"layer.json", "payload"}:
        raise ValueError("Existing SKSE virtual layer contains unexpected top-level entries.")
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    if (
        not isinstance(payload, dict)
        or payload.get("managed_by") != "Wyrd-SKSE-VirtualLayer"
        or payload.get("layer_id") != layer_id
        or payload.get("files") != expected_files
    ):
        raise ValueError("Existing SKSE virtual layer ownership manifest does not match the verified source.")
    expected_paths = {Path(relative) for relative in expected_files}
    seen_files = set()
    for item in layer_dir.rglob("*"):
        if item.is_symlink():
            raise OSError(f"Existing SKSE virtual layer contains a symlink: {item}")
        if item.is_dir():
            continue
        if not item.is_file():
            raise OSError(f"Existing SKSE virtual layer contains a non-regular entry: {item}")
        if item == manifest_path:
            continue
        if payload_dir not in item.parents:
            raise ValueError(f"Existing SKSE virtual layer contains an unrecorded file: {item.relative_to(layer_dir)}")
        relative = item.relative_to(payload_dir)
        if relative not in expected_paths:
            raise ValueError(f"Existing SKSE virtual layer contains an unrecorded file: {relative}")
        record = expected_files[relative.as_posix()]
        if _sha256(item) != record["sha256"] or item.stat().st_size != record["size"]:
            raise OSError(f"Existing SKSE virtual layer file failed hash verification: {relative}")
        seen_files.add(relative)
    if seen_files != expected_paths:
        missing = sorted(path.as_posix() for path in expected_paths - seen_files)
        raise OSError("Existing SKSE virtual layer is incomplete: " + ", ".join(missing[:12]))
    return payload


def _copy_skse_file_verified(source: Path, destination: Path, expected: dict) -> None:
    """Copy one verified regular file without following links or changing its source."""
    source_fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    destination_fd = None
    digest = hashlib.sha256()
    total = 0
    try:
        source_stat = os.fstat(source_fd)
        if not stat.S_ISREG(source_stat.st_mode):
            raise OSError(f"SKSE source is not a regular file: {source}")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        destination_fd = os.open(destination, flags, 0o644)
        with os.fdopen(source_fd, "rb") as input_stream:
            source_fd = -1
            with os.fdopen(destination_fd, "wb") as output_stream:
                destination_fd = None
                for chunk in iter(lambda: input_stream.read(1024 * 1024), b""):
                    output_stream.write(chunk)
                    digest.update(chunk)
                    total += len(chunk)
                output_stream.flush()
                os.fsync(output_stream.fileno())
        if digest.hexdigest() != expected["sha256"] or total != int(expected["size"]):
            raise OSError(f"SKSE source changed while staging; hash or size mismatch: {source}")
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    finally:
        if source_fd >= 0:
            os.close(source_fd)
        if destination_fd is not None:
            os.close(destination_fd)


def stage_skse_virtual_layer(game_path: Path) -> dict:
    """Stage a hash-verified copy of Wyrd-owned SKSE files outside Skyrim.

    The physical SKSE installation is read-only input. No source files,
    ownership records, rollback snapshots or game directories are moved,
    removed, renamed or modified by this operation.
    """
    temporary_layer = None
    try:
        game = _game_root(game_path)
        inspection = inspect_skse_installation(game)
        if not inspection.get("ok") or inspection.get("state") != "installed":
            detected_state = str(inspection.get("state", "unknown"))
            detail = inspection.get(
                "message",
                "Only a current, hash-verified Wyrd-managed SKSE installation can be staged.",
            )
            next_step = (
                "Install the matching SKSE build through Wyrd, verify that the SKSE status becomes Installed, then stage the virtual layer."
                if detected_state == "not_installed" else
                "Resolve the SKSE ownership/runtime status in Wyrd before staging; unmanaged or unverified files are never adopted automatically."
                if detected_state in {"unmanaged", "modified", "runtime_mismatch", "distribution_mismatch"} else
                "Refresh and verify the SKSE status before staging."
            )
            return {
                "ok": False,
                "state": detected_state,
                "runtime": inspection.get("runtime"),
                "distribution": inspection.get("distribution"),
                "available_skse_version": inspection.get("available_skse_version", inspection.get("skse_version")),
                "unmanaged_files": inspection.get("unmanaged_files", []),
                "message": f"SKSE virtual staging requires a verified Wyrd-managed installation. Current state: {detected_state}. {detail} {next_step}",
                "game_files_changed": False,
            }

        source_manifest = _load_manifest(game)
        if not isinstance(source_manifest, dict):
            raise ValueError("Wyrd's SKSE ownership manifest is missing; no virtual layer was created.")
        if Path(str(source_manifest.get("game_path", ""))).expanduser().resolve() != game:
            raise ValueError("Wyrd's SKSE ownership manifest belongs to a different game folder.")
        owned_files = _read_manifest_files(game, source_manifest)
        if not owned_files:
            raise ValueError("Wyrd's SKSE ownership manifest contains no files.")
        current_runtime = str(inspection.get("runtime") or "")
        current_distribution = str(inspection.get("distribution") or "")
        if (
            not current_runtime
            or source_manifest.get("game_runtime") != current_runtime
            or source_manifest.get("distribution") != current_distribution
            or source_manifest.get("skse_version") != inspection.get("skse_version")
        ):
            raise ValueError("SKSE manifest metadata no longer matches the detected Skyrim runtime/store.")

        expected_files = {
            relative: {
                "sha256": info["sha256"],
                "size": int(info.get("size", _target_path(game, relative).stat().st_size)),
            }
            for relative, info in sorted(owned_files.items())
        }
        source_manifest_path = _manifest_path(game)
        source_manifest_sha256 = _sha256(source_manifest_path)
        fingerprint = {
            "game_path": str(game),
            "game_runtime": current_runtime,
            "distribution": current_distribution,
            "skse_version": str(inspection["skse_version"]),
            "source_manifest_sha256": source_manifest_sha256,
            "files": expected_files,
        }
        fingerprint_bytes = json.dumps(
            fingerprint, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")
        layer_id = hashlib.sha256(fingerprint_bytes).hexdigest()
        data_root = Path(managed_paths()["root"]).expanduser()
        candidate_root = data_root.resolve(strict=False)
        if (
            candidate_root == game
            or candidate_root in game.parents
            or game in candidate_root.parents
        ):
            raise OSError("Wyrd virtual-deployment storage overlaps the physical Skyrim game directory.")
        root = _ensure_virtual_storage_directory(data_root)
        virtual_root = _ensure_virtual_storage_directory(root / "virtual-deployment")
        games_root = _ensure_virtual_storage_directory(virtual_root / "games")
        game_key = hashlib.sha256(str(game).encode("utf-8")).hexdigest()[:24]
        game_store = _ensure_virtual_storage_directory(games_root / game_key)
        layers_root = _ensure_virtual_storage_directory(game_store / "layers")

        layer_dir = layers_root / f"skse-{layer_id[:24]}"
        if layer_dir.exists() or layer_dir.is_symlink():
            _verify_staged_skse_layer(layer_dir, expected_files, layer_id)
            return {
                "ok": True,
                "layer_path": str((layer_dir / "payload").resolve(strict=True)),
                "layer_id": layer_id,
                "file_count": len(expected_files),
                "runtime": current_runtime,
                "distribution": current_distribution,
                "skse_version": inspection["skse_version"],
                "already_staged": True,
                "game_files_changed": False,
                "message": (
                    f"Verified SKSE {inspection['skse_version']} virtual layer already exists "
                    f"({len(expected_files)} files). The physical game installation was left untouched."
                ),
            }

        temporary_layer = Path(tempfile.mkdtemp(prefix=".skse-stage-", dir=layers_root))
        payload_root = temporary_layer / "payload"
        payload_root.mkdir()
        for relative, record in expected_files.items():
            source = _target_path(game, relative)
            if source.is_symlink() or not source.is_file():
                raise OSError(f"Wyrd-managed SKSE source became missing or unsafe: {relative}")
            destination = payload_root / _safe_relative(relative)
            destination.parent.mkdir(parents=True, exist_ok=True)
            _copy_skse_file_verified(source, destination, record)

        staged_manifest = {
            "schema": 1,
            "managed_by": "Wyrd-SKSE-VirtualLayer",
            "layer_id": layer_id,
            "source_game_path": str(game),
            "source_manifest_sha256": source_manifest_sha256,
            "game_runtime": current_runtime,
            "distribution": current_distribution,
            "skse_version": inspection["skse_version"],
            "created_at": _utc_now(),
            "files": expected_files,
        }
        _write_json_atomic(temporary_layer / "layer.json", staged_manifest)
        _verify_staged_skse_layer(temporary_layer, expected_files, layer_id)
        if layer_dir.exists() or layer_dir.is_symlink():
            raise OSError("The SKSE virtual layer appeared during staging; refusing to overwrite it.")
        os.replace(temporary_layer, layer_dir)
        temporary_layer = None
        _verify_staged_skse_layer(layer_dir, expected_files, layer_id)
        return {
            "ok": True,
            "layer_path": str((layer_dir / "payload").resolve(strict=True)),
            "layer_id": layer_id,
            "file_count": len(expected_files),
            "runtime": current_runtime,
            "distribution": current_distribution,
            "skse_version": inspection["skse_version"],
            "already_staged": False,
            "game_files_changed": False,
            "message": (
                f"Staged and verified {len(expected_files)} Wyrd-managed SKSE files "
                f"for Skyrim {current_runtime}. The original physical SKSE files and recovery snapshots were left untouched."
            ),
        }
    except Exception as error:
        return {
            "ok": False,
            "message": f"Could not stage SKSE for virtual deployment: {error}",
            "game_files_changed": False,
        }
    finally:
        if temporary_layer is not None and temporary_layer.exists() and not temporary_layer.is_symlink():
            shutil.rmtree(temporary_layer, ignore_errors=True)


def inspect_skse_installation(game_path: Path) -> dict:
    """Read-only status scan. It never launches Proton or changes game files."""
    try:
        game = _game_root(game_path)
        runtime = read_skyrim_runtime_version(game)
        distribution = detect_skyrim_distribution(game)
        build = SKSE_BUILDS.get((distribution, runtime or ""))
        manifest = _load_manifest(game)
        if manifest:
            installed_runtime = str(manifest.get("game_runtime", ""))
            installed_distribution = str(manifest.get("distribution", "steam"))
            try:
                owned_files = _read_manifest_files(game, manifest)
            except (OSError, ValueError) as error:
                return {
                    "ok": False, "state": "modified", "runtime": runtime,
                    "message": f"SKSE ownership check needs attention: {error}",
                    "rollback_available": False,
                }
            rollback = manifest.get("rollback", {})
            snapshot = rollback.get("snapshot", "") if isinstance(rollback, dict) else ""
            backup_root = _state_root(game) / "backups"
            rollback_available = bool(
                not backup_root.is_symlink()
                and snapshot and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", snapshot)
                and (backup_root / snapshot / "previous.json").is_file()
                and not (backup_root / snapshot).is_symlink()
            )
            matches_runtime = bool(runtime and installed_runtime == runtime)
            matches_distribution = bool(distribution and installed_distribution == distribution)
            files_ok = bool(owned_files)
            state = (
                "installed" if matches_runtime and matches_distribution and files_ok
                else "distribution_mismatch" if not matches_distribution
                else "runtime_mismatch"
            )
            if not distribution:
                state = "unsupported_distribution"
            elif not build:
                state = "unsupported_runtime"
            return {
                "ok": state == "installed", "state": state,
                "runtime": runtime, "distribution": distribution,
                "skse_version": manifest.get("skse_version", "unknown"),
                "available_skse_version": build["skse_version"] if build else None,
                "installed_runtime": installed_runtime,
                "installed_distribution": installed_distribution,
                "installable": bool(build and build.get("installable", True)),
                "download_url": (build.get("download_url") or build.get("archive_url")) if build else None,
                "file_count": len(owned_files), "rollback_available": rollback_available,
                "message": (
                    f"SKSE {manifest.get('skse_version', 'unknown')} is installed and all "
                    f"{len(owned_files)} Wyrd-managed files match."
                    if state == "installed" else
                    f"Installed SKSE targets Skyrim {installed_runtime}; detected game runtime is "
                    f"{runtime or 'unknown'}."
                    if state == "runtime_mismatch" else
                    f"Installed SKSE is for {installed_distribution}; detected store is {distribution or 'unknown'}."
                    if state == "distribution_mismatch" else
                    "Could not identify this Skyrim installation as Steam or GOG; no store-specific build will be selected."
                    if state == "unsupported_distribution" else
                    f"SKSE files are recorded, but runtime {runtime or 'unknown'} has no supported build for {distribution} in Wyrd."
                ),
            }
        # Presence detection must not depend on the store/runtime catalogue.
        # A valid loader or runtime DLL can exist even when this exact build is
        # not catalogued, or when store metadata is temporarily unavailable.
        unmanaged_entries = sorted(
            item.name for item in game.iterdir()
            if (
                item.name.casefold() == "skse64_loader.exe"
                or (
                    item.name.casefold().startswith("skse64_")
                    and item.suffix.casefold() == ".dll"
                )
            )
            and (item.is_file() or item.is_symlink())
        )
        if unmanaged_entries:
            build_version = build.get("skse_version") if build else None
            return {
                "ok": False, "state": "unmanaged", "runtime": runtime,
                "distribution": distribution,
                "skse_version": build_version,
                "available_skse_version": build_version,
                "file_count": 0, "rollback_available": False,
                "installable": bool(build and build.get("installable", True)),
                "download_url": (build.get("download_url") or build.get("archive_url")) if build else None,
                "message": (
                    "SKSE-like root files already exist but are not owned by Wyrd. "
                    "Their compatibility cannot be verified without an exact store/runtime match; "
                    "the files have been left untouched."
                ),
                "unmanaged_files": unmanaged_entries,
            }
        if not distribution:
            return {
                "ok": False, "state": "unsupported_distribution",
                "runtime": runtime, "distribution": None,
                "rollback_available": False,
                "message": "Could not identify this game folder as a Steam or GOG installation. Store-specific SKSE packages will not be guessed.",
            }
        if not runtime:
            return {
                "ok": False, "state": "runtime_unknown", "runtime": None,
                "rollback_available": False,
                "message": "Could not read SkyrimSE.exe's runtime version.",
            }
        if not build:
            return {
                "ok": False, "state": "unsupported_runtime", "runtime": runtime,
                "distribution": distribution, "rollback_available": False,
                "message": f"No verified SKSE build is catalogued for {distribution.upper()} Skyrim {runtime}.",
            }
        return {
            "ok": False, "state": "not_installed", "runtime": runtime,
            "distribution": distribution,
            "skse_version": build["skse_version"], "file_count": 0,
            "rollback_available": False,
            "installable": bool(build.get("installable", True)),
            "download_url": build.get("download_url"),
            "message": (
                f"Skyrim {runtime} is detected. Official SKSE {build['skse_version']} is available."
                if build.get("installable", True) else
                f"SKSE {build['skse_version']} matches Steam runtime {runtime}, but its official package is hosted on Nexus. Automatic Nexus acquisition is not enabled yet."
            ),
        }
    except Exception as error:
        return {
            "ok": False, "state": "error", "runtime": None,
            "rollback_available": False, "message": f"Could not inspect SKSE safely: {error}",
        }


def _seven_zip() -> str:
    for name in ("7zz", "7z", "7za"):
        candidate = shutil.which(name)
        if candidate:
            return candidate
    raise RuntimeError(
        "A 7-Zip command is required to unpack the official SKSE archive. "
        "Install 7-Zip (7zz/7z) on Linux, then refresh this page."
    )


def _notify_progress(callback: Callable[[str], None] | None, message: str) -> None:
    """Send best-effort progress text without allowing UI observers to break installation."""
    if callback is None:
        return
    try:
        callback(message)
    except Exception:
        pass


def _download_archive(
    url: str,
    destination: Path,
    maximum: int,
    progress_callback: Callable[[str], None] | None = None,
) -> str:
    parsed_url = urlparse(url)
    if parsed_url.scheme != "https" or parsed_url.netloc != "skse.silverlock.org":
        raise ValueError("SKSE archive URL is not an approved official HTTPS source.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_symlink():
        raise OSError("Cached SKSE archive path is a symlink; refusing to replace it.")
    temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.part")
    total = 0
    try:
        _notify_progress(progress_callback, "Connecting to the official SKSE download…")
        request = Request(url, headers={"User-Agent": "Wyrd-SKSE-Manager/1.0"})
        with urlopen(request, timeout=30) as response, temporary.open("xb") as output:
            try:
                content_length = int(response.headers.get("Content-Length", "0"))
            except (TypeError, ValueError):
                content_length = 0
            last_percent = -1
            final_url = urlparse(response.geturl())
            if final_url.scheme != "https" or final_url.netloc != "skse.silverlock.org":
                raise ValueError("SKSE download redirected away from the official HTTPS host.")
            while True:
                chunk = response.read(128 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > maximum:
                    raise ValueError("Official SKSE archive exceeded the expected safety size limit.")
                output.write(chunk)
                if content_length > 0:
                    percent = min(100, int(total * 100 / content_length))
                    if percent != last_percent:
                        _notify_progress(progress_callback, f"Downloading official SKSE archive… {percent}%")
                        last_percent = percent
            output.flush()
            os.fsync(output.fileno())
        if total < 1024:
            raise ValueError("The downloaded SKSE archive is unexpectedly small.")
        os.replace(temporary, destination)
        _notify_progress(progress_callback, "Download complete. Verifying the archive…")
        return _sha256(destination)
    finally:
        temporary.unlink(missing_ok=True)


def _archive_member_paths(listing: str) -> list[str]:
    paths: list[str] = []
    current_path: str | None = None
    current_fields: dict[str, str] = {}

    seen_first_path = False

    def finish() -> None:
        nonlocal seen_first_path
        if current_path is None:
            return
        # 7-Zip's -slt output starts with the archive's own absolute path.
        # Skip that header entry; all following Path entries are members.
        if not seen_first_path:
            seen_first_path = True
            return
        normalized = current_path.replace("\\", "/")
        path = PurePosixPath(normalized)
        if path.is_absolute() or re.match(r"^[A-Za-z]:", normalized):
            raise ValueError(f"Archive contains an absolute path: {current_path}")
        if any(part in {"", ".", ".."} for part in path.parts):
            raise ValueError(f"Archive contains an unsafe path: {current_path}")
        if "Symbolic Link" in current_fields or "Hard Link" in current_fields:
            raise ValueError(f"Archive contains a link entry that Wyrd will not extract: {current_path}")
        if normalized in paths:
            raise ValueError(f"Archive contains duplicate entries for: {current_path}")
        paths.append(normalized)

    for line in listing.splitlines():
        if line.startswith("Path = "):
            finish()
            current_path = line[7:].strip()
            current_fields = {}
        elif " = " in line and current_path is not None:
            key, value = line.split(" = ", 1)
            current_fields[key] = value
    finish()
    if not paths:
        raise ValueError("Could not read the SKSE archive's member list.")
    if len(paths) > 5000:
        raise ValueError("SKSE archive has an unexpected number of entries.")
    return paths


def _is_pe64_x64(path: Path) -> bool:
    try:
        with path.open("rb") as stream:
            header = stream.read(4096)
        if len(header) < 0x40 or header[:2] != b"MZ":
            return False
        pe_offset = int.from_bytes(header[0x3C:0x40], "little")
        if pe_offset + 26 > len(header) or header[pe_offset:pe_offset + 4] != b"PE\0\0":
            return False
        machine = int.from_bytes(header[pe_offset + 4:pe_offset + 6], "little")
        optional_magic = int.from_bytes(header[pe_offset + 24:pe_offset + 26], "little")
        return machine == 0x8664 and optional_magic == 0x20B
    except OSError:
        return False


def _extract_payload(
    archive: Path,
    build: dict,
    work_root: Path,
    progress_callback: Callable[[str], None] | None = None,
) -> tuple[dict[str, Path], Path]:
    seven_zip = _seven_zip()
    _notify_progress(progress_callback, "Checking archive integrity…")
    test = subprocess.run(
        [seven_zip, "t", str(archive)], capture_output=True, text=True,
        timeout=60, check=False,
    )
    if test.returncode != 0:
        raise ValueError("The SKSE archive failed 7-Zip's integrity test.")
    _notify_progress(progress_callback, "Inspecting the archive contents…")
    listing = subprocess.run(
        [seven_zip, "l", "-slt", str(archive)], capture_output=True, text=True,
        timeout=30, check=False,
    )
    if listing.returncode != 0:
        raise ValueError("Could not inspect the SKSE archive before extraction.")
    _archive_member_paths(listing.stdout)
    extract_dir = work_root / f"extract-{uuid.uuid4().hex}"
    extract_dir.mkdir(parents=True, exist_ok=False)
    try:
        _notify_progress(progress_callback, "Extracting SKSE files…")
        extracted = subprocess.run(
            [seven_zip, "x", "-y", f"-o{extract_dir}", str(archive)],
            capture_output=True, text=True, timeout=90, check=False,
        )
        if extracted.returncode != 0:
            raise ValueError("SKSE archive extraction failed.")
        _notify_progress(progress_callback, "Validating the loader, runtime DLL and base scripts…")
        files = []
        total_size = 0
        for item in extract_dir.rglob("*"):
            if item.is_symlink():
                raise ValueError("Extracted SKSE archive contains a symlink; installation refused.")
            try:
                item.resolve(strict=True).relative_to(extract_dir.resolve(strict=True))
            except (OSError, ValueError, RuntimeError):
                raise ValueError("Extracted SKSE path escaped the temporary directory.")
            if item.is_file():
                total_size += item.stat().st_size
                files.append(item)
        if total_size > 32 * 1024 * 1024 or len(files) > 5000:
            raise ValueError("Extracted SKSE package exceeded its safety limits.")
    
        loader_candidates = [
            item for item in files if item.name.casefold() == "skse64_loader.exe"
        ]
        package_root = None
        runtime_dll = None
        for loader in loader_candidates:
            matching_dll = next(
                (item for item in loader.parent.iterdir()
                 if item.is_file() and not item.is_symlink()
                 and item.name.casefold() == build["runtime_dll"].casefold()),
                None,
            )
            if matching_dll is not None:
                package_root = loader.parent
                runtime_dll = matching_dll
                break
        if package_root is None or runtime_dll is None:
            raise ValueError(
                f"Official archive does not contain skse64_loader.exe and {build['runtime_dll']} together."
            )
        loader = package_root / "skse64_loader.exe"
        if not _is_pe64_x64(loader) or not _is_pe64_x64(runtime_dll):
            raise ValueError("SKSE loader/runtime DLL are not valid 64-bit Windows PE files.")
    
        payload: dict[str, Path] = {
            "skse64_loader.exe": loader,
            build["runtime_dll"]: runtime_dll,
        }
        for item in package_root.iterdir():
            if (item.is_file() and not item.is_symlink()
                    and item.name.casefold().startswith("skse64_")
                    and item.suffix.casefold() == ".dll"):
                if not _is_pe64_x64(item):
                    raise ValueError(f"SKSE DLL is not a valid x64 PE file: {item.name}")
                payload[item.name] = item
    
        script_roots = [
            item for item in files
            if item.is_file() and item.suffix.casefold() == ".pex"
            and [part.casefold() for part in item.relative_to(extract_dir).parts][-2:-1] == ["scripts"]
        ]
        if not script_roots:
            # Some archive versions may wrap the standard Data/Scripts directory in
            # one extra top-level folder. Accept only a Scripts parent directory.
            script_roots = [
                item for item in files
                if item.is_file() and item.suffix.casefold() == ".pex"
                and any(part.casefold() == "scripts" for part in item.relative_to(extract_dir).parts[:-1])
            ]
        for item in script_roots:
            relative = item.relative_to(extract_dir)
            parts = list(relative.parts)
            script_index = next(
                index for index, part in enumerate(parts[:-1])
                if part.casefold() == "scripts"
            )
            if script_index < 1 or parts[script_index - 1].casefold() != "data":
                raise ValueError(f"Unexpected SKSE script path: {relative}")
            script_relative = Path("Data") / "Scripts" / Path(*parts[script_index + 1:])
            if script_relative.suffix.casefold() != ".pex":
                continue
            key = script_relative.as_posix()
            if key in payload:
                raise ValueError(f"Duplicate SKSE payload path: {key}")
            payload[key] = item
    
        if not any(key.startswith("Data/Scripts/") for key in payload):
            raise ValueError("Official archive contains no compiled SKSE Data/Scripts files.")
        if not payload:
            raise ValueError("Official SKSE archive produced no installable files.")
        return payload, extract_dir
    except BaseException:
        shutil.rmtree(extract_dir, ignore_errors=True)
        raise


def _restore_snapshot(game: Path, current_files: dict, snapshot_dir: Path) -> None:
    if snapshot_dir.is_symlink() or not snapshot_dir.is_dir():
        raise OSError("SKSE rollback snapshot directory is missing or unsafe.")
    previous_path = snapshot_dir / "previous.json"
    if previous_path.is_symlink() or not previous_path.is_file():
        raise OSError("SKSE rollback snapshot metadata is missing or unsafe.")
    previous_record = json.loads(previous_path.read_text(encoding="utf-8"))
    previous_manifest = previous_record.get("previous_manifest")
    if previous_manifest is not None:
        if not isinstance(previous_manifest, dict) or previous_manifest.get("managed_by") != "Wyrd-SKSE":
            raise ValueError("Previous SKSE manifest in the rollback snapshot is invalid.")
        if Path(str(previous_manifest.get("game_path", ""))).resolve() != game.resolve():
            raise ValueError("Rollback snapshot belongs to a different Skyrim folder.")
    previous_files = previous_manifest.get("files", {}) if isinstance(previous_manifest, dict) else {}
    if not isinstance(previous_files, dict):
        raise ValueError("Previous SKSE file inventory in the rollback snapshot is invalid.")
    # Validate the entire current Wyrd install before touching any destination.
    for relative, info in current_files.items():
        target = _target_path(game, relative)
        if target.is_symlink() or not target.is_file() or _sha256(target) != info["sha256"]:
            raise OSError(f"Current SKSE file changed; rollback stopped without modifying it: {relative}")
    # Validate every backup before starting the restoration.
    backup_files: dict[str, Path] = {}
    for relative, info in previous_files.items():
        rel = _safe_relative(relative).as_posix()
        backup = snapshot_dir / "files" / _safe_relative(relative)
        if backup.is_symlink() or not backup.is_file():
            raise OSError(f"Rollback backup is missing or unsafe: {rel}")
        try:
            backup.resolve(strict=True).relative_to((snapshot_dir / "files").resolve(strict=True))
        except (OSError, ValueError, RuntimeError):
            raise OSError(f"Rollback backup escapes its snapshot: {rel}")
        if _sha256(backup) != info["sha256"]:
            raise OSError(f"Rollback backup does not match: {rel}")
        backup_files[rel] = backup
    for relative in current_files:
        _target_path(game, relative).unlink()
    for relative, backup in backup_files.items():
        target = _target_path(game, relative, create_parents=True)
        temp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.rollback")
        try:
            shutil.copy2(backup, temp)
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)
    manifest_path = _manifest_path(game)
    if isinstance(previous_manifest, dict):
        _write_json_atomic(manifest_path, previous_manifest)
    else:
        manifest_path.unlink(missing_ok=True)


def install_skse(
    game_path: Path,
    archive_path: Path | None = None,
    progress_callback: Callable[[str], None] | None = None,
) -> dict:
    """Download, validate, back up and install the catalogued SKSE build."""
    _notify_progress(progress_callback, "Checking Skyrim and the selected SKSE build…")
    game = _game_root(game_path)
    quiescence = inspect_downgrade_quiescence(allow_steam=True)
    if not quiescence.get("ok"):
        return {"ok": False, "message": quiescence.get("message", "Close MO2 and Skyrim before installing SKSE.")}
    runtime = read_skyrim_runtime_version(game)
    distribution = detect_skyrim_distribution(game)
    build = SKSE_BUILDS.get((distribution, runtime or ""))
    if not distribution:
        return {
            "ok": False,
            "message": "Could not identify this game folder as Steam or GOG. No store-specific SKSE package was selected and nothing was changed.",
        }
    if not build:
        return {
            "ok": False,
            "message": f"No verified SKSE package is catalogued for {distribution.upper()} Skyrim {runtime or 'unknown'}. Nothing was changed.",
        }
    if not build.get("installable", True) and archive_path is None:
        return {
            "ok": False,
            "message": f"SKSE {build['skse_version']} matches {distribution.upper()} runtime {runtime}, but requires a user-provided archive.",
        }
    state = inspect_skse_installation(game)
    if state.get("state") == "installed" and state.get("skse_version") == build["skse_version"]:
        return {"ok": True, "already_installed": True, "message": state["message"]}
    if state.get("state") in {"modified", "unmanaged", "distribution_mismatch", "unsupported_distribution", "error"}:
        return {
            "ok": False,
            "message": state.get("message", "Existing SKSE files are not safely manageable; nothing was changed."),
        }

    manifest_path = _manifest_path(game)
    previous_manifest = _load_manifest(game)
    previous_files: dict[str, dict] = {}
    if previous_manifest:
        try:
            previous_files = _read_manifest_files(game, previous_manifest)
        except (OSError, ValueError) as error:
            return {"ok": False, "message": f"Existing SKSE files failed ownership verification: {error}"}

    state_root = _state_root(game, create=True)
    download_root = state_root / "downloads"
    if download_root.is_symlink():
        return {"ok": False, "message": "SKSE download cache is a symlink; installation refused."}
    download_root.mkdir(parents=True, exist_ok=True)
    supplied_archive = Path(archive_path).expanduser() if archive_path is not None else None
    if supplied_archive is not None:
        if supplied_archive.is_symlink() or not supplied_archive.is_file():
            return {"ok": False, "message": "Selected SKSE archive is missing, unsafe, or not a regular file."}
        if supplied_archive.stat().st_size > 200 * 1024 * 1024:
            return {"ok": False, "message": "Selected SKSE archive exceeds the 200 MiB safety limit."}
        archive = supplied_archive.resolve(strict=True)
        archive_name = archive.name
    else:
        archive = download_root / build["archive_name"]
        archive_name = build["archive_name"]
    work_root = state_root / "work"
    if work_root.is_symlink():
        return {"ok": False, "message": "SKSE temporary directory is a symlink; installation refused."}
    work_root.mkdir(parents=True, exist_ok=True)
    snapshot_name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    backup_root = state_root / "backups"
    if backup_root.is_symlink():
        return {"ok": False, "message": "SKSE backup directory is a symlink; installation refused."}
    backup_root.mkdir(parents=True, exist_ok=True)
    snapshot_dir = backup_root / snapshot_name
    extraction_root: Path | None = None
    payload: dict[str, Path] = {}
    snapshot_created = False
    new_files: dict[str, dict] = {}
    try:
        if supplied_archive is not None:
            _notify_progress(progress_callback, "Verifying the selected SKSE archive…")
            archive_hash = _sha256(archive)
        else:
            archive_hash = _download_archive(
                build["archive_url"], archive, int(build["archive_max_bytes"]),
                progress_callback=progress_callback,
            )
        payload, extraction_root = _extract_payload(
            archive, build, work_root, progress_callback=progress_callback,
        )
        for relative, source in payload.items():
            target = _target_path(game, relative)
            if target.exists():
                if relative not in previous_files:
                    raise OSError(
                        f"Unmanaged file already exists at {relative}; Wyrd will not overwrite it."
                    )
                if target.is_symlink() or not target.is_file():
                    raise OSError(f"Existing SKSE target is unsafe: {relative}")
                if _sha256(target) != previous_files[relative]["sha256"]:
                    raise OSError(f"Existing Wyrd-managed file changed: {relative}")
        # Previous-version files that are no longer in the new payload are
        # removed only after their exact current hashes have been verified.
        for relative in previous_files:
            _target_path(game, relative)

        _notify_progress(progress_callback, "Creating a verified recovery copy of existing SKSE files…")
        snapshot_dir.mkdir(parents=True, exist_ok=False)
        (snapshot_dir / "files").mkdir()
        _write_json_atomic(
            snapshot_dir / "previous.json",
            {"previous_manifest": previous_manifest, "created_at": _utc_now()},
        )
        for relative, info in previous_files.items():
            source = _target_path(game, relative)
            backup = snapshot_dir / "files" / _safe_relative(relative)
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, backup)
            if _sha256(backup) != info["sha256"]:
                raise OSError(f"Could not verify pre-install backup for {relative}")
        snapshot_created = True

        # Remove only verified Wyrd-owned previous files; all are recoverable
        # from the snapshot just created.
        if previous_files:
            _notify_progress(progress_callback, "Replacing the previous Wyrd-managed SKSE files…")
        for relative in previous_files:
            _target_path(game, relative).unlink()

        total_payload_files = len(payload)
        for index, (relative, source) in enumerate(payload.items(), start=1):
            _notify_progress(
                progress_callback,
                f"Installing SKSE files… {index} of {total_payload_files}: {Path(relative).name}",
            )
            target = _target_path(game, relative, create_parents=True)
            if target.exists():
                raise OSError(f"Unexpected file appeared during installation: {relative}")
            temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.skse")
            try:
                shutil.copyfile(source, temporary)
                os.chmod(temporary, 0o644)
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
            new_files[relative] = {
                "sha256": _sha256(target),
                "size": target.stat().st_size,
            }

        _notify_progress(progress_callback, "Saving the SKSE installation record…")
        manifest = {
            "schema": 1,
            "managed_by": "Wyrd-SKSE",
            "game_path": str(game),
            "game_runtime": runtime,
            "distribution": distribution,
            "skse_version": build["skse_version"],
            "archive_name": archive_name,
            "archive_url": build.get("archive_url"),
            "archive_sha256": archive_hash,
            "installed_at": _utc_now(),
            "files": new_files,
            "rollback": {"snapshot": snapshot_name},
        }
        _write_json_atomic(manifest_path, manifest)
        if extraction_root is not None:
            shutil.rmtree(extraction_root, ignore_errors=True)
        _notify_progress(progress_callback, "SKSE installation complete. Refreshing Wyrd…")
        return {
            "ok": True, "already_installed": False,
            "skse_version": build["skse_version"], "runtime": runtime,
            "file_count": len(new_files), "rollback_available": True,
            "message": (
                f"SKSE {build['skse_version']} installed for Skyrim {runtime}. "
                f"{len(new_files)} files were installed and a verified rollback snapshot was saved."
            ),
        }
    except Exception as error:
        # Best-effort atomic recovery. If recovery cannot be proven, preserve
        # the snapshot and report its path rather than deleting recovery data.
        recovery_error = None
        if snapshot_created:
            try:
                # Include every newly copied payload file, even if an exception
                # occurred before its ownership entry was appended to new_files.
                recovery_files = {}
                impacted_paths = set(payload) | set(previous_files)
                for relative in impacted_paths:
                    target = _target_path(game, relative)
                    if not target.exists():
                        continue
                    if target.is_symlink() or not target.is_file():
                        raise OSError(f"An affected SKSE path became unsafe during recovery: {relative}")
                    current_hash = _sha256(target)
                    allowed_hashes = set()
                    source = payload.get(relative)
                    if source is not None:
                        allowed_hashes.add(_sha256(source))
                    previous_info = previous_files.get(relative)
                    if previous_info:
                        allowed_hashes.add(previous_info["sha256"])
                    if current_hash not in allowed_hashes:
                        raise OSError(f"An affected SKSE file changed during recovery: {relative}")
                    if source is not None and current_hash == _sha256(source):
                        recovery_files[relative] = {"sha256": current_hash}
                _restore_snapshot(game, recovery_files, snapshot_dir)
            except Exception as rollback_error:
                recovery_error = str(rollback_error)
        if extraction_root is not None and extraction_root.exists():
            shutil.rmtree(extraction_root, ignore_errors=True)
        if not snapshot_created and snapshot_dir.exists():
            shutil.rmtree(snapshot_dir, ignore_errors=True)
        if recovery_error:
            return {
                "ok": False,
                "message": (
                    f"SKSE installation failed: {error}. Automatic recovery needs attention: "
                    f"{recovery_error}. Keep this recovery snapshot: {snapshot_dir}"
                ),
            }
        return {"ok": False, "message": f"SKSE installation failed safely: {error}"}


def remove_skse(game_path: Path) -> dict:
    """Remove only verified Wyrd-managed SKSE files, retaining a recovery snapshot.

    The returned snapshot identifier can be used by restore_removed_skse() if a
    surrounding downgrade/restore transaction needs to put SKSE back.
    """
    snapshot_dir: Path | None = None
    removed: list[str] = []
    manifest: dict | None = None
    game: Path | None = None
    try:
        game = _game_root(game_path)
        quiescence = inspect_downgrade_quiescence(allow_steam=True)
        if not quiescence.get("ok"):
            return {"ok": False, "message": quiescence.get("message", "Close MO2 and Skyrim before removing SKSE.")}
        manifest = _load_manifest(game)
        if not manifest:
            return {"ok": False, "message": "No Wyrd-managed SKSE installation was found. Unmanaged files were left untouched."}
        current_files = _read_manifest_files(game, manifest)

        state_root = _state_root(game, create=True)
        backup_root = state_root / "backups"
        if backup_root.is_symlink():
            return {"ok": False, "message": "SKSE backup directory is a symlink; removal refused."}
        backup_root.mkdir(parents=True, exist_ok=True)
        snapshot_name = "removed-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
        snapshot_dir = backup_root / snapshot_name
        snapshot_dir.mkdir(parents=False, exist_ok=False)
        (snapshot_dir / "files").mkdir()
        _write_json_atomic(
            snapshot_dir / "previous.json",
            {"previous_manifest": manifest, "created_at": _utc_now(), "reason": "explicit_remove"},
        )

        # Stage and verify every managed file before deleting any live file.
        for relative, info in current_files.items():
            source = _target_path(game, relative)
            backup = snapshot_dir / "files" / _safe_relative(relative)
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, backup)
            if _sha256(backup) != info["sha256"]:
                raise OSError(f"Could not verify recovery copy for {relative}")

        for relative, info in current_files.items():
            target = _target_path(game, relative)
            if target.is_symlink() or not target.is_file() or _sha256(target) != info["sha256"]:
                raise OSError(f"SKSE file changed during removal; stopped before deleting it: {relative}")
        for relative in current_files:
            _target_path(game, relative).unlink()
            removed.append(relative)

        manifest_path = _manifest_path(game)
        if manifest_path.is_symlink() or not manifest_path.is_file():
            raise OSError("SKSE ownership manifest changed during removal.")
        manifest_path.unlink()
        return {
            "ok": True,
            "snapshot": snapshot_name,
            "file_count": len(removed),
            "message": (
                f"Removed {len(removed)} Wyrd-managed SKSE files. Third-party plugins and MO2 mods were not touched. "
                "A verified recovery snapshot was retained."
            ),
        }
    except Exception as error:
        recovery_error = None
        if game is not None and manifest is not None and snapshot_dir is not None and removed:
            try:
                for relative in removed:
                    target = _target_path(game, relative, create_parents=True)
                    backup = snapshot_dir / "files" / _safe_relative(relative)
                    if target.exists() or target.is_symlink():
                        raise OSError(f"Cannot safely restore SKSE because a file appeared at {relative}.")
                    if backup.is_symlink() or not backup.is_file():
                        raise OSError(f"SKSE recovery copy is missing or unsafe: {relative}")
                    shutil.copy2(backup, target)
                    if _sha256(target) != _sha256(backup):
                        raise OSError(f"Restored SKSE file failed verification: {relative}")
                _write_json_atomic(_manifest_path(game), manifest)
            except Exception as restore_error:
                recovery_error = str(restore_error)
        elif snapshot_dir is not None and not removed:
            shutil.rmtree(snapshot_dir, ignore_errors=True)
        if recovery_error:
            return {
                "ok": False,
                "message": f"SKSE removal stopped: {error}. Automatic recovery needs attention: {recovery_error}. Keep snapshot: {snapshot_dir}",
            }
        return {"ok": False, "message": f"SKSE removal stopped safely: {error}"}


def restore_removed_skse(game_path: Path, snapshot_name: str) -> dict:
    """Restore an SKSE install previously removed by remove_skse()."""
    try:
        game = _game_root(game_path)
        quiescence = inspect_downgrade_quiescence(allow_steam=True)
        if not quiescence.get("ok"):
            return {"ok": False, "message": quiescence.get("message", "Close MO2 and Skyrim before restoring SKSE.")}
        if not isinstance(snapshot_name, str) or not re.fullmatch(r"removed-[A-Za-z0-9_-]{1,80}", snapshot_name):
            return {"ok": False, "message": "Invalid SKSE removal snapshot identifier."}
        if _load_manifest(game):
            return {"ok": False, "message": "A Wyrd-managed SKSE installation already exists; restore was refused."}
        backup_root = _state_root(game) / "backups"
        snapshot_dir = backup_root / snapshot_name
        if backup_root.is_symlink() or snapshot_dir.is_symlink() or not snapshot_dir.is_dir():
            return {"ok": False, "message": "SKSE removal snapshot is missing or unsafe."}
        previous_path = snapshot_dir / "previous.json"
        if previous_path.is_symlink() or not previous_path.is_file():
            return {"ok": False, "message": "SKSE removal snapshot metadata is missing or unsafe."}
        record = json.loads(previous_path.read_text(encoding="utf-8"))
        previous_manifest = record.get("previous_manifest")
        if not isinstance(previous_manifest, dict) or previous_manifest.get("managed_by") != "Wyrd-SKSE":
            return {"ok": False, "message": "SKSE removal snapshot does not contain a valid Wyrd ownership manifest."}
        if Path(str(previous_manifest.get("game_path", ""))).resolve() != game.resolve():
            return {"ok": False, "message": "SKSE removal snapshot belongs to a different Skyrim folder."}
        previous_files = previous_manifest.get("files", {})
        if not isinstance(previous_files, dict) or not previous_files:
            return {"ok": False, "message": "SKSE removal snapshot contains no managed file inventory."}
        for relative in previous_files:
            target = _target_path(game, relative)
            if target.exists() or target.is_symlink():
                return {"ok": False, "message": f"Cannot restore SKSE because a file now exists at {relative}."}
        _restore_snapshot(game, {}, snapshot_dir)
        return {
            "ok": True,
            "message": f"Restored the previous Wyrd-managed SKSE installation ({len(previous_files)} files).",
        }
    except Exception as error:
        return {"ok": False, "message": f"SKSE restore stopped safely: {error}"}


def rollback_skse(game_path: Path) -> dict:
    """Undo the last Wyrd SKSE install/update after re-verifying every file."""
    try:
        game = _game_root(game_path)
        quiescence = inspect_downgrade_quiescence(allow_steam=True)
        if not quiescence.get("ok"):
            return {"ok": False, "message": quiescence.get("message", "Close MO2 and Skyrim before rollback.")}
        manifest = _load_manifest(game)
        if not manifest:
            return {"ok": False, "message": "No Wyrd-managed SKSE installation was found."}
        current_files = _read_manifest_files(game, manifest)
        rollback = manifest.get("rollback", {})
        snapshot_name = rollback.get("snapshot", "") if isinstance(rollback, dict) else ""
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", snapshot_name):
            return {"ok": False, "message": "No valid SKSE rollback snapshot is available."}
        backup_root = _state_root(game) / "backups"
        if backup_root.is_symlink():
            return {"ok": False, "message": "SKSE backup directory is a symlink; rollback refused."}
        snapshot_dir = backup_root / snapshot_name
        if snapshot_dir.is_symlink() or not snapshot_dir.is_dir():
            return {"ok": False, "message": "SKSE rollback snapshot is missing or unsafe."}
        _restore_snapshot(game, current_files, snapshot_dir)
        return {
            "ok": True,
            "message": (
                f"Rolled back SKSE {manifest.get('skse_version', 'unknown')}. "
                "The previous Wyrd-managed files were restored, or the newly installed files were removed."
            ),
        }
    except Exception as error:
        return {"ok": False, "message": f"SKSE rollback stopped safely: {error}"}
