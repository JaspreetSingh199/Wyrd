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
from typing import Callable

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


def _notify_progress(callback: Callable[[str], None] | None, message: str) -> None:
    if callback is None:
        return
    try:
        callback(message)
    except Exception:
        pass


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


def _valid_shader_manifest(game: Path, manifest: dict) -> bool:
    """Validate that a stale manifest is genuinely Wyrd's shader-pack record."""
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema_version") != 1
        or manifest.get("game_path") != str(game)
        or manifest.get("repository") != SHADER_REPOSITORY
        or manifest.get("branch") != SHADER_BRANCH
    ):
        return False
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        return False
    for relative, digest in files.items():
        if not isinstance(relative, str) or not isinstance(digest, str):
            return False
        parts = PurePosixPath(relative).parts
        if (
            len(parts) < 2
            or parts[0] not in {"Shaders", "Textures"}
            or PurePosixPath(relative).is_absolute()
            or any(part in {"", ".", ".."} for part in parts)
            or len(digest) != 64
            or any(character not in "0123456789abcdef" for character in digest.casefold())
        ):
            return False
    return True


def inspect_shader_pack(game_path: Path) -> dict:
    try:
        _notify_progress(progress_callback, "Checking the Skyrim shader folder and Wyrd ownership record…")
        game = _game_root(game_path)
        destination = game / SHADER_DIRECTORY
        state_dir, manifest_path = _state_paths(game)
        if manifest_path.is_symlink():
            return {
                "state": "blocked",
                "message": "Wyrd's shader ownership record is a symlink; installation and removal are blocked.",
            }
        manifest_exists = manifest_path.exists()
        manifest = _load_manifest(game)
        inventory = _shader_inventory(destination)

        if manifest_exists and manifest is None:
            return {
                "state": "blocked",
                "message": "A shader ownership record exists but is unreadable or belongs to another game. Wyrd will not replace it.",
                **inventory,
            }

        if manifest is not None:
            if not _valid_shader_manifest(game, manifest):
                return {
                    "state": "blocked",
                    "message": "The existing shader ownership record is invalid or does not match this Wyrd shader collection. Files were left untouched.",
                    **inventory,
                }
            files = manifest["files"]
            if destination.is_symlink():
                return {
                    "state": "blocked",
                    "message": "reshade-shaders is a symlink; Wyrd will not use or replace it.",
                    **inventory,
                }
            if not destination.exists():
                return {
                    "state": "missing",
                    "message": (
                        "Wyrd's previous shader collection folder is missing, but its ownership record is intact. "
                        "No shader files are present to overwrite. Install Default Shaders can safely restore the collection."
                    ),
                    "recoverable": True,
                    "file_count": len(files),
                    **inventory,
                }
            if not destination.is_dir():
                return {
                    "state": "blocked",
                    "message": "The reshade-shaders path exists but is not a directory; files were left untouched.",
                    **inventory,
                }

            valid = True
            for relative, expected in files.items():
                path = _tracked_file(destination, relative)
                if not path.is_file() or _sha256(path) != expected:
                    valid = False
                    break
            if valid:
                mask_key = "Textures/UIMask.png"
                mask_managed = mask_key in files and inventory["uimask_present"]
                return {
                    "state": "installed",
                    "message": f"Official shader collection is installed ({len(files)} tracked files).",
                    "file_count": len(files),
                    "uimask_managed": mask_managed,
                    "uimask_kind": (
                        manifest.get("uimask_kind", "managed")
                        if mask_managed else ("unmanaged" if inventory["uimask_present"] else "missing")
                    ),
                    **inventory,
                }
            return {
                "state": "modified",
                "message": "Shader files changed or are missing since Wyrd installed them. Wyrd will not overwrite or remove them.",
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
        return {
            "state": "not_installed",
            "message": "The official shader collection is not installed.",
            **inventory,
        }
    except (OSError, ValueError) as error:
        return {"state": "error", "message": str(error)}


def _extract_shader_archive(
    archive: Path,
    staging: Path,
    progress_callback: Callable[[str], None] | None = None,
) -> dict[str, str]:
    tracked: dict[str, str] = {}
    total_size = 0
    with zipfile.ZipFile(archive) as bundle:
        entries = bundle.infolist()
        if len(entries) > MAX_FILES:
            raise ValueError("Shader archive contains too many entries.")
        _notify_progress(progress_callback, f"Extracting ReShade shader files… 0 of {len(entries)} archive entries")
        for index, entry in enumerate(entries, start=1):
            if index == 1 or index % 200 == 0:
                _notify_progress(
                    progress_callback,
                    f"Extracting ReShade shader files… {index} of {len(entries)} archive entries",
                )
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


def install_default_shader_pack(
    game_path: Path,
    progress_callback: Callable[[str], None] | None = None,
) -> dict:
    """Download and install crosire's upstream slim shader collection."""
    archive_path: Path | None = None
    staging: Path | None = None
    try:
        game = _game_root(game_path)
        destination = game / SHADER_DIRECTORY
        current = inspect_shader_pack(game)
        if current["state"] == "installed":
            return {"ok": True, "already_installed": True, "message": current["message"]}
        recovering_missing_pack = current.get("state") == "missing" and current.get("recoverable") is True
        if current["state"] != "not_installed" and not recovering_missing_pack:
            return {"ok": False, "message": current["message"]}

        state_dir, manifest_path = _state_paths(game)
        state_dir.mkdir(parents=True, exist_ok=True)
        if state_dir.is_symlink() or manifest_path.is_symlink():
            return {"ok": False, "message": "The shader state directory or ownership record is unsafe; installation was blocked."}
        if recovering_missing_pack:
            previous_manifest = _load_manifest(game)
            if not _valid_shader_manifest(game, previous_manifest or {}) or destination.exists() or destination.is_symlink():
                return {"ok": False, "message": "The missing shader pack or stale ownership record changed during recovery. Nothing was installed."}
            previous_manifest_hash = _sha256(manifest_path)
        elif manifest_path.exists():
            return {"ok": False, "message": "A shader state record already exists; inspect it before installing."}
        else:
            previous_manifest_hash = None

        fd, archive_name = tempfile.mkstemp(prefix="reshade-shaders-", suffix=".zip", dir=str(state_dir))
        os.close(fd)
        archive_path = Path(archive_name)
        _notify_progress(progress_callback, "Connecting to the official ReShade shader repository…")
        request = urllib.request.Request(
            SHADER_ARCHIVE_URL,
            headers={"User-Agent": "Wyrd-ReShade-Manager/1.0"},
        )
        received = 0
        with urllib.request.urlopen(request, timeout=90) as response, archive_path.open("wb") as output:
            try:
                content_length = int(response.headers.get("Content-Length", "0"))
            except (TypeError, ValueError):
                content_length = 0
            last_percent = -1
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                received += len(chunk)
                if received > MAX_ARCHIVE_BYTES:
                    raise ValueError("Shader archive exceeds the download size limit.")
                output.write(chunk)
                if content_length > 0:
                    percent = min(100, int(received * 100 / content_length))
                    if percent != last_percent:
                        _notify_progress(progress_callback, f"Downloading ReShade shaders… {percent}%")
                        last_percent = percent
                elif received == 1024 * 1024 or received % (10 * 1024 * 1024) < 1024 * 1024:
                    _notify_progress(
                        progress_callback,
                        f"Downloading ReShade shaders… {received // (1024 * 1024)} MiB received",
                    )
        _notify_progress(progress_callback, "Download complete. Verifying the shader archive…")
        if not zipfile.is_zipfile(archive_path):
            raise ValueError("Upstream shader download was not a valid ZIP archive.")

        staging = Path(tempfile.mkdtemp(prefix=".reshade-shaders-stage-", dir=str(game)))
        _notify_progress(progress_callback, "Inspecting archive paths and extracting verified effects…")
        files = _extract_shader_archive(
            archive_path, staging, progress_callback=progress_callback,
        )
        # Refuse any destination or ownership change while the download was in progress.
        if destination.exists() or destination.is_symlink():
            raise ValueError("reshade-shaders appeared during installation; nothing was overwritten.")
        if recovering_missing_pack:
            if (
                manifest_path.is_symlink()
                or not manifest_path.is_file()
                or _sha256(manifest_path) != previous_manifest_hash
                or not _valid_shader_manifest(game, _load_manifest(game) or {})
            ):
                raise ValueError("The stale Wyrd shader ownership record changed during recovery; nothing was overwritten.")
        elif manifest_path.exists() or manifest_path.is_symlink():
            raise ValueError("A shader ownership record appeared during installation; nothing was overwritten.")
        _notify_progress(progress_callback, "Installing the verified shader folder and saving its ownership record…")
        os.rename(staging, destination)
        staging = None
        manifest = {
            "schema_version": 1,
            "game_path": str(game),
            "repository": SHADER_REPOSITORY,
            "branch": SHADER_BRANCH,
            "files": files,
            "uimask_kind": "placeholder",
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
        _notify_progress(progress_callback, "ReShade shaders installed. Search-path setup will run next…")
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
            updated["uimask_kind"] = "placeholder"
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




def _validate_uimask_png(path: Path) -> tuple[int, int]:
    """Validate PNG structure, CRCs and practical texture bounds."""
    max_bytes = 32 * 1024 * 1024
    max_dimension = 8192
    if path.is_symlink() or not path.is_file():
        raise ValueError("Selected UI mask is missing or is a symlink.")
    if path.stat().st_size < 45 or path.stat().st_size > max_bytes:
        raise ValueError("UI mask PNG must be between 45 bytes and 32 MB.")

    signature = b"\x89PNG\r\n\x1a\n"
    with path.open("rb") as stream:
        if stream.read(8) != signature:
            raise ValueError("Selected file is not a valid PNG image.")
        width = height = None
        saw_idat = False
        saw_iend = False
        first_chunk = True
        while True:
            header = stream.read(8)
            if len(header) != 8:
                raise ValueError("PNG is truncated before its end marker.")
            length = struct.unpack(">I", header[:4])[0]
            kind = header[4:]
            if length > max_bytes:
                raise ValueError("PNG contains an oversized chunk.")
            payload = stream.read(length)
            crc_raw = stream.read(4)
            if len(payload) != length or len(crc_raw) != 4:
                raise ValueError("PNG contains a truncated chunk.")
            expected_crc = struct.unpack(">I", crc_raw)[0]
            if (zlib.crc32(kind + payload) & 0xFFFFFFFF) != expected_crc:
                raise ValueError("PNG checksum validation failed.")
            if first_chunk:
                if kind != b"IHDR" or length != 13:
                    raise ValueError("PNG does not begin with a valid IHDR chunk.")
                width, height, depth, color, compression, filtering, interlace = struct.unpack(
                    ">IIBBBBB", payload
                )
                legal_depths = {
                    0: {1, 2, 4, 8, 16},
                    2: {8, 16},
                    3: {1, 2, 4, 8},
                    4: {8, 16},
                    6: {8, 16},
                }
                if color not in legal_depths or depth not in legal_depths[color]:
                    raise ValueError("PNG uses an unsupported color format.")
                if not (1 <= width <= max_dimension and 1 <= height <= max_dimension):
                    raise ValueError("UI mask dimensions must be between 1 and 8192 pixels.")
                if width * height > 64 * 1024 * 1024:
                    raise ValueError("UI mask pixel count exceeds the 64-megapixel limit.")
                if compression != 0 or filtering != 0 or interlace not in {0, 1}:
                    raise ValueError("PNG uses unsupported compression or filtering settings.")
                first_chunk = False
            elif kind == b"IHDR":
                raise ValueError("PNG contains multiple IHDR chunks.")
            if kind == b"IDAT":
                saw_idat = True
            if kind == b"IEND":
                if length != 0 or not saw_idat:
                    raise ValueError("PNG is missing image data or has an invalid IEND chunk.")
                saw_iend = True
                break
        if not saw_iend or stream.read(1):
            raise ValueError("PNG has trailing data or is missing its end marker.")
    return int(width), int(height)


def _verified_shader_manifest(game: Path, destination: Path) -> tuple[dict, dict]:
    manifest = _load_manifest(game)
    if not manifest or manifest.get("repository") != SHADER_REPOSITORY:
        raise ValueError("The shader folder is not verified as Wyrd-managed.")
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise ValueError("Wyrd shader ownership manifest is empty or invalid.")
    for relative, expected in files.items():
        target = _tracked_file(destination, relative)
        if not target.is_file() or _sha256(target) != expected:
            raise ValueError(
                f"A Wyrd-managed shader file changed or is missing: {relative}. Nothing was changed."
            )
    return manifest, files


def upload_custom_uimask_texture(game_path: Path, source_path: Path) -> dict:
    """Install a user-supplied PNG as UIMask.png, replacing only Wyrd-owned masks."""
    staged: Path | None = None
    backup: Path | None = None
    installed_hash: str | None = None
    mask: Path | None = None
    try:
        game = _game_root(game_path)
        destination = game / SHADER_DIRECTORY
        manifest, files = _verified_shader_manifest(game, destination)
        textures_dir = destination / "Textures"
        if textures_dir.is_symlink():
            raise ValueError("The shader Textures folder is a symlink.")
        textures_dir.mkdir(exist_ok=True)
        mask = textures_dir / "UIMask.png"
        if mask.is_symlink():
            raise ValueError("UIMask.png is a symlink; it was left untouched.")

        source = Path(source_path).expanduser()
        if source.is_symlink() or not source.is_file():
            raise ValueError("Selected UI mask PNG is missing or is a symlink.")
        if source.suffix.casefold() != ".png":
            raise ValueError("Choose a PNG image file.")
        mask_key = "Textures/UIMask.png"
        tracked_hash = files.get(mask_key)
        if mask.exists():
            if not mask.is_file():
                raise ValueError("UIMask.png is not a regular file.")
            if not tracked_hash or _sha256(mask) != tracked_hash:
                raise ValueError(
                    "An untracked or user-managed UIMask.png already exists. Wyrd will not overwrite it."
                )
            if source.resolve(strict=True) == mask.resolve(strict=True):
                return {"ok": True, "already_present": True,
                        "message": "That PNG is already installed as the Wyrd-managed UIMask.png."}
        elif tracked_hash:
            raise ValueError(
                "Wyrd's manifest still records UIMask.png, but the file is missing. "
                "Repair the shader pack before uploading another mask."
            )
        width, height = _validate_uimask_png(source)

        fd, staged_name = tempfile.mkstemp(prefix=".uimask-upload-", dir=str(textures_dir))
        staged = Path(staged_name)
        try:
            copied = 0
            with os.fdopen(fd, "wb") as output, source.open("rb") as input_stream:
                while True:
                    chunk = input_stream.read(1024 * 1024)
                    if not chunk:
                        break
                    copied += len(chunk)
                    if copied > 32 * 1024 * 1024:
                        raise ValueError("UI mask PNG exceeds the 32 MB limit.")
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            staged_width, staged_height = _validate_uimask_png(staged)
            if (staged_width, staged_height) != (width, height):
                raise ValueError("The selected UI mask changed while Wyrd was copying it.")
            os.chmod(staged, 0o644)
            installed_hash = _sha256(staged)

            if mask.exists():
                fd, backup_name = tempfile.mkstemp(prefix=".uimask-previous-", dir=str(textures_dir))
                os.close(fd)
                backup = Path(backup_name)
                backup.unlink()
                mask.rename(backup)
            os.replace(staged, mask)
            staged = None

            updated = dict(manifest)
            updated_files = dict(files)
            updated_files[mask_key] = installed_hash
            updated["files"] = updated_files
            updated["uimask_kind"] = "custom"
            try:
                _write_manifest(_state_paths(game)[1], updated)
            except BaseException:
                if mask.is_file() and not mask.is_symlink() and _sha256(mask) == installed_hash:
                    mask.unlink()
                if backup is not None and backup.exists() and not mask.exists():
                    backup.rename(mask)
                    backup = None
                raise

            if backup is not None:
                backup.unlink(missing_ok=True)
                backup = None
            return {
                "ok": True,
                "message": (
                    f"Installed your {width}×{height} UI mask as UIMask.png. "
                    "In ReShade, click Reload. White mask areas protect the UI from effects; black areas leave effects enabled."
                ),
            }
        finally:
            if staged is not None:
                staged.unlink(missing_ok=True)
    except (OSError, ValueError) as error:
        if backup is not None and backup.exists() and mask is not None and not mask.exists():
            try:
                backup.rename(mask)
                backup = None
            except OSError:
                pass
        if backup is not None:
            backup.unlink(missing_ok=True)
        return {"ok": False, "message": f"Could not upload the UI mask safely: {error}"}


def remove_uimask_texture(game_path: Path) -> dict:
    """Remove only a UIMask.png owned by Wyrd and still matching its recorded hash."""
    backup: Path | None = None
    mask: Path | None = None
    try:
        game = _game_root(game_path)
        destination = game / SHADER_DIRECTORY
        manifest, files = _verified_shader_manifest(game, destination)
        mask_key = "Textures/UIMask.png"
        expected = files.get(mask_key)
        if not expected:
            raise ValueError("UIMask.png is not recorded as Wyrd-managed; it was left untouched.")
        mask = _tracked_file(destination, mask_key)
        if not mask.is_file() or _sha256(mask) != expected:
            raise ValueError("UIMask.png changed since Wyrd recorded it; it was left untouched.")

        fd, backup_name = tempfile.mkstemp(prefix=".uimask-remove-", dir=str(mask.parent))
        os.close(fd)
        backup = Path(backup_name)
        backup.unlink()
        mask.rename(backup)

        updated = dict(manifest)
        updated_files = dict(files)
        updated_files.pop(mask_key, None)
        updated["files"] = updated_files
        updated.pop("uimask_kind", None)
        try:
            _write_manifest(_state_paths(game)[1], updated)
        except BaseException:
            if backup.exists() and not mask.exists():
                backup.rename(mask)
                backup = None
            raise

        backup.unlink(missing_ok=True)
        backup = None
        return {"ok": True, "message": "Wyrd-managed UIMask.png removed. Shader effects and presets were left untouched."}
    except (OSError, ValueError) as error:
        if backup is not None and backup.exists() and mask is not None and not mask.exists():
            try:
                backup.rename(mask)
                backup = None
            except OSError:
                pass
        if backup is not None:
            backup.unlink(missing_ok=True)
        return {"ok": False, "message": f"Could not remove the UI mask safely: {error}"}


def remove_default_shader_pack(
    game_path: Path,
    progress_callback: Callable[[str], None] | None = None,
) -> dict:
    """Remove only an unmodified shader tree whose complete manifest verifies."""
    try:
        _notify_progress(progress_callback, "Verifying Wyrd-owned shader files before removal…")
        game = _game_root(game_path)
        destination = game / SHADER_DIRECTORY
        _, manifest_path = _state_paths(game)
        manifest = _load_manifest(game)
        if not manifest or manifest.get("repository") != SHADER_REPOSITORY:
            return {"ok": False, "message": "No valid Wyrd shader ownership record was found; nothing was removed."}
        files = manifest.get("files")
        if not isinstance(files, dict) or not files:
            return {"ok": False, "message": "Shader ownership record is incomplete; files were left untouched."}
        for index, (relative, expected) in enumerate(files.items(), start=1):
            if index == 1 or index % 200 == 0:
                _notify_progress(progress_callback, f"Verifying shader files… {index} of {len(files)}")
            path = _tracked_file(destination, relative)
            if not path.is_file() or _sha256(path) != expected:
                return {"ok": False, "message": "A shader file changed or is missing; the complete shader folder was left untouched."}
        # Only delete the exact files in the manifest. Keep any user-added files.
        _notify_progress(progress_callback, "Removing verified Wyrd-managed shader files…")
        for index, relative in enumerate(sorted(files, key=lambda value: value.count("/"), reverse=True), start=1):
            if index == 1 or index % 200 == 0:
                _notify_progress(progress_callback, f"Removing verified shader files… {index} of {len(files)}")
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
