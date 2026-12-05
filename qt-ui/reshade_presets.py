"""Safe ReShade preset packages with dependency and effect-file inspection."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Callable

from proton_runtime import managed_paths
from reshade_shaders import preset_library_path

MANIFEST = "wyrd-preset.json"
MAX_ARCHIVE = 100 * 1024 * 1024
MAX_EXPANDED = 384 * 1024 * 1024
MAX_FILES = 8000
ALLOWED = {".ini", ".fx", ".fxh", ".png", ".jpg", ".jpeg", ".bmp", ".dds",
           ".tga", ".tif", ".tiff", ".hdr", ".cube", ".lut", ".txt", ".md", ".json"}
BLOCKED = {".exe", ".dll", ".asi", ".addon", ".addon32", ".addon64", ".bat",
           ".cmd", ".com", ".scr", ".ps1", ".sh", ".so", ".dylib", ".msi"}


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _packages_root() -> Path:
    library = preset_library_path()
    root = library / "packages"
    if library.is_symlink() or root.is_symlink():
        raise OSError("Wyrd preset package directory is a symlink.")
    root.mkdir(parents=True, exist_ok=True)
    return root


def _game_root(path: Path) -> Path:
    game = Path(path).expanduser()
    if game.is_symlink() or not game.is_dir():
        raise ValueError("Skyrim game directory is missing or unsafe.")
    game = game.resolve(strict=True)
    exe = game / "SkyrimSE.exe"
    if exe.is_symlink() or not exe.is_file():
        raise ValueError("SkyrimSE.exe was not found in the selected game directory.")
    return game


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")
    return (slug or "reshade-preset")[:48]


def _values(value) -> list[str]:
    if value is None:
        return []
    source = value if isinstance(value, (list, tuple)) else re.split(r"[,;\n]", str(value))
    output = []
    for item in source:
        value = str(item).strip()
        if value and value not in output:
            output.append(value[:160])
    return output[:40]


def _metadata(value: dict | None, default_name: str) -> dict:
    value = value if isinstance(value, dict) else {}
    source_url = str(value.get("source_url", "")).strip()
    if source_url and not source_url.startswith("https://"):
        raise ValueError("Preset source links must use HTTPS.")
    return {
        "name": (str(value.get("name") or default_name).strip() or default_name)[:120],
        "source_url": source_url[:500],
        "requires_community_shaders": bool(value.get("requires_community_shaders")),
        "weather_mods": _values(value.get("weather_mods")),
        "community_shaders_features": _values(value.get("community_shaders_features")),
        "notes": str(value.get("notes", "")).strip()[:1000],
    }


def _notify_progress(callback: Callable[[str], None] | None, message: str) -> None:
    if callback is None:
        return
    try:
        callback(message)
    except Exception:
        pass


def _extract(
    source: Path,
    staging: Path,
    progress_callback: Callable[[str], None] | None = None,
) -> tuple[str, dict[str, str]]:
    tracked: dict[str, str] = {}
    if source.suffix.lower() == ".ini":
        _notify_progress(progress_callback, "Copying the selected ReShade preset…")
        target = staging / source.name
        shutil.copy2(source, target)
        tracked[target.name] = _hash(target)
        return target.name, tracked
    if source.suffix.lower() != ".zip":
        raise ValueError("Choose a ReShade .ini preset or ZIP preset bundle.")
    if source.stat().st_size > MAX_ARCHIVE:
        raise ValueError("Preset archive exceeds the 100 MB limit.")

    presets = []
    expanded = 0
    _notify_progress(progress_callback, "Inspecting the preset ZIP archive…")
    with zipfile.ZipFile(source) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_FILES:
            raise ValueError("Preset archive contains too many entries.")
        for index, entry in enumerate(entries, start=1):
            if index == 1 or index % 100 == 0:
                _notify_progress(
                    progress_callback,
                    f"Extracting preset assets… {index} of {len(entries)} archive entries",
                )
            raw = entry.filename.replace("\\", "/")
            parts = PurePosixPath(raw).parts
            if not parts or raw.startswith("/") or any(p in {"", ".", ".."} for p in parts):
                raise ValueError("Preset archive contains an unsafe path.")
            if entry.is_dir():
                continue
            if ((entry.external_attr >> 16) & 0o170000) == 0o120000:
                raise ValueError("Preset archive contains a symbolic link.")
            suffix = Path(parts[-1]).suffix.lower()
            if suffix in BLOCKED:
                raise ValueError(f"Preset archive contains a blocked executable: {parts[-1]}")
            if parts[-1].casefold() == MANIFEST.casefold():
                raise ValueError("Preset bundle contains Wyrd's reserved ownership-manifest filename.")
            if suffix not in ALLOWED:
                if parts[-1] in {".DS_Store", "Thumbs.db"} or "__MACOSX" in parts:
                    continue
                raise ValueError(f"Preset bundle contains an unsupported asset: {parts[-1]}")
            expanded += entry.file_size
            if expanded > MAX_EXPANDED:
                raise ValueError("Preset archive expands beyond the 384 MB limit.")
            relative = PurePosixPath(*parts)
            target = staging.joinpath(*relative.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            actual_size = 0
            with archive.open(entry) as input_stream, target.open("xb") as output_stream:
                while True:
                    chunk = input_stream.read(1024 * 1024)
                    if not chunk:
                        break
                    actual_size += len(chunk)
                    if actual_size > entry.file_size or actual_size + expanded - entry.file_size > MAX_EXPANDED:
                        raise ValueError("Preset archive expands beyond the declared safety limit.")
                    output_stream.write(chunk)
                    digest.update(chunk)
            if actual_size != entry.file_size:
                raise ValueError("Preset archive entry size did not match its declared size.")
            tracked[relative.as_posix()] = digest.hexdigest()
            if suffix == ".ini":
                presets.append(relative.as_posix())
    if len(presets) != 1:
        raise ValueError("A ZIP bundle must contain exactly one .ini preset.")
    return presets[0], tracked


def import_preset_package(
    source_path: Path,
    metadata: dict | None = None,
    progress_callback: Callable[[str], None] | None = None,
) -> dict:
    """Import an .ini or a ZIP bundle without writing into the game directory."""
    staging = None
    try:
        _notify_progress(progress_callback, "Checking the selected preset package…")
        source = Path(source_path).expanduser()
        if source.is_symlink() or not source.is_file():
            raise ValueError("Selected preset file is missing or is a symlink.")
        if source.suffix.lower() not in {".ini", ".zip"}:
            raise ValueError("Choose a ReShade .ini preset or ZIP preset bundle.")
        root = _packages_root()
        staging = Path(tempfile.mkdtemp(prefix=".preset-import-", dir=str(root)))
        preset_relative, files = _extract(source, staging, progress_callback=progress_callback)
        details = _metadata(metadata, Path(preset_relative).stem)
        package_id = (
            f"{_slug(details['name'])}-"
            f"{hashlib.sha256((details['name'] + _hash(staging / preset_relative)).encode()).hexdigest()[:8]}"
        )
        destination = root / package_id

        # The original import dialog may have used a friendly display name
        # different from the source filename. On re-import, the default name
        # becomes the filename stem. Match one unverified Wyrd package by the
        # recorded preset INI hash, filename and complete asset-name set so a
        # repair still targets the original package instead of creating a
        # second entry. Ambiguous matches are deliberately not guessed.
        if not destination.exists():
            source_preset_hash = files.get(preset_relative)
            source_asset_names = sorted(
                PurePosixPath(relative).name.casefold() for relative in files
            )
            repair_candidates = []
            for candidate in root.iterdir():
                if candidate.name.startswith(".") or candidate.is_symlink() or not candidate.is_dir():
                    continue
                candidate_manifest = _manifest(candidate)
                if not candidate_manifest:
                    continue
                old_preset_relative = candidate_manifest.get("preset_file")
                old_files = candidate_manifest.get("files")
                if (
                    not isinstance(old_preset_relative, str)
                    or not isinstance(old_files, dict)
                    or old_files.get(old_preset_relative) != source_preset_hash
                    or PurePosixPath(old_preset_relative).name.casefold()
                        != PurePosixPath(preset_relative).name.casefold()
                ):
                    continue
                old_asset_names = sorted(
                    PurePosixPath(relative).name.casefold()
                    for relative in old_files if isinstance(relative, str)
                )
                if old_asset_names != source_asset_names:
                    continue
                existing_verified, _ = _verify(candidate, candidate_manifest)
                if not existing_verified:
                    repair_candidates.append((candidate, candidate_manifest))
            if len(repair_candidates) == 1:
                candidate, candidate_manifest = repair_candidates[0]
                destination = candidate
                package_id = candidate.name
                details["name"] = str(candidate_manifest.get("name") or details["name"])
        existing_backup = None
        if destination.is_symlink():
            raise ValueError("A preset package path is a symlink; Wyrd will not replace it.")
        if destination.exists():
            if not destination.is_dir():
                raise ValueError("A non-directory item already uses this preset package name.")
            existing_manifest = _manifest(destination)
            if (
                not existing_manifest
                or existing_manifest.get("name") != details["name"]
                or not isinstance(existing_manifest.get("files"), dict)
                or not isinstance(existing_manifest.get("preset_file"), str)
                or existing_manifest.get("package_id") != package_id
            ):
                raise ValueError(
                    "A package with this ID exists but its Wyrd ownership record is invalid. "
                    "It was left untouched; choose a different preset name or inspect the package manually."
                )
            existing_verified, _existing_message = _verify(destination, existing_manifest)
            package_contents_match = (
                existing_manifest.get("preset_file") == preset_relative
                and existing_manifest.get("files") == files
                and all(existing_manifest.get(key) == value for key, value in details.items())
            )
            if existing_verified and package_contents_match:
                shutil.rmtree(staging)
                staging = None
                return {
                    "ok": True,
                    "already_imported": True,
                    "package_id": package_id,
                    "name": details["name"],
                    "package_path": str(destination),
                    "preset_path": str(destination / str(existing_manifest["preset_file"])),
                    "file_count": len(existing_manifest["files"]),
                    "message": f"{details['name']} is already imported and its package files are verified.",
                }

        manifest = {"schema_version": 1, "package_id": package_id,
                    "preset_file": preset_relative, "files": files, **details}
        _notify_progress(progress_callback, "Saving the verified preset package into Wyrd's library…")
        with (staging / MANIFEST).open("x", encoding="utf-8") as stream:
            json.dump(manifest, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())

        # Re-importing the same preset ID may repair a missing/modified INI or
        # asset. Preserve the previous damaged package by an atomic rename;
        # never delete it as part of a repair.
        if destination.exists():
            existing_backup = root / f".{package_id}.recovery-{os.urandom(8).hex()}"
            os.rename(destination, existing_backup)
        try:
            os.rename(staging, destination)
            staging = None
        except OSError:
            if existing_backup is not None and existing_backup.exists() and not destination.exists():
                os.rename(existing_backup, destination)
                existing_backup = None
            raise

        message = f"Imported {details['name']} as a managed preset package ({len(files)} files)."
        if existing_backup is not None:
            message += (
                "\n\nThe previous damaged package was preserved for recovery at: "
                + str(existing_backup)
            )
        return {"ok": True, "package_id": package_id, "name": details["name"],
                "package_path": str(destination), "preset_path": str(destination / preset_relative),
                "file_count": len(files), "repaired_existing": existing_backup is not None,
                "recovery_path": str(existing_backup) if existing_backup is not None else None,
                "message": message}
    except (OSError, ValueError, RuntimeError, NotImplementedError, zipfile.BadZipFile) as error:
        return {"ok": False, "message": f"Preset import failed safely: {error}"}
    finally:
        if staging is not None and staging.exists() and not staging.is_symlink():
            shutil.rmtree(staging, ignore_errors=True)


def _manifest(package: Path) -> dict | None:
    path = package / MANIFEST
    if package.is_symlink() or path.is_symlink() or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema_version") != 1 or data.get("package_id") != package.name:
        return None
    return data


def _tracked(package: Path, relative: str) -> Path:
    parts = PurePosixPath(relative).parts
    if not parts or PurePosixPath(relative).is_absolute() or any(p in {"", ".", ".."} for p in parts):
        raise ValueError("Preset manifest contains an unsafe path.")
    current = package
    for part in parts[:-1]:
        current = current / part
        if current.is_symlink() or not current.is_dir():
            raise ValueError("Preset package contains an unsafe or missing directory.")
    target = current / parts[-1]
    if target.is_symlink():
        raise ValueError("Preset package contains a symlink; files were left untouched.")
    return target


def _verify(package: Path, manifest: dict) -> tuple[bool, str]:
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        return False, "Package ownership manifest is empty or invalid."
    for relative, expected in files.items():
        try:
            target = _tracked(package, relative)
            if not target.is_file() or _hash(target) != expected:
                return False, f"Package file changed or is missing: {relative}"
        except (OSError, ValueError) as error:
            return False, str(error)
    return True, "All package files match their recorded SHA-256 hashes."


def _parse_ini(path: Path) -> tuple[set[tuple[str, str]], bool]:
    in_general = False
    values = {}
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith((";", "#")):
            continue
        if line.startswith("[") and line.endswith("]"):
            in_general = line[1:-1].strip().casefold() == "general"
            continue
        if in_general and "=" in line:
            key, value = line.split("=", 1)
            key = key.strip().casefold()
            if key in {"techniques", "techniquesorting"}:
                values[key] = value
    raw = values.get("techniques") or values.get("techniquesorting", "")
    pairs = set()
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        if "@" in item:
            technique, effect = item.split("@", 1)
            effect = Path(effect.strip().strip('"')).name.casefold()
            technique = technique.strip()
            if technique and effect.endswith(".fx"):
                pairs.add((technique, effect))
        else:
            # ReShade's normal Techniques list commonly stores technique
            # identifiers only. Resolve these against declarations in .fx files.
            technique = item.strip().strip('"')
            if technique:
                pairs.add((technique, ""))
    return pairs, bool(values.get("techniques"))


def _fx_index(roots: list[Path]) -> dict[str, list[Path]]:
    index: dict[str, list[Path]] = {}
    visited = set()
    for root in roots:
        if root.is_symlink() or not root.is_dir():
            continue
        for path in root.rglob("*"):
            if path.suffix.casefold() != ".fx" or path.is_symlink() or not path.is_file():
                continue
            try:
                resolved = path.resolve(strict=True)
            except OSError:
                continue
            if resolved in visited:
                continue
            visited.add(resolved)
            index.setdefault(path.name.casefold(), []).append(path)
    return index


def analyze_preset_package(game_path: Path, package_id: str) -> dict:
    """Check active techniques, their .fx files, includes, textures and declared mod needs."""
    try:
        game = _game_root(game_path)
        root = _packages_root()
        package = root / package_id
        if package.parent.resolve() != root.resolve() or package.is_symlink() or not package.is_dir():
            raise ValueError("Selected preset package path is unsafe.")
        manifest = _manifest(package)
        if not manifest:
            raise ValueError("No valid Wyrd ownership manifest was found.")
        verified, verification = _verify(package, manifest)
        preset = _tracked(package, str(manifest.get("preset_file", "")))
        if not preset.is_file():
            raise ValueError("Preset .ini file is missing.")

        pairs, has_active_list = _parse_ini(preset)
        roots = [package, game / "reshade-shaders" / "Shaders"]
        for child in root.iterdir():
            if child.is_dir() and not child.is_symlink():
                roots.append(child)
        index = _fx_index(roots)
        shader_files = {
            path.resolve(): path
            for matches in index.values()
            for path in matches
        }
        declarations_by_file: dict[Path, set[str]] = {}
        files_by_technique: dict[str, set[Path]] = {}
        for shader in shader_files.values():
            try:
                code = shader.read_text(encoding="utf-8-sig", errors="replace")
            except OSError:
                continue
            declarations = {
                match.casefold()
                for match in re.findall(
                    r"(?im)^\s*technique(?:\d+)?\s+([A-Za-z_][A-Za-z0-9_]*)", code
                )
            }
            declarations_by_file[shader] = declarations
            for declaration in declarations:
                files_by_technique.setdefault(declaration, set()).add(shader)

        missing_effects, missing_techniques = set(), set()
        missing_includes, missing_textures = set(), set()
        resolved_effects: set[Path] = set()
        ambiguous_techniques = set()
        for technique, effect in pairs:
            if effect:
                matches = index.get(effect, [])
                if not matches:
                    missing_effects.add(effect)
                    continue
                resolved_effects.update(matches)
                if not any(
                    technique.casefold() in declarations_by_file.get(shader, set())
                    for shader in matches
                ):
                    missing_techniques.add(f"{technique}@{effect}")
            else:
                matches = files_by_technique.get(technique.casefold(), set())
                if not matches:
                    missing_techniques.add(technique)
                    continue
                resolved_effects.update(matches)
                if len(matches) > 1:
                    ambiguous_techniques.add(technique)

        resolved_effect_list = sorted(resolved_effects, key=lambda path: (path.name.casefold(), str(path).casefold()))
        for shader in resolved_effect_list:
            code = shader.read_text(encoding="utf-8-sig", errors="replace")
            for include in re.findall(r'(?im)^\s*#include\s+"([^"]+)"', code):
                candidates = [shader.parent / include, package / include]
                candidates += [root / include for root in roots if root != package]
                if not any(p.is_file() and not p.is_symlink() for p in candidates):
                    missing_includes.add(f"{shader.name}: {include}")
            for texture in re.findall(
                r'(?i)\bsource\s*=\s*"([^"]+\.(?:png|jpe?g|bmp|dds|tga|tiff?|hdr))"', code
            ):
                candidates = [shader.parent / texture, package / texture,
                              game / "reshade-shaders" / "Textures" / texture]
                if not any(p.is_file() and not p.is_symlink() for p in candidates):
                    missing_textures.add(f"{shader.name}: {texture}")

        return {
            "ok": True, "package_id": package_id, "name": manifest.get("name", package_id),
            "package_path": str(package), "preset_path": str(preset),
            "manifest_verified": verified, "verification_message": verification,
            "active_effects": sorted({shader.name for shader in resolved_effect_list}, key=str.casefold),
            "active_effect_count": len(resolved_effect_list),
            "active_techniques": sorted(t for t, _ in pairs),
            "has_active_techniques_list": has_active_list,
            "ambiguous_techniques": sorted(ambiguous_techniques),
            "missing_effects": sorted(missing_effects),
            "missing_techniques": sorted(missing_techniques),
            "missing_includes": sorted(missing_includes),
            "missing_textures": sorted(missing_textures),
            "requires_community_shaders": bool(manifest.get("requires_community_shaders")),
            "weather_mods": manifest.get("weather_mods", []),
            "community_shaders_features": manifest.get("community_shaders_features", []),
            "source_url": manifest.get("source_url", ""),
            "notes": manifest.get("notes", ""),
            "requires_full_addon_support": bool(manifest.get("requires_community_shaders")),
            "shader_search_paths": sorted({
                str(path.resolve()) for path in package.rglob("Shaders")
                if path.is_dir() and not path.is_symlink()
            }),
            "texture_search_paths": sorted({
                str(path.resolve()) for path in package.rglob("Textures")
                if path.is_dir() and not path.is_symlink()
            }),
            "effect_files_ready": not (missing_effects or missing_techniques or missing_includes or missing_textures),
            "manual_requirements_note": (
                "Wyrd cannot reliably inspect MO2's virtual mod list. Confirm Community Shaders, "
                "its feature modules and weather requirements in the active MO2 profile. "
                "Community Shaders does not officially support Linux/macOS, although a Linux community guide exists; "
                "Proton compatibility is not guaranteed. Also add the package's listed Shaders/Textures folders "
                "to ReShade's Effect and Texture Search Paths."
            ),
        }
    except (OSError, ValueError) as error:
        return {"ok": False, "message": f"Preset dependency inspection failed safely: {error}"}


def _reshade_z_path(path: Path, recursive: bool = False) -> str:
    """Convert a host path to Proton's standard Z: drive path for ReShade."""
    resolved = path.resolve(strict=True)
    value = "Z:" + str(resolved).replace("/", "\\")
    if recursive:
        value = value.rstrip("\\") + r"\**"
    return value


