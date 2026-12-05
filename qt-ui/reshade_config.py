"""Safe, non-destructive ReShade search-path configuration for Skyrim."""
from __future__ import annotations

import hashlib
import os
import stat
import tempfile
from pathlib import Path

from reshade_shaders import _game_root, _shader_inventory

EFFECT_PATH = r".\reshade-shaders\Shaders\**"
TEXTURE_PATH = r".\reshade-shaders\Textures\**"
CONFIG_NAME = "ReShade.ini"


def _path_key(value: str) -> str:
    return value.strip().strip('"').replace("/", "\\").rstrip("\\").casefold()


def _read_search_paths(lines: list[str]) -> dict[str, list[str]]:
    result = {"effectsearchpaths": [], "texturesearchpaths": []}
    section = ""
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip().casefold()
            continue
        if section != "general" or "=" not in stripped or stripped.startswith((";", "#")):
            continue
        key, value = stripped.split("=", 1)
        key = key.strip().casefold()
        if key in result:
            result[key].extend(item.strip().strip('"') for item in value.split(",") if item.strip())
    return result


def inspect_reshade_search_paths(game_path: Path) -> dict:
    try:
        game = _game_root(game_path)
        config = game / CONFIG_NAME
        inventory = _shader_inventory(game / "reshade-shaders")
        if config.is_symlink():
            return {"state": "blocked", "message": "ReShade.ini is a symlink; Wyrd will not edit it.", **inventory}
        if config.exists() and not config.is_file():
            return {"state": "blocked", "message": "ReShade.ini is not a regular file; Wyrd will not edit it.", **inventory}
        lines = config.read_text(encoding="utf-8-sig", errors="replace").splitlines() if config.is_file() else []
        paths = _read_search_paths(lines)
        effect_ok = any(_path_key(value) == _path_key(EFFECT_PATH) for value in paths["effectsearchpaths"])
        texture_ok = any(_path_key(value) == _path_key(TEXTURE_PATH) for value in paths["texturesearchpaths"])
        return {
            "state": "configured" if effect_ok and texture_ok else "needs_configuration",
            "config_path": str(config),
            "effect_configured": effect_ok,
            "texture_configured": texture_ok,
            "message": "ReShade shader search paths are configured." if effect_ok and texture_ok
                       else "ReShade is not configured to search Wyrd's default shader folders.",
            **inventory,
        }
    except (OSError, ValueError) as error:
        return {"state": "error", "message": str(error)}


def configure_reshade_search_paths(game_path: Path) -> dict:
    """Append default shader paths to [GENERAL] without replacing any existing values."""
    temporary: Path | None = None
    try:
        game = _game_root(game_path)
        shader_root = game / "reshade-shaders"
        if shader_root.is_symlink() or not shader_root.is_dir():
            raise ValueError("The reshade-shaders folder is missing or unsafe. Install or locate shaders first.")
        inventory = _shader_inventory(shader_root)
        if inventory["effect_count"] < 1:
            raise ValueError("No .fx effect files were found under reshade-shaders. The folder may be empty or incomplete.")

        config = game / CONFIG_NAME
        if config.is_symlink() or (config.exists() and not config.is_file()):
            raise ValueError("ReShade.ini is not a regular file; Wyrd will not edit it.")

        original_bytes = config.read_bytes() if config.is_file() else b""
        original_hash = hashlib.sha256(original_bytes).hexdigest()
        text = original_bytes.decode("utf-8-sig", errors="replace")
        had_bom = original_bytes.startswith(b"\xef\xbb\xbf")
        newline = "\r\n" if "\r\n" in text else "\n"
        lines = text.splitlines()
        section_ranges = []
        section = ""
        general_start = None
        general_end = None
        for index, line in enumerate(lines):
            stripped = line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                if section == "general" and general_end is None:
                    general_end = index
                section = stripped[1:-1].strip().casefold()
                if section == "general" and general_start is None:
                    general_start = index
        if general_start is not None and general_end is None:
            general_end = len(lines)

        additions = {
            "effectsearchpaths": EFFECT_PATH,
            "texturesearchpaths": TEXTURE_PATH,
        }
        changed = False
        if general_start is None:
            if lines and lines[-1].strip():
                lines.append("")
            lines.extend(["[GENERAL]", f"EffectSearchPaths={EFFECT_PATH}",
                          f"TextureSearchPaths={TEXTURE_PATH}"])
            changed = True
        else:
            general_lines = lines[general_start + 1:general_end]
            existing = _read_search_paths(lines)
            insertions = []
            for key, value in additions.items():
                if not any(_path_key(item) == _path_key(value) for item in existing[key]):
                    display_key = "EffectSearchPaths" if key == "effectsearchpaths" else "TextureSearchPaths"
                    current = next((line.split("=", 1)[1].strip() for line in general_lines
                                    if "=" in line and line.split("=", 1)[0].strip().casefold() == key), None)
                    if current is not None:
                        updated = current.rstrip().rstrip(",") + "," + value
                        replaced = False
                        for index in range(general_start + 1, general_end):
                            line = lines[index]
                            if "=" in line and line.split("=", 1)[0].strip().casefold() == key:
                                lines[index] = f"{line.split('=', 1)[0]}={updated}"
                                replaced = True
                                break
                        if replaced:
                            changed = True
                    else:
                        insertions.append(f"{display_key}={value}")
            if insertions:
                lines[general_end:general_end] = insertions
                changed = True

        if not changed:
            return {
                "ok": True, "changed": False,
                "message": "ReShade shader search paths are already configured.",
                "config_path": str(config), **inventory,
            }

        output = newline.join(lines).rstrip("\r\n") + newline
        payload = (("\ufeff" if had_bom else "") + output).encode("utf-8")
        fd, temp_name = tempfile.mkstemp(prefix=".reshade-config-", dir=str(game))
        temporary = Path(temp_name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            if config.exists():
                current_bytes = config.read_bytes()
                if hashlib.sha256(current_bytes).hexdigest() != original_hash:
                    raise ValueError("ReShade.ini changed while Wyrd was preparing the update; no change was applied.")
                os.chmod(temporary, stat.S_IMODE(config.stat().st_mode))
                os.replace(temporary, config)
            else:
                # A hard link creates the new config only if another process
                # has not created it after our initial check.
                os.link(temporary, config, follow_symlinks=False)
                temporary.unlink()
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
                temporary = None

        return {
            "ok": True, "changed": True,
            "message": (
                "Configured ReShade to search reshade-shaders/Shaders and "
                "reshade-shaders/Textures. Return to ReShade Home and press Reload."
            ),
            "config_path": str(config), **inventory,
        }
    except (OSError, ValueError) as error:
        return {"ok": False, "message": f"Could not configure ReShade search paths safely: {error}"}
