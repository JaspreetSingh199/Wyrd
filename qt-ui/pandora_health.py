"""Read-only per-instance health checks for Wyrd-managed Pandora installs."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pandora_manager import (
    PANDORA_MARKER, PANDORA_MOD_DIR, PANDORA_SHA256, PANDORA_VERSION,
)


def inspect_pandora_instance(instance: dict, prefix: Path, install: Path, game: Path) -> dict:
    """Verify Pandora's package, selected-profile activation and MO2 registration."""
    checks: list[tuple[str, bool, str]] = []
    storage = instance.get("storage") or {}
    mods_record = storage.get("mods") or {}
    mods_value = mods_record.get("path") if mods_record.get("status") == "available" else ""
    mods = Path(str(mods_value or (Path(str(instance.get("path") or "")) / "mods"))).expanduser()
    mod = mods / PANDORA_MOD_DIR
    try:
        if mods.is_symlink() or not mods.is_dir():
            raise OSError("MO2 Mods directory is missing or unsafe.")
        mods = mods.resolve(strict=True)
        if mod.is_symlink() or not mod.is_dir():
            raise OSError("Pandora mod folder is missing.")
        marker_path = mod / PANDORA_MARKER
        if marker_path.is_symlink() or not marker_path.is_file():
            raise OSError("Wyrd ownership manifest is missing or unsafe.")
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
        if marker.get("owner") != "Wyrd" or marker.get("tool") != "pandora-behaviour-engine-plus":
            raise OSError("Ownership manifest does not identify a Wyrd Pandora installation.")
        if marker.get("version") != PANDORA_VERSION or marker.get("archive_sha256") != PANDORA_SHA256:
            raise OSError("Ownership manifest does not match the currently pinned Pandora release.")
        files = marker.get("files")
        if not isinstance(files, list) or not files:
            raise OSError("Ownership manifest has no file inventory.")
        expected = {PANDORA_MARKER}
        for item in files:
            relative = Path(str(item.get("path") or ""))
            if relative.is_absolute() or not relative.parts or any(part in ("", ".", "..") for part in relative.parts):
                raise OSError("Ownership manifest contains an unsafe path.")
            target = mod.joinpath(*relative.parts)
            if target.is_symlink() or not target.is_file():
                raise OSError(f"Managed file is missing or unsafe: {relative.as_posix()}")
            if target.stat().st_size != item.get("size"):
                raise OSError(f"Managed file size changed: {relative.as_posix()}")
            digest = hashlib.sha256(target.read_bytes()).hexdigest()
            if digest != item.get("sha256"):
                raise OSError(f"Managed file checksum changed: {relative.as_posix()}")
            expected.add(relative.as_posix())
        actual = {item.relative_to(mod).as_posix() for item in mod.rglob("*") if item.is_file() or item.is_symlink()}
        if actual != expected:
            raise OSError("Pandora folder contains unexpected or missing files.")
        checks.append(("Package files and ownership", True, f"Verified {len(files)} managed files ({marker.get('version', 'unknown version')})."))
    except (OSError, ValueError, TypeError, RuntimeError) as error:
        checks.append(("Package files and ownership", False, str(error)))

    profile_path = str(instance.get("selected_profile_path") or "")
    profile_ok = instance.get("selected_profile_status") == "verified" and bool(profile_path)
    if profile_ok:
        profile = Path(profile_path).expanduser()
        modlist = profile / "modlist.txt"
        try:
            if profile.is_symlink() or modlist.is_symlink() or not modlist.is_file():
                raise OSError("Selected profile or modlist.txt is missing or unsafe.")
            lines = modlist.read_text(encoding="utf-8-sig").splitlines()
            entries = [line for line in lines if line and line[0] in "+-" and line[1:].strip().casefold() == PANDORA_MOD_DIR.casefold()]
            if len(entries) != 1 or not entries[0].startswith("+"):
                raise OSError("Pandora is missing, duplicated, or disabled in the selected profile.")
            checks.append(("Selected profile activation", True, "Pandora is enabled in the selected profile."))
        except (OSError, UnicodeError) as error:
            checks.append(("Selected profile activation", False, str(error)))
    else:
        checks.append(("Selected profile activation", False, "No verified selected MO2 profile is available."))

    registration_ok = False
    registration_detail = "MO2 executable registration was not verified."
    try:
        from mo2_tool_integration import inspect_mo2_tool_entries
        result = inspect_mo2_tool_entries(instance, prefix, install, game)
        if not result.get("ok"):
            registration_detail = result.get("message", registration_detail)
        else:
            pandora = [entry for entry in result.get("entries", []) if entry.get("tool_id") == "pandora"]
            if len(pandora) != 1:
                registration_detail = "Expected exactly one Pandora executable registration; found " + str(len(pandora)) + "."
            elif not pandora[0].get("run_allowed"):
                registration_detail = pandora[0].get("reason") or "Pandora executable registration is invalid."
            else:
                registration_ok = True
                registration_detail = "Executable, arguments, working directory and Pandora Output routing are verified."
    except Exception as error:
        registration_detail = f"Could not verify MO2 registration: {error}"
    checks.append(("MO2 executable and output routing", registration_ok, registration_detail))

    healthy = bool(checks) and all(item[1] for item in checks)
    return {
        "ok": healthy,
        "status": "healthy" if healthy else "needs_attention",
        "checks": [{"name": name, "ok": passed, "detail": detail} for name, passed, detail in checks],
        "tooltip": "\n".join(("✓ " if passed else "✗ ") + name + ": " + detail for name, passed, detail in checks),
    }
