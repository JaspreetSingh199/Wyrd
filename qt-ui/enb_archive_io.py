"""Safe inspection and extraction of user-supplied ZIP, 7z and RAR archives.

The archive is treated as an opaque container. This module validates container
metadata and paths only; package-specific selection and interpretation happen
in the ENB manager. ZIP uses the Python standard library. 7z and RAR require
a local 7-Zip executable (7zz, 7z or 7za). Wyrd does not download archive tools.
"""

from __future__ import annotations

import os
import re
import selectors
import shutil
import stat
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable


MAX_ARCHIVE_BYTES = 2 * 1024 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 20_000
MAX_FILE_BYTES = 512 * 1024 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
COMPRESSION_RATIO_WARNING_THRESHOLD = 300
MAX_LISTING_BYTES = 16 * 1024 * 1024
SUPPORTED_SUFFIXES = {".zip", ".7z", ".rar"}
_CHUNK_SIZE = 1024 * 1024


class ArchiveSafetyError(ValueError):
    """The selected archive is unsupported or violates an import safety rule."""


def _notify(callback: Callable[[str], None] | None, message: str) -> None:
    if callback is None:
        return
    try:
        callback(message)
    except Exception:
        pass


def _hashable_archive(path: Path) -> Path:
    archive = Path(path).expanduser()
    if archive.is_symlink() or not archive.is_file():
        raise ArchiveSafetyError("Choose a regular archive file. Symlinks are not accepted.")
    try:
        resolved = archive.resolve(strict=True)
        size = resolved.stat().st_size
    except OSError as error:
        raise ArchiveSafetyError(f"Could not inspect the selected archive: {error}") from error
    if size <= 0 or size > MAX_ARCHIVE_BYTES:
        raise ArchiveSafetyError(
            f"Archive size must be between 1 byte and {MAX_ARCHIVE_BYTES // (1024 * 1024)} MiB."
        )
    if resolved.suffix.casefold() not in SUPPORTED_SUFFIXES:
        raise ArchiveSafetyError("Supported archives are ZIP, 7z and RAR.")
    return resolved


def _seven_zip() -> str:
    for name in ("7zz", "7z", "7za"):
        executable = shutil.which(name)
        if executable:
            return executable
    raise ArchiveSafetyError(
        "This archive needs 7-Zip support. Install 7zz, 7z or 7za on this system, then try again. "
        "ZIP archives do not need an external tool."
    )


def _normalise_member(raw: str, *, directory: bool) -> str:
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise ArchiveSafetyError("The archive contains an empty or invalid entry name.")
    if any(ord(char) < 32 for char in raw):
        raise ArchiveSafetyError("The archive contains control characters in an entry name.")
    name = raw.replace("\\", "/")
    if name.startswith("/") or name.startswith("//") or re.match(r"^[A-Za-z]:", name):
        raise ArchiveSafetyError(f"Absolute or drive-qualified archive path is not allowed: {raw!r}")
    if directory and name.endswith("/"):
        name = name[:-1]
    parts = name.split("/")
    if not name or any(part in {"", ".", ".."} for part in parts):
        raise ArchiveSafetyError(f"Archive path traversal or empty path component: {raw!r}")
    if any(any(char in part for char in '<>:"|?*') for part in parts):
        raise ArchiveSafetyError(f"Windows-invalid or alternate-stream path is not allowed: {raw!r}")
    if parts[0].startswith("-"):
        raise ArchiveSafetyError(f"Archive paths beginning with a switch prefix are not allowed: {raw!r}")
    if len(name.encode("utf-8")) > 1024 or any(len(part.encode("utf-8")) > 240 for part in parts):
        raise ArchiveSafetyError(f"Archive path exceeds the supported Windows path limits: {raw!r}")
    reserved = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    for part in parts:
        stem = part.split(".", 1)[0].upper()
        if (
            part.rstrip(" .") != part
            or stem in reserved
            or re.fullmatch(r"(?:COM|LPT)[1-9]", stem)
        ):
            raise ArchiveSafetyError(f"Windows-special archive path is not allowed: {raw!r}")
    return PurePosixPath(*parts).as_posix()


