"""Safe ReShade preset packages with dependency and effect-file inspection."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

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


def _extract(source: Path, staging: Path) -> tuple[str, dict[str, str]]:
    tracked: dict[str, str] = {}
    if source.suffix.lower() == ".ini":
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
    with zipfile.ZipFile(source) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_FILES:
            raise ValueError("Preset archive contains too many entries.")
        for entry in entries:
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


def import_preset_package(source_path: Path, metadata: dict | None = None) -> dict:
    """Import an .ini or a ZIP bundle without writing into the game directory."""
    staging = None
    try:
        source = Path(source_path).expanduser()
        if source.is_symlink() or not source.is_file():
            raise ValueError("Selected preset file is missing or is a symlink.")
        if source.suffix.lower() not in {".ini", ".zip"}:
            raise ValueError("Choose a ReShade .ini preset or ZIP preset bundle.")
        root = _packages_root()
        staging = Path(tempfile.mkdtemp(prefix=".preset-import-", dir=str(root)))
        preset_relative, files = _extract(source, staging)
        details = _metadata(metadata, Path(preset_relative).stem)
        package_id = (
            f"{_slug(details['name'])}-"
            f"{hashlib.sha256((details['name'] + _hash(staging / preset_relative)).encode()).hexdigest()[:8]}"
        )
        destination = root / package_id
        if destination.exists() or destination.is_symlink():
            raise ValueError("This preset package already exists in Wyrd's library.")
        manifest = {"schema_version": 1, "package_id": package_id,
                    "preset_file": preset_relative, "files": files, **details}
        with (staging / MANIFEST).open("x", encoding="utf-8") as stream:
            json.dump(manifest, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.rename(staging, destination)
        staging = None
        return {"ok": True, "package_id": package_id, "name": details["name"],
                "package_path": str(destination), "preset_path": str(destination / preset_relative),
                "file_count": len(files),
                "message": f"Imported {details['name']} as a managed preset package ({len(files)} files)."}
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
        if "@" not in item:
            continue
        technique, effect = item.split("@", 1)
        effect = Path(effect.strip()).name.casefold()
        technique = technique.strip()
        if technique and effect.endswith(".fx"):
            pairs.add((technique, effect))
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
        missing_effects, missing_techniques = set(), set()
        missing_includes, missing_textures = set(), set()
        resolved_effects = []
        effects_for_technique: dict[str, set[str]] = {}
        for technique, effect in pairs:
            effects_for_technique.setdefault(effect, set()).add(technique)
        for effect, techniques in effects_for_technique.items():
            matches = index.get(effect, [])
            if not matches:
                missing_effects.add(effect)
                continue
            resolved_effects.extend(matches)
            declarations = set()
            for shader in matches:
                code = shader.read_text(encoding="utf-8-sig", errors="replace")
                declarations.update(re.findall(
                    r"(?im)^\s*technique(?:\d+)?\s+([A-Za-z_][A-Za-z0-9_]*)", code
                ))
            for technique in techniques:
                if technique not in declarations:
                    missing_techniques.add(f"{technique}@{effect}")

        for shader in resolved_effects:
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
            "active_effects": sorted(effects_for_technique),
            "active_techniques": sorted(t for t, _ in pairs),
            "has_active_techniques_list": has_active_list,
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
        results.append({"package_id": package.name, "name": manifest.get("name", package.name),
                        "package_path": str(package), "report": report,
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