def _general_section(lines: list[str]) -> tuple[int, int]:
    section = ""
    start = None
    end = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if section == "general" and end is None:
                end = index
            section = stripped[1:-1].strip().casefold()
            if section == "general" and start is None:
                start = index
    if start is not None and end is None:
        end = len(lines)
    return start, end


def _set_general_value(lines: list[str], key: str, value: str, append_paths: bool = False) -> bool:
    start, end = _general_section(lines)
    if start is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend(["[GENERAL]", f"{key}={value}"])
        return True
    matches = [
        index for index in range(start + 1, end)
        if "=" in lines[index]
        and lines[index].split("=", 1)[0].strip().casefold() == key.casefold()
    ]
    output_value = value
    if append_paths and matches:
        existing = []
        for index in matches:
            existing.extend(
                item.strip().strip('"')
                for item in lines[index].split("=", 1)[1].split(",")
                if item.strip()
            )
        normalize = lambda item: item.strip().strip('"').replace("/", "\\").rstrip("\\").casefold()
        if not any(normalize(item) == normalize(value) for item in existing):
            existing.append(value)
        output_value = ",".join(existing)
    changed = False
    if not matches:
        lines.insert(end, f"{key}={output_value}")
        return True
    for index in matches:
        original = lines[index]
        new_line = f"{original.split('=', 1)[0]}={output_value}"
        if new_line != original:
            lines[index] = new_line
            changed = True
    return changed