def _validate_entries(entries: list[dict]) -> list[dict]:
    if len(entries) > MAX_ARCHIVE_ENTRIES:
        raise ArchiveSafetyError(f"The archive contains more than {MAX_ARCHIVE_ENTRIES:,} entries.")
    seen: dict[str, dict] = {}
    total_size = 0
    files = 0
    for entry in entries:
        if entry.get("link") or entry.get("special") or entry.get("encrypted"):
            raise ArchiveSafetyError(
                f"Links, special files and encrypted entries are not accepted: {entry.get('path', 'unknown')}"
            )
        normal = _normalise_member(str(entry.get("path", "")), directory=bool(entry.get("directory")))
        key = normal.casefold()
        if key in seen:
            raise ArchiveSafetyError(f"Duplicate or case-colliding archive path: {normal}")
        entry["path"] = normal
        seen[key] = entry
        if entry.get("directory"):
            entry["size"] = 0
            continue
        size = entry.get("size")
        packed = entry.get("packed_size")
        if not isinstance(size, int) or size < 0 or size > MAX_FILE_BYTES:
            raise ArchiveSafetyError(f"Archive entry has an invalid or excessive size: {normal}")
        if not isinstance(packed, int) or packed < 0:
            packed = 0
        compression_ratio = (
            (size / packed) if size and packed > 0 else None
        )
        entry["compression_ratio"] = compression_ratio
        entry["compression_warning"] = bool(
            size and (
                packed == 0
                or compression_ratio is None
                or compression_ratio > COMPRESSION_RATIO_WARNING_THRESHOLD
            )
        )
        total_size += size
        files += 1
        if total_size > MAX_TOTAL_BYTES:
            raise ArchiveSafetyError(
                f"Expanded archive content exceeds {MAX_TOTAL_BYTES // (1024 * 1024)} MiB."
            )
    for key, entry in seen.items():
        parts = key.split("/")
        for index in range(1, len(parts)):
            parent = "/".join(parts[:index])
            existing = seen.get(parent)
            if existing is not None and not existing.get("directory"):
                raise ArchiveSafetyError(
                    f"An archive file is also used as a parent directory: {entry['path']}"
                )
    if files == 0:
        raise ArchiveSafetyError("The archive contains no regular files.")
    return entries


def _inspect_zip(archive: Path) -> list[dict]:
    entries = []
    try:
        with zipfile.ZipFile(archive) as package:
            for info in package.infolist():
                directory = info.is_dir()
                mode = (info.external_attr >> 16) & 0xFFFF
                file_type = stat.S_IFMT(mode)
                if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
                    entries.append({
                        "path": info.filename, "size": info.file_size,
                        "packed_size": info.compress_size, "directory": directory,
                        "link": file_type == stat.S_IFLNK, "special": file_type not in (stat.S_IFLNK,),
                        "encrypted": bool(info.flag_bits & 0x1),
                    })
                    continue
                if file_type == stat.S_IFDIR and not directory:
                    raise ArchiveSafetyError(f"ZIP directory metadata conflicts with its name: {info.filename}")
                if file_type == stat.S_IFREG and directory:
                    raise ArchiveSafetyError(f"ZIP file metadata conflicts with its name: {info.filename}")
                if info.compress_type not in {
                    zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED,
                    zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA,
                }:
                    raise ArchiveSafetyError(f"Unsupported ZIP compression method: {info.filename}")
                entries.append({
                    "path": info.filename, "size": info.file_size,
                    "packed_size": info.compress_size, "directory": directory,
                    "link": False, "special": False,
                    "encrypted": bool(info.flag_bits & 0x1),
                })
    except (zipfile.BadZipFile, OSError, RuntimeError) as error:
        if isinstance(error, ArchiveSafetyError):
            raise
        raise ArchiveSafetyError(f"Could not read ZIP archive: {error}") from error
    return _validate_entries(entries)


