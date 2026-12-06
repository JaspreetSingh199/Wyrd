"""Download and own a verified SKSE payload outside the physical Skyrim directory.

The payload is mounted over Skyrim only inside Wyrd's private launch namespace.
No SKSE loader, DLL or script is installed into the user's game directory.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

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
    return {
        "ok": True,
        "state": "prepared",
        "layer_path": str((layer_dir / "payload").resolve(strict=True)),
        "layer_id": verified["layer_id"],
        "file_count": verified["file_count"],
        "runtime": runtime,
        "distribution": distribution,
        "skse_version": build["skse_version"],
        "already_prepared": True,
        "game_files_changed": False,
        "message": (
            f"Verified SKSE {build['skse_version']} is ready for Skyrim {runtime} "
            f"({verified['file_count']} files). It will be exposed only inside the launch overlay."
        ),
    }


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
            _game_store, layers_root = _storage_paths(game, create=False)
        except OSError:
            return {**base, "message": f"Skyrim {runtime} is detected. SKSE {build['skse_version']} has not been prepared yet."}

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


def prepare_skse_virtual_layer(
    game_path: Path,
    archive_path: Path | None = None,
    progress_callback=None,
) -> dict:
    """Download/extract official SKSE into Wyrd storage and verify its full layer."""
    extract_root: Path | None = None
    temporary_layer: Path | None = None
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
        if not build.get("installable", True) and archive_path is None and not build.get("archive_url"):
            return {
                "ok": False, "state": "archive_required",
                "runtime": runtime, "distribution": distribution,
                "skse_version": build["skse_version"],
                "download_url": build.get("download_url"),
                "requires_archive": True, "game_files_changed": False,
                "message": (
                    f"SKSE {build['skse_version']} matches Skyrim {runtime}, but the official package "
                    "is hosted by an external provider. Download the matching archive and select it in Wyrd."
                ),
            }

        existing = inspect_skse_virtual_layer(game)
        if existing.get("ok") and archive_path is None:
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
        if supplied_archive is not None:
            if supplied_archive.is_symlink() or not supplied_archive.is_file():
                raise ValueError("Selected SKSE archive is missing, unsafe, or not a regular file.")
            if supplied_archive.stat().st_size > 200 * 1024 * 1024:
                raise ValueError("Selected SKSE archive exceeds the 200 MiB safety limit.")
            archive = supplied_archive.resolve(strict=True)
            archive_name = archive.name
            _notify_progress(progress_callback, "Verifying the selected official SKSE archive…")
            archive_hash = _sha256(archive)
        else:
            archive_name = build.get("archive_name")
            archive_url = build.get("archive_url")
            if not archive_name or not archive_url:
                raise ValueError("This SKSE build has no direct official archive URL; select its downloaded archive.")
            archive = downloads / archive_name
            archive_hash = _download_archive(
                archive_url, archive, int(build.get("archive_max_bytes", 5 * 1024 * 1024)),
                progress_callback=progress_callback,
            )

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
            return _result_from_layer(layer_dir, game, runtime, distribution, build)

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
        return {
            "ok": True, "state": "prepared",
            "layer_path": str((layer_dir / "payload").resolve(strict=True)),
            "layer_id": verified["layer_id"],
            "file_count": verified["file_count"],
            "runtime": runtime, "distribution": distribution,
            "skse_version": build["skse_version"],
            "already_prepared": False, "game_files_changed": False,
            "message": (
                f"Downloaded, extracted and verified SKSE {build['skse_version']} "
                f"for Skyrim {runtime} ({verified['file_count']} files). "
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


def remove_skse_virtual_layer(game_path: Path) -> dict:
    """Remove only the verified Wyrd-owned virtual layer, never game files."""
    try:
        game = _game_root(game_path)
        quiescence = inspect_downgrade_quiescence(allow_steam=True)
        if not quiescence.get("ok"):
            return {"ok": False, "game_files_changed": False,
                    "message": quiescence.get("message", "Close MO2 and Skyrim before removing the SKSE layer.")}
        status = inspect_skse_virtual_layer(game)
        if not status.get("ok"):
            return {"ok": False, "game_files_changed": False,
                    "message": "No verified prepared SKSE virtual layer was found; nothing was removed."}
        game_store, layers_root = _storage_paths(game, create=False)
        payload = Path(status["layer_path"])
        layer_dir = payload.parent
        if payload.name != "payload" or layer_dir.is_symlink() or not layer_dir.is_dir():
            raise OSError("The prepared SKSE layer path is missing or unsafe.")
        if layer_dir.resolve(strict=True).parent != layers_root.resolve(strict=True):
            raise OSError("The prepared SKSE layer resolves outside Wyrd's verified layer store.")
        verified = _load_verified_skse_virtual_layer(payload)
        if verified["layer_id"] != status["layer_id"]:
            raise OSError("The prepared SKSE layer identity changed before removal.")
        shutil.rmtree(layer_dir)
        return {
            "ok": True, "game_files_changed": False,
            "message": (
                f"Removed the Wyrd-managed SKSE {status['skse_version']} virtual layer. "
                "The physical Skyrim directory, Steam prefix and saves were not changed."
            ),
        }
    except Exception as error:
        return {"ok": False, "game_files_changed": False,
                "message": f"Could not remove the SKSE virtual layer safely: {error}"}
