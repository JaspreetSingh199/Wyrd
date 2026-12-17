"""Pinned, Wyrd-owned Pandora package installation for an MO2 instance.

Pandora is installed as an ordinary MO2 mod. It is launched by the existing
MO2/USVFS tool workflow; this module never touches the Skyrim game directory.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
import uuid
from datetime import datetime, timezone
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

PANDORA_VERSION = "5.0.0-beta"
PANDORA_URL = (
    "https://github.com/Monitor221hz/Pandora-Behaviour-Engine-Plus/releases/"
    "download/v5.0.0-beta/Pandora_Behaviour_Engine_v5.0.0-beta.zip"
)
PANDORA_SHA256 = "44e295ff246ae1f8f61918828a1114c0a477ccd926cfdd0d5ca10c1ab15b91e3"
PANDORA_MOD_DIR = "Wyrd - Pandora Behaviour Engine"
PANDORA_MARKER = ".wyrd-pandora-install.json"
MAX_ARCHIVE_BYTES = 300 * 1024 * 1024
MAX_UNPACKED_BYTES = 1_000_000_000
MAX_FILES = 20_000


class PandoraInstallError(RuntimeError):
    """A safe Pandora install/remove operation could not be completed."""


def _safe_regular_directory(path: Path, *, create: bool = False) -> Path:
    path = path.expanduser()
    if path.is_symlink():
        raise PandoraInstallError(f"Refusing symlink directory: {path}")
    if create:
        path.mkdir(parents=True, exist_ok=True)
    if not path.is_dir():
        raise PandoraInstallError(f"Directory does not exist: {path}")
    resolved = path.resolve(strict=True)
    if resolved != path.absolute():
        # Resolve only for validation; don't accept a path whose components
        # redirect outside the selected instance.
        for parent in (path, *path.parents):
            if parent.is_symlink():
                raise PandoraInstallError(f"Refusing symlink path component: {parent}")
    return resolved


def _download_verified(destination: Path, progress_callback=None) -> None:
    digest = hashlib.sha256()
    total = 0
    request = urllib.request.Request(
        PANDORA_URL, headers={"User-Agent": "Wyrd-Mod-Manager"}
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response, destination.open("xb") as out:
            expected = int(response.headers.get("Content-Length") or 0)
            if progress_callback:
                progress_callback("Downloading official Pandora archive…", 5)
            if response.status != 200:
                raise PandoraInstallError(f"Pandora download returned HTTP {response.status}.")
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_ARCHIVE_BYTES:
                    raise PandoraInstallError("Pandora archive exceeded the permitted download size.")
                digest.update(chunk)
                out.write(chunk)
                if progress_callback and expected > 0:
                    progress_callback("Downloading official Pandora archive…", min(45, 5 + int(total * 40 / expected)))
            out.flush()
            os.fsync(out.fileno())
    except PandoraInstallError:
        raise
    except Exception as error:
        raise PandoraInstallError(f"Could not download the official Pandora archive: {error}") from error
    if progress_callback:
        progress_callback("Verifying Pandora archive checksum…", 48)
    if digest.hexdigest() != PANDORA_SHA256:
        raise PandoraInstallError("Pandora archive SHA-256 did not match the pinned official release.")


def _cached_verified_archive(progress_callback=None) -> tuple[Path, bool]:
    """Return Wyrd's persistent, checksum-verified Pandora release archive."""
    from proton_runtime import managed_paths

    root = Path(managed_paths()["root"]).expanduser()
    cache_root = root / "downloads" / "pandora"
    for component in (root, root / "downloads", cache_root):
        if component.is_symlink():
            raise PandoraInstallError(f"Refusing symlink in Pandora download cache: {component}")
        if component.exists() and not component.is_dir():
            raise PandoraInstallError(f"Pandora download cache path is not a directory: {component}")
        if not component.exists():
            component.mkdir()
    cache_root = cache_root.resolve(strict=True)
    archive = cache_root / f"Pandora_Behaviour_Engine_{PANDORA_VERSION}.zip"

    def valid_cached_file(path: Path) -> bool:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_ARCHIVE_BYTES:
            return False
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest() == PANDORA_SHA256

    if archive.exists() or archive.is_symlink():
        if valid_cached_file(archive):
            if progress_callback:
                progress_callback("Reusing checksum-verified Pandora download from Wyrd's cache…", 45)
            return archive, True
        if archive.is_symlink() or not archive.is_file():
            raise PandoraInstallError("Pandora cache entry is not a safe regular file; refusing to replace it.")
        archive.unlink()

    temporary = cache_root / f".{archive.name}.{uuid.uuid4().hex}.part"
    try:
        _download_verified(temporary, progress_callback)
        os.replace(temporary, archive)
    finally:
        temporary.unlink(missing_ok=True)
    return archive, False