def _run_listing(command: list[str]) -> str:
    # Spool listing output to disk so a malicious archive cannot make
    # communicate() allocate an unbounded amount of memory before the limit
    # is checked.
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as error_output:
        try:
            process = subprocess.Popen(
                command, stdout=output, stderr=error_output,
            )
        except OSError as error:
            raise ArchiveSafetyError(f"Could not start the local 7-Zip tool: {error}") from error
        try:
            process.wait(timeout=90)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise ArchiveSafetyError("Archive inspection timed out; no files were extracted.")
        listing_size = output.tell()
        if listing_size > MAX_LISTING_BYTES:
            raise ArchiveSafetyError("Archive listing is too large to inspect safely.")
        error_output.seek(max(0, error_output.tell() - 800))
        detail = error_output.read(800).decode("utf-8", errors="replace").strip()
        if process.returncode != 0:
            raise ArchiveSafetyError(f"7-Zip could not inspect this archive. {detail}")
        output.seek(0)
        try:
            return output.read(MAX_LISTING_BYTES + 1).decode("utf-8-sig", errors="strict")
        except UnicodeDecodeError as error:
            raise ArchiveSafetyError("7-Zip returned an invalid UTF-8 archive listing.") from error


def _listing_flag_is_set(fields: dict[str, str], name: str) -> bool:
    value = fields.get(name, "").strip().casefold()
    return value not in {"", "-", "0", "false", "no"}


def _inspect_seven_zip(archive: Path) -> list[dict]:
    tool = _seven_zip()
    listing = _run_listing([tool, "l", "-slt", "-sccUTF-8", str(archive)])
    if "----------" not in listing:
        raise ArchiveSafetyError("7-Zip returned an unrecognised archive listing.")
    body = listing.split("----------", 1)[1]
    entries = []
    for block in re.split(r"\r?\n\s*\r?\n", body):
        fields = {}
        for line in block.splitlines():
            if " = " in line:
                key, value = line.split(" = ", 1)
                fields[key.strip()] = value.strip()
        raw_path = fields.get("Path")
        if not raw_path:
            continue

        # The 7z container format does not consistently emit the "Folder"
        # property used by ZIP/RAR listings. Native 7z listings identify
        # directories through Attributes = D (and may include a Unix mode
        # token such as drwxr-xr-x in the same value).
        attributes = fields.get("Attributes", "")
        attribute_tokens = attributes.split()
        attribute_mode = next(
            (
                token for token in attribute_tokens
                if len(token) >= 10
                and token[0] in "-dlbcp"
                and re.fullmatch(r"[rwxStT-]{9}", token[1:10])
            ),
            "",
        )
        mode = fields.get("Mode", "") or attribute_mode
        directory = (
            fields.get("Folder") == "+"
            or "D" in attribute_tokens
            or mode.startswith("d")
            or raw_path.endswith(("/", "\\\\"))
        )
        if (
            "Size" not in fields
            and fields.get("Folder") not in {"+", "-"}
            and not directory
            and not mode
        ):
            continue
        encrypted = fields.get("Encrypted") == "+"
        symbolic = (
            _listing_flag_is_set(fields, "Symbolic Link")
            or _listing_flag_is_set(fields, "Hard Link")
        )
        special = (
            _listing_flag_is_set(fields, "Reparse Point")
            or _listing_flag_is_set(fields, "Alternate Stream")
        )
        if mode:
            if mode.startswith(("-", "d", "l", "b", "c", "p", "s")):
                if mode[0] not in {"-", "d"}:
                    symbolic = symbolic or mode[0] == "l"
                    special = special or mode[0] not in {"-", "d", "l"}
                if mode[0] == "d" and not directory:
                    special = True
                if mode[0] == "-" and directory:
                    special = True
            elif re.fullmatch(r"[0-7]+", mode):
                file_type = stat.S_IFMT(int(mode, 8))
                if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
                    symbolic = symbolic or file_type == stat.S_IFLNK
                    special = special or file_type not in (stat.S_IFLNK,)
        entries.append({
            "path": raw_path,
            "size": int(fields.get("Size", "0") or "0"),
            "packed_size": int(fields.get("Packed Size", "0") or "0"),
            "directory": directory,
            "link": symbolic,
            "special": special,
            "encrypted": encrypted,
        })
    return _validate_entries(entries)


