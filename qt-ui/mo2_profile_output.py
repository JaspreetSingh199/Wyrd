"""Profile-scoped MO2 executable output-mod preferences."""
from __future__ import annotations

import configparser
import hashlib
import os
import shutil
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, unquote

from process_monitor import detect_mo2_processes


def _profile_ini(instance: dict, prefix_root: Path | str) -> Path:
    if instance.get("selected_profile_status") != "verified":
        raise RuntimeError("The selected MO2 profile is not verified.")
    profile_text = str(instance.get("selected_profile_path") or "")
    if not profile_text:
        raise RuntimeError("The selected MO2 profile path is unavailable.")
    prefix = Path(prefix_root).expanduser().resolve(strict=True)
    profile = Path(profile_text).expanduser()
    if profile.is_symlink() or not profile.is_dir():
        raise RuntimeError("The selected MO2 profile directory is missing or unsafe.")
    resolved = profile.resolve(strict=True)
    resolved.relative_to(prefix)
    ini = resolved / "settings.ini"
    if ini.is_symlink():
        raise RuntimeError("The selected settings.ini is a symlink.")
    if ini.exists() and not ini.is_file():
        raise RuntimeError("The selected settings.ini is not a regular file.")
    return ini


def read_executable_output_mod(instance: dict, prefix_root: Path | str, title: str) -> str:
    ini = _profile_ini(instance, prefix_root)
    if not ini.exists():
        return ""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    parser.read(ini, encoding="utf-8-sig")
    if not parser.has_section("custom_overwrites"):
        return ""
    # MO2 stores executable-title keys URL-encoded (spaces become %20).
    # Decode keys before comparing so verification matches MO2's own format.
    wanted = str(title or "").strip().casefold()
    for key, value in parser.items("custom_overwrites", raw=True):
        if unquote(key).strip().casefold() == wanted:
            return value.strip()
    return ""


def _create_verified_output_settings_backup(ini: Path, original_bytes: bytes, stamp: str) -> Path:
    """Create and verify a protected byte-for-byte copy of profile settings.ini."""
    digest = hashlib.sha256(original_bytes).hexdigest()
    backup = ini.with_name(f"settings.ini.wyrd-output-backup-{stamp}-{digest[:10]}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(str(backup), flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(original_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        info = backup.lstat()
        if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
            raise RuntimeError("The profile settings backup is not a regular file.")
        if backup.read_bytes() != original_bytes:
            raise RuntimeError("MO2 profile settings backup failed byte-for-byte verification.")
    except Exception:
        try:
            info = backup.lstat()
            if stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode):
                backup.unlink()
        except OSError:
            pass
        raise
    return backup


