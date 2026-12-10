"""Prepare verified ENB wrapper and opaque user-profile OverlayFS layers."""
from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path, PurePosixPath
from typing import Iterable

import enb_manager


class EnbVirtualLayerError(RuntimeError):
    """An ENB package/profile cannot safely be exposed in the virtual game view."""


_PROTECTED_DESTINATIONS = {"dxgi.dll", "d3dcompiler_47.dll"}


def _relative_destination(value: str) -> str:
    if not isinstance(value, str) or "\\" in value:
        raise EnbVirtualLayerError("ENB virtual-layer paths must use safe POSIX separators.")
    try:
        return enb_manager._safe_relative(value)
    except Exception as error:
        raise EnbVirtualLayerError(str(error)) from error


def _check_physical_destination(game: Path, relative: str) -> None:
    """Refuse to shadow physical targets or traverse symlinks."""
    target = game
    parts = PurePosixPath(relative).parts
    for index, part in enumerate(parts):
        if target.is_symlink():
            raise EnbVirtualLayerError(f"ENB destination parent is a symlink: {target}")
        if not target.exists():
            return
        if not target.is_dir():
            raise EnbVirtualLayerError(f"ENB destination parent is not a directory: {target}")
        try:
            matches = [item.name for item in target.iterdir() if item.name.casefold() == part.casefold()]
        except OSError as error:
            raise EnbVirtualLayerError(f"Could not inspect ENB destination parent {target}: {error}") from error
        if matches and part not in matches:
            raise EnbVirtualLayerError(f"ENB destination has a case-insensitive collision: {matches[0]} conflicts with {part}")
        target = target / part
        if target.is_symlink():
            raise EnbVirtualLayerError(f"ENB destination is a symlink and will not be shadowed: {relative}")
        final = index == len(parts) - 1
        if not final and target.exists() and not target.is_dir():
            raise EnbVirtualLayerError(f"ENB destination parent is not a directory: {target}")
        if final and target.exists():
            raise EnbVirtualLayerError(
                f"An existing physical Skyrim file would be shadowed by ENB: {relative}. "
                "Wyrd leaves existing game files untouched."
            )


def _profile_inventory(profile_path: Path) -> dict[str, dict]:
    """Hash regular files and validate all paths without interpreting file contents."""
    files: dict[str, dict] = {}
    seen: dict[str, tuple[str, str]] = {}
    root = profile_path.resolve(strict=True)
    if profile_path.is_symlink() or not profile_path.is_dir():
        raise EnbVirtualLayerError("The selected ENB profile folder is missing or unsafe.")

    def register(relative_path: str, entry_type: str) -> str:
        relative = _relative_destination(relative_path)
        key = relative.casefold()
        existing = seen.get(key)
        if existing and (existing[0] != relative or existing[1] != entry_type):
            raise EnbVirtualLayerError(
                f"ENB profile contains case-insensitive path/type collisions: {existing[0]} and {relative}"
            )
        seen[key] = (relative, entry_type)
        return relative

    def fail_walk(error):
        raise EnbVirtualLayerError(f"Could not inspect ENB profile directory: {error}")

    for current, directories, filenames in os.walk(root, topdown=True, onerror=fail_walk, followlinks=False):
        current_path = Path(current)
        for name in list(directories):
            child = current_path / name
            if child.is_symlink() or not child.is_dir():
                raise EnbVirtualLayerError(f"ENB profile contains an unsafe directory entry: {child}")
            register(child.relative_to(root).as_posix(), "directory")
        for name in filenames:
            source = current_path / name
            if source.is_symlink():
                raise EnbVirtualLayerError(f"ENB profile contains a symlink: {source.relative_to(root)}")
            try:
                mode = source.lstat().st_mode
            except OSError as error:
                raise EnbVirtualLayerError(f"Could not inspect ENB profile file {source}: {error}") from error
            if not stat.S_ISREG(mode):
                raise EnbVirtualLayerError(f"ENB profile contains a non-regular file: {source.relative_to(root)}")
            relative = register(source.relative_to(root).as_posix(), "file")
            digest = hashlib.sha256()
            try:
                with source.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                files[relative] = {"sha256": digest.hexdigest(), "size": source.stat().st_size}
            except OSError as error:
                raise EnbVirtualLayerError(f"Could not read ENB profile file {relative}: {error}") from error

    file_keys = {path.casefold() for path in files}
    for key in file_keys:
        prefix = key + "/"
        if any(other.startswith(prefix) for other in seen):
            raise EnbVirtualLayerError(f"ENB profile path is both a file and a parent directory: {seen[key][0]}")
    return files

