"""Archive handling and verified payload utilities for virtual SKSE deployment.

This module deliberately contains no physical game-folder installer, remover,
ownership manifest, or rollback implementation. Prepared SKSE payloads live in
Wyrd storage and are exposed only by the OverlayFS launch session.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import uuid
from pathlib import Path, PurePosixPath
from urllib.request import Request, urlopen
from urllib.parse import urlparse
from typing import Callable

def detect_skyrim_distribution(game_path: Path) -> str | None:
    """Identify Steam or GOG from store-owned metadata without guessing.

    Steam's AppID manifest is outside the game directory in steamapps/.
    GOG's installer metadata is expected beside the game executable. A copied
    game folder without either marker remains unknown and cannot be installed
    against a store-specific SKSE package.
    """
    game = Path(game_path).expanduser()
    steam_manifest = game.parent.parent / "appmanifest_489830.acf"
    if steam_manifest.is_file() and not steam_manifest.is_symlink():
        try:
            manifest_text = steam_manifest.read_text(encoding="utf-8", errors="replace")
            if re.search(r'"appid"\s+"489830"', manifest_text):
                return "steam"
        except OSError:
            pass

    try:
        for marker in game.glob("goggame-*.info"):
            if marker.is_symlink() or not marker.is_file():
                continue
            try:
                metadata = json.loads(marker.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            searchable = json.dumps(metadata, ensure_ascii=False).casefold()
            if "skyrim" in searchable and ("elder scrolls" in searchable or "special edition" in searchable):
                return "gog"
    except OSError:
        pass
    return None

def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def _write_json_atomic(path: Path, payload: dict) -> None:
    if path.is_symlink():
        raise OSError(f"Refusing to write through a symlink: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(temporary, flags, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise

def _game_root(game_path: Path) -> Path:
    game = Path(game_path).expanduser()
    if game.is_symlink() or not game.is_dir():
        raise ValueError("The detected Skyrim folder is missing or is a symlink.")
    resolved = game.resolve(strict=True)
    executable = resolved / "SkyrimSE.exe"
    if executable.is_symlink() or not executable.is_file():
        raise ValueError("SkyrimSE.exe is missing or unsafe.")
    return resolved

def _ensure_virtual_storage_directory(path: Path) -> Path:
    """Create one Wyrd storage directory while rejecting symlinked components."""
    absolute = Path(path).expanduser().absolute()
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current = current / part
        if current.is_symlink():
            raise OSError(f"Wyrd virtual-deployment storage contains a symlink: {current}")
        if current.exists() and not current.is_dir():
            raise OSError(f"Wyrd virtual-deployment storage path is not a directory: {current}")
        if not current.exists():
            current.mkdir()
    return absolute.resolve(strict=True)

def _verify_staged_skse_layer(layer_dir: Path, expected_files: dict[str, dict], layer_id: str) -> dict:
    """Verify every staged SKSE file and reject unrecorded/unsafe entries."""
    manifest_path = layer_dir / "layer.json"
    payload_dir = layer_dir / "payload"
    if (
        layer_dir.is_symlink() or not layer_dir.is_dir()
        or manifest_path.is_symlink() or not manifest_path.is_file()
        or payload_dir.is_symlink() or not payload_dir.is_dir()
    ):
        raise OSError("Existing SKSE virtual layer is missing its safe payload or layer manifest.")
    if {item.name for item in layer_dir.iterdir()} != {"layer.json", "payload"}:
        raise ValueError("Existing SKSE virtual layer contains unexpected top-level entries.")
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    if (
        not isinstance(payload, dict)
        or payload.get("managed_by") != "Wyrd-SKSE-VirtualLayer"
        or payload.get("layer_id") != layer_id
        or payload.get("files") != expected_files
    ):
        raise ValueError("Existing SKSE virtual layer ownership manifest does not match the verified source.")
    expected_paths = {Path(relative) for relative in expected_files}
    seen_files = set()
    for item in layer_dir.rglob("*"):
        if item.is_symlink():
            raise OSError(f"Existing SKSE virtual layer contains a symlink: {item}")
        if item.is_dir():
            continue
        if not item.is_file():
            raise OSError(f"Existing SKSE virtual layer contains a non-regular entry: {item}")
        if item == manifest_path:
            continue
        if payload_dir not in item.parents:
            raise ValueError(f"Existing SKSE virtual layer contains an unrecorded file: {item.relative_to(layer_dir)}")
        relative = item.relative_to(payload_dir)
        if relative not in expected_paths:
            raise ValueError(f"Existing SKSE virtual layer contains an unrecorded file: {relative}")
        record = expected_files[relative.as_posix()]
        if _sha256(item) != record["sha256"] or item.stat().st_size != record["size"]:
            raise OSError(f"Existing SKSE virtual layer file failed hash verification: {relative}")
        seen_files.add(relative)
    if seen_files != expected_paths:
        missing = sorted(path.as_posix() for path in expected_paths - seen_files)
        raise OSError("Existing SKSE virtual layer is incomplete: " + ", ".join(missing[:12]))
    return payload

def _copy_skse_file_verified(source: Path, destination: Path, expected: dict) -> None:
    """Copy one verified regular file without following links or changing its source."""
    source_fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    destination_fd = None
    digest = hashlib.sha256()
    total = 0
    try:
        source_stat = os.fstat(source_fd)
        if not stat.S_ISREG(source_stat.st_mode):
            raise OSError(f"SKSE source is not a regular file: {source}")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        destination_fd = os.open(destination, flags, 0o644)
        with os.fdopen(source_fd, "rb") as input_stream:
            source_fd = -1
            with os.fdopen(destination_fd, "wb") as output_stream:
                destination_fd = None
                for chunk in iter(lambda: input_stream.read(1024 * 1024), b""):
                    output_stream.write(chunk)
                    digest.update(chunk)
                    total += len(chunk)
                output_stream.flush()
                os.fsync(output_stream.fileno())
        if digest.hexdigest() != expected["sha256"] or total != int(expected["size"]):
            raise OSError(f"SKSE source changed while staging; hash or size mismatch: {source}")
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    finally:
        if source_fd >= 0:
            os.close(source_fd)
        if destination_fd is not None:
            os.close(destination_fd)

def _seven_zip() -> str:
    for name in ("7zz", "7z", "7za"):
        candidate = shutil.which(name)
        if candidate:
            return candidate
    raise RuntimeError(
        "A 7-Zip command is required to unpack the official SKSE archive. "
        "Install 7-Zip (7zz/7z) on Linux, then refresh this page."
    )

def _notify_progress(callback: Callable[[str], None] | None, message: str) -> None:
    """Send best-effort progress text without allowing UI observers to break installation."""
    if callback is None:
        return
    try:
        callback(message)
    except Exception:
        pass

def _download_archive(
    url: str,
    destination: Path,
    maximum: int,
    progress_callback: Callable[[str], None] | None = None,
) -> str:
    parsed_url = urlparse(url)
    if parsed_url.scheme != "https" or parsed_url.netloc != "skse.silverlock.org":
        raise ValueError("SKSE archive URL is not an approved official HTTPS source.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_symlink():
        raise OSError("Cached SKSE archive path is a symlink; refusing to replace it.")
    temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.part")
    total = 0
    try:
        _notify_progress(progress_callback, "Connecting to the official SKSE download…")
        request = Request(url, headers={"User-Agent": "Wyrd-SKSE-Manager/1.0"})
        with urlopen(request, timeout=30) as response, temporary.open("xb") as output:
            try:
                content_length = int(response.headers.get("Content-Length", "0"))
            except (TypeError, ValueError):
                content_length = 0
            last_percent = -1
            final_url = urlparse(response.geturl())
            if final_url.scheme != "https" or final_url.netloc != "skse.silverlock.org":
                raise ValueError("SKSE download redirected away from the official HTTPS host.")
            while True:
                chunk = response.read(128 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > maximum:
                    raise ValueError("Official SKSE archive exceeded the expected safety size limit.")
                output.write(chunk)
                if content_length > 0:
                    percent = min(100, int(total * 100 / content_length))
                    if percent != last_percent:
                        _notify_progress(progress_callback, f"Downloading official SKSE archive… {percent}%")
                        last_percent = percent
            output.flush()
            os.fsync(output.fileno())
        if total < 1024:
            raise ValueError("The downloaded SKSE archive is unexpectedly small.")
        os.replace(temporary, destination)
        _notify_progress(progress_callback, "Download complete. Verifying the archive…")
        return _sha256(destination)
    finally:
        temporary.unlink(missing_ok=True)

def _archive_member_paths(listing: str) -> list[str]:
    paths: list[str] = []
    current_path: str | None = None
    current_fields: dict[str, str] = {}

    seen_first_path = False

    def finish() -> None:
        nonlocal seen_first_path
        if current_path is None:
            return
        # 7-Zip's -slt output starts with the archive's own absolute path.
        # Skip that header entry; all following Path entries are members.
        if not seen_first_path:
            seen_first_path = True
            return
        normalized = current_path.replace("\\", "/")
        path = PurePosixPath(normalized)
        if path.is_absolute() or re.match(r"^[A-Za-z]:", normalized):
            raise ValueError(f"Archive contains an absolute path: {current_path}")
        if any(part in {"", ".", ".."} for part in path.parts):
            raise ValueError(f"Archive contains an unsafe path: {current_path}")
        if "Symbolic Link" in current_fields or "Hard Link" in current_fields:
            raise ValueError(f"Archive contains a link entry that Wyrd will not extract: {current_path}")
        if normalized in paths:
            raise ValueError(f"Archive contains duplicate entries for: {current_path}")
        paths.append(normalized)

    for line in listing.splitlines():
        if line.startswith("Path = "):
            finish()
            current_path = line[7:].strip()
            current_fields = {}
        elif " = " in line and current_path is not None:
            key, value = line.split(" = ", 1)
            current_fields[key] = value
    finish()
    if not paths:
        raise ValueError("Could not read the SKSE archive's member list.")
    if len(paths) > 5000:
        raise ValueError("SKSE archive has an unexpected number of entries.")
    return paths

def _is_pe64_x64(path: Path) -> bool:
    try:
        with path.open("rb") as stream:
            header = stream.read(4096)
        if len(header) < 0x40 or header[:2] != b"MZ":
            return False
        pe_offset = int.from_bytes(header[0x3C:0x40], "little")
        if pe_offset + 26 > len(header) or header[pe_offset:pe_offset + 4] != b"PE\0\0":
            return False
        machine = int.from_bytes(header[pe_offset + 4:pe_offset + 6], "little")
        optional_magic = int.from_bytes(header[pe_offset + 24:pe_offset + 26], "little")
        return machine == 0x8664 and optional_magic == 0x20B
    except OSError:
        return False

def _extract_payload(
    archive: Path,
    build: dict,
    work_root: Path,
    progress_callback: Callable[[str], None] | None = None,
) -> tuple[dict[str, Path], Path]:
    seven_zip = _seven_zip()
    _notify_progress(progress_callback, "Checking archive integrity…")
    test = subprocess.run(
        [seven_zip, "t", str(archive)], capture_output=True, text=True,
        timeout=60, check=False,
    )
    if test.returncode != 0:
        raise ValueError("The SKSE archive failed 7-Zip's integrity test.")
    _notify_progress(progress_callback, "Inspecting the archive contents…")
    listing = subprocess.run(
        [seven_zip, "l", "-slt", str(archive)], capture_output=True, text=True,
        timeout=30, check=False,
    )
    if listing.returncode != 0:
        raise ValueError("Could not inspect the SKSE archive before extraction.")
    _archive_member_paths(listing.stdout)
    extract_dir = work_root / f"extract-{uuid.uuid4().hex}"
    extract_dir.mkdir(parents=True, exist_ok=False)
    try:
        _notify_progress(progress_callback, "Extracting SKSE files…")
        extracted = subprocess.run(
            [seven_zip, "x", "-y", f"-o{extract_dir}", str(archive)],
            capture_output=True, text=True, timeout=90, check=False,
        )
        if extracted.returncode != 0:
            raise ValueError("SKSE archive extraction failed.")
        _notify_progress(progress_callback, "Validating the loader, runtime DLL and base scripts…")
        files = []
        total_size = 0
        for item in extract_dir.rglob("*"):
            if item.is_symlink():
                raise ValueError("Extracted SKSE archive contains a symlink; installation refused.")
            try:
                item.resolve(strict=True).relative_to(extract_dir.resolve(strict=True))
            except (OSError, ValueError, RuntimeError):
                raise ValueError("Extracted SKSE path escaped the temporary directory.")
            if item.is_file():
                total_size += item.stat().st_size
                files.append(item)
        if total_size > 32 * 1024 * 1024 or len(files) > 5000:
            raise ValueError("Extracted SKSE package exceeded its safety limits.")
    
        loader_candidates = [
            item for item in files if item.name.casefold() == "skse64_loader.exe"
        ]
        package_root = None
        runtime_dll = None
        for loader in loader_candidates:
            matching_dll = next(
                (item for item in loader.parent.iterdir()
                 if item.is_file() and not item.is_symlink()
                 and item.name.casefold() == build["runtime_dll"].casefold()),
                None,
            )
            if matching_dll is not None:
                package_root = loader.parent
                runtime_dll = matching_dll
                break
        if package_root is None or runtime_dll is None:
            raise ValueError(
                f"Official archive does not contain skse64_loader.exe and {build['runtime_dll']} together."
            )
        loader = package_root / "skse64_loader.exe"
        if not _is_pe64_x64(loader) or not _is_pe64_x64(runtime_dll):
            raise ValueError("SKSE loader/runtime DLL are not valid 64-bit Windows PE files.")
    
        payload: dict[str, Path] = {
            "skse64_loader.exe": loader,
            build["runtime_dll"]: runtime_dll,
        }
        for item in package_root.iterdir():
            if (item.is_file() and not item.is_symlink()
                    and item.name.casefold().startswith("skse64_")
                    and item.suffix.casefold() == ".dll"):
                if not _is_pe64_x64(item):
                    raise ValueError(f"SKSE DLL is not a valid x64 PE file: {item.name}")
                payload[item.name] = item
    
        script_roots = [
            item for item in files
            if item.is_file() and item.suffix.casefold() == ".pex"
            and [part.casefold() for part in item.relative_to(extract_dir).parts][-2:-1] == ["scripts"]
        ]
        if not script_roots:
            # Some archive versions may wrap the standard Data/Scripts directory in
            # one extra top-level folder. Accept only a Scripts parent directory.
            script_roots = [
                item for item in files
                if item.is_file() and item.suffix.casefold() == ".pex"
                and any(part.casefold() == "scripts" for part in item.relative_to(extract_dir).parts[:-1])
            ]
        for item in script_roots:
            relative = item.relative_to(extract_dir)
            parts = list(relative.parts)
            script_index = next(
                index for index, part in enumerate(parts[:-1])
                if part.casefold() == "scripts"
            )
            if script_index < 1 or parts[script_index - 1].casefold() != "data":
                raise ValueError(f"Unexpected SKSE script path: {relative}")
            script_relative = Path("Data") / "Scripts" / Path(*parts[script_index + 1:])
            if script_relative.suffix.casefold() != ".pex":
                continue
            key = script_relative.as_posix()
            if key in payload:
                raise ValueError(f"Duplicate SKSE payload path: {key}")
            payload[key] = item
    
        if not any(key.startswith("Data/Scripts/") for key in payload):
            raise ValueError("Official archive contains no compiled SKSE Data/Scripts files.")
        if not payload:
            raise ValueError("Official SKSE archive produced no installable files.")
        return payload, extract_dir
    except BaseException:
        shutil.rmtree(extract_dir, ignore_errors=True)
        raise
