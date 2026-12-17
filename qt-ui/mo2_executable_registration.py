"""Safe, instance-scoped MO2 executable registration."""
from __future__ import annotations

import configparser
import hashlib
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from process_monitor import detect_mo2_processes


def _encode_qsettings_value(value: str) -> str:
    """Encode a scalar value for MO2's QSettings INI array representation."""
    value = str(value or "")
    # QSettings INI values treat backslashes as escape introducers. Normalize
    # Windows paths before writing so sequences such as \\t and \\u survive.
    value = value.replace("\\", "/")
    return value.replace("\n", "\\n").replace("\r", "\\r")


def register_mo2_executable(
    instance: dict, prefix_root: Path | str, *, title: str, binary: str,
    arguments: str = "", working_directory: str = "",
) -> dict:
    """Append one executable to exactly the selected instance's MO2 INI."""
    title = str(title or "").strip()
    binary = str(binary or "").strip()
    if not title or not binary.lower().endswith(".exe"):
        return {"ok": False, "message": "Enter a title and select a Windows .exe file."}
    if any(ord(char) < 32 for value in (title, binary, arguments, working_directory) for char in str(value)):
        return {"ok": False, "message": "Executable fields cannot contain control characters."}

    prefix = Path(prefix_root).expanduser()
    config_value = str(instance.get("config") or "").strip()
    if not config_value:
        return {"ok": False, "message": "The selected MO2 instance has no verified configuration path."}
    config_path = Path(config_value).expanduser()
    try:
        if config_path.is_symlink() or not config_path.is_file():
            raise ValueError("MO2 configuration is missing or is a symlink.")
        config_path.resolve(strict=True).relative_to(prefix.resolve(strict=True))
        instance_path = Path(str(instance.get("path") or "")).expanduser()
        if instance_path.is_symlink() or not instance_path.is_dir():
            raise ValueError("Selected MO2 instance path is missing or unsafe.")
        if config_path.parent.resolve(strict=True) != instance_path.resolve(strict=True):
            raise ValueError("MO2 configuration is not directly inside the selected instance.")
    except (OSError, ValueError, RuntimeError) as error:
        return {"ok": False, "message": f"Refusing to edit this MO2 configuration: {error}"}

    process_scan = detect_mo2_processes(prefix)
    if not process_scan.get("ok"):
        return {"ok": False, "message": process_scan.get("message", "Could not verify MO2 is closed.")}
    if process_scan.get("processes"):
        return {"ok": False, "message": "Close MO2 before adding an executable. No configuration was changed."}

    try:
        original = config_path.read_text(encoding="utf-8-sig")
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.read_string(original)
        if parser.has_section("customExecutables"):
            section = parser["customExecutables"]
            size = int(section.get("size", "0"))
            if size < 0 or size > 512:
                raise ValueError("MO2 executable array size is invalid.")
            for index in range(1, size + 1):
                old_title = section.get(f"{index}\\title", section.get(f"{index}\\\\title", ""))
                if old_title.strip().casefold() == title.casefold():
                    return {"ok": False, "message": f"An executable titled '{title}' is already registered in this instance."}
            next_index = size + 1
            header = re.search(r"(?im)^\[customExecutables\][ \t]*$", original)
            if not header:
                raise ValueError("MO2 executable settings use an unsupported layout; refusing to rewrite them.")
            following = re.search(r"(?m)^\[", original[header.end():])
            end = header.end() + following.start() if following else len(original)
            section_text = original[header.end():end]
            size_match = re.search(r"(?im)^size\s*=\s*\d+\s*$", section_text)
            if not size_match:
                raise ValueError("MO2 executable array has no recognizable size field.")
            section_text = section_text[:size_match.start()] + f"size={next_index}" + section_text[size_match.end():]
            entry_lines = "".join(
                f"{next_index}\\{key}={_encode_qsettings_value(value)}\n"
                for key, value in (
                    ("title", title), ("binary", binary),
                    ("arguments", arguments), ("workingDirectory", working_directory),
                )
            )
            updated = original[:header.end()] + section_text.rstrip("\r\n") + "\n" + entry_lines + original[end:]
        else:
            next_index = 1
            block = "[customExecutables]\nsize=1\n" + "".join(
                f"{next_index}\\{key}={_encode_qsettings_value(value)}\n"
                for key, value in (
                    ("title", title), ("binary", binary),
                    ("arguments", arguments), ("workingDirectory", working_directory),
                )
            )
            updated = original.rstrip() + "\n\n" + block

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        original_digest = hashlib.sha256(config_path.read_bytes()).hexdigest()
        backup = config_path.with_name(
            config_path.name + f".wyrd-backup-{timestamp}-{original_digest[:10]}"
        )
        if backup.exists():
            return {"ok": False, "message": "A backup with this timestamp and digest already exists; refusing to overwrite it."}
        shutil.copy2(config_path, backup)
        if hashlib.sha256(backup.read_bytes()).hexdigest() != original_digest:
            backup.unlink(missing_ok=True)
            return {"ok": False, "message": "MO2 INI backup failed SHA-256 verification; configuration was not changed."}
        fd, temporary_name = tempfile.mkstemp(prefix=".wyrd-mo2-", dir=str(config_path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                handle.write(updated)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_name, config_path)
        finally:
            if os.path.exists(temporary_name):
                os.unlink(temporary_name)

        verify = configparser.ConfigParser(interpolation=None, strict=False)
        verify.read(config_path, encoding="utf-8")
        section = verify["customExecutables"] if verify.has_section("customExecutables") else {}
        saved_title = section.get(f"{next_index}\\title", "").strip()
        saved_binary = section.get(f"{next_index}\\binary", "").strip()
        if saved_title != title or saved_binary != _encode_qsettings_value(binary):
            shutil.copy2(backup, config_path)
            return {"ok": False, "message": "MO2 registration read-back did not match. Original configuration was restored from backup."}
        return {"ok": True, "message": f"Added '{title}' to the selected MO2 instance.", "backup": str(backup)}
    except (OSError, ValueError, configparser.Error) as error:
        return {"ok": False, "message": f"Could not safely register the executable: {error}"}



def remove_mo2_executable(
    instance: dict, prefix_root: Path | str, *, title: str, binary: str,
) -> dict:
    """Remove one exact title+binary registration from the selected MO2 INI."""
    title = str(title or "").strip()
    binary = str(binary or "").strip()
    if not title or (binary and not binary.lower().endswith(".exe")):
        return {"ok": False, "message": "A title and, when supplied, a Windows .exe path are required."}
    prefix = Path(prefix_root).expanduser()
    config_value = str(instance.get("config") or "").strip()
    if not config_value:
        return {"ok": False, "message": "The selected MO2 instance has no verified configuration path."}
    config_path = Path(config_value).expanduser()
    try:
        if config_path.is_symlink() or not config_path.is_file():
            raise ValueError("MO2 configuration is missing or is a symlink.")
        config_path.resolve(strict=True).relative_to(prefix.resolve(strict=True))
        instance_path = Path(str(instance.get("path") or "")).expanduser()
        if instance_path.is_symlink() or not instance_path.is_dir():
            raise ValueError("Selected MO2 instance path is missing or unsafe.")
        if config_path.parent.resolve(strict=True) != instance_path.resolve(strict=True):
            raise ValueError("MO2 configuration is not directly inside the selected instance.")
    except (OSError, ValueError, RuntimeError) as error:
        return {"ok": False, "message": f"Refusing to edit this MO2 configuration: {error}"}

    process_scan = detect_mo2_processes(prefix)
    if not process_scan.get("ok"):
        return {"ok": False, "message": process_scan.get("message", "Could not verify MO2 is closed.")}
    if process_scan.get("processes"):
        return {"ok": False, "message": "Close MO2 before removing an executable. No configuration was changed."}

    try:
        original = config_path.read_text(encoding="utf-8-sig")
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.read_string(original)
        if not parser.has_section("customExecutables"):
            return {"ok": False, "message": "No custom executable registrations were found."}
        section = parser["customExecutables"]
        size = int(section.get("size", "0"))
        if size < 0 or size > 512:
            raise ValueError("MO2 executable array size is invalid.")
        matches = []
        for index in range(1, size + 1):
            saved_title = section.get(f"{index}\\title", section.get(f"{index}\\\\title", "")).strip()
            saved_binary = section.get(f"{index}\\binary", section.get(f"{index}\\\\binary", "")).strip()
            if saved_title.casefold() == title.casefold() and (
                not binary or saved_binary.replace("\\\\", "\\").casefold() == binary.casefold()
            ):
                matches.append(index)
        if len(matches) != 1:
            return {"ok": False, "message": "The exact Wyrd executable registration was not found uniquely; nothing was removed."}
        removed_index = matches[0]
        header = re.search(r"(?im)^\[customExecutables\][ \t]*$", original)
        if not header:
            raise ValueError("MO2 executable settings use an unsupported layout.")
        following = re.search(r"(?m)^\[", original[header.end():])
        end = header.end() + following.start() if following else len(original)
        lines = original[header.end():end].splitlines(keepends=True)
        output = []
        for line in lines:
            match = re.match(r"^([1-9][0-9]*)\\([^=]+)=", line)
            if match:
                index = int(match.group(1))
                if index == removed_index:
                    continue
                if index > removed_index:
                    line = f"{index - 1}\\{match.group(2)}=" + line[match.end():]
            size_match = re.match(r"(?i)^size\s*=\s*[0-9]+", line)
            if size_match:
                line = line[:size_match.start()] + f"size={size - 1}" + line[size_match.end():]
            output.append(line)
        updated = original[:header.end()] + "".join(output) + original[end:]
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        original_digest = hashlib.sha256(config_path.read_bytes()).hexdigest()
        backup = config_path.with_name(
            config_path.name + f".wyrd-backup-{timestamp}-{original_digest[:10]}"
        )
        if backup.exists():
            return {"ok": False, "message": "A backup with this timestamp and digest already exists; refusing to overwrite it."}
        shutil.copy2(config_path, backup)
        if hashlib.sha256(backup.read_bytes()).hexdigest() != original_digest:
            backup.unlink(missing_ok=True)
            return {"ok": False, "message": "MO2 INI backup failed SHA-256 verification; configuration was not changed."}
        fd, temporary_name = tempfile.mkstemp(prefix=".wyrd-mo2-", dir=str(config_path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                handle.write(updated)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_name, config_path)
        finally:
            if os.path.exists(temporary_name):
                os.unlink(temporary_name)
        verify = configparser.ConfigParser(interpolation=None, strict=False)
        verify.read(config_path, encoding="utf-8")
        verified_section = verify["customExecutables"] if verify.has_section("customExecutables") else {}
        if int(verified_section.get("size", "-1")) != size - 1:
            shutil.copy2(backup, config_path)
            return {"ok": False, "message": "MO2 removal read-back failed; original configuration was restored."}
        for index in range(1, size):
            if verified_section.get(f"{index}\\title", "").strip().casefold() == title.casefold():
                shutil.copy2(backup, config_path)
                return {"ok": False, "message": "MO2 removal left a duplicate title; original configuration was restored."}
        return {"ok": True, "message": f"Removed '{title}' from the selected MO2 instance.", "backup": str(backup)}
    except (OSError, ValueError, configparser.Error) as error:
        return {"ok": False, "message": f"Could not safely remove the executable: {error}"}
