"""Read-only per-instance health checks for Wyrd-managed Pandora installs."""
from __future__ import annotations

from pathlib import Path

from pandora_manager import (
    PANDORA_MOD_DIR, verify_pandora_package,
)


def inspect_pandora_instance(instance: dict, prefix: Path, install: Path, game: Path) -> dict:
    """Verify Pandora's package, selected-profile activation and MO2 registration."""
    checks: list[tuple[str, bool, str]] = []
    storage = instance.get("storage") or {}
    mods_record = storage.get("mods") or {}
    mods_value = mods_record.get("path") if mods_record.get("status") == "available" else ""
    mods = Path(str(mods_value or (Path(str(instance.get("path") or "")) / "mods"))).expanduser()
    mod = mods / PANDORA_MOD_DIR

    # A genuinely absent package with no Pandora executable registration is a
    # normal optional-tool state, not a broken installation. Do this check
    # before requiring Pandora's profile activation or output mod.
    if not mod.exists() and not mod.is_symlink():
        try:
            from mo2_tool_integration import inspect_mo2_tool_entries
            inventory = inspect_mo2_tool_entries(instance, prefix, install, game)
            if inventory.get("ok"):
                registered = [
                    entry for entry in inventory.get("entries", [])
                    if entry.get("tool_id") == "pandora"
                ]
                if not registered:
                    return {
                        "ok": True,
                        "status": "not_installed",
                        "checks": [],
                        "tooltip": "Pandora is not installed in this MO2 instance. This is optional; no action is needed.",
                    }
        except Exception:
            # If registration cannot be inspected, fall through to normal
            # health checks rather than incorrectly declaring it absent.
            pass

    try:
        if mods.is_symlink() or not mods.is_dir():
            raise OSError("MO2 Mods directory is missing or unsafe.")
        mods = mods.resolve(strict=True)
        if mod.is_symlink() or not mod.is_dir():
            raise OSError("Pandora mod folder is missing.")
        package = verify_pandora_package(mod)
        checks.append(("Package files and ownership", True, f"Verified {package['file_count']} managed files ({package['version']})."))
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

    output_mod = mods / "Pandora Output"
    output_enabled = False
    output_detail = "Pandora Output mod is missing or unsafe in this MO2 instance."
    if output_mod.is_symlink() or not output_mod.is_dir():
        checks.append(("Pandora Output mod", False, output_detail))
    elif profile_ok:
        try:
            if profile.is_symlink() or modlist.is_symlink() or not modlist.is_file():
                raise OSError("Selected profile or modlist.txt is missing or unsafe.")
            output_entries = [
                line for line in modlist.read_text(encoding="utf-8-sig").splitlines()
                if line and line[0] in "+-" and line[1:].strip().casefold() == "pandora output"
            ]
            if len(output_entries) != 1:
                raise OSError("Pandora Output is missing or duplicated in the selected profile.")
            if not output_entries[0].startswith("+"):
                raise OSError("Pandora Output mod is not enabled in the selected MO2 profile.")
            output_enabled = True
            output_detail = "Pandora Output exists and is enabled in the selected profile."
        except (OSError, UnicodeError) as error:
            output_detail = str(error)
        checks.append(("Pandora Output mod", output_enabled, output_detail))
    else:
        checks.append(("Pandora Output mod", False, "No verified selected MO2 profile is available."))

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
