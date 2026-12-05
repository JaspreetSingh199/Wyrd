"""Safe installation of the upstream ReShade shader collection and preset library.

The shader collection is kept in the game's reshade-shaders directory because
that is the conventional ReShade layout. Existing directories are never
overwritten. Wyrd tracks every installed file by hash before allowing removal.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import tempfile
import urllib.request
import zipfile
import zlib
from pathlib import Path, PurePosixPath

from proton_runtime import managed_paths

SHADER_REPOSITORY = "crosire/reshade-shaders"
SHADER_BRANCH = "slim"
SHADER_ARCHIVE_URL = (
    "https://codeload.github.com/crosire/reshade-shaders/zip/refs/heads/slim"
)
SHADER_DIRECTORY = "reshade-shaders"
MAX_ARCHIVE_BYTES = 80 * 1024 * 1024
MAX_EXTRACTED_BYTES = 512 * 1024 * 1024
MAX_FILES = 12000


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _game_root(game_path: Path) -> Path:
    game = Path(game_path).expanduser()
    if game.is_symlink() or not game.is_dir():
        raise ValueError("Skyrim game directory is missing or unsafe.")
    game = game.resolve(strict=True)
    exe = game / "SkyrimSE.exe"
    if exe.is_symlink() or not exe.is_file():
        raise ValueError("SkyrimSE.exe was not found in the selected game directory.")
    return game


def _state_paths(game: Path) -> tuple[Path, Path]:
    root = managed_paths()["root"]
    state_dir = root / "reshade"
    if root.is_symlink() or state_dir.is_symlink():
        raise OSError("Wyrd ReShade state directory is a symlink.")
    key = hashlib.sha256(str(game).encode("utf-8")).hexdigest()[:16]
    return state_dir, state_dir / f"shaders-{key}.json"


def _load_manifest(game: Path) -> dict | None:
    _, path = _state_paths(game)
    if path.is_symlink() or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("game_path") != str(game):
        return None
    return data


def _write_manifest(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink() or path.is_symlink():
        raise OSError("Wyrd shader manifest path is unsafe.")
    fd, temporary = tempfile.mkstemp(prefix=".reshade-shaders-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _tracked_file(destination: Path, relative: str) -> Path:
    parts = PurePosixPath(relative).parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise ValueError("Shader manifest contains an unsafe relative path.")
    if destination.is_symlink() or not destination.is_dir():
        raise ValueError("The shader root is missing or unsafe; files were left untouched.")
    current = destination
    for part in parts[:-1]:
        current = current / part
        if current.is_symlink() or not current.is_dir():
            raise ValueError("A shader directory is missing or unsafe; files were left untouched.")
    target = current / parts[-1]
    if target.is_symlink():
        raise ValueError("A tracked shader file is a symlink; files were left untouched.")
    return target




def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload)) + kind + payload
        + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    )


def _neutral_uimask_png() -> bytes:
    """Return a 1x1 black grayscale mask: a safe no-op until a custom mask is made."""
    header = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(b"\x00\x00"))
        + _png_chunk(b"IEND", b"")
    )


def _shader_inventory(destination: Path) -> dict:
    if destination.is_symlink() or not destination.is_dir():
        return {"effect_count": 0, "texture_count": 0, "effect_path": str(destination / "Shaders"), "texture_path": str(destination / "Textures")}
    effects = 0
    textures = 0
    for path in destination.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        suffix = path.suffix.casefold()
        if suffix == ".fx":
            effects += 1
        elif suffix in {".png", ".jpg", ".jpeg", ".bmp", ".dds", ".tga", ".tif", ".tiff", ".hdr"}:
            textures += 1
    textures_dir = destination / "Textures"
    mask_path = textures_dir / "UIMask.png"
    uimask_present = (
        not textures_dir.is_symlink() and textures_dir.is_dir()
        and not mask_path.is_symlink() and mask_path.is_file()
    )
    return {
        "effect_count": effects,
        "texture_count": textures,
        "uimask_present": uimask_present,
        "effect_path": str(destination / "Shaders"),
        "texture_path": str(textures_dir),
    }


def inspect_shader_pack(game_path: Path) -> dict:
    try:
        game = _game_root(game_path)
        destination = game / SHADER_DIRECTORY
        inventory = _shader_inventory(destination)
        manifest = _load_manifest(game)
        if manifest and manifest.get("repository") == SHADER_REPOSITORY:
            files = manifest.get("files", {})
            if isinstance(files, dict) and files:
                valid = True
                for relative, expected in files.items():
                    path = _tracked_file(destination, relative)
                    if not path.is_file():
                        valid = False
                        break
                    if _sha256(path) != expected:
                        valid = False
                        break
                if valid:
                    return {
                        "state": "installed",
                        "message": f"Official shader collection is installed ({len(files)} tracked files).",
                        "file_count": len(files),
                        **inventory,
                    }
                return {
                    "state": "modified",
                    "message": "Shader files changed since Wyrd installed them. Wyrd will not overwrite or remove them.",
                    "file_count": len(files),
                    **inventory,
                }
        if destination.is_symlink():
            return {"state": "blocked", "message": "reshade-shaders is a symlink; Wyrd will not use it."}
        if destination.exists():
            return {
                "state": "existing",
                "message": (
                    "reshade-shaders already exists but is not verified as Wyrd-managed. "
                    "Wyrd will not overwrite it. "
                    + (f"Found {inventory['effect_count']} .fx effect file(s)." if inventory["effect_count"] else "No .fx effect files were found.")
                ),
                **inventory,
            }
        return {"state": "not_installed", "message": "The official shader collection is not installed.", **inventory}
    except (OSError, ValueError) as error:
        return {"state": "error", "message": str(error)}


def _extract_shader_archive(archive: Path, staging: Path) -> dict[str, str]:
    tracked: dict[str, str] = {}
    total_size = 0
    with zipfile.ZipFile(archive) as bundle:
        entries = bundle.infolist()
        if len(entries) > MAX_FILES:
            raise ValueError("Shader archive contains too many entries.")
        for entry in entries:
            raw = entry.filename.replace("\\", "/")
            parts = PurePosixPath(raw).parts
            if len(parts) < 3 or parts[1] not in {"Shaders", "Textures"}:
                continue
            if any(part in {"", ".", ".."} for part in parts):
                raise ValueError("Shader archive contains an unsafe path.")
            if entry.is_dir():
                continue
            mode = (entry.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise ValueError("Shader archive contains a symbolic link.")
            relative = PurePosixPath(*parts[1:])
            if relative.is_absolute():
                raise ValueError("Shader archive contains an absolute path.")
            total_size += entry.file_size
            if total_size > MAX_EXTRACTED_BYTES:
                raise ValueError("Shader archive expands beyond the safety limit.")
            target = staging.joinpath(*relative.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            with bundle.open(entry) as source, target.open("xb") as output:
                while True:
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
                    digest.update(chunk)
            tracked[relative.as_posix()] = digest.hexdigest()
    if not any(name.startswith("Shaders/") and name.endswith(".fx") for name in tracked):
        raise ValueError("The downloaded repository did not contain ReShade .fx effects.")
    if not any(name.startswith("Shaders/") for name in tracked):
        raise ValueError("The downloaded repository did not contain a Shaders folder.")
    textures_dir = staging / "Textures"
    textures_dir.mkdir(exist_ok=True)
    # UIMask.fx declares UIMask.png as its default external texture. The
    # upstream slim branch does not ship that file. Add an all-black mask so
    # both UIMask techniques load as a no-op until the user creates a real UI mask.
    default_mask = textures_dir / "UIMask.png"
    if not default_mask.exists():
        payload = _neutral_uimask_png()
        with default_mask.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        tracked["Textures/UIMask.png"] = hashlib.sha256(payload).hexdigest()
    return tracked


def install_default_shader_pack(game_path: Path) -> dict:
    """Download and install crosire's upstream slim shader collection."""
    archive_path: Path | None = None
    staging: Path | None = None
    try:
        game = _game_root(game_path)
        destination = game / SHADER_DIRECTORY
        current = inspect_shader_pack(game)
        if current["state"] == "installed":
            return {"ok": True, "already_installed": True, "message": current["message"]}
        if current["state"] != "not_installed":
            return {"ok": False, "message": current["message"]}

        state_dir, manifest_path = _state_paths(game)
        state_dir.mkdir(parents=True, exist_ok=True)
        if state_dir.is_symlink() or manifest_path.exists() or manifest_path.is_symlink():
            return {"ok": False, "message": "A shader state record already exists; inspect it before installing."}

        fd, archive_name = tempfile.mkstemp(prefix="reshade-shaders-", suffix=".zip", dir=str(state_dir))
        os.close(fd)
        archive_path = Path(archive_name)
        request = urllib.request.Request(
            SHADER_ARCHIVE_URL,
            headers={"User-Agent": "Wyrd-ReShade-Manager/1.0"},
        )
        received = 0
        with urllib.request.urlopen(request, timeout=90) as response, archive_path.open("wb") as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                received += len(chunk)
                if received > MAX_ARCHIVE_BYTES:
                    raise ValueError("Shader archive exceeds the download size limit.")
                output.write(chunk)
        if not zipfile.is_zipfile(archive_path):
            raise ValueError("Upstream shader download was not a valid ZIP archive.")

        staging = Path(tempfile.mkdtemp(prefix=".reshade-shaders-stage-", dir=str(game)))
        files = _extract_shader_archive(archive_path, staging)
        # Refuse a destination created while the download was in progress.
        if destination.exists() or destination.is_symlink():
            raise ValueError("reshade-shaders appeared during installation; nothing was overwritten.")
        os.rename(staging, destination)
        staging = None
        manifest = {
            "schema_version": 1,
            "game_path": str(game),
            "repository": SHADER_REPOSITORY,
            "branch": SHADER_BRANCH,
            "files": files,
        }
        try:
            _write_manifest(manifest_path, manifest)
        except BaseException:
            # Roll back only if every installed file still matches the hashes
            # produced by this operation.
            safe = all(
                (destination / name).is_file()
                and not (destination / name).is_symlink()
                and _sha256(destination / name) == digest
                for name, digest in files.items()
            )
            if safe:
                shutil.rmtree(destination)
            raise
        return {
            "ok": True,
            "already_installed": False,
            "message": (
                f"Installed {len(files)} files from {SHADER_REPOSITORY} ({SHADER_BRANCH}). "
                "In ReShade Settings, add reshade-shaders/Shaders to Effect Search Paths "
                "and reshade-shaders/Textures to Texture Search Paths, then select Reload."
            ),
            "file_count": len(files),
            "shader_path": str(destination / "Shaders"),
            "texture_path": str(destination / "Textures"),
        }
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        return {"ok": False, "message": f"Shader installation failed safely: {error}"}
    finally:
        if archive_path is not None:
            archive_path.unlink(missing_ok=True)
        if staging is not None and staging.exists() and not staging.is_symlink():
            shutil.rmtree(staging, ignore_errors=True)