def _extract_checked(archive: Path, destination: Path, progress_callback=None) -> list[dict]:
    inventory: list[dict] = []
    total = 0
    try:
        with zipfile.ZipFile(archive) as package:
            infos = package.infolist()
            if not infos or len(infos) > MAX_FILES:
                raise PandoraInstallError("Pandora archive has an invalid file count.")
            seen: set[str] = set()
            for index, info in enumerate(infos, start=1):
                if progress_callback:
                    progress_callback("Extracting and validating Pandora files…", 50 + int(index * 40 / len(infos)))
                name = info.filename.replace("\\", "/")
                member = PurePosixPath(name)
                if member.is_absolute() or not name or any(part in ("", ".", "..") for part in member.parts):
                    raise PandoraInstallError(f"Unsafe path in Pandora archive: {info.filename}")
                normalized = "/".join(member.parts).casefold()
                if normalized in seen:
                    raise PandoraInstallError(f"Duplicate/case-colliding archive path: {info.filename}")
                seen.add(normalized)
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode) or (mode and not (stat.S_ISREG(mode) or stat.S_ISDIR(mode))):
                    raise PandoraInstallError(f"Unsupported special file in archive: {info.filename}")
                if info.file_size < 0 or info.file_size > MAX_UNPACKED_BYTES:
                    raise PandoraInstallError("Pandora archive contains an oversized file.")
                total += info.file_size
                if total > MAX_UNPACKED_BYTES:
                    raise PandoraInstallError("Pandora archive expands beyond the permitted size.")
                target = destination.joinpath(*member.parts)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with package.open(info) as source, target.open("xb") as out:
                    shutil.copyfileobj(source, out, 1024 * 1024)
                inventory.append({
                    "path": "/".join(member.parts),
                    "size": target.stat().st_size,
                    "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                })
    except PandoraInstallError:
        raise
    except (OSError, zipfile.BadZipFile, RuntimeError) as error:
        raise PandoraInstallError(f"Could not safely extract Pandora: {error}") from error
    # Pandora.Engine.csproj declares AssemblyName "Pandora Behaviour Engine+".
    # The release archive can also contain another Pandora-named executable
    # (for example a companion/utility); only this application is the MO2
    # launcher. Do not select by a broad substring or by archive ordering.
    launchers = [
        item for item in inventory
        if Path(item["path"]).suffix.casefold() == ".exe"
        and Path(item["path"]).stem.casefold() == "pandora behaviour engine+"
    ]
    if len(launchers) != 1:
        discovered = [
            item["path"] for item in inventory
            if Path(item["path"]).suffix.casefold() == ".exe"
            and "pandora" in Path(item["path"]).stem.casefold()
        ]
        raise PandoraInstallError(
            "Could not identify exactly one official Pandora Behaviour Engine+ launcher. "
            f"Expected one 'Pandora Behaviour Engine+.exe'; found {len(launchers)}. "
            f"Pandora-named executables: {', '.join(discovered) or 'none'}. "
            "Nothing was installed."
        )
    return inventory



def enable_pandora_in_selected_profile(instance: dict, prefix_root: Path | str) -> dict:
    """Enable only Wyrd's managed Pandora mod in this instance's selected MO2 profile."""
    prefix = Path(prefix_root).expanduser()
    profile_value = str(instance.get("selected_profile_path") or "").strip()
    if instance.get("selected_profile_status") != "verified" or not profile_value:
        raise PandoraInstallError("The selected MO2 profile is not verified; Pandora was installed but not enabled.")
    profile = Path(profile_value).expanduser()
    if profile.is_symlink() or not profile.is_dir():
        raise PandoraInstallError("The selected MO2 profile is missing or unsafe.")
    try:
        profile.resolve(strict=True).relative_to(prefix.resolve(strict=True))
    except (OSError, ValueError, RuntimeError) as error:
        raise PandoraInstallError("The selected MO2 profile is outside Skyrim's verified Proton prefix.") from error
    modlist = profile / "modlist.txt"
    if modlist.is_symlink() or not modlist.is_file():
        raise PandoraInstallError("The selected profile has no safe modlist.txt; it was not changed.")
    original = modlist.read_bytes()
    try:
        text = original.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise PandoraInstallError("The selected profile modlist is not valid UTF-8; it was not changed.") from error

    target = PANDORA_MOD_DIR.casefold()
    lines = text.splitlines(keepends=True)
    found = False
    changed: list[str] = []
    for line in lines:
        body = line.rstrip("\r\n")
        ending = line[len(body):]
        if body and body[0] in "+-" and body[1:].strip().casefold() == target:
            if found:
                raise PandoraInstallError("The selected profile contains duplicate Wyrd Pandora entries; refusing an ambiguous edit.")
            found = True
            changed.append(line if body[0] == "+" else "+" + body[1:] + ending)
        else:
            changed.append(line)
    if not found:
        if changed and not changed[-1].endswith(("\n", "\r")):
            changed[-1] += "\n"
        changed.append("+" + PANDORA_MOD_DIR + "\n")

    updated = "".join(changed).encode("utf-8")
    if updated == original:
        return {"ok": True, "changed": False, "profile": str(profile), "backup": None}

    from backup_manager import create_mo2_profile_modlist_backup
    backup = create_mo2_profile_modlist_backup(profile, prefix, modlist, original)
    try:
        fd, temporary_name = tempfile.mkstemp(prefix=".wyrd-pandora-modlist-", dir=str(profile))
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(updated)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_name, modlist)
            if modlist.read_bytes() != updated:
                raise PandoraInstallError(
                    f"Profile activation did not pass byte-for-byte verification. Backup retained at {backup}."
                )
        finally:
            if os.path.exists(temporary_name):
                os.unlink(temporary_name)
    except Exception as error:
        # Keep the verified Backup Manager copy. If the atomic replacement
        # partially succeeded, restore only while the live bytes match our
        # intended write; otherwise leave the user's newer data untouched.
        try:
            if modlist.is_file() and not modlist.is_symlink() and modlist.read_bytes() == updated:
                fd, rollback_name = tempfile.mkstemp(prefix=".wyrd-pandora-modlist-rollback-", dir=str(profile))
                try:
                    with os.fdopen(fd, "wb") as handle:
                        handle.write(original)
                        handle.flush()
                        os.fsync(handle.fileno())
                    os.replace(rollback_name, modlist)
                finally:
                    if os.path.exists(rollback_name):
                        os.unlink(rollback_name)
                if modlist.read_bytes() != original:
                    raise PandoraInstallError(
                        f"Profile activation failed and rollback verification failed. Backup retained at {backup}."
                    ) from error
        except Exception as rollback_error:
            raise PandoraInstallError(
                f"Profile activation failed; automatic rollback needs attention. "
                f"Backup retained at {backup}. Details: {rollback_error}"
            ) from error
        raise
    return {
        "ok": True, "changed": True, "profile": str(profile),
        "backup": str(backup), "written_sha256": hashlib.sha256(updated).hexdigest(),
    }



def verify_pandora_package(mod_directory: Path | str) -> dict:
    """Verify the complete Wyrd-owned Pandora package before repair.

    Read-only validation of pinned release metadata, manifest file sizes and
    hashes, launcher ownership, and every filesystem entry in the package tree.
    """
    mod = Path(mod_directory).expanduser()
    if mod.is_symlink() or not mod.is_dir():
        raise PandoraInstallError("Wyrd-managed Pandora mod folder is missing or unsafe.")
    marker_path = mod / PANDORA_MARKER
    if marker_path.is_symlink() or not marker_path.is_file():
        raise PandoraInstallError("Pandora ownership marker is missing or unsafe.")
    try:
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as error:
        raise PandoraInstallError(f"Pandora ownership marker is invalid: {error}") from error
    if (marker.get("owner") != "Wyrd"
            or marker.get("tool") != "pandora-behaviour-engine-plus"
            or marker.get("version") != PANDORA_VERSION
            or marker.get("archive_sha256") != PANDORA_SHA256):
        raise PandoraInstallError("Pandora ownership marker does not match the pinned Wyrd release.")
    files = marker.get("files")
    if not isinstance(files, list) or not files:
        raise PandoraInstallError("Pandora ownership manifest has no file inventory.")
    expected: set[str] = {PANDORA_MARKER}
    launcher = str(marker.get("executable") or "")
    launcher_matches = 0
    for item in files:
        if not isinstance(item, dict):
            raise PandoraInstallError("Pandora ownership manifest contains an invalid file record.")
        raw = str(item.get("path") or "")
        if "\\\\" in raw:
            raise PandoraInstallError("Pandora ownership manifest contains a non-portable path.")
        relative = PurePosixPath(raw)
        if (not raw or relative.is_absolute() or not relative.parts
                or any(part in ("", ".", "..") for part in relative.parts)):
            raise PandoraInstallError("Pandora ownership manifest contains an unsafe path.")
        normalized = relative.as_posix()
        if normalized in expected:
            raise PandoraInstallError(f"Pandora ownership manifest contains a duplicate path: {normalized}")
        target = mod.joinpath(*relative.parts)
        if target.is_symlink() or not target.is_file():
            raise PandoraInstallError(f"Managed Pandora file is missing or unsafe: {normalized}")
        try:
            size = target.stat().st_size
            digest = hashlib.sha256(target.read_bytes()).hexdigest()
        except OSError as error:
            raise PandoraInstallError(f"Could not verify managed Pandora file {normalized}: {error}") from error
        if size != item.get("size"):
            raise PandoraInstallError(f"Managed Pandora file size changed: {normalized}")
        if digest != item.get("sha256"):
            raise PandoraInstallError(f"Managed Pandora file checksum changed: {normalized}")
        if normalized == launcher:
            launcher_matches += 1
        expected.add(normalized)
    if launcher_matches != 1:
        raise PandoraInstallError("Pandora launcher path is not uniquely present in the verified file manifest.")
    expected_dirs: set[str] = set()
    for name in expected:
        parent = PurePosixPath(name).parent
        while parent.parts:
            expected_dirs.add(parent.as_posix())
            parent = parent.parent
    actual: set[str] = set()
    for entry in mod.rglob("*"):
        name = entry.relative_to(mod).as_posix()
        if entry.is_symlink():
            raise PandoraInstallError(f"Pandora package contains a symlink: {name}")
        if entry.is_dir() or entry.is_file():
            actual.add(name)
        else:
            raise PandoraInstallError(f"Pandora package contains an unsupported filesystem entry: {name}")
    if actual != expected | expected_dirs:
        raise PandoraInstallError("Pandora package contains unexpected or missing files or directories.")
    return {
        "ok": True, "marker": marker, "mod_path": str(mod),
        "executable": str(mod.joinpath(*PurePosixPath(launcher).parts)),
        "file_count": len(files), "version": PANDORA_VERSION,
    }



def install_pandora(instance: dict, progress_callback=None) -> dict:
    """Install the pinned Pandora release as a Wyrd-owned mod in the selected instance."""
    instance_path = _safe_regular_directory(Path(str(instance.get("path") or "")))
    mods_value = instance.get("mods")
    mods_path = Path(str(mods_value)).expanduser() if mods_value else instance_path / "mods"
    mods_path = _safe_regular_directory(mods_path)
    try:
        mods_path.relative_to(instance_path)
    except ValueError as error:
        raise PandoraInstallError("The selected instance's Mods directory is outside the instance.") from error
    target = mods_path / PANDORA_MOD_DIR
    if target.exists() or target.is_symlink():
        raise PandoraInstallError(
            f"{target} already exists. Wyrd will not overwrite an existing MO2 mod."
        )
    staging_parent = mods_path
    staging = Path(tempfile.mkdtemp(prefix=".wyrd-pandora-stage-", dir=staging_parent))
    if progress_callback:
        progress_callback("Preparing a private staging folder…", 2)
    try:
        archive, reused_archive = _cached_verified_archive(progress_callback)
        payload = staging / "payload"
        payload.mkdir()
        inventory = _extract_checked(archive, payload, progress_callback)
        exe = next(
            item["path"] for item in inventory
            if Path(item["path"]).suffix.casefold() == ".exe"
            and Path(item["path"]).stem.casefold() == "pandora behaviour engine+"
        )
        marker = {
            "owner": "Wyrd",
            "tool": "pandora-behaviour-engine-plus",
            "version": PANDORA_VERSION,
            "archive_sha256": PANDORA_SHA256,
            "executable": exe,
            "files": inventory,
        }
        (payload / PANDORA_MARKER).write_text(
            json.dumps(marker, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        if progress_callback:
            progress_callback("Installing verified files into the MO2 mod folder…", 95)
        os.replace(payload, target)
        if progress_callback:
            progress_callback("Pandora package installed. Preparing MO2 registration…", 100)
        return {
            "ok": True, "mod_path": str(target),
            "executable": str(target / Path(exe)),
            "version": PANDORA_VERSION, "file_count": len(inventory),
            "archive": str(archive), "archive_reused": reused_archive,
        }
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def remove_pandora(mods_directory: Path | str) -> dict:
    """Remove only an intact Wyrd-owned Pandora mod; generated output is untouched."""
    mods = _safe_regular_directory(Path(mods_directory))
    target = mods / PANDORA_MOD_DIR
    if target.is_symlink() or not target.is_dir():
        raise PandoraInstallError("Wyrd-managed Pandora mod was not found or is unsafe.")
    marker_path = target / PANDORA_MARKER
    if marker_path.is_symlink() or not marker_path.is_file():
        raise PandoraInstallError("Pandora ownership marker is missing; refusing to remove this mod.")
    try:
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise PandoraInstallError(f"Pandora ownership marker is invalid: {error}") from error
    if (marker.get("owner") != "Wyrd"
            or marker.get("tool") != "pandora-behaviour-engine-plus"
            or marker.get("archive_sha256") != PANDORA_SHA256
            or not isinstance(marker.get("files"), list)):
        raise PandoraInstallError("Pandora ownership marker does not match the pinned Wyrd package.")
    expected: set[str] = {PANDORA_MARKER}
    for item in marker["files"]:
        relative = PurePosixPath(str(item.get("path") or ""))
        if relative.is_absolute() or not relative.parts or any(p in ("", ".", "..") for p in relative.parts):
            raise PandoraInstallError("Pandora ownership manifest contains an unsafe path.")
        file_path = target.joinpath(*relative.parts)
        if file_path.is_symlink() or not file_path.is_file():
            raise PandoraInstallError(f"Managed Pandora file is missing or unsafe: {relative}")
        if file_path.stat().st_size != item.get("size"):
            raise PandoraInstallError(f"Managed Pandora file was modified: {relative}")
        digest = hashlib.sha256(file_path.read_bytes()).hexdigest()
        if digest != item.get("sha256"):
            raise PandoraInstallError(f"Managed Pandora file was modified: {relative}")
        expected.add(relative.as_posix())
    # Verify the complete tree, not just regular files. An unexpected empty
    # directory or special filesystem entry is user data too; do not silently
    # remove it as part of Wyrd's package cleanup.
    expected_directories: set[str] = set()
    for relative_name in expected:
        parent = PurePosixPath(relative_name).parent
        while parent.parts:
            expected_directories.add(parent.as_posix())
            parent = parent.parent

    actual_entries: set[str] = set()
    for entry in target.rglob("*"):
        relative_name = entry.relative_to(target).as_posix()
        if entry.is_symlink():
            raise PandoraInstallError(
                f"Pandora mod contains an unexpected symlink: {relative_name}; refusing destructive cleanup."
            )
        if entry.is_dir():
            actual_entries.add(relative_name)
        elif entry.is_file():
            actual_entries.add(relative_name)
        else:
            raise PandoraInstallError(
                f"Pandora mod contains an unsupported filesystem entry: {relative_name}; refusing destructive cleanup."
            )

    if actual_entries != expected | expected_directories:
        raise PandoraInstallError(
            "Pandora mod contains unexpected files or directories; refusing destructive cleanup."
        )
    shutil.rmtree(target)
    return {"ok": True, "removed": str(target), "preserved_output": True}



def rollback_pandora_profile_activation(
    instance: dict, prefix_root: Path | str, *, backup_path: Path | str,
    expected_sha256: str,
) -> dict:
    """Restore the exact pre-install modlist only if no later edit replaced Wyrd's write."""
    prefix = Path(prefix_root).expanduser()
    profile_value = str(instance.get("selected_profile_path") or "").strip()
    if instance.get("selected_profile_status") != "verified" or not profile_value:
        return {"ok": False, "message": "The selected MO2 profile is no longer verified."}
    profile = Path(profile_value).expanduser()
    backup = Path(backup_path).expanduser()
    try:
        if prefix.is_symlink() or not prefix.is_dir() or profile.is_symlink() or not profile.is_dir():
            raise PandoraInstallError("The Proton prefix or selected profile is missing or unsafe.")
        resolved_prefix = prefix.resolve(strict=True)
        resolved_profile = profile.resolve(strict=True)
        resolved_profile.relative_to(resolved_prefix)
        if backup.is_symlink() or not backup.is_file() or backup.resolve(strict=True).parent != resolved_profile:
            raise PandoraInstallError("The profile recovery backup is missing, unsafe or outside the selected profile.")
        import re
        match = re.fullmatch(
            r"modlist\.txt\.wyrd-pandora-backup-(\d{8}T\d{12}Z)-([a-f0-9]{10})",
            backup.name,
        )
        if not match:
            raise PandoraInstallError("The profile recovery backup has an unrecognized name.")
        original = backup.read_bytes()
        if hashlib.sha256(original).hexdigest()[:10] != match.group(2):
            raise PandoraInstallError("The profile recovery backup failed its embedded SHA-256 check.")
        modlist = resolved_profile / "modlist.txt"
        if modlist.is_symlink() or not modlist.is_file():
            raise PandoraInstallError("The live profile modlist is missing or unsafe.")
        current = modlist.read_bytes()
        if hashlib.sha256(current).hexdigest() != expected_sha256:
            raise PandoraInstallError("The profile modlist changed after Pandora activation; preserving the newer user changes.")
        fd, temporary = tempfile.mkstemp(prefix=".wyrd-pandora-rollback-", dir=str(resolved_profile))
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(original)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, modlist)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        if modlist.read_bytes() != original:
            raise PandoraInstallError(
                f"Restored profile modlist failed byte-for-byte verification. Recovery backup retained at {backup}."
            )
        return {"ok": True, "message": "Restored the exact pre-install profile modlist.", "backup": str(backup)}
    except (OSError, ValueError, RuntimeError) as error:
        return {"ok": False, "message": str(error)}
