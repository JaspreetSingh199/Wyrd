"""Immutable ENB wrapper/preset library with Wyrd-owned activation state.

All imported content stays under Wyrd's data directory. Activation updates one
per-game Wyrd manifest; this module never writes to the physical Skyrim folder.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Callable

from enb_archive_io import (
    ArchiveSafetyError,
    extract_selected_archive,
    inspect_user_archive,
)
from proton_runtime import managed_paths


SCHEMA = 1
PACKAGE_MARKER = "Wyrd-ENB-Package"
STATE_MARKER = "Wyrd-ENB-Activation"
PACKAGE_TYPES = {"wrapper", "preset"}
WRAPPER_FILES = {"d3d11.dll", "d3dcompiler_46e.dll"}
PRESET_SUFFIXES = {
    ".ini", ".fx", ".fxh", ".bmp", ".png", ".jpg", ".jpeg", ".dds",
    ".tga", ".tif", ".tiff", ".hdr", ".cube", ".lut", ".txt",
}
EXECUTABLE_SUFFIXES = {
    ".dll", ".exe", ".asi", ".com", ".scr", ".bat", ".cmd", ".ps1",
    ".sh", ".so", ".dylib", ".msi",
}


class EnbManagerError(RuntimeError):
    """A package, activation record or import operation could not be verified."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _game_root(path: Path) -> Path:
    game = Path(path).expanduser()
    if game.is_symlink() or not game.is_dir():
        raise EnbManagerError("The detected Skyrim game directory is missing or unsafe.")
    game = game.resolve(strict=True)
    executable = game / "SkyrimSE.exe"
    if executable.is_symlink() or not executable.is_file():
        raise EnbManagerError("SkyrimSE.exe is missing from the detected game directory.")
    return game


def _ensure_directory(path: Path) -> Path:
    """Create one Wyrd-owned directory after checking every component for links."""
    target = Path(path).expanduser()
    missing = []
    cursor = target
    while not cursor.exists():
        if cursor.is_symlink():
            raise EnbManagerError(f"Wyrd ENB storage contains a symlink: {cursor}")
        missing.append(cursor)
        if cursor.parent == cursor:
            break
        cursor = cursor.parent
    if cursor.is_symlink() or not cursor.is_dir():
        raise EnbManagerError(f"Wyrd ENB storage parent is missing or unsafe: {cursor}")
    # Also reject symlinked ancestors above the nearest existing parent. A
    # managed data root must not be redirected through a user-created link.
    for ancestor in (cursor, *cursor.parents):
        if ancestor.is_symlink():
            raise EnbManagerError(f"Wyrd ENB storage path contains a symlink: {ancestor}")
    for directory in reversed(missing):
        directory.mkdir(mode=0o700)
    if target.is_symlink() or not target.is_dir():
        raise EnbManagerError(f"Wyrd ENB storage directory is unsafe: {target}")
    return target.resolve(strict=True)


def _game_key(game: Path) -> str:
    return hashlib.sha256(str(game.resolve(strict=True)).encode("utf-8")).hexdigest()[:32]


def _game_state_root(game: Path, *, create: bool = False) -> Path:
    root = managed_paths()["root"] / "enb-v1" / "games" / _game_key(game)
    if create:
        return _ensure_directory(root)
    for ancestor in (root, *root.parents):
        if ancestor.is_symlink():
            raise EnbManagerError(f"Wyrd ENB state path contains a symlink: {ancestor}")
    return root


def _packages_root(game: Path, *, create: bool = False) -> Path:
    root = _game_state_root(game, create=create) / "packages"
    if create:
        return _ensure_directory(root)
    for ancestor in (root, *root.parents):
        if ancestor.is_symlink():
            raise EnbManagerError(f"Wyrd ENB package storage contains a symlink: {ancestor}")
    return root


def package_library_path(game_path: Path) -> Path:
    """Return the verified per-game ENB library directory for the Open Library action."""
    game = _game_root(game_path)
    return _packages_root(game, create=True)


def _activation_path(game: Path, *, create: bool = False) -> Path:
    root = _game_state_root(game, create=create)
    return root / "activation.json"


def _package_path(game: Path, package_id: str) -> Path:
    if not isinstance(package_id, str) or not re.fullmatch(r"[a-f0-9]{32}", package_id):
        raise EnbManagerError("The ENB package identifier is invalid.")
    return _packages_root(game) / package_id


def _safe_relative(value: str) -> str:
    if not isinstance(value, str) or not value or "\x00" in value:
        raise EnbManagerError("The ENB package contains an invalid relative path.")
    raw = value.replace("\\", "/")
    raw_parts = raw.split("/")
    parts = PurePosixPath(raw).parts
    if raw.startswith("/") or any(part in {"", ".", ".."} for part in raw_parts):
        raise EnbManagerError(f"Unsafe ENB package path: {value!r}")
    if re.match(r"^[A-Za-z]:", raw):
        raise EnbManagerError(f"Drive-qualified ENB package path is not allowed: {value!r}")
    if any(any(char in part for char in '<>:"|?*') for part in parts):
        raise EnbManagerError(f"Windows-invalid ENB package path: {value!r}")
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    for part in parts:
        if part != part.rstrip(" .") or not part.rstrip(" ."):
            raise EnbManagerError(f"Windows-invalid ENB package path component: {part!r}")
        if part.split(".", 1)[0].upper() in reserved:
            raise EnbManagerError(f"Windows-reserved ENB package path component: {part!r}")
    return PurePosixPath(*parts).as_posix()


