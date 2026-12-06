"""Prepare verified ENB manager packages as immutable OverlayFS lower layers.

This module reuses enb_manager's existing archive import, package ownership,
and SHA-256 verification. It never applies files to physical Skyrim.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import uuid
from pathlib import Path, PurePosixPath

import enb_manager
from virtual_layer_contract import (
    VirtualLayerContractError,
    verify_virtual_layer,
    verify_virtual_layer_stack,
)


class EnbVirtualLayerError(RuntimeError):
    """An imported ENB package could not be prepared as a safe virtual layer."""


def _layers_root(game: Path) -> Path:
    try:
        managed_root = Path(enb_manager.managed_paths()["root"]).expanduser()
        enb_manager._ensure_no_symlink_path(managed_root, create=True)
        root = managed_root / "virtual-deployment" / "games" / enb_manager._game_key(game) / "layers"
        return enb_manager._ensure_no_symlink_path(root, create=True)
    except Exception as error:
        raise EnbVirtualLayerError(f"Could not prepare Wyrd virtual-layer storage safely: {error}") from error


def _copy_package_file(source: Path, destination: Path, expected: dict, relative: str) -> None:
    source_fd = None
    destination_fd = None
    try:
        source_fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        source_stat = os.fstat(source_fd)
        if not os.path.isfile(source) or source_stat.st_size != expected["size"]:
            raise EnbVirtualLayerError(f"The imported ENB package file changed before layer creation: {relative}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        destination_fd = os.open(destination, flags, 0o600)
        digest = hashlib.sha256()
        with os.fdopen(source_fd, "rb") as incoming, os.fdopen(destination_fd, "wb") as outgoing:
            source_fd = None
            destination_fd = None
            while True:
                chunk = incoming.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
                outgoing.write(chunk)
            outgoing.flush()
            os.fsync(outgoing.fileno())
        if digest.hexdigest() != expected["sha256"] or destination.stat().st_size != expected["size"]:
            raise EnbVirtualLayerError(f"The ENB virtual-layer copy failed verification: {relative}")
    finally:
        if source_fd is not None:
            os.close(source_fd)
        if destination_fd is not None:
            os.close(destination_fd)


def _prepare_package_layer(
    game: Path,
    kind: str,
    package_id: str,
    layers_root: Path,
    *,
    runtime_config_overrides: dict[str, dict] | None = None,
    runtime_config_sources: dict[str, str | Path] | None = None,
) -> dict:
    try:
        record = enb_manager._load_package(kind, package_id, verify=True)
        package_root = enb_manager._package_path(kind, package_id)
    except Exception as error:
        raise EnbVirtualLayerError(f"The selected ENB {kind} package is not verified: {error}") from error

    layer_type = "enb-binaries" if kind == "binaries" else "enb-setups"
    files = dict(record["files"])
    if not files:
        raise EnbVirtualLayerError("The selected ENB package contains no files.")
    runtime_config_overrides = dict(runtime_config_overrides or {})
    runtime_config_sources = dict(runtime_config_sources or {})
    if runtime_config_overrides and kind != "setups":
        raise EnbVirtualLayerError("Runtime configuration snapshots are valid only for ENB setup packages.")
    if set(runtime_config_sources) - set(runtime_config_overrides):
        raise EnbVirtualLayerError("A runtime configuration source has no matching verified integrity record.")
    runtime_root = (
        _runtime_config_root(game, package_id, create=False)
        if runtime_config_sources else None
    )
    mutable_paths = {item.casefold() for item in enb_manager.ENB_GENERATED_CONFIG_PATHS}
    for relative, info in runtime_config_overrides.items():
        if relative not in files or relative.casefold() not in mutable_paths:
            raise EnbVirtualLayerError(
                f"Refusing to snapshot an unowned or non-runtime ENB configuration path: {relative}"
            )
        if (
            not isinstance(info, dict)
            or not isinstance(info.get("sha256"), str)
            or len(info["sha256"]) != 64
            or any(character not in "0123456789abcdef" for character in info["sha256"])
            or not isinstance(info.get("size"), int)
            or isinstance(info.get("size"), bool)
            or info["size"] < 0
        ):
            raise EnbVirtualLayerError(f"Invalid active runtime configuration record: {relative}")
        current = (
            Path(runtime_config_sources[relative]).expanduser()
            if relative in runtime_config_sources
            else enb_manager._game_target(game, relative)
        )
        if runtime_root is not None and relative in runtime_config_sources:
            try:
                current.resolve(strict=True).relative_to(runtime_root.resolve(strict=True))
            except (OSError, RuntimeError, ValueError) as error:
                raise EnbVirtualLayerError(
                    f"Persisted ENB runtime configuration is outside Wyrd storage: {relative}"
                ) from error
            enb_manager._ensure_no_symlink_path(current.parent)
        if current.is_symlink() or not current.is_file() or not stat.S_ISREG(current.lstat().st_mode):
            raise EnbVirtualLayerError(f"Active ENB runtime configuration is missing or unsafe: {relative}")
        if current.stat().st_size != info["size"] or enb_manager._sha256(current) != info["sha256"]:
            raise EnbVirtualLayerError(f"Active ENB runtime configuration changed during launch preparation: {relative}")
        files[relative] = dict(info)
    archive_sha256 = record.get("archive_sha256")
    if archive_sha256 is not None and (
        not isinstance(archive_sha256, str)
        or len(archive_sha256) != 64
        or any(character not in "0123456789abcdef" for character in archive_sha256)
    ):
        raise EnbVirtualLayerError("The selected ENB package has invalid source archive metadata.")

    fingerprint = {
        "source_game_path": str(game),
        "layer_type": layer_type,
        "source_package_id": package_id,
        "source_archive_sha256": archive_sha256,
        "files": files,
    }
    canonical = json.dumps(fingerprint, sort_keys=True, separators=(",", ":")).encode("utf-8")
    layer_id = hashlib.sha256(canonical).hexdigest()
    layer_name = f"enb-{kind}-{layer_id[:24]}"
    final_root = layers_root / layer_name
    final_payload = final_root / "payload"

    if final_root.exists() or final_root.is_symlink():
        try:
            existing = verify_virtual_layer(final_payload, expected_game_path=game)
        except Exception as error:
            raise EnbVirtualLayerError(
                f"An existing ENB virtual layer is present but cannot be trusted: {error}"
            ) from error
        if existing["layer_id"] != layer_id or existing.get("source_package_id") != package_id:
            raise EnbVirtualLayerError("An existing ENB virtual layer has an unexpected identity.")
        return existing

    temporary_root = layers_root / f".{layer_name}.{uuid.uuid4().hex}.importing"
    if temporary_root.exists() or temporary_root.is_symlink():
        raise EnbVirtualLayerError("An ENB virtual-layer staging path already exists.")
    temporary_root.mkdir(mode=0o700)
    payload = temporary_root / "payload"
    payload.mkdir(mode=0o700)
    try:
        source_payload = package_root / "payload"
        for relative, info in sorted(files.items()):
            if relative in runtime_config_overrides:
                source = (
                    Path(runtime_config_sources[relative]).expanduser()
                    if relative in runtime_config_sources
                    else enb_manager._game_target(game, relative)
                )
            else:
                source = source_payload.joinpath(*PurePosixPath(relative).parts)
            destination = payload.joinpath(*PurePosixPath(relative).parts)
            _copy_package_file(source, destination, info, relative)

        manifest = {
            "schema": 1,
            "managed_by": "Wyrd-VirtualLayer",
            "layer_type": layer_type,
            "layer_id": layer_id,
            "source_game_path": str(game),
            "source_package_id": package_id,
            "source_archive_sha256": archive_sha256,
            "package_name": str(record.get("name") or "ENB package"),
            "files": files,
        }
        enb_manager._write_json_atomic(temporary_root / "layer.json", manifest)
        verified = verify_virtual_layer(payload, expected_game_path=game)
        if verified["layer_id"] != layer_id:
            raise EnbVirtualLayerError("The staged ENB virtual layer has an unexpected identity.")
        os.replace(temporary_root, final_root)
        return verify_virtual_layer(final_payload, expected_game_path=game)
    except BaseException:
        shutil.rmtree(temporary_root, ignore_errors=True)
        raise


def prepare_enb_virtual_layers(
    game_path: Path,
    *,
    binary_package_id: str | None = None,
    setup_package_id: str | None = None,
    runtime_config_overrides: dict[str, dict] | None = None,
    runtime_config_sources: dict[str, str | Path] | None = None,
) -> dict:
    """Prepare selected imported ENB packages as ordered, verified lower layers.

    The returned order is ENB binaries then ENB setup. Add verified SKSE
    payload before these paths when constructing the combined Skyrim session.
    """
    if not binary_package_id and not setup_package_id:
        raise EnbVirtualLayerError("Choose at least one imported ENB package.")
    try:
        game = enb_manager._game_root(Path(game_path).expanduser())
    except Exception as error:
        raise EnbVirtualLayerError(f"Skyrim could not be verified for ENB layer preparation: {error}") from error

    layers_root = _layers_root(game)
    prepared = []
    if binary_package_id:
        prepared.append(_prepare_package_layer(game, "binaries", binary_package_id, layers_root))
    if setup_package_id:
        prepared.append(_prepare_package_layer(
            game, "setups", setup_package_id, layers_root,
            runtime_config_overrides=runtime_config_overrides,
            runtime_config_sources=runtime_config_sources,
        ))
    elif runtime_config_overrides or runtime_config_sources:
        raise EnbVirtualLayerError("Runtime configuration snapshots require an active ENB setup package.")

    try:
        stack = verify_virtual_layer_stack(
            [item["payload_path"] for item in prepared],
            expected_game_path=game,
        )
    except VirtualLayerContractError as error:
        raise EnbVirtualLayerError(str(error)) from error

    return {
        **stack,
        "layers": prepared,
        "message": (
            f"Prepared {len(prepared)} verified ENB virtual layer(s) with "
            f"{stack['file_count']} file(s). Skyrim's physical files were not changed."
        ),
    }


def _runtime_config_root(game: Path, package_id: str, *, create: bool) -> Path:
    if (
        not isinstance(package_id, str)
        or len(package_id) != 32
        or any(character not in "0123456789abcdef" for character in package_id)
    ):
        raise EnbVirtualLayerError("Invalid ENB runtime configuration package identifier.")
    state = enb_manager._game_state_root(game, create=create)
    return enb_manager._ensure_no_symlink_path(
        state / "runtime-configs" / package_id,
        create=create,
    )


def _load_runtime_config_manifest(game: Path, package_id: str, package: dict) -> tuple[Path, dict]:
    root = _runtime_config_root(game, package_id, create=False)
    manifest_path = root / "runtime-configs.json"
    if not root.exists():
        return root, {"files": {}}
    if root.is_symlink() or not root.is_dir():
        raise EnbVirtualLayerError("The ENB runtime configuration store is missing or unsafe.")
    if manifest_path.is_symlink():
        raise EnbVirtualLayerError("The ENB runtime configuration manifest is a symlink.")
    if not manifest_path.exists():
        if any(root.iterdir()):
            raise EnbVirtualLayerError("The ENB runtime configuration store contains unrecorded data.")
        return root, {"files": {}}
    if not manifest_path.is_file():
        raise EnbVirtualLayerError("The ENB runtime configuration manifest is not a regular file.")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise EnbVirtualLayerError(f"Could not read ENB runtime configuration manifest: {error}") from error
    if (
        not isinstance(manifest, dict)
        or manifest.get("managed_by") != "Wyrd-ENB-RuntimeConfig"
        or manifest.get("schema") != 1
        or manifest.get("game_path") != str(game)
        or manifest.get("package_id") != package_id
        or not isinstance(manifest.get("files"), dict)
    ):
        raise EnbVirtualLayerError("The ENB runtime configuration manifest has invalid ownership metadata.")

    allowed = {item.casefold() for item in enb_manager.ENB_GENERATED_CONFIG_PATHS}
    verified = {}
    expected_files = {"runtime-configs.json"}
    expected_directories = {"snapshots"}
    for relative, info in manifest["files"].items():
        if (
            not isinstance(relative, str)
            or relative not in package["files"]
            or relative.casefold() not in allowed
            or not isinstance(info, dict)
        ):
            raise EnbVirtualLayerError(f"Invalid or unowned persisted ENB configuration path: {relative!r}")
        digest = info.get("sha256")
        size = info.get("size")
        storage_path = info.get("storage_path")
        if (
            not isinstance(digest, str)
            or len(digest) != 64
            or any(character not in "0123456789abcdef" for character in digest)
            or not isinstance(size, int)
            or isinstance(size, bool)
            or size < 0
        ):
            raise EnbVirtualLayerError(f"Invalid persisted ENB configuration integrity record: {relative}")
        expected_storage = PurePosixPath("snapshots", *PurePosixPath(relative).parts, digest).as_posix()
        if storage_path != expected_storage:
            raise EnbVirtualLayerError(f"Invalid persisted ENB configuration storage path: {relative}")
        target = root.joinpath(*PurePosixPath(storage_path).parts)
        if target.is_symlink() or not target.is_file() or not stat.S_ISREG(target.lstat().st_mode):
            raise EnbVirtualLayerError(f"Persisted ENB runtime configuration is missing or unsafe: {relative}")
        if target.stat().st_size != size or enb_manager._sha256(target) != digest:
            raise EnbVirtualLayerError(f"Persisted ENB runtime configuration failed verification: {relative}")
        verified[relative] = {
            "sha256": digest,
            "size": size,
            "storage_path": storage_path,
            "source_path": str(target.resolve(strict=True)),
        }
        expected_files.add(storage_path)
        parts = PurePosixPath(storage_path).parts
        for index in range(1, len(parts)):
            expected_directories.add("/".join(parts[:index]))

    actual_files = set()
    actual_directories = set()
    for directory, subdirs, filenames in os.walk(root, topdown=True, followlinks=False):
        current = Path(directory)
        for name in list(subdirs):
            item = current / name
            relative = item.relative_to(root).as_posix()
            if item.is_symlink() or relative not in expected_directories:
                raise EnbVirtualLayerError(f"Untracked or unsafe ENB runtime configuration directory: {relative}")
        for name in filenames:
            item = current / name
            relative = item.relative_to(root).as_posix()
            if item.is_symlink() or relative not in expected_files or not item.is_file():
                raise EnbVirtualLayerError(f"Untracked or unsafe ENB runtime configuration file: {relative}")
            actual_files.add(relative)
        for name in subdirs:
            actual_directories.add((current / name).relative_to(root).as_posix())
    if actual_files != expected_files or actual_directories != expected_directories:
        raise EnbVirtualLayerError("The ENB runtime configuration inventory does not match its manifest.")
    return root, {"files": verified}


def load_enb_runtime_config_overrides(game_path: Path, package_id: str) -> dict:
    """Load Wyrd-owned persisted ENB config snapshots for one saved setup package."""
    game = enb_manager._game_root(Path(game_path).expanduser())
    package = enb_manager._load_package("setups", package_id, verify=True)
    _root, manifest = _load_runtime_config_manifest(game, package_id, package)
    files = {}
    sources = {}
    for relative, info in manifest["files"].items():
        files[relative] = {"sha256": info["sha256"], "size": info["size"]}
        sources[relative] = info["source_path"]
    return {"files": files, "sources": sources}


def persist_enb_runtime_config_snapshot(
    game_path: Path,
    package_id: str,
    relative: str,
    source_path: Path | str,
) -> dict:
    """Persist one ENB runtime config written into a completed session's upper layer."""
    game = enb_manager._game_root(Path(game_path).expanduser())
    package = enb_manager._load_package("setups", package_id, verify=True)
    relative = enb_manager._safe_relative(relative)
    allowed = {item.casefold() for item in enb_manager.ENB_GENERATED_CONFIG_PATHS}
    if relative not in package["files"] or relative.casefold() not in allowed:
        raise EnbVirtualLayerError(
            f"Refusing to persist a non-owned or non-allowlisted ENB runtime config: {relative}"
        )

    source = Path(source_path).expanduser()
    if source.is_symlink() or not source.is_file() or not stat.S_ISREG(source.lstat().st_mode):
        raise EnbVirtualLayerError(f"Session ENB runtime config is missing or unsafe: {relative}")
    enb_manager._ensure_no_symlink_path(source.parent)
    digest = enb_manager._sha256(source)
    size = source.stat().st_size
    root, manifest = _load_runtime_config_manifest(game, package_id, package)
    snapshots_root = enb_manager._ensure_no_symlink_path(root / "snapshots", create=True)
    storage_relative = PurePosixPath("snapshots", *PurePosixPath(relative).parts, digest)
    destination = root.joinpath(*storage_relative.parts)
    enb_manager._ensure_no_symlink_path(destination.parent, create=True)
    expected = {"sha256": digest, "size": size}
    if destination.exists() or destination.is_symlink():
        if (
            destination.is_symlink()
            or not destination.is_file()
            or destination.stat().st_size != size
            or enb_manager._sha256(destination) != digest
        ):
            raise EnbVirtualLayerError(f"An existing persisted ENB config snapshot is unsafe: {relative}")
    else:
        _copy_package_file(source, destination, expected, relative)

    files = {
        path: {
            "sha256": info["sha256"],
            "size": info["size"],
            "storage_path": info["storage_path"],
        }
        for path, info in manifest["files"].items()
    }
    files[relative] = {
        "sha256": digest,
        "size": size,
        "storage_path": storage_relative.as_posix(),
    }
    enb_manager._write_json_atomic(root / "runtime-configs.json", {
        "managed_by": "Wyrd-ENB-RuntimeConfig",
        "schema": 1,
        "game_path": str(game),
        "package_id": package_id,
        "files": files,
    })
    return {"ok": True, "path": relative, "sha256": digest, "size": size}
