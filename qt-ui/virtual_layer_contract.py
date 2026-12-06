"""Common verification contract for Wyrd's immutable virtual mod layers.

SKSE keeps its existing specialised manifest verifier. ENB packages use the
common Wyrd-VirtualLayer manifest, and both are adapted to the same ordered
layer-stack interface before a launch session is created.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from pathlib import Path, PurePosixPath
from typing import Iterable


class VirtualLayerContractError(RuntimeError):
    """A virtual layer failed identity, path, inventory, or hash verification."""


_ENB_DLL_ALLOWLIST = {"d3d11.dll", "d3dcompiler_46e.dll"}
_LAYER_ORDER = {"skse": 0, "enb-binaries": 1, "enb-setups": 2}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(descriptor, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_payload(value: Path | str) -> Path:
    payload = Path(value).expanduser()
    if payload.is_symlink() or not payload.is_dir() or payload.name != "payload":
        raise VirtualLayerContractError(
            "A virtual layer must point to its regular payload/ directory."
        )
    absolute = payload.absolute()
    current = Path(absolute.anchor)
    for component in absolute.parts[1:]:
        current = current / component
        if current.is_symlink():
            raise VirtualLayerContractError(
                f"A virtual layer path contains a symlink: {current}"
            )
    try:
        return payload.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise VirtualLayerContractError(
            f"The virtual layer payload could not be resolved safely: {error}"
        ) from error


def _safe_relative(raw: object) -> str:
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise VirtualLayerContractError("A virtual layer contains an invalid relative path.")
    if raw.startswith("/") or "\\" in raw or ":" in raw:
        raise VirtualLayerContractError(f"Unsafe virtual-layer path: {raw!r}")
    if any(ord(character) < 32 for character in raw):
        raise VirtualLayerContractError(f"Control characters are not allowed in virtual-layer paths: {raw!r}")
    parts = raw.split("/")
    reserved = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    for part in parts:
        stem = part.split(".", 1)[0].upper()
        if (
            part in {"", ".", ".."}
            or part.rstrip(" .") != part
            or any(character in part for character in '<>:"|?*')
            or stem in reserved
            or re.fullmatch(r"(?:COM|LPT)[1-9]", stem)
        ):
            raise VirtualLayerContractError(f"Unsafe virtual-layer path: {raw!r}")
    normal = PurePosixPath(*parts).as_posix()
    if normal != raw:
        raise VirtualLayerContractError(f"Non-canonical virtual-layer path: {raw!r}")
    return normal


def _verify_generic_enb_layer(
    payload: Path,
    manifest: dict,
    expected_game_path: Path | str | None,
) -> dict:
    if manifest.get("schema") != 1 or manifest.get("managed_by") != "Wyrd-VirtualLayer":
        raise VirtualLayerContractError("The virtual layer has an unsupported ownership manifest.")
    layer_type = manifest.get("layer_type")
    if layer_type not in {"enb-binaries", "enb-setups"}:
        raise VirtualLayerContractError(f"Unsupported virtual layer type: {layer_type!r}")

    source_game_path = manifest.get("source_game_path")
    source_package_id = manifest.get("source_package_id")
    archive_sha256 = manifest.get("source_archive_sha256")
    layer_id = manifest.get("layer_id")
    if not isinstance(source_game_path, str) or not source_game_path:
        raise VirtualLayerContractError("The virtual layer is missing its source game identity.")
    if not isinstance(source_package_id, str) or not re.fullmatch(r"[a-f0-9]{32}", source_package_id):
        raise VirtualLayerContractError("The virtual layer has an invalid source package identifier.")
    if archive_sha256 is not None and (
        not isinstance(archive_sha256, str)
        or not re.fullmatch(r"[a-f0-9]{64}", archive_sha256)
    ):
        raise VirtualLayerContractError("The virtual layer has an invalid source archive digest.")
    try:
        source_game = Path(source_game_path).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise VirtualLayerContractError("The virtual layer source game directory is missing or unsafe.") from error
    if expected_game_path is not None:
        try:
            expected_game = Path(expected_game_path).expanduser().resolve(strict=True)
        except (OSError, RuntimeError) as error:
            raise VirtualLayerContractError("The expected Skyrim game directory is missing or unsafe.") from error
        if source_game != expected_game:
            raise VirtualLayerContractError("The virtual layer belongs to a different Skyrim game directory.")

    raw_files = manifest.get("files")
    if not isinstance(raw_files, dict) or not raw_files:
        raise VirtualLayerContractError("The virtual layer manifest contains no file records.")
    if not isinstance(layer_id, str) or not re.fullmatch(r"[a-f0-9]{64}", layer_id):
        raise VirtualLayerContractError("The virtual layer has an invalid content identifier.")

    verified_files: dict[str, dict] = {}
    casefolded: dict[str, str] = {}
    for raw_relative, raw_record in sorted(raw_files.items()):
        relative = _safe_relative(raw_relative)
        key = relative.casefold()
        if key in casefolded:
            raise VirtualLayerContractError(
                f"The virtual layer contains a case-colliding path: {casefolded[key]} and {relative}."
            )
        casefolded[key] = relative
        if not isinstance(raw_record, dict):
            raise VirtualLayerContractError(f"Invalid integrity record for {relative}.")
        expected_hash = raw_record.get("sha256")
        expected_size = raw_record.get("size")
        if (
            not isinstance(expected_hash, str)
            or not re.fullmatch(r"[a-f0-9]{64}", expected_hash)
            or not isinstance(expected_size, int)
            or isinstance(expected_size, bool)
            or expected_size < 0
        ):
            raise VirtualLayerContractError(f"Invalid hash or size record for {relative}.")

        if layer_type == "enb-binaries":
            if "/" in relative or relative.casefold() not in _ENB_DLL_ALLOWLIST:
                raise VirtualLayerContractError(f"Unexpected ENB binary target: {relative}")
        elif relative.casefold().endswith(".dll"):
            raise VirtualLayerContractError(
                f"ENB setup layers may not contain DLL files: {relative}"
            )

        target = payload.joinpath(*PurePosixPath(relative).parts)
        try:
            target_stat = target.lstat()
        except OSError as error:
            raise VirtualLayerContractError(f"A virtual layer file is missing: {relative}") from error
        if not stat.S_ISREG(target_stat.st_mode):
            raise VirtualLayerContractError(f"A virtual layer file is not a regular file: {relative}")
        try:
            target.resolve(strict=True).relative_to(payload)
        except (OSError, RuntimeError, ValueError) as error:
            raise VirtualLayerContractError(f"A virtual layer file escapes its payload: {relative}") from error
        if target_stat.st_size != expected_size or _sha256_file(target) != expected_hash:
            raise VirtualLayerContractError(f"A virtual layer file failed hash/size verification: {relative}")
        verified_files[relative] = {"sha256": expected_hash, "size": expected_size}

    actual_files: set[str] = set()
    actual_directories: set[str] = set()
    for entry in payload.rglob("*"):
        try:
            mode = entry.lstat().st_mode
        except OSError as error:
            raise VirtualLayerContractError(f"Could not inspect a virtual layer entry: {entry}") from error
        if stat.S_ISLNK(mode):
            raise VirtualLayerContractError(
                f"The virtual layer contains a symlink: {entry.relative_to(payload).as_posix()}"
            )
        relative = entry.relative_to(payload).as_posix()
        if stat.S_ISDIR(mode):
            actual_directories.add(relative)
        elif stat.S_ISREG(mode):
            actual_files.add(relative)
        else:
            raise VirtualLayerContractError(
                f"The virtual layer contains a special file: {relative}"
            )

    expected_directories = set()
    for relative in verified_files:
        parts = PurePosixPath(relative).parts
        for index in range(1, len(parts)):
            expected_directories.add("/".join(parts[:index]))
    if actual_files != set(verified_files) or actual_directories != expected_directories:
        extra = sorted(actual_files - set(verified_files))
        missing = sorted(set(verified_files) - actual_files)
        unexpected_dirs = sorted(actual_directories - expected_directories)
        detail = []
        if extra:
            detail.append("unrecorded files: " + ", ".join(extra[:6]))
        if missing:
            detail.append("missing files: " + ", ".join(missing[:6]))
        if unexpected_dirs:
            detail.append("unrecorded directories: " + ", ".join(unexpected_dirs[:6]))
        raise VirtualLayerContractError(
            "The virtual layer inventory does not match its manifest"
            + (": " + "; ".join(detail) if detail else ".")
        )

    fingerprint = {
        "source_game_path": str(source_game),
        "layer_type": layer_type,
        "source_package_id": source_package_id,
        "source_archive_sha256": archive_sha256,
        "files": verified_files,
    }
    canonical = json.dumps(fingerprint, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if hashlib.sha256(canonical).hexdigest() != layer_id:
        raise VirtualLayerContractError("The virtual layer content identifier does not match its manifest.")

    return {
        "payload_path": str(payload),
        "layer_id": layer_id,
        "layer_type": layer_type,
        "source_game_path": str(source_game),
        "source_package_id": source_package_id,
        "package_name": str(manifest.get("package_name") or "ENB package"),
        "file_count": len(verified_files),
        "files": verified_files,
    }


def verify_virtual_layer(
    value: Path | str,
    *,
    expected_game_path: Path | str | None = None,
) -> dict:
    """Verify one SKSE or ENB payload and return the common layer description."""
    payload = _safe_payload(value)
    manifest_path = payload.parent / "layer.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise VirtualLayerContractError("The virtual layer is missing its adjacent layer.json manifest.")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise VirtualLayerContractError(f"The virtual layer manifest could not be read: {error}") from error
    if not isinstance(manifest, dict):
        raise VirtualLayerContractError("The virtual layer manifest is not an object.")

    owner = manifest.get("managed_by")
    if owner == "Wyrd-SKSE-VirtualLayer":
        # Preserve the exact existing SKSE verifier and adapt its result;
        # no SKSE manifest, extraction, or removal semantics are rewritten.
        from virtual_deployment import _load_verified_skse_virtual_layer

        try:
            info = _load_verified_skse_virtual_layer(payload)
            source_game = Path(manifest.get("source_game_path", "")).expanduser().resolve(strict=True)
        except Exception as error:
            raise VirtualLayerContractError(f"The existing SKSE layer verification failed: {error}") from error
        if expected_game_path is not None:
            expected_game = Path(expected_game_path).expanduser().resolve(strict=True)
            if source_game != expected_game:
                raise VirtualLayerContractError("The SKSE layer belongs to a different Skyrim game directory.")
        return {
            **info,
            "layer_type": "skse",
            "source_game_path": str(source_game),
        }
    if owner == "Wyrd-VirtualLayer":
        return _verify_generic_enb_layer(payload, manifest, expected_game_path)
    raise VirtualLayerContractError("The directory is not a recognised Wyrd virtual layer.")


def verify_virtual_layer_stack(
    layer_payloads_low_to_high: Iterable[Path | str],
    *,
    expected_game_path: Path | str,
) -> dict:
    """Verify ordered SKSE/ENB lower layers for one merged game view.

    Order is fixed as SKSE, ENB binaries, then ENB setup. Any destination
    collision between independently supplied layers is rejected; optional
    ENB components should be resolved into a profile before layer creation.
    """
    layers = [
        verify_virtual_layer(path, expected_game_path=expected_game_path)
        for path in layer_payloads_low_to_high
    ]
    previous_rank = -1
    seen_ids: set[str] = set()
    winners: dict[str, tuple[str, str, dict]] = {}
    required_files: dict[str, str] = {}
    for layer in layers:
        rank = _LAYER_ORDER.get(layer["layer_type"])
        if rank is None or rank < previous_rank:
            raise VirtualLayerContractError(
                "Virtual layers must be ordered SKSE, ENB binaries, then ENB setup."
            )
        previous_rank = rank
        if layer["layer_id"] in seen_ids:
            raise VirtualLayerContractError("The same virtual layer was supplied more than once.")
        seen_ids.add(layer["layer_id"])
        for relative, record in layer["files"].items():
            key = relative.casefold()
            previous = winners.get(key)
            if previous is not None:
                raise VirtualLayerContractError(
                    f"Virtual layer destination collision at {relative}: "
                    f"{previous[0]} and {layer['layer_type']}. Resolve it before creating the session."
                )
            winners[key] = (layer["layer_type"], relative, record)
            required_files[relative] = record["sha256"]

    return {
        "ok": True,
        "layers": layers,
        "layer_types": [layer["layer_type"] for layer in layers],
        "payload_paths": [layer["payload_path"] for layer in layers],
        "required_overlay_files": required_files,
        "file_count": len(required_files),
        "game_files_changed": False,
    }
