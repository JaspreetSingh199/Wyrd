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

def _create_verified_backup(config_path: Path, original_bytes: bytes) -> Path:
    """Create an exclusive, verified MO2 INI backup without following links."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    digest = hashlib.sha256(original_bytes).hexdigest()
    backup = config_path.with_name(
        config_path.name + f".wyrd-backup-{timestamp}-{digest[:10]}"
    )
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    # O_EXCL rejects every pre-existing destination, including dangling symlinks.
    fd = os.open(str(backup), flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(original_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        if hashlib.sha256(backup.read_bytes()).hexdigest() != digest:
            raise OSError("MO2 INI backup failed SHA-256 verification.")
    except Exception:
        backup.unlink(missing_ok=True)
        raise
    return backup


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
        original_bytes = config_path.read_bytes()
        original = original_bytes.decode("utf-8-sig")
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
            header = re.search(
                r"(?im)^[ \t]*\[customExecutables\][ \t]*(?:[;#][^\\r\\n]*)?\\r?$",
                original,
            )
            if not header:
                raise ValueError(
                    "MO2 customExecutables section was parsed but its raw header could not be located safely."
                )
            following = re.search(r"(?m)^[ \t]*\[", original[header.end():])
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

        backup = _create_verified_backup(config_path, original_bytes)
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
        original_bytes = config_path.read_bytes()
        original = original_bytes.decode("utf-8-sig")
        # MO2/QSettings files in the wild can indent section headers or append
        # comments. Normalize only this header in a parser-only copy; preserve
        # the original bytes/text for the surgical edit below.
        normalized_for_parser = re.sub(
            r"(?im)^[ \t]*\[customExecutables\][ \t]*(?:[;#][^\\r\\n]*)?\\r?$",
            "[customExecutables]",
            original,
        )
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.read_string(normalized_for_parser)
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
        # ConfigParser already confirmed the section exists. Accept harmless
        # indentation and trailing comments in QSettings' section header.
        header = re.search(
            r"(?im)^[ \t]*\[customExecutables\][ \t]*(?:[;#][^\\r\\n]*)?\\r?$",
            original,
        )
        if not header:
            raise ValueError(
                "MO2 customExecutables section was parsed but its raw header could not be located safely."
            )
        following = re.search(r"(?m)^[ \t]*\[", original[header.end():])
        end = header.end() + following.start() if following else len(original)
        lines = original[header.end():end].splitlines(keepends=True)
        output = []
        removed_fields = 0
        for line in lines:
            # QSettings array keys are normally N\\field; tolerate extra
            # escaping and surrounding whitespace without touching other keys.
            match = re.match(
                r"^[ \t]*([1-9][0-9]*)\\+([^=]+?)\s*=",
                line,
            )
            if match:
                index = int(match.group(1))
                if index == removed_index:
                    removed_fields += 1
                    continue
                if index > removed_index:
                    newline_prefix = line[:match.start(1)]
                    separator = line[match.start(2) - 1:match.start(2)]
                    line = (
                        newline_prefix + str(index - 1) + separator
                        + match.group(2) + "=" + line[match.end():]
                    )
            size_match = re.match(r"(?i)^([ \t]*size\s*=\s*)[0-9]+", line)
            if size_match:
                line = line[:size_match.start()] + size_match.group(1) + str(size - 1) + line[size_match.end():]
            output.append(line)
        if removed_fields == 0:
            raise ValueError("The reserved executable entry was identified but no raw fields could be safely removed.")
        updated = original[:header.end()] + "".join(output) + original[end:]
        backup = _create_verified_backup(config_path, original_bytes)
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
        verified_text = config_path.read_text(encoding="utf-8")
        verified_text = re.sub(
            r"(?im)^[ \t]*\[customExecutables\][ \t]*(?:[;#][^\\r\\n]*)?\\r?$",
            "[customExecutables]",
            verified_text,
        )
        verify.read_string(verified_text)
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