def inspect_user_archive(archive_path: Path) -> dict:
    """Read archive metadata and return a safe, deterministic file inventory."""
    archive = _hashable_archive(Path(archive_path))
    if archive.suffix.casefold() == ".zip":
        entries = _inspect_zip(archive)
    else:
        entries = _inspect_seven_zip(archive)
    files = [entry for entry in entries if not entry["directory"]]
    return {
        "ok": True,
        "archive_path": str(archive),
        "archive_name": archive.name,
        "archive_format": archive.suffix[1:].upper(),
        "entry_count": len(entries),
        "file_count": len(files),
        "total_size": sum(entry["size"] for entry in files),
        "entries": entries,
    }


def _stage_path(root: Path, relative: str) -> Path:
    rel = _normalise_member(relative, directory=False)
    target = root
    for index, part in enumerate(PurePosixPath(rel).parts):
        target = target / part
        final = index == len(PurePosixPath(rel).parts) - 1
        if target.is_symlink():
            raise ArchiveSafetyError(f"Extraction encountered a symlink in staging: {target}")
        if not final and target.exists() and not target.is_dir():
            raise ArchiveSafetyError(f"Extraction path parent is not a directory: {target}")
        if not final and not target.exists():
            target.mkdir()
    try:
        target.resolve(strict=False).relative_to(root.resolve(strict=True))
    except (OSError, ValueError, RuntimeError) as error:
        raise ArchiveSafetyError(f"Extraction path escapes staging: {relative}") from error
    return target


def _write_exclusive(path: Path, chunks: Iterable[bytes], expected_size: int) -> int:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    written = 0
    try:
        with os.fdopen(descriptor, "wb") as output:
            for chunk in chunks:
                written += len(chunk)
                if written > MAX_FILE_BYTES or written > expected_size:
                    raise ArchiveSafetyError(f"Extracted content exceeded its declared size: {path.name}")
                output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    if written != expected_size:
        path.unlink(missing_ok=True)
        raise ArchiveSafetyError(f"Extracted size did not match the archive listing: {path.name}")
    return written


def _zip_chunks(package: zipfile.ZipFile, info: zipfile.ZipInfo):
    with package.open(info, "r") as source:
        while True:
            chunk = source.read(_CHUNK_SIZE)
            if not chunk:
                break
            yield chunk


def _seven_zip_chunks(tool: str, archive: Path, member: str, expected_size: int, destination: Path) -> int:
    command = [tool, "e", "-so", "-spd", str(archive), member]
    written = 0
    with tempfile.TemporaryFile() as error_output:
        try:
            process = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=error_output,
            )
        except OSError as error:
            raise ArchiveSafetyError(f"Could not start 7-Zip extraction: {error}") from error
        selector = selectors.DefaultSelector()
        created = False
        try:
            assert process.stdout is not None
            selector.register(process.stdout, selectors.EVENT_READ)
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(destination, flags, 0o600)
            created = True
            with os.fdopen(descriptor, "wb") as output:
                deadline = time.monotonic() + 120
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise ArchiveSafetyError(f"7-Zip extraction timed out: {member}")
                    events = selector.select(min(remaining, 0.5))
                    if not events:
                        continue
                    chunk = os.read(process.stdout.fileno(), _CHUNK_SIZE)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > MAX_FILE_BYTES or written > expected_size:
                        raise ArchiveSafetyError(f"Extracted content exceeded its declared size: {member}")
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            remaining = max(1.0, deadline - time.monotonic())
            try:
                return_code = process.wait(timeout=remaining)
            except subprocess.TimeoutExpired as error:
                raise ArchiveSafetyError(f"7-Zip extraction timed out: {member}") from error
            if return_code != 0:
                error_output.seek(max(0, error_output.tell() - 800))
                detail = error_output.read(800).decode("utf-8", errors="replace").strip()
                raise ArchiveSafetyError(
                    f"7-Zip reported an extraction or CRC error for {member}. {detail}"
                )
            if written != expected_size:
                raise ArchiveSafetyError(f"Extracted size did not match the listing: {member}")
            return written
        except BaseException:
            if process.poll() is None:
                process.kill()
            process.wait()
            if created:
                destination.unlink(missing_ok=True)
            raise
        finally:
            selector.close()
            if process.stdout is not None:
                process.stdout.close()