def add_default_uimask_texture(game_path: Path) -> dict:
    """Add Wyrd's neutral UIMask.png only to an intact Wyrd-managed shader pack."""
    created: Path | None = None
    try:
        game = _game_root(game_path)
        destination = game / SHADER_DIRECTORY
        manifest = _load_manifest(game)
        if not manifest or manifest.get("repository") != SHADER_REPOSITORY:
            return {
                "ok": False,
                "message": "The shader folder is not verified as Wyrd-managed. Wyrd will not add files to an unmanaged collection.",
            }
        files = manifest.get("files")
        if not isinstance(files, dict) or not files:
            raise ValueError("Wyrd shader ownership manifest is empty or invalid.")
        for relative, expected in files.items():
            target = _tracked_file(destination, relative)
            if not target.is_file() or _sha256(target) != expected:
                raise ValueError(f"Existing Wyrd shader file changed or is missing: {relative}. Nothing was added.")

        textures_dir = destination / "Textures"
        if textures_dir.is_symlink():
            raise ValueError("The shader Textures folder is a symlink; nothing was changed.")
        textures_dir.mkdir(exist_ok=True)
        mask = textures_dir / "UIMask.png"
        if mask.is_symlink():
            raise ValueError("UIMask.png is a symlink; nothing was changed.")
        if mask.exists():
            if not mask.is_file():
                raise ValueError("UIMask.png is not a regular file; nothing was changed.")
            return {"ok": True, "already_present": True, "message": "UIMask.png already exists; it was left untouched."}

        payload = _neutral_uimask_png()
        fd, temp_name = tempfile.mkstemp(prefix=".uimask-", dir=str(textures_dir))
        temp = Path(temp_name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temp, 0o644)
            digest = _sha256(temp)
            os.link(temp, mask, follow_symlinks=False)
            created = mask
            updated = dict(manifest)
            updated_files = dict(files)
            updated_files["Textures/UIMask.png"] = digest
            updated["files"] = updated_files
            try:
                _write_manifest(_state_paths(game)[1], updated)
            except BaseException:
                if mask.is_file() and not mask.is_symlink() and _sha256(mask) == digest:
                    mask.unlink()
                created = None
                raise
        finally:
            temp.unlink(missing_ok=True)

        return {
            "ok": True,
            "already_present": False,
            "message": (
                "Added a neutral black UIMask.png. The UIMask effects can now load, "
                "but the blank mask does not hide any UI yet. Create a custom mask later if needed."
            ),
        }
    except (OSError, ValueError) as error:
        if created is not None and created.is_file() and not created.is_symlink():
            try:
                created.unlink()
            except OSError:
                pass
        return {"ok": False, "message": f"Could not add the default UI mask safely: {error}"}