def _write_json_atomic(path: Path, value: dict) -> None:
    if path.is_symlink():
        raise EnbManagerError(f"Refusing to replace a symlinked ENB state file: {path}")
    parent = _ensure_directory(path.parent)
    temporary = parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    encoded = json.dumps(value, indent=2, sort_keys=True).encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(temporary, flags, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(encoded)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _read_json(path: Path, label: str) -> dict:
    if path.is_symlink() or not path.is_file():
        raise EnbManagerError(f"Wyrd's {label} is missing or unsafe: {path}")
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise EnbManagerError(f"Could not read Wyrd's {label}: {error}") from error
    if not isinstance(result, dict):
        raise EnbManagerError(f"Wyrd's {label} is invalid.")
    return result


def _default_activation(game: Path) -> dict:
    return {
        "managed_by": STATE_MARKER,
        "schema": SCHEMA,
        "game_path": str(game),
        "wrapper_package_id": None,
        "preset_package_id": None,
        "profile_id": None,
        "updated_at": None,
    }


def _read_activation(game: Path, *, verify_packages: bool = True) -> dict:
    path = _activation_path(game)
    if path.is_symlink():
        raise EnbManagerError(f"Wyrd's ENB activation manifest is a symlink: {path}")
    if not path.exists():
        return _default_activation(game)
    record = _read_json(path, "ENB activation manifest")
    if (
        record.get("managed_by") != STATE_MARKER
        or record.get("schema") != SCHEMA
        or record.get("game_path") != str(game)
    ):
        raise EnbManagerError("Wyrd's ENB activation manifest does not match this Skyrim installation.")
    for package_type in ("wrapper", "preset"):
        package_id = record.get(f"{package_type}_package_id")
        if package_id is not None:
            if not isinstance(package_id, str) or not re.fullmatch(r"[a-f0-9]{32}", package_id):
                raise EnbManagerError(f"The active ENB {package_type} package identifier is invalid.")
            if verify_packages:
                package = _load_package(game, package_id)
                if package["package_type"] != package_type:
                    raise EnbManagerError(f"The active ENB {package_type} pointer references the wrong package type.")
    if record.get("preset_package_id") and not record.get("wrapper_package_id"):
        raise EnbManagerError("An ENB preset is selected without its required wrapper package.")
    profile_id = record.get("profile_id")
    if profile_id is not None and (
        not isinstance(profile_id, str) or not re.fullmatch(r"[a-f0-9]{32}", profile_id)
    ):
        raise EnbManagerError("The active ENB profile identifier is invalid.")
    return record


def _candidate_roots(inventory: dict, package_type: str) -> list[dict]:
    entries = [item for item in inventory["entries"] if not item.get("directory")]
    candidates: list[dict] = []
    if package_type == "wrapper":
        folders: dict[str, dict[str, str]] = {}
        for entry in entries:
            path = entry["path"]
            parts = PurePosixPath(path).parts
            if not parts or parts[-2:-1] == ():
                continue
            if parts[-2].casefold() != "wrapperversion":
                continue
            name = parts[-1].casefold()
            if name not in WRAPPER_FILES:
                continue
            parent = PurePosixPath(*parts[:-1]).as_posix()
            if parent == ".":
                parent = ""
            folders.setdefault(parent.casefold(), {"root": parent, "paths": {}})
            folders[parent.casefold()]["paths"][name] = path
        for folder in folders.values():
            if set(folder["paths"]) == WRAPPER_FILES:
                source_to_target = {
                    source: name for name, source in folder["paths"].items()
                }
                candidates.append({
                    "root": folder["root"],
                    "source_to_target": source_to_target,
                    "ignored_files": [],
                })
    elif package_type == "preset":
        seen_roots = set()
        for entry in entries:
            path = entry["path"]
            parts = PurePosixPath(path).parts
            if not parts or parts[-1].casefold() != "enbseries.ini":
                continue
            root = PurePosixPath(*parts[:-1]).as_posix()
            if root == ".":
                root = ""
            key = root.casefold()
            if key in seen_roots:
                continue
            seen_roots.add(key)
            prefix = root + "/" if root else ""
            selected: dict[str, str] = {}
            ignored = []
            for candidate in entries:
                source = candidate["path"]
                source_fold = source.casefold()
                prefix_fold = prefix.casefold()
                if PurePosixPath(source).name.casefold() == "enblocal.ini":
                    ignored.append(source)
                    continue
                if source_fold == (prefix + "enbseries.ini").casefold():
                    selected[source] = "enbseries.ini"
                    continue
                folder_prefix = (prefix + "enbseries/").casefold()
                if not source_fold.startswith(folder_prefix):
                    continue
                relative = source[len(prefix):]
                suffix = PurePosixPath(relative).suffix.casefold()
                if suffix in EXECUTABLE_SUFFIXES:
                    raise EnbManagerError(
                        f"Preset archive contains an executable payload that is not accepted: {source}"
                    )
                if suffix not in PRESET_SUFFIXES:
                    ignored.append(source)
                    continue
                # Canonicalise only the root folder. Child names are preserved.
                child = relative.split("/", 1)[1] if "/" in relative else ""
                if not child:
                    continue
                selected[source] = "enbseries/" + child
            if any(target == "enbseries.ini" for target in selected.values()):
                candidates.append({
                    "root": root,
                    "source_to_target": selected,
                    "ignored_files": ignored,
                })
    else:
        raise EnbManagerError("Unknown ENB package type.")
    return candidates


def inspect_enb_import_archive(archive_path: Path, package_type: str) -> dict:
    """Inspect a user archive and discover valid wrapper/preset roots without extracting."""
    if package_type not in PACKAGE_TYPES:
        raise EnbManagerError("Choose an ENB wrapper or preset archive.")
    archive = Path(archive_path).expanduser()
    if archive.is_symlink() or not archive.is_file():
        raise EnbManagerError("Choose a regular archive file. Symlinks are not accepted.")
    inventory = inspect_user_archive(archive)
    candidates = _candidate_roots(inventory, package_type)
    if not candidates:
        expected = (
            "WrapperVersion/d3d11.dll and WrapperVersion/d3dcompiler_46e.dll"
            if package_type == "wrapper" else
            "enbseries.ini and optional enbseries/ files"
        )
        raise EnbManagerError(f"This archive does not contain a supported {package_type} root ({expected}).")
    output = []
    for candidate in candidates:
        selected_paths = list(candidate["source_to_target"])
        selected_entries = [
            item for item in inventory["entries"]
            if not item.get("directory") and item["path"] in candidate["source_to_target"]
        ]
        output.append({
            "root": candidate["root"],
            "files": [
                {
                    "source": item["path"],
                    "target": candidate["source_to_target"][item["path"]],
                    "size": item["size"],
                }
                for item in selected_entries
            ],
            "selected_paths": selected_paths,
            "ignored_files": list(candidate["ignored_files"]),
            "file_count": len(selected_entries),
            "total_size": sum(item["size"] for item in selected_entries),
        })
    return {
        "ok": True,
        "archive_path": str(archive.resolve(strict=True)),
        "archive_name": archive.name,
        "archive_format": archive.suffix[1:].upper(),
        "archive_sha256": _sha256(archive),
        "package_type": package_type,
        "candidates": output,
        "message": f"Found {len(output)} valid {package_type} root(s) in {archive.name}.",
    }


def _validate_payload_type(package_type: str, files: dict[str, dict]) -> None:
    paths = set(files)
    if package_type == "wrapper":
        if paths != WRAPPER_FILES:
            raise EnbManagerError("An ENB wrapper package must contain exactly d3d11.dll and d3dcompiler_46e.dll.")
        return
    if package_type != "preset" or "enbseries.ini" not in paths:
        raise EnbManagerError("An ENB preset package must contain enbseries.ini.")
    for relative in paths:
        safe = _safe_relative(relative)
        suffix = PurePosixPath(safe).suffix.casefold()
        if safe == "enbseries.ini":
            continue
        if not safe.casefold().startswith("enbseries/"):
            raise EnbManagerError(f"Preset payload is outside the ENBSeries folder: {safe}")
        if suffix in EXECUTABLE_SUFFIXES or suffix not in PRESET_SUFFIXES:
            raise EnbManagerError(f"Unsupported ENB preset asset: {safe}")


def _load_package(game: Path, package_id: str) -> dict:
    package_root = _package_path(game, package_id)
    if package_root.is_symlink() or not package_root.is_dir():
        raise EnbManagerError(f"Imported ENB package is missing or unsafe: {package_id}")
    manifest = _read_json(package_root / "manifest.json", "ENB package manifest")
    if (
        manifest.get("managed_by") != PACKAGE_MARKER
        or manifest.get("schema") != SCHEMA
        or manifest.get("package_id") != package_id
        or manifest.get("game_path") != str(game)
        or manifest.get("package_type") not in PACKAGE_TYPES
        or not isinstance(manifest.get("files"), dict)
    ):
        raise EnbManagerError(f"Imported ENB package manifest is invalid: {package_id}")
    files: dict[str, dict] = {}
    seen = set()
    payload = package_root / "payload"
    if payload.is_symlink() or not payload.is_dir():
        raise EnbManagerError(f"Imported ENB package payload is missing or unsafe: {package_id}")
    for raw, info in manifest["files"].items():
        relative = _safe_relative(raw)
        if relative.casefold() in seen or not isinstance(info, dict):
            raise EnbManagerError(f"Imported ENB package has invalid or colliding file entries: {relative}")
        seen.add(relative.casefold())
        expected_hash = info.get("sha256")
        size = info.get("size")
        if not isinstance(expected_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_hash):
            raise EnbManagerError(f"Imported ENB package hash is invalid: {relative}")
        if not isinstance(size, int) or size < 0:
            raise EnbManagerError(f"Imported ENB package size is invalid: {relative}")
        source = payload.joinpath(*PurePosixPath(relative).parts)
        if source.is_symlink() or not source.is_file():
            raise EnbManagerError(f"Imported ENB package file is missing or unsafe: {relative}")
        stat = source.stat()
        if stat.st_size != size or _sha256(source) != expected_hash:
            raise EnbManagerError(f"Imported ENB package file failed hash verification: {relative}")
        files[relative] = {"size": size, "sha256": expected_hash}
    _validate_payload_type(manifest["package_type"], files)
    actual = set()
    for path in payload.rglob("*"):
        if path.is_symlink():
            raise EnbManagerError(f"Imported ENB package contains a symlink: {path.relative_to(payload)}")
        if path.is_file():
            actual.add(path.relative_to(payload).as_posix())
    if actual != set(files):
        raise EnbManagerError("Imported ENB package payload inventory does not match its manifest.")
    return {**manifest, "files": files, "package_path": package_root, "payload_path": payload}


def import_enb_package(
    game_path: Path,
    archive_path: Path,
    package_type: str,
    *,
    selected_root: str,
    expected_archive_sha256: str,
    display_name: str | None = None,
    progress_callback: Callable[[str], None] | None = None,
) -> dict:
    """Import a selected wrapper or preset root into an immutable Wyrd package."""
    game = _game_root(game_path)
    preview = inspect_enb_import_archive(archive_path, package_type)
    if preview["archive_sha256"] != expected_archive_sha256:
        raise EnbManagerError("The archive changed after preview. Inspect it again before importing.")
    candidate = next((item for item in preview["candidates"] if item["root"] == selected_root), None)
    if candidate is None:
        raise EnbManagerError("The selected archive root is no longer present. Inspect the archive again.")
    packages_root = _packages_root(game, create=True)
    package_id = uuid.uuid4().hex
    with tempfile.TemporaryDirectory(prefix=".enb-import-", dir=str(packages_root)) as temporary:
        work_root = Path(temporary)
        extraction = work_root / "extracted"
        package_stage = work_root / "package"
        package_stage.mkdir(mode=0o700)
        payload = package_stage / "payload"
        payload.mkdir(mode=0o700)
        extracted = extract_selected_archive(
            Path(archive_path), extraction,
            selected_paths=candidate["selected_paths"],
            progress_callback=progress_callback,
        )
        extracted_root = Path(extracted["staging_path"])
        records = {}
        for index, file in enumerate(candidate["files"], 1):
            source = extracted_root.joinpath(*PurePosixPath(file["source"]).parts)
            target_relative = _safe_relative(file["target"])
            target = payload.joinpath(*PurePosixPath(target_relative).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.is_symlink() or not source.is_file() or target.exists():
                raise EnbManagerError(f"Selected ENB archive file changed or is unsafe: {file['source']}")
            shutil.copyfile(source, target, follow_symlinks=False)
            if target.is_symlink() or not target.is_file():
                raise EnbManagerError(f"Could not safely stage ENB package file: {target_relative}")
            stat = target.stat()
            digest = _sha256(target)
            if stat.st_size != file["size"]:
                raise EnbManagerError(f"Staged ENB file size changed: {target_relative}")
            records[target_relative] = {"size": stat.st_size, "sha256": digest}
            if progress_callback:
                progress_callback(f"Verifying ENB package files… {index}/{len(candidate['files'])}")
        _validate_payload_type(package_type, records)
        name = (display_name or Path(archive_path).stem).strip()[:120] or package_type.title()
        manifest = {
            "managed_by": PACKAGE_MARKER,
            "schema": SCHEMA,
            "package_id": package_id,
            "package_type": package_type,
            "name": name,
            "game_path": str(game),
            "created_at": _utc_now(),
            "source_archive_name": preview["archive_name"],
            "source_archive_sha256": preview["archive_sha256"],
            "source_root": selected_root,
            "file_count": len(records),
            "total_size": sum(item["size"] for item in records.values()),
            "files": records,
        }
        _write_json_atomic(package_stage / "manifest.json", manifest)
        _load_package_from_stage(package_stage, game, package_id)
        destination = packages_root / package_id
        if destination.exists() or destination.is_symlink():
            raise EnbManagerError("The new ENB package destination already exists.")
        os.replace(package_stage, destination)
    verified = _load_package(game, package_id)
    return {
        "ok": True,
        "package_id": package_id,
        "package_type": package_type,
        "name": verified["name"],
        "file_count": verified["file_count"],
        "total_size": verified["total_size"],
        "message": f"Imported {verified['name']} as an inactive {package_type} package. No Skyrim files were changed.",
    }


def _load_package_from_stage(package_root: Path, game: Path, package_id: str) -> dict:
    manifest = _read_json(package_root / "manifest.json", "staged ENB package manifest")
    if (
        manifest.get("managed_by") != PACKAGE_MARKER
        or manifest.get("schema") != SCHEMA
        or manifest.get("package_id") != package_id
        or manifest.get("game_path") != str(game)
        or not isinstance(manifest.get("files"), dict)
    ):
        raise EnbManagerError("The staged ENB package manifest is invalid.")
    files = manifest["files"]
    _validate_payload_type(manifest["package_type"], files)
    for relative, info in files.items():
        safe = _safe_relative(relative)
        path = package_root / "payload" / safe
        if path.is_symlink() or not path.is_file():
            raise EnbManagerError(f"The staged ENB package file is missing or unsafe: {safe}")
        if path.stat().st_size != info.get("size") or _sha256(path) != info.get("sha256"):
            raise EnbManagerError(f"The staged ENB package file failed hash verification: {safe}")
    return manifest


def set_active_enb_package(game_path: Path, package_type: str, package_id: str | None) -> dict:
    """Atomically select one immutable package or disable that package type."""
    if package_type not in PACKAGE_TYPES:
        raise EnbManagerError("Choose an ENB wrapper or preset package.")
    game = _game_root(game_path)
    state = _read_activation(game, verify_packages=False)
    if package_id is not None:
        package = _load_package(game, package_id)
        if package["package_type"] != package_type:
            raise EnbManagerError(f"The selected package is not an ENB {package_type}.")
    if package_type == "preset" and package_id is not None:
        wrapper_id = state.get("wrapper_package_id")
        if not wrapper_id:
            raise EnbManagerError("Select an ENB wrapper before enabling a preset.")
        wrapper = _load_package(game, wrapper_id)
        if wrapper["package_type"] != "wrapper":
            raise EnbManagerError("The active ENB wrapper pointer is invalid.")
    if package_type == "wrapper" and package_id is not None and state.get("preset_package_id"):
        preset = _load_package(game, state["preset_package_id"])
        if preset["package_type"] != "preset":
            raise EnbManagerError("Disable the active ENB preset before switching its wrapper.")
    if package_type == "wrapper" and package_id is None and (
        state.get("preset_package_id") or state.get("profile_id")
    ):
        raise EnbManagerError(
            "Disable the active ENB preset/profile before disabling its wrapper. "
            "Wyrd will not leave a profile selected without its wrapper."
        )
    state[f"{package_type}_package_id"] = package_id
    state["updated_at"] = _utc_now()
    _write_json_atomic(_activation_path(game, create=True), state)
    return {
        "ok": True,
        "package_type": package_type,
        "package_id": package_id,
        "message": (
            f"ENB {package_type} is disabled for the next MO2 launch."
            if package_id is None else
            f"Selected the ENB {package_type} for the next Wyrd-managed MO2 launch."
        ),
    }


def update_enb_package(
    game_path: Path,
    existing_package_id: str,
    archive_path: Path,
    *,
    selected_root: str,
    expected_archive_sha256: str,
    progress_callback: Callable[[str], None] | None = None,
) -> dict:
    """Import a new immutable revision, then atomically switch if the old one is active."""
    game = _game_root(game_path)
    existing = _load_package(game, existing_package_id)
    current_state = _read_activation(game)
    was_active = current_state.get(f"{existing['package_type']}_package_id") == existing_package_id
    imported = import_enb_package(
        game, archive_path, existing["package_type"],
        selected_root=selected_root,
        expected_archive_sha256=expected_archive_sha256,
        display_name=existing["name"],
        progress_callback=progress_callback,
    )
    if was_active:
        try:
            set_active_enb_package(game, existing["package_type"], imported["package_id"])
        except Exception as error:
            raise EnbManagerError(
                "The new revision was imported but could not replace the active package. "
                f"The previous package remains selected; the new package was kept inactive. {error}"
            ) from error
    return {
        **imported,
        "replaced_package_id": existing_package_id,
        "previous_package_retained": True,
        "message": (
            f"Imported an updated {existing['package_type']} revision. "
            + ("The new revision is selected; the previous revision remains in the library for rollback."
               if was_active else
               "The previous package was inactive and remains in the library.")
        ),
    }


def reset_enb_activation_selection(game_path: Path) -> dict:
    """Archive and clear only Wyrd's per-game activation pointers.

    This is a recovery action for a malformed activation manifest or missing/
    damaged active package. Package payloads and every Skyrim file are kept.
    """
    game = _game_root(game_path)
    activation_path = _activation_path(game, create=True)
    archive_path = None
    if activation_path.is_symlink():
        raise EnbManagerError("Wyrd's ENB activation manifest is a symlink; no files were changed.")
    if activation_path.exists():
        if not activation_path.is_file():
            raise EnbManagerError("Wyrd's ENB activation path is not a regular file.")
        recovery_root = _ensure_directory(
            _game_state_root(game, create=True) / "recovery" / "activation"
        )
        archive_path = recovery_root / f"activation-{uuid.uuid4().hex}.json.corrupt"
        raw = activation_path.read_bytes()
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(archive_path, flags, 0o600)
        with os.fdopen(descriptor, "wb") as output:
            output.write(raw)
            output.flush()
            os.fsync(output.fileno())
    _write_json_atomic(activation_path, _default_activation(game))
    verified = _read_activation(game)
    if verified.get("wrapper_package_id") or verified.get("preset_package_id") or verified.get("profile_id"):
        raise EnbManagerError("The ENB activation reset did not verify; package/profile selection remains blocked.")
    return {
        "ok": True,
        "archive_path": str(archive_path) if archive_path else None,
        "message": (
            "Cleared Wyrd's wrapper, legacy preset and profile selections. Imported packages and profile folders were kept. "
            "No Skyrim files, MO2 files, prefix data or saves were changed."
            + (f" Previous activation manifest archived at: {archive_path}" if archive_path else "")
        ),
    }


def remove_enb_package(game_path: Path, package_id: str) -> dict:
    """Remove one verified inactive package from Wyrd's library only."""
    game = _game_root(game_path)
    package = _load_package(game, package_id)
    state = _read_activation(game, verify_packages=False)
    if package_id in {state.get("wrapper_package_id"), state.get("preset_package_id")}:
        raise EnbManagerError("Disable this ENB package before removing it from Wyrd's library.")
    root = package["package_path"]
    if root.is_symlink() or not root.is_dir():
        raise EnbManagerError("The selected ENB package directory is missing or unsafe.")
    shutil.rmtree(root)
    return {"ok": True, "message": f"Removed {package['name']} from Wyrd's ENB library. No Skyrim files were changed."}


def inspect_enb_manager(game_path: Path) -> dict:
    """Return package inventory and verified per-game ENB activation selection."""
    game = _game_root(game_path)
    packages_root = _packages_root(game, create=False)
    packages = []
    if packages_root.exists():
        for entry in sorted(packages_root.iterdir(), key=lambda item: item.name.casefold()):
            if entry.is_symlink() or not entry.is_dir() or not re.fullmatch(r"[a-f0-9]{32}", entry.name):
                continue
            try:
                package = _load_package(game, entry.name)
                packages.append({
                    "package_id": package["package_id"],
                    "package_type": package["package_type"],
                    "name": package["name"],
                    "file_count": package["file_count"],
                    "total_size": package["total_size"],
                    "created_at": package["created_at"],
                    "state": "verified",
                })
            except Exception as error:
                package_type = "unknown"
                package_name = entry.name
                try:
                    # Keep a damaged active row identifiable so the user can
                    # disable its Wyrd selection without trusting its payload.
                    raw_manifest = _read_json(entry / "manifest.json", "ENB package manifest")
                    if (
                        raw_manifest.get("managed_by") == PACKAGE_MARKER
                        and raw_manifest.get("schema") == SCHEMA
                        and raw_manifest.get("package_id") == entry.name
                        and raw_manifest.get("game_path") == str(game)
                        and raw_manifest.get("package_type") in PACKAGE_TYPES
                    ):
                        package_type = raw_manifest["package_type"]
                        package_name = str(raw_manifest.get("name") or entry.name)[:120]
                except Exception:
                    pass
                packages.append({
                    "package_id": entry.name,
                    "package_type": package_type,
                    "name": package_name,
                    "file_count": 0,
                    "total_size": 0,
                    "state": "needs_attention",
                    "message": str(error),
                })
    activation_error = None
    try:
        # Parse the Wyrd-owned pointers independently from payload integrity.
        # This keeps a damaged active package visible so the user can disable
        # it without giving Wyrd permission to activate or overwrite it.
        activation = _read_activation(game, verify_packages=False)
        active_ids = {
            activation.get("wrapper_package_id"),
            activation.get("preset_package_id"),
        } - {None}
        for package_id in sorted(active_ids):
            try:
                _load_package(game, package_id)
            except Exception as package_error:
                activation_error = (
                    f"Active ENB package {package_id} needs attention: {package_error}"
                )
                break
    except Exception as error:
        activation = _default_activation(game)
        active_ids = set()
        activation_error = str(error)
    for package in packages:
        package["active"] = package["package_id"] in active_ids
    wrapper = next((item for item in packages if item["package_id"] == activation.get("wrapper_package_id")), None)
    preset = next((item for item in packages if item["package_id"] == activation.get("preset_package_id")), None)
    return {
        "ok": activation_error is None,
        "game_path": str(game),
        "packages": packages,
        "activation": activation,
        "active_wrapper": wrapper,
        "active_preset": preset,
        "activation_error": activation_error,
        "message": (
            f"{len([item for item in packages if item['state'] == 'verified'])} verified package(s); "
            "ENB is configured for the next Wyrd-managed MO2 launch."
            if activation_error is None else
            f"ENB activation needs attention: {activation_error}"
        ),
    }

_PROFILE_ID_RE = re.compile(r"^[a-f0-9]{32}$")
_PROFILE_INDEX_MARKER = "Wyrd-ENB-Profiles"

def _profiles_root(game: Path, *, create: bool = False) -> Path:
    root = _game_state_root(game, create=create) / "profiles"
    if create:
        return _ensure_directory(root)
    for ancestor in (root, *root.parents):
        if ancestor.is_symlink():
            raise EnbManagerError(f"Wyrd ENB profile storage contains a symlink: {ancestor}")
    return root

def _profile_index_path(game: Path, *, create: bool = False) -> Path:
    return _game_state_root(game, create=create) / "profiles.json"

def _profile_name(value: str) -> str:
    if not isinstance(value, str):
        raise EnbManagerError("Enter a profile name.")
    name = " ".join(value.split())
    if not name or len(name) > 80 or any(ord(char) < 32 for char in name):
        raise EnbManagerError("Profile names must contain 1–80 printable characters.")
    return name

def _read_profile_index(game: Path) -> dict:
    _profiles_root(game, create=False)  # Validate managed ancestors without creating them.
    path = _profile_index_path(game)
    if path.is_symlink():
        raise EnbManagerError("Wyrd's ENB profile index is a symlink.")
    if not path.exists():
        return {"managed_by": _PROFILE_INDEX_MARKER, "schema": 1, "game_path": str(game), "profiles": []}
    index = _read_json(path, "ENB profile index")
    if index.get("managed_by") != _PROFILE_INDEX_MARKER or index.get("schema") != 1 or index.get("game_path") != str(game) or not isinstance(index.get("profiles"), list):
        raise EnbManagerError("Wyrd's ENB profile index is invalid or belongs to another game.")
    ids, names = set(), set()
    for item in index["profiles"]:
        if not isinstance(item, dict):
            raise EnbManagerError("Wyrd's ENB profile index contains an invalid entry.")
        pid = item.get("profile_id")
        name = _profile_name(item.get("name"))
        if not isinstance(pid, str) or not _PROFILE_ID_RE.fullmatch(pid) or pid in ids or name.casefold() in names:
            raise EnbManagerError("Wyrd's ENB profile index contains invalid or duplicate profiles.")
        ids.add(pid); names.add(name.casefold())
    return index

def _profile_folder_name(value: str) -> str:
    """Validate a display name as one portable, human-readable folder name."""
    name = _profile_name(value)
    invalid = set('/\\<>:"|?*')
    if name in {".", ".."} or name.startswith(".") or name.endswith((".", " ")) or any(char in invalid for char in name):
        raise EnbManagerError("Profile names must be valid folder names: no path separators, reserved characters or leading dots.")
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    if name.split(".", 1)[0].upper() in reserved:
        raise EnbManagerError("That profile name is reserved by Windows and cannot be used as a portable folder name.")
    return name


def _profile_path(game: Path, profile_id: str, *, name: str | None = None) -> Path:
    if not isinstance(profile_id, str) or not _PROFILE_ID_RE.fullmatch(profile_id):
        raise EnbManagerError("The ENB profile identifier is invalid.")
    root = _profiles_root(game)
    legacy_path = root / profile_id
    try:
        folder_name = _profile_folder_name(name) if name is not None else None
    except EnbManagerError:
        # Older profile names could contain characters unsuitable for folder names.
        # Keep those legacy profiles accessible until renamed to a portable name.
        folder_name = None
    named_path = root / folder_name if folder_name else None
    if named_path is not None and named_path != legacy_path and named_path.exists():
        if legacy_path.exists() or legacy_path.is_symlink():
            raise EnbManagerError(f"Both legacy and named folders exist for ENB profile '{name}'. Resolve the duplicate before continuing.")
        path = named_path
    else:
        path = legacy_path
    if path.is_symlink() or not path.is_dir():
        raise EnbManagerError("The ENB profile folder is missing or unsafe.")
    resolved_root, resolved = root.resolve(strict=True), path.resolve(strict=True)
    try:
        resolved.relative_to(resolved_root)
    except ValueError as error:
        raise EnbManagerError("The ENB profile folder resolves outside Wyrd's profile storage.") from error
    if named_path is not None and path == legacy_path and named_path != legacy_path:
        if named_path.exists() or named_path.is_symlink():
            raise EnbManagerError(f"Cannot migrate profile '{name}': its named folder already exists. Nothing was overwritten.")
        # Migrate only the directory entry. User files and subdirectories are untouched.
        try:
            os.replace(legacy_path, named_path)
        except OSError as error:
            raise EnbManagerError(f"Could not rename the legacy ENB profile folder to '{name}': {error}") from error
        resolved = named_path.resolve(strict=True)
    return resolved


def _load_enb_profile(game: Path, profile_id: str) -> dict:
    index = _read_profile_index(game)
    item = next((entry for entry in index["profiles"] if entry["profile_id"] == profile_id), None)
    if item is None:
        raise EnbManagerError("The selected ENB profile is not registered with Wyrd.")
    return {
        "profile_id": profile_id, "name": item["name"],
        "path": _profile_path(game, profile_id, name=item["name"]),
        "created_at": item.get("created_at"),
    }


def create_enb_profile(game_path: Path, name: str) -> dict:
    game = _game_root(game_path); name = _profile_folder_name(name); index = _read_profile_index(game)
    if any(item["name"].casefold() == name.casefold() for item in index["profiles"]):
        raise EnbManagerError("An ENB profile with that name already exists.")
    root = _profiles_root(game, create=True)
    if any(entry.name.casefold() == name.casefold() for entry in root.iterdir()):
        raise EnbManagerError("A folder with that ENB profile name already exists in Wyrd's profile storage.")
    profile_id = uuid.uuid4().hex; folder = root / name
    folder.mkdir(mode=0o700)
    index["profiles"].append({"profile_id": profile_id, "name": name, "created_at": _utc_now()})
    try:
        _write_json_atomic(_profile_index_path(game, create=True), index)
    except Exception:
        folder.rmdir(); raise
    return {
        "ok": True, "profile_id": profile_id, "name": name, "path": folder,
        "message": f"Created ENB profile '{name}'. Add the author's files to its folder.",
    }


def rename_enb_profile(game_path: Path, profile_id: str, name: str) -> dict:
    game = _game_root(game_path); name = _profile_folder_name(name); index = _read_profile_index(game)
    item = next((entry for entry in index["profiles"] if entry["profile_id"] == profile_id), None)
    if item is None: raise EnbManagerError("The ENB profile no longer exists.")
    if any(entry["profile_id"] != profile_id and entry["name"].casefold() == name.casefold() for entry in index["profiles"]):
        raise EnbManagerError("An ENB profile with that name already exists.")
    profile = _load_enb_profile(game, profile_id)
    source = Path(profile["path"])
    root = _profiles_root(game).resolve(strict=True)
    target = root / name
    if source != target:
        for entry in root.iterdir():
            if entry != source and entry.name.casefold() == name.casefold():
                raise EnbManagerError("A folder with that ENB profile name already exists in Wyrd's profile storage.")
        if target.exists() or target.is_symlink():
            raise EnbManagerError("The destination ENB profile folder already exists; no files were moved.")
        os.replace(source, target)
    old_name = item["name"]
    item["name"] = name
    try:
        _write_json_atomic(_profile_index_path(game, create=True), index)
    except Exception:
        item["name"] = old_name
        if source != target and target.exists() and not source.exists():
            os.replace(target, source)
        raise
    return {
        "ok": True, "profile_id": profile_id, "name": name, "path": str(target),
        "message": f"Renamed ENB profile to '{name}'. Its files were kept in the renamed folder.",
    }


def set_active_enb_profile(game_path: Path, profile_id: str | None) -> dict:
    game = _game_root(game_path); state = _read_activation(game, verify_packages=False); profile = None
    if profile_id is not None:
        if state.get("preset_package_id"):
            raise EnbManagerError("Clear the legacy archive preset before selecting a folder profile.")
        profile = _load_enb_profile(game, profile_id); wrapper_id = state.get("wrapper_package_id")
        if not wrapper_id: raise EnbManagerError("Select an ENB wrapper before enabling a profile.")
        if _load_package(game, wrapper_id).get("package_type") != "wrapper":
            raise EnbManagerError("The active ENB wrapper pointer is invalid.")
    state["profile_id"] = profile_id; state["updated_at"] = _utc_now()
    _write_json_atomic(_activation_path(game, create=True), state)
    return {"ok": True, "profile_id": profile_id, "message": f"ENB profile '{profile['name']}' selected for the next Wyrd-managed MO2 launch." if profile else "ENB profile disabled for the next Wyrd-managed MO2 launch."}

def delete_enb_profile(game_path: Path, profile_id: str) -> dict:
    game = _game_root(game_path); state = _read_activation(game, verify_packages=False)
    if state.get("profile_id") == profile_id: raise EnbManagerError("Disable the active ENB profile before deleting it.")
    profile = _load_enb_profile(game, profile_id); index = _read_profile_index(game)
    folder = profile["path"]; root = _profiles_root(game).resolve(strict=True); tombstone = root / f".deleting-{uuid.uuid4().hex}"
    os.replace(folder, tombstone)
    index["profiles"] = [item for item in index["profiles"] if item["profile_id"] != profile_id]
    try: _write_json_atomic(_profile_index_path(game, create=True), index)
    except Exception:
        os.replace(tombstone, folder); raise
    shutil.rmtree(tombstone)
    if not index["profiles"]:
        index_path = _profile_index_path(game)
        if index_path.exists() and not index_path.is_symlink():
            index_path.unlink()
        profiles_root = _profiles_root(game)
        try:
            profiles_root.rmdir()
        except OSError:
            pass
        state_root = _game_state_root(game)
        try:
            (state_root / "packages").rmdir()
        except OSError:
            pass
        try:
            state_root.rmdir()
            games_root = state_root.parent
            games_root.rmdir()
            games_root.parent.rmdir()
        except OSError:
            pass
    return {"ok": True, "message": f"Deleted ENB profile '{profile['name']}' and its folder contents."}

def inspect_enb_profiles(game_path: Path) -> dict:
    game = _game_root(game_path); index = _read_profile_index(game); activation = _read_activation(game, verify_packages=False)
    active_id = activation.get("profile_id")
    if active_id is not None:
        _load_enb_profile(game, active_id)
    profiles = []
    for item in sorted(index["profiles"], key=lambda entry: entry["name"].casefold()):
        profile = _load_enb_profile(game, item["profile_id"])
        profiles.append({"profile_id": profile["profile_id"], "name": profile["name"], "path": str(profile["path"]), "active": profile["profile_id"] == activation.get("profile_id"), "created_at": profile.get("created_at")})
    return {"ok": True, "profiles": profiles, "active_profile_id": activation.get("profile_id")}