def activate_preset_package(game_path: Path, package_id: str) -> dict:
    """Point ReShade at a verified managed preset and its bundled effects/resources."""
    try:
        game = _game_root(game_path)
        packages = _packages_root()
        package = packages / package_id
        if package.parent.resolve() != packages.resolve() or package.is_symlink() or not package.is_dir():
            raise ValueError("Selected preset package path is unsafe.")
        manifest = _manifest(package)
        if not manifest:
            raise ValueError("No valid Wyrd ownership manifest was found for this preset.")
        verified, verification = _verify(package, manifest)
        if not verified:
            raise ValueError(verification + " The preset was not activated.")
        preset = _tracked(package, str(manifest.get("preset_file", "")))
        if not preset.is_file() or preset.suffix.casefold() != ".ini":
            raise ValueError("The managed package does not contain a valid preset .ini file.")

        config = game / "ReShade.ini"
        if config.is_symlink() or (config.exists() and not config.is_file()):
            raise ValueError("ReShade.ini is not a regular file; Wyrd will not edit it.")
        original = config.read_bytes() if config.is_file() else b""
        original_hash = hashlib.sha256(original).hexdigest()
        had_bom = original.startswith(b"\xef\xbb\xbf")
        source_text = original.decode("utf-8-sig", errors="replace")
        newline = "\r\n" if "\r\n" in source_text else "\n"
        lines = source_text.splitlines()

        preset_windows_path = _reshade_z_path(preset)
        changes = _set_general_value(lines, "PresetPath", preset_windows_path)
        general_start, general_end = _general_section(lines)
        if general_start is not None and general_end is not None:
            has_startup_override = any(
                "=" in lines[index]
                and lines[index].split("=", 1)[0].strip().casefold() == "startuppresetpath"
                and lines[index].split("=", 1)[1].strip().strip('"')
                for index in range(general_start + 1, general_end)
            )
            if has_startup_override:
                changes = _set_general_value(
                    lines, "StartupPresetPath", preset_windows_path
                ) or changes

        effect_dirs = sorted({
            path for path in package.rglob("Shaders")
            if path.is_dir() and not path.is_symlink()
        })
        if not effect_dirs:
            effect_dirs = sorted({
                path.parent for path in package.rglob("*.fx")
                if path.is_file() and not path.is_symlink()
            })
        texture_dirs = sorted({
            path for path in package.rglob("Textures")
            if path.is_dir() and not path.is_symlink()
        })
        if not texture_dirs:
            texture_files = [
                path for path in package.rglob("*")
                if path.is_file() and not path.is_symlink()
                and path.suffix.casefold() in {
                    ".png", ".jpg", ".jpeg", ".bmp", ".dds", ".tga", ".tif", ".tiff", ".hdr"
                }
            ]
            texture_dirs = sorted({path.parent for path in texture_files})

        effect_paths = [_reshade_z_path(path, recursive=True) for path in effect_dirs]
        texture_paths = [_reshade_z_path(path, recursive=True) for path in texture_dirs]
        for effect_path in effect_paths:
            changes = _set_general_value(lines, "EffectSearchPaths", effect_path, append_paths=True) or changes
        for texture_path in texture_paths:
            changes = _set_general_value(lines, "TextureSearchPaths", texture_path, append_paths=True) or changes

        if not changes:
            return {
                "ok": True, "already_active": True,
                "message": f"{manifest.get('name', package_id)} is already selected in ReShade.",
                "preset_path": str(preset),
                "reshade_preset_path": preset_windows_path,
                "effect_search_paths": effect_paths,
                "texture_search_paths": texture_paths,
                "config_path": str(config),
            }

        output = newline.join(lines).rstrip("\r\n") + newline
        payload = (("\ufeff" if had_bom else "") + output).encode("utf-8")
        fd, temporary_name = tempfile.mkstemp(prefix=".reshade-preset-", dir=str(game))
        temporary = Path(temporary_name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            if config.exists():
                current = config.read_bytes()
                if hashlib.sha256(current).hexdigest() != original_hash:
                    raise ValueError("ReShade.ini changed while Wyrd was preparing the update; no changes were applied.")
                os.chmod(temporary, stat.S_IMODE(config.stat().st_mode))
                os.replace(temporary, config)
            else:
                os.link(temporary, config, follow_symlinks=False)
                temporary.unlink()
        finally:
            temporary.unlink(missing_ok=True)

        return {
            "ok": True,
            "already_active": False,
            "message": (
                f"Selected {manifest.get('name', package_id)} in ReShade. "
                "Close and relaunch Skyrim so ReShade loads the new preset, or select it from ReShade's preset browser."
            ),
            "preset_path": str(preset),
            "reshade_preset_path": preset_windows_path,
            "effect_search_paths": effect_paths,
            "texture_search_paths": texture_paths,
            "config_path": str(config),
        }
    except (OSError, ValueError) as error:
        return {"ok": False, "message": f"Could not activate the preset safely: {error}"}


def is_preset_package_active(game_path: Path, package_id: str) -> bool:
    """Check whether ReShade.ini currently points at this managed preset."""
    game = _game_root(game_path)
    packages = _packages_root()
    package = packages / package_id
    if package.parent.resolve() != packages.resolve() or package.is_symlink() or not package.is_dir():
        return False
    manifest = _manifest(package)
    if not manifest:
        return False
    preset = _tracked(package, str(manifest.get("preset_file", "")))
    config = game / "ReShade.ini"
    if config.is_symlink() or not config.is_file():
        return False
    section = ""
    current = ""
    for line in config.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip().casefold()
        elif section == "general" and "=" in stripped and not stripped.startswith((";", "#")):
            key, value = stripped.split("=", 1)
            if key.strip().casefold() == "presetpath":
                current = value.strip().strip('"')
    if not current:
        return False
    normalize = lambda value: value.replace("/", "\\").rstrip("\\").casefold()
    return normalize(current) == normalize(_reshade_z_path(preset))


def inspect_preset_packages(game_path: Path) -> list[dict]:
    _game_root(game_path)
    root = _packages_root()
    results = []
    for package in sorted(root.iterdir(), key=lambda item: item.name.casefold()):
        if package.is_symlink() or not package.is_dir() or package.name.startswith("."):
            continue
        manifest = _manifest(package)
        if not manifest:
            continue
        report = analyze_preset_package(game_path, package.name)
        try:
            active = is_preset_package_active(game_path, package.name)
        except (OSError, ValueError):
            active = False
        results.append({"package_id": package.name, "name": manifest.get("name", package.name),
                        "package_path": str(package), "report": report, "active": active,
                        "state": "verified" if report.get("manifest_verified") else "modified"})
    return results


def remove_preset_package(package_id: str) -> dict:
    """Remove only unchanged package files; modified or user-added content is retained."""
    try:
        root = _packages_root()
        package = root / package_id
        if package.parent.resolve() != root.resolve() or package.is_symlink() or not package.is_dir():
            raise ValueError("Selected preset package path is unsafe.")
        manifest = _manifest(package)
        if not manifest:
            raise ValueError("No valid Wyrd ownership manifest was found; package was left untouched.")
        verified, message = _verify(package, manifest)
        if not verified:
            return {"ok": False, "message": f"{message} Package was left untouched."}
        for relative in sorted(manifest["files"], key=lambda item: item.count("/"), reverse=True):
            _tracked(package, relative).unlink()
        for folder in sorted((p for p in package.rglob("*") if p.is_dir() and not p.is_symlink()),
                             key=lambda item: len(item.parts), reverse=True):
            try:
                folder.rmdir()
            except OSError:
                pass
        manifest_path = package / MANIFEST
        remaining = [path for path in package.rglob("*") if path != manifest_path]
        if remaining:
            # Keep the manifest when untracked/user-added content remains so
            # the package stays visible and openable in Wyrd's library.
            retained = " Untracked/user-added files or folders were retained; the package remains visible for manual review."
        else:
            manifest_path.unlink()
            package.rmdir()
            retained = ""
        return {"ok": True, "message": f"Removed Wyrd-managed preset files: {manifest.get('name', package_id)}.{retained}"}
    except (OSError, ValueError) as error:
        return {"ok": False, "message": f"Preset package removal failed safely: {error}"}
