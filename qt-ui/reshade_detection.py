"""Read-only ReShade environment inspection for Skyrim SE under Proton.

This module deliberately does not install, remove, download, or modify runtime
files. A detected DLL is reported by path only; ownership/role is not inferred
from its filename.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from proton_runtime import _steam_root_for_game, inspect_proton_build
from steam_prefix import steam_compat_prefix


_HOOK_DLLS = ("d3d11.dll", "dxgi.dll", "d3dcompiler_47.dll")
_RESHADE_MARKERS = ("ReShade.ini", "reshade.ini")


def _inspect_file(path: Path) -> dict[str, Any]:
    try:
        if path.is_symlink():
            return {"path": str(path), "state": "symlink", "safe_to_replace": False}
        if not path.exists():
            return {"path": str(path), "state": "absent", "safe_to_replace": False}
        if not path.is_file():
            return {"path": str(path), "state": "not_regular_file", "safe_to_replace": False}
        stat = path.stat()
        return {
            "path": str(path),
            "state": "present",
            "size_bytes": stat.st_size,
            "safe_to_replace": False,
            "ownership": "unknown",
        }
    except OSError as error:
        return {"path": str(path), "state": "inspection_error", "message": str(error),
                "safe_to_replace": False}


def inspect_reshade_environment(game_path: Path, proton_path: Path) -> dict[str, Any]:
    """Inspect the game directory, selected Proton build and existing AppID prefix."""
    game = Path(game_path).expanduser()
    proton = Path(proton_path).expanduser()
    if game.is_symlink() or not game.is_dir():
        return {"ok": False, "message": "Skyrim game directory is missing or unsafe."}
    if proton.is_symlink() or not proton.is_dir():
        return {"ok": False, "message": "Selected Proton runtime is missing or unsafe."}

    proton_state = inspect_proton_build(proton)
    if not proton_state.get("ok"):
        return {"ok": False, "message": proton_state.get("message", "Proton runtime validation failed."),
                "proton": proton_state}

    try:
        steam_root = _steam_root_for_game(game, Path.home())
        prefix = steam_compat_prefix(steam_root)
        if prefix.is_symlink() or not prefix.is_dir():
            prefix_state = {"state": "missing_or_unsafe", "path": str(prefix)}
        else:
            initialized = (prefix / "pfx/drive_c/users").is_dir()
            prefix_state = {
                "state": "initialized" if initialized else "present_but_uninitialized",
                "path": str(prefix),
            }
    except (OSError, RuntimeError, ValueError) as error:
        prefix_state = {"state": "unresolved", "message": str(error)}

    hooks = [_inspect_file(game / name) for name in _HOOK_DLLS]
    markers = [_inspect_file(game / name) for name in _RESHADE_MARKERS]
    shader_dir = game / "reshade-shaders"
    if shader_dir.is_symlink():
        shader_state = {"path": str(shader_dir), "state": "symlink"}
    elif shader_dir.is_dir():
        shader_state = {"path": str(shader_dir), "state": "present"}
    elif shader_dir.exists():
        shader_state = {"path": str(shader_dir), "state": "not_directory"}
    else:
        shader_state = {"path": str(shader_dir), "state": "absent"}

    return {
        "ok": True,
        "game_path": str(game.resolve()),
        "proton": proton_state,
        "prefix": prefix_state,
        "hook_files": hooks,
        "reshade_markers": markers,
        "shader_directory": shader_state,
        "install_plan": {
            "state": "available_after_user_confirmation",
            "message": (
                "The initial official x64 D3D11 build can add dxgi.dll when that "
                "file is absent. Existing files are never overwritten; runtime "
                "compatibility must be tested by the user after installation."
            ),
            "proposed_changes": ["official ReShade 6.8.0 ReShade64.dll as dxgi.dll"],
        },
        "read_only": True,
    }
