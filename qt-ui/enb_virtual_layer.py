"""Build verified immutable ENB lower layers for Wyrd's existing MO2 OverlayFS."""
from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Iterable

import enb_manager


class EnbVirtualLayerError(RuntimeError):
    """An ENB package cannot safely be exposed in the virtual game view."""


_PROTECTED_DESTINATIONS = {"dxgi.dll", "d3dcompiler_47.dll"}


def _relative_destination(value: str) -> str:
    try:
        return enb_manager._safe_relative(value)
    except Exception as error:
        raise EnbVirtualLayerError(str(error)) from error


def _check_physical_destination(game: Path, relative: str) -> None:
    """Refuse to shadow any existing physical target or traverse a symlink."""
    target = game
    parts = PurePosixPath(relative).parts
    for index, part in enumerate(parts):
        if target.is_symlink():
            raise EnbVirtualLayerError(f"ENB destination parent is a symlink: {target}")
        if not target.exists():
            # Once a parent is absent, none of the remaining path can exist.
            return
        if not target.is_dir():
            raise EnbVirtualLayerError(f"ENB destination parent is not a directory: {target}")
        try:
            matches = [item.name for item in target.iterdir() if item.name.casefold() == part.casefold()]
        except OSError as error:
            raise EnbVirtualLayerError(f"Could not inspect ENB destination parent {target}: {error}") from error
        if matches and part not in matches:
            raise EnbVirtualLayerError(
                f"ENB destination has a case-insensitive collision: {matches[0]} conflicts with {part}"
            )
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


def prepare_enb_virtual_layers(
    game_path: Path,
    *,
    reserved_destinations: Iterable[str] = (),
) -> dict:
    """Resolve the active Wyrd wrapper and preset to immutable verified payloads.

    The returned layers are in low-to-high precedence order: wrapper, then
    preset. The caller prepends SKSE when present. No file is copied into,
    removed from or modified inside the physical Skyrim directory.
    """
    try:
        game = enb_manager._game_root(game_path)
        # Revalidate the complete managed storage path, including all parent
        # components, before reading package and activation records.
        enb_manager._packages_root(game, create=True)
        activation = enb_manager._read_activation(game, verify_packages=False)
    except Exception as error:
        raise EnbVirtualLayerError(f"Could not verify Wyrd's ENB activation state: {error}") from error

    selected = []
    wrapper_id = activation.get("wrapper_package_id")
    preset_id = activation.get("preset_package_id")
    if preset_id and not wrapper_id:
        raise EnbVirtualLayerError("An ENB preset is selected without its required wrapper.")

    for package_type, package_id, layer_type in (
        ("wrapper", wrapper_id, "enb-wrapper"),
        ("preset", preset_id, "enb-preset"),
    ):
        if not package_id:
            continue
        try:
            package = enb_manager._load_package(game, package_id)
        except Exception as error:
            raise EnbVirtualLayerError(
                f"The active ENB {package_type} package failed verification: {error}"
            ) from error
        if package.get("package_type") != package_type:
            raise EnbVirtualLayerError(
                f"The selected ENB package is not a {package_type} package."
            )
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
            key = destination.casefold()
            if key in _PROTECTED_DESTINATIONS:
                raise EnbVirtualLayerError(f"ENB packages may not replace protected hook files: {destination}")
            files[destination] = dict(record)
        selected.append({
            "layer_type": layer_type,
            "package_type": package_type,
            "package_id": package_id,
            "package_name": package.get("name", package_id),
            "payload_path": payload,
            "files": files,
        })

    seen = {str(item).casefold(): str(item) for item in reserved_destinations}
    package_destinations = set()
    required_overlay_files = {}
    for layer in selected:
        for relative, record in layer["files"].items():
            key = relative.casefold()
            if key in seen:
                raise EnbVirtualLayerError(
                    f"ENB destination collides with an existing virtual layer: {relative} "
                    f"(already supplied as {seen[key]})."
                )
            if key in package_destinations:
                raise EnbVirtualLayerError(f"ENB wrapper/preset destination collision: {relative}")
            package_destinations.add(key)
            _check_physical_destination(game, relative)
            required_overlay_files[relative] = record["sha256"]
            seen[key] = relative

    return {
        "layers": selected,
        "payload_paths": [item["payload_path"] for item in selected],
        "required_overlay_files": required_overlay_files,
        "layer_types": [item["layer_type"] for item in selected],
        "message": (
            f"Verified {len(selected)} active ENB layer(s) for the next MO2 launch."
            if selected else "No ENB packages are selected."
        ),
    }