def prepare_enb_virtual_layers(game_path: Path, *, reserved_destinations: Iterable[str] = ()) -> dict:
    """Resolve wrapper, legacy preset and selected opaque profile, low-to-high precedence."""
    try:
        game = enb_manager._game_root(game_path)
        activation = enb_manager._read_activation(game, verify_packages=False)
    except Exception as error:
        raise EnbVirtualLayerError(f"Could not verify Wyrd's ENB activation state: {error}") from error

    selected = []
    wrapper_id = activation.get("wrapper_package_id")
    preset_id = activation.get("preset_package_id")
    profile_id = activation.get("profile_id")
    if (preset_id or profile_id) and not wrapper_id:
        raise EnbVirtualLayerError("An ENB preset/profile is selected without its required wrapper.")

    for package_type, package_id, layer_type in (
        ("wrapper", wrapper_id, "enb-wrapper"),
        ("preset", preset_id, "enb-preset-legacy"),
    ):
        if not package_id:
            continue
        try:
            package = enb_manager._load_package(game, package_id)
        except Exception as error:
            raise EnbVirtualLayerError(f"The active ENB {package_type} package failed verification: {error}") from error
        if package.get("package_type") != package_type:
            raise EnbVirtualLayerError(f"The selected ENB package is not a {package_type} package.")
        payload = Path(package["payload_path"]).resolve(strict=True)
        try:
            payload.relative_to(game)
        except ValueError:
            pass
        else:
            raise EnbVirtualLayerError("ENB package payload must be outside the physical Skyrim directory.")
        files = {}
        for relative, record in sorted(package["files"].items()):
            destination = _relative_destination(relative)
            if destination.casefold() in _PROTECTED_DESTINATIONS:
                raise EnbVirtualLayerError(f"ENB packages may not replace protected hook files: {destination}")
            files[destination] = dict(record)
        selected.append({
            "layer_type": layer_type, "package_id": package_id,
            "package_name": package.get("name", package_id),
            "payload_path": payload, "files": files,
        })

    if profile_id:
        try:
            profile = enb_manager._load_enb_profile(game, profile_id)
            files = _profile_inventory(profile["path"])
        except Exception as error:
            raise EnbVirtualLayerError(f"The active ENB profile failed safety verification: {error}") from error
        if files:
            selected.append({
                "layer_type": "enb-profile", "profile_id": profile_id,
                "profile_name": profile["name"], "package_name": profile["name"],
                "payload_path": profile["path"], "files": files,
            })

    seen = {str(item).casefold(): str(item) for item in reserved_destinations}
    destinations = set()
    required_overlay_files = {}
    for layer in selected:
        for relative, record in layer["files"].items():
            key = relative.casefold()
            if key in seen:
                raise EnbVirtualLayerError(
                    f"ENB destination collides with an existing virtual layer: {relative} (already supplied as {seen[key]})."
                )
            if key in destinations:
                raise EnbVirtualLayerError(f"ENB wrapper/preset/profile destination collision: {relative}")
            destinations.add(key)
            _check_physical_destination(game, relative)
            required_overlay_files[relative] = record["sha256"]
            seen[key] = relative

    return {
        "layers": selected,
        "payload_paths": [item["payload_path"] for item in selected],
        "required_overlay_files": required_overlay_files,
        "layer_types": [item["layer_type"] for item in selected],
        "message": f"Verified {len(selected)} active ENB layer(s) for the next MO2 launch."
        if selected else "No ENB wrapper/profile is selected.",
    }
