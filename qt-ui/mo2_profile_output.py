"""Profile-scoped MO2 executable output-mod preferences."""
from __future__ import annotations

import configparser
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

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
    if not ini.exists():
        # MO2 creates settings.ini for profile-specific settings. Do not create
        # a guessed layout when the selected profile has never persisted one.
        raise RuntimeError("The selected profile has no settings.ini; open it once in MO2 and retry.")
    if not ini.is_file():
        raise RuntimeError("The selected settings.ini is not a regular file.")
    return ini


def read_executable_output_mod(instance: dict, prefix_root: Path | str, title: str) -> str:
    ini = _profile_ini(instance, prefix_root)
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    parser.read(ini, encoding="utf-8-sig")
    if not parser.has_section("custom_overwrites"):
        return ""
    return parser["custom_overwrites"].get(title, "").strip()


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
        original = ini.read_text(encoding="utf-8-sig")
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.optionxform = str
        parser.read_string(original)
        if parser.has_section("custom_overwrites"):
            section = parser["custom_overwrites"]
            if section.get(title, "").strip() == output_mod:
                return {"ok": True, "message": f"'{title}' already outputs to '{output_mod}'."}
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
                if stripped.startswith(title + "=") or stripped.startswith(title + " ="):
                    newline = "\r\n" if line.endswith("\r\n") else "\n"
                    lines[index] = f"{title}={output_mod}{newline}"
                    replaced = True
                    break
            if not replaced:
                lines.append(f"{title}={output_mod}\n")
            updated = original[:start] + "".join(lines) + original[end:]
        else:
            block = f"\n[custom_overwrites]\n{title}={output_mod}\n"
            updated = original.rstrip() + "\n" + block

        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup = ini.with_name(f"settings.ini.wyrd-output-backup-{stamp}")
        shutil.copy2(ini, backup)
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
        verified = configparser.ConfigParser(interpolation=None, strict=False)
        verified.optionxform = str
        verified.read(ini, encoding="utf-8-sig")
        actual = verified.get("custom_overwrites", title, fallback="").strip()
        if actual != output_mod:
            shutil.copy2(backup, ini)
            return {"ok": False, "message": "MO2 profile output setting failed read-back; the original settings.ini was restored."}
        return {"ok": True, "message": f"'{title}' now outputs to '{output_mod}' in profile '{Path(instance['selected_profile_path']).name}'.", "backup": str(backup)}
    except (OSError, ValueError, configparser.Error, RuntimeError) as error:
        return {"ok": False, "message": f"Could not safely configure the selected MO2 profile: {error}"}