def remove_default_shader_pack(game_path: Path) -> dict:
    """Remove only an unmodified shader tree whose complete manifest verifies."""
    try:
        game = _game_root(game_path)
        destination = game / SHADER_DIRECTORY
        _, manifest_path = _state_paths(game)
        manifest = _load_manifest(game)
        if not manifest or manifest.get("repository") != SHADER_REPOSITORY:
            return {"ok": False, "message": "No valid Wyrd shader ownership record was found; nothing was removed."}
        files = manifest.get("files")
        if not isinstance(files, dict) or not files:
            return {"ok": False, "message": "Shader ownership record is incomplete; files were left untouched."}
        for relative, expected in files.items():
            path = _tracked_file(destination, relative)
            if not path.is_file() or _sha256(path) != expected:
                return {"ok": False, "message": "A shader file changed or is missing; the complete shader folder was left untouched."}
        # Only delete the exact files in the manifest. Keep any user-added files.
        for relative in sorted(files, key=lambda value: value.count("/"), reverse=True):
            (destination / relative).unlink()
        for folder in sorted(
            (path for path in destination.rglob("*") if path.is_dir() and not path.is_symlink()),
            key=lambda value: len(value.parts), reverse=True,
        ):
            try:
                folder.rmdir()
            except OSError:
                pass
        try:
            destination.rmdir()
        except OSError:
            pass
        if manifest_path.is_symlink():
            return {"ok": False, "message": "Shader files were removed, but the state record became a symlink and was retained."}
        manifest_path.unlink(missing_ok=True)
        return {"ok": True, "message": "Wyrd-managed shader files removed. User-added files and presets were retained."}
    except (OSError, ValueError) as error:
        return {"ok": False, "message": f"Shader removal failed safely: {error}"}


def preset_library_path() -> Path:
    root = managed_paths()["root"]
    reshade_root = root / "reshade"
    directory = reshade_root / "presets"
    if root.is_symlink() or reshade_root.is_symlink() or directory.is_symlink():
        raise OSError("Wyrd preset library path is a symlink.")
    directory.mkdir(parents=True, exist_ok=True)
    return directory