def configure_executable_output_mod(
    instance: dict, prefix_root: Path | str, *, title: str,
    output_mod: str, mods_root: Path | str,
) -> dict:
    """Set MO2's profile-specific custom_overwrites mapping for one executable."""
    ini = _profile_ini(instance, prefix_root)
    mods = Path(mods_root).expanduser()
    target = mods / output_mod
    if mods.is_symlink() or not mods.is_dir() or target.is_symlink() or not target.is_dir():
        return {"ok": False, "message": "The selected output mod is missing or unsafe."}
    try:
        target.resolve(strict=True).relative_to(mods.resolve(strict=True))
    except (OSError, ValueError, RuntimeError):
        return {"ok": False, "message": "The output mod is outside the selected instance's MO2 Mods directory."}
    scan = detect_mo2_processes(Path(prefix_root))
    if not scan.get("ok"):
        return {"ok": False, "message": scan.get("message", "Could not verify MO2 is closed.")}
    if scan.get("processes"):
        return {"ok": False, "message": "Close MO2 before changing profile-specific output settings."}

    try:
        if ini.is_symlink() or (ini.exists() and not ini.is_file()):
            raise RuntimeError("The selected profile settings.ini became unsafe during preflight.")
        original_bytes = ini.read_bytes() if ini.exists() else None
        original = original_bytes.decode("utf-8-sig") if original_bytes is not None else ""
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.optionxform = str
        parser.read_string(original)
        title_key = quote(str(title).strip(), safe="")
        if parser.has_section("custom_overwrites"):
            existing_value = next(
                (
                    value.strip() for key, value in parser.items("custom_overwrites", raw=True)
                    if unquote(key).strip().casefold() == str(title).strip().casefold()
                ),
                "",
            )
            if existing_value == output_mod:
                return {
                    "ok": True, "changed": False,
                    "message": f"'{title}' already outputs to '{output_mod}'.",
                }
            header = "[custom_overwrites]"
            position = original.casefold().find(header.casefold())
            if position < 0:
                raise RuntimeError("Could not locate the custom_overwrites profile section.")
            start = position + len(header)
            next_section = original.find("\n[", start)
            end = len(original) if next_section < 0 else start + next_section + 1
            section_text = original[start:end]
            lines = section_text.splitlines(keepends=True)
            replaced = False
            for index, line in enumerate(lines):
                stripped = line.lstrip()
                key = stripped.split("=", 1)[0].strip() if "=" in stripped else ""
                if unquote(key).strip().casefold() == str(title).strip().casefold():
                    newline = "\r\n" if line.endswith("\r\n") else "\n"
                    lines[index] = f"{title_key}={output_mod}{newline}"
                    replaced = True
                    break
            if not replaced:
                lines.append(f"{title_key}={output_mod}\n")
            updated = original[:start] + "".join(lines) + original[end:]
        else:
            block = f"\n[custom_overwrites]\n{title_key}={output_mod}\n"
            updated = original.rstrip() + "\n" + block

        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup = _create_verified_output_settings_backup(ini, original_bytes, stamp) if original_bytes is not None else None
        live_now = ini.read_bytes() if ini.exists() else None
        if ini.is_symlink() or live_now != original_bytes:
            raise RuntimeError("The selected profile settings.ini changed during configuration; preserving the newer state.")
        fd, temporary = tempfile.mkstemp(prefix=".wyrd-profile-", dir=str(ini.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                handle.write(updated)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, ini)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        try:
            verified = configparser.ConfigParser(interpolation=None, strict=False)
            verified.optionxform = str
            verified.read(ini, encoding="utf-8-sig")
            actual = read_executable_output_mod(instance, prefix_root, title)
            if actual != output_mod:
                raise RuntimeError("MO2 did not return the configured custom_overwrites value.")
        except Exception as verification_error:
            rollback = rollback_executable_output_mod(
                instance, prefix_root,
                expected_bytes=updated.encode("utf-8"),
                original_bytes=original_bytes,
            )
            detail = rollback.get("message", "rollback status unavailable")
            return {
                "ok": False,
                "message": f"MO2 profile output setting failed read-back: {verification_error}. {detail}",
            }
        return {
            "ok": True, "changed": True,
            "message": f"'{title}' now outputs to '{output_mod}' in profile '{Path(instance['selected_profile_path']).name}'.",
            "backup": str(backup) if backup is not None and backup.exists() else None,
            # Internal transaction snapshot: rollback is allowed only while the
            # live file still exactly matches the bytes Wyrd wrote.
            "original_bytes": original_bytes,
            "expected_bytes": updated.encode("utf-8"),
        }
    except (OSError, ValueError, configparser.Error, RuntimeError) as error:
        return {"ok": False, "message": f"Could not safely configure the selected MO2 profile: {error}"}



def rollback_executable_output_mod(
    instance: dict, prefix_root: Path | str, *, expected_bytes: bytes,
    original_bytes: bytes | None,
) -> dict:
    """Undo Wyrd's output mapping only if settings.ini is still byte-identical to its write."""
    try:
        ini = _profile_ini(instance, prefix_root)
        scan = detect_mo2_processes(Path(prefix_root))
        if not scan.get("ok"):
            return {"ok": False, "message": scan.get("message", "Could not verify MO2 is closed.")}
        if scan.get("processes"):
            return {"ok": False, "message": "MO2 is running; refusing to roll back profile output settings."}
        if ini.is_symlink() or not ini.is_file():
            return {"ok": False, "message": "The settings.ini written by Wyrd is missing or unsafe; it was not changed."}
        if ini.read_bytes() != expected_bytes:
            return {"ok": False, "message": "settings.ini has changed since Wyrd configured Pandora; preserving the newer user changes."}
        if original_bytes is None:
            ini.unlink()
            if ini.exists():
                return {"ok": False, "message": "The newly created settings.ini could not be removed."}
            return {"ok": True, "message": "Removed the settings.ini created by this Pandora install."}
        fd, temporary = tempfile.mkstemp(prefix=".wyrd-profile-rollback-", dir=str(ini.parent))
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(original_bytes)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, ini)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        if ini.read_bytes() != original_bytes:
            return {"ok": False, "message": "Restored settings.ini failed byte-for-byte verification; retain its backup for manual recovery."}
        return {"ok": True, "message": "Restored the exact pre-install settings.ini bytes."}
    except (OSError, ValueError, RuntimeError) as error:
        return {"ok": False, "message": f"Could not safely roll back profile output settings: {error}"}