def extract_selected_archive(
    archive_path: Path,
    destination: Path,
    selected_paths: Iterable[str] | None = None,
    *,
    progress_callback: Callable[[str], None] | None = None,
) -> dict:
    """Extract validated regular files into a newly-created isolated directory.

    The destination must not already exist. On any error, only the directory
    created by this function is removed.
    """
    archive = _hashable_archive(Path(archive_path))
    inspection = inspect_user_archive(archive)
    allowed = None
    if selected_paths is not None:
        allowed = {_normalise_member(path, directory=False) for path in selected_paths}
    selected = [
        entry for entry in inspection["entries"]
        if not entry["directory"] and (allowed is None or entry["path"] in allowed)
    ]
    if allowed is not None and {entry["path"] for entry in selected} != allowed:
        missing = sorted(allowed - {entry["path"] for entry in selected})
        raise ArchiveSafetyError("Selected archive entries were not found: " + ", ".join(missing[:8]))
    if not selected:
        raise ArchiveSafetyError("No regular files were selected for extraction.")
    total = sum(entry["size"] for entry in selected)
    if total > MAX_TOTAL_BYTES:
        raise ArchiveSafetyError("Selected files exceed the safe expanded-size limit.")

    stage = Path(destination).expanduser()
    if stage.exists() or stage.is_symlink():
        raise ArchiveSafetyError("The extraction staging directory already exists.")
    parent = stage.parent
    if parent.is_symlink() or not parent.is_dir():
        raise ArchiveSafetyError("The extraction staging parent is missing or unsafe.")
    stage.mkdir(mode=0o700)
    extracted = []
    try:
        _notify(progress_callback, f"Extracting {len(selected)} archive file(s)…")
        if archive.suffix.casefold() == ".zip":
            with zipfile.ZipFile(archive) as package:
                infos = {info.filename.replace("\\", "/").rstrip("/"): info for info in package.infolist() if not info.is_dir()}
                for index, entry in enumerate(selected, 1):
                    target = _stage_path(stage, entry["path"])
                    _write_exclusive(target, _zip_chunks(package, infos[entry["path"]]), entry["size"])
                    extracted.append({"path": entry["path"], "size": entry["size"]})
                    _notify(progress_callback, f"Extracting files… {index}/{len(selected)}")
        else:
            tool = _seven_zip()
            for index, entry in enumerate(selected, 1):
                target = _stage_path(stage, entry["path"])
                _seven_zip_chunks(tool, archive, entry["path"], entry["size"], target)
                extracted.append({"path": entry["path"], "size": entry["size"]})
                _notify(progress_callback, f"Extracting files… {index}/{len(selected)}")
        return {
            "ok": True, "staging_path": str(stage), "file_count": len(extracted),
            "total_size": sum(item["size"] for item in extracted), "files": extracted,
        }
    except ArchiveSafetyError:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    except (zipfile.BadZipFile, RuntimeError, OSError) as error:
        shutil.rmtree(stage, ignore_errors=True)
        raise ArchiveSafetyError(
            f"Archive extraction failed or integrity verification failed: {error}"
        ) from error
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
