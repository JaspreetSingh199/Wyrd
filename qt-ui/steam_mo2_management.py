"""Wyrd MO2 installation and safe, complete removal of known in-prefix MO2 data."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from proton_runtime import (
    _runtime_environment, _steam_root_for_game, inspect_proton_build, managed_paths,
)
from steam_prefix import APP_ID, steam_compat_prefix
from steam_mo2_discovery import (
    inspect_skyrim_prefix_mo2_installation,
    inspect_any_skyrim_prefix_mo2_instances,
)
from downgrade_preflight import inspect_downgrade_quiescence
from mo2_registry import _reject_symlinked_path_components
from wine_process_guard import build_guarded_wine_command, wait_for_wine_process


def install_mo2_into_skyrim_prefix(proton_path: Path, game_path: Path,
                                      home: Path | None = None, callback=None) -> dict:
    """Download and run the official MO2 Windows installer in Skyrim's existing prefix.

    The installer is interactive so the user can review its options. Wyrd supplies
    the intended C:\\Modding\\MO2 target and never creates or resets a prefix.
    """
    home = (home or Path.home()).expanduser()
    proton = Path(proton_path).expanduser().resolve()
    game = Path(game_path).expanduser().resolve()
    validation = inspect_proton_build(proton)
    if not validation.get("ok"):
        raise RuntimeError(validation.get("message", "Selected Proton build is invalid."))
    if not game.is_dir():
        raise RuntimeError(f"Skyrim game directory is missing: {game}")
    steam_root = _steam_root_for_game(game, home)
    prefix = steam_compat_prefix(steam_root)
    if prefix.is_symlink() or not prefix.is_dir():
        raise RuntimeError("Skyrim's Steam compatdata prefix is missing or unsafe. Launch Skyrim through Steam once first.")
    try:
        prefix.resolve(strict=True).relative_to(steam_root.resolve(strict=True))
    except (OSError, ValueError, RuntimeError):
        raise RuntimeError("Skyrim compatdata prefix is outside the detected Steam root.")
    pfx, wine_drive = prefix / "pfx", prefix / "pfx/drive_c"
    if pfx.is_symlink() or wine_drive.is_symlink() or not wine_drive.is_dir():
        raise RuntimeError("Skyrim's Proton prefix is missing, uninitialized or unsafe.")
    install = wine_drive / "Modding/MO2"
    if install.is_symlink() or install.parent.is_symlink() or install.parent.parent.is_symlink():
        raise RuntimeError("Refusing to install MO2 through a symlinked path inside Skyrim's prefix.")
    marker, executable = install / ".wyrd-managed.json", install / "ModOrganizer.exe"
    if install.exists():
        if executable.is_file() and not executable.is_symlink():
            return {"ok": True, "already_installed": True, "executable": str(executable),
                    "prefix": str(prefix), "install": str(install),
                    "message": "An MO2 executable already exists at the intended install location."}
        raise RuntimeError(f"MO2 target already exists and will not be overwritten: {install}")

    version = "2.5.2"
    installer_name = f"Mod.Organizer-{version}.exe"
    url = f"https://github.com/ModOrganizer2/modorganizer/releases/download/v{version}/{installer_name}"
    downloads = managed_paths(home)["root"] / "downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    installer = downloads / installer_name
    if callback:
        callback(5, f"Downloading official Mod Organizer 2 {version} installer…")
    if not installer.is_file() or installer.is_symlink() or installer.stat().st_size < 50_000_000:
        partial = downloads / (installer_name + ".part")
        partial.unlink(missing_ok=True)
        request = urllib.request.Request(url, headers={"User-Agent": "Wyrd MO2 installer"})
        try:
            with urllib.request.urlopen(request, timeout=60) as response, partial.open("wb") as output:
                total = int(response.headers.get("Content-Length", "0") or 0)
                downloaded = 0
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
                    downloaded += len(chunk)
                    if callback and total:
                        callback(min(35, 5 + int(30 * downloaded / total)),
                                 f"Downloading MO2 installer… {downloaded // (1024 * 1024)} MB")
            if partial.stat().st_size < 50_000_000:
                raise RuntimeError("Downloaded MO2 installer is unexpectedly small.")
            os.replace(partial, installer)
        except Exception:
            partial.unlink(missing_ok=True)
            raise
    if callback:
        callback(40, "Launching official MO2 installer in Skyrim's Proton prefix…")
    env = _runtime_environment(proton, steam_root, prefix)
    env["STEAM_COMPAT_APP_ID"] = APP_ID
    env["SteamAppId"] = APP_ID
    env["SteamGameId"] = APP_ID
    command = [str(proton / "proton"), "run", str(installer),
               r"/DIR=C:\\Modding\\MO2"]
    guarded_command, guard_description = build_guarded_wine_command(
        command, max_memory_bytes=6 * 1024 ** 3, max_processes=256,
    )
    diagnostics = managed_paths(home)["root"] / "logs" / "skyrim-launch.log"
    diagnostics.parent.mkdir(parents=True, exist_ok=True)
    try:
        with diagnostics.open("a", encoding="utf-8") as log:
            log.write(
                "\\n=== Wyrd MO2 installer (resource guarded) ===\\n"
                f"command: {json.dumps(guarded_command)}\\n"
                f"guard: {guard_description}\\n"
                "limits: MemoryMax/RSS 6 GiB; TasksMax/processes 256\\n"
            )
            log.flush()
            process = subprocess.Popen(
                guarded_command, cwd=str(steam_root), env=env,
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            log.write(f"guarded_wrapper_pid: {process.pid}\\n")
            log.flush()
    except OSError as error:
        raise RuntimeError(f"Could not start MO2 installer under the Wine resource guard: {error}") from error
    if callback:
        callback(45, "MO2 installer process started. Waiting for its setup window; complete the wizard when it appears.")
        callback(46, f"Wine resource guard active: {guard_description}. Installer-only limits: 6 GiB memory and 256 tasks.")
    try:
        return_code = wait_for_wine_process(
            process,
            timeout_seconds=1800,
            max_rss_bytes=6 * 1024 ** 3,
            max_processes=256,
            guard_description=guard_description,
            on_warning=(lambda message: callback(47, message)) if callback else None,
        )
    except (TimeoutError, RuntimeError):
        raise
    if return_code != 0:
        raise RuntimeError(f"MO2 installer exited with status {return_code}.")
    if not executable.is_file() or executable.is_symlink():
        raise RuntimeError(
            "MO2 installer closed, but ModOrganizer.exe was not found at "
            f"{install}. Check the installer's destination and retry."
        )
    marker.write_text(json.dumps({
        "managed_by": "Wyrd", "version": version,
        "installed": datetime.now(timezone.utc).isoformat(),
        "proton": str(proton), "steam_root": str(steam_root),
        "game_app_id": APP_ID, "game_path": str(game),
        "prefix": str(prefix), "install": str(install),
        "installation_mode": "official-windows-installer",
    }, indent=2), encoding="utf-8")
    if callback:
        callback(100, "Official MO2 installer completed; ModOrganizer.exe verified.")
    return {"ok": True, "already_installed": False, "executable": str(executable),
            "version": version, "proton": str(proton), "prefix": str(prefix),
            "install": str(install), "game_path": str(game),
            "message": f"MO2 {version} installed and verified in Skyrim's existing Steam prefix."}



def inspect_mo2_removal_plan(game_path: Path, home: Path | None = None) -> dict:
    """Build a read-only plan for removing MO2 and all known in-prefix instances.

    Only dedicated MO2 roots discovered below Skyrim's existing AppID 489830
    prefix are eligible. The prefix itself, Skyrim files and saves are never
    targets. Custom storage outside those roots is reported, not traversed.
    """
    home = (home or Path.home()).expanduser()
    try:
        game = _reject_symlinked_path_components(Path(game_path).expanduser(), "Skyrim game")
        if not game.is_dir() or not (game / "SkyrimSE.exe").is_file():
            raise RuntimeError("A verified Skyrim Special Edition installation is required.")
        steam_root = _steam_root_for_game(game, home).resolve(strict=True)
        prefix = steam_compat_prefix(steam_root)
        prefix = _reject_symlinked_path_components(prefix, "Skyrim AppID 489830 prefix")
        resolved_prefix = prefix.resolve(strict=True)
        if resolved_prefix != steam_compat_prefix(steam_root).resolve(strict=True):
            raise RuntimeError("The detected directory is not Skyrim AppID 489830's existing compatdata prefix.")
        pfx = resolved_prefix / "pfx"
        drive_c = pfx / "drive_c"
        users = drive_c / "users"
        if any(path.is_symlink() for path in (pfx, drive_c, users)):
            raise RuntimeError("Skyrim's Proton user-data path contains a symlink; MO2 removal was refused.")
        if not users.is_dir():
            raise RuntimeError("Skyrim's existing Proton user-data directory is missing.")

        inventory = inspect_any_skyrim_prefix_mo2_instances(game, home)
        if not inventory.get("ok"):
            raise RuntimeError(inventory.get("message", "MO2 instance inventory could not be verified."))

        candidates: list[Path] = []
        for raw in inventory.get("scan_roots", []):
            candidate = _reject_symlinked_path_components(Path(raw), "MO2 instance root")
            if not candidate.is_dir():
                continue
            if candidate.name.casefold() not in {"modorganizer", "mo2"}:
                continue
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(resolved_prefix)
            candidates.append(resolved)

        installation = inventory.get("installation", {}) or {}
        install_value = installation.get("install")
        if install_value:
            install = _reject_symlinked_path_components(Path(install_value), "MO2 installation")
            if install.exists():
                if not install.is_dir():
                    raise RuntimeError("The discovered MO2 installation path is not a directory.")
                resolved_install = install.resolve(strict=True)
                resolved_install.relative_to(resolved_prefix)
                if resolved_install.name.casefold() != "mo2":
                    raise RuntimeError("The discovered MO2 installation is not the dedicated MO2 directory.")
                candidates.append(resolved_install)

        # The conventional installation can contain MO2 program files even
        # when a stale/missing ownership marker prevents normal registration.
        conventional_install = drive_c / "Modding" / "MO2"
        if conventional_install.exists():
            conventional_install = _reject_symlinked_path_components(
                conventional_install, "conventional MO2 installation"
            )
            if not conventional_install.is_dir():
                raise RuntimeError("The conventional MO2 installation path is not a directory.")
            candidates.append(conventional_install.resolve(strict=True))

        # Remove nested duplicates by selecting only their highest MO2 root.
        targets: list[Path] = []
        for candidate in sorted(set(candidates), key=lambda item: (len(item.parts), str(item).casefold())):
            if any(candidate == parent or parent in candidate.parents for parent in targets):
                continue
            if candidate == resolved_prefix or resolved_prefix not in candidate.parents:
                raise RuntimeError(f"Refusing to remove a path outside the verified Skyrim prefix: {candidate}")
            if candidate.name.casefold() not in {"modorganizer", "mo2"}:
                raise RuntimeError(f"Refusing an unexpected MO2 removal target: {candidate}")
            targets.append(candidate)

        # The installer cache is a Wyrd-owned artifact, not Steam or MO2 user
        # data. Remove only the exact installer filenames Wyrd downloads.
        installer_targets: list[Path] = []
        downloads = managed_paths(home)["root"] / "downloads"
        for filename in ("Mod.Organizer-2.5.2.exe", "Mod.Organizer-2.5.2.exe.part"):
            item = downloads / filename
            if item.exists() or item.is_symlink():
                item = _reject_symlinked_path_components(item, "Wyrd MO2 installer cache")
                if item.is_file():
                    installer_targets.append(item.resolve(strict=True))
                else:
                    raise RuntimeError(f"MO2 installer cache entry is not a regular file: {item}")

        # Custom storage outside the roots above may be shared with other games
        # or applications. Report it explicitly rather than deleting arbitrary
        # user-selected directories.
        retained_storage = []
        for instance in inventory.get("instances", []):
            storage = instance.get("storage", {}) or {}
            for category in ("base", "profiles", "mods", "downloads", "cache", "overwrite"):
                record = storage.get(category, {}) or {}
                # Instance discovery exposes most storage entries as
                # {"path": ..., "status": ...}, but cache/overwrite retain
                # the native (path, status) tuple returned by configured_path().
                # Accept both representations rather than assuming one shape.
                if isinstance(record, dict):
                    raw_path = record.get("path")
                    storage_status = record.get("status", "unknown")
                elif isinstance(record, (tuple, list)) and len(record) >= 2:
                    raw_path, storage_status = record[0], record[1]
                else:
                    raise RuntimeError(
                        "Unexpected MO2 storage inventory format for "
                        f"{instance.get('name', 'unknown')} / {category}."
                    )
                if not raw_path:
                    continue
                path = Path(raw_path).expanduser()
                try:
                    resolved_path = path.resolve(strict=False)
                except (OSError, RuntimeError):
                    resolved_path = path
                contained = any(
                    resolved_path == target or target in resolved_path.parents
                    for target in targets
                )
                if not contained and storage_status in {"available", "missing", "symlink"}:
                    item = {
                        "instance": str(instance.get("name") or "Unnamed instance"),
                        "category": category,
                        "path": str(path),
                        "status": storage_status,
                    }
                    if item not in retained_storage:
                        retained_storage.append(item)

        return {
            "ok": True,
            "prefix": str(resolved_prefix),
            "targets": [str(path) for path in targets],
            "installer_targets": [str(path) for path in installer_targets],
            "instance_count": len(inventory.get("instances", [])),
            "skyrim_instance_count": len(inventory.get("skyrim_instances", [])),
            "retained_custom_storage": retained_storage,
            "message": (
                f"Found {len(inventory.get('instances', []))} MO2 instance(s) and "
                f"{len(targets)} dedicated MO2 data/program root(s) to remove."
            ),
        }
    except (OSError, ValueError, RuntimeError) as error:
        return {"ok": False, "targets": [], "installer_targets": [],
                "retained_custom_storage": [], "message": str(error)}



_MO2_GLOBAL_SETTINGS_SECTION = r"Software\Mod Organizer Team\Mod Organizer"


def _read_wine_registry_value(registry_file: Path, section_name: str, value_name: str) -> str | None:
    """Read one Wine registry string value from user.reg without launching Wine."""
    if registry_file.is_symlink() or not registry_file.is_file():
        raise RuntimeError("Skyrim's existing Proton user.reg is missing or unsafe.")
    try:
        lines = registry_file.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as error:
        raise RuntimeError(f"Could not read Skyrim's existing Proton user.reg: {error}") from error

    slash = chr(92)
    wanted_section = section_name.replace(slash * 2, slash).casefold()
    value_pattern = re.compile(r'^"' + re.escape(value_name) + r'"=(.*)    """Remove MO2 program files and all discovered MO2 instance roots.

    Requires MO2 and Skyrim to be stopped. Steam may remain open. The Steam
    AppID 489830 prefix, game files and saves are never deleted. Custom storage
    outside dedicated MO2 roots is returned as retained data.
    """
    home = (home or Path.home()).expanduser()
    quiescence = inspect_downgrade_quiescence(allow_steam=True)
    if not quiescence.get("ok"):
        return {"ok": False, "removed": [], "message": quiescence.get(
            "message", "Close MO2 and Skyrim before removing MO2."
        )}
    plan = inspect_mo2_removal_plan(game_path, home)
    if not plan.get("ok"):
        return {"ok": False, "removed": [], "message": plan.get("message", "MO2 removal preflight failed safely.")}
    targets = [Path(item) for item in plan.get("targets", [])]
    installer_targets = [Path(item) for item in plan.get("installer_targets", [])]
    if not targets and not installer_targets:
        return {
            "ok": False, "removed": [],
            "message": "No MO2 installation or known MO2 instance data was found in Skyrim's AppID 489830 prefix.",
        }

    prefix = Path(plan["prefix"])
    resolved_prefix = prefix.resolve(strict=True)
    # Revalidate every target immediately before deleting anything. No target
    # may be the prefix itself, an ancestor of it, or outside the prefix.
    for target in targets:
        checked = _reject_symlinked_path_components(target, "MO2 removal target")
        resolved = checked.resolve(strict=True)
        if resolved == resolved_prefix or resolved_prefix not in resolved.parents:
            return {"ok": False, "removed": [], "message": f"MO2 removal target escaped Skyrim's prefix: {target}"}
        if resolved.name.casefold() not in {"modorganizer", "mo2"} or not resolved.is_dir():
            return {"ok": False, "removed": [], "message": f"MO2 removal target changed or is unsafe: {target}"}
    for target in installer_targets:
        checked = _reject_symlinked_path_components(target, "MO2 installer cache")
        if checked.is_symlink() or not checked.is_file():
            return {"ok": False, "removed": [], "message": f"MO2 installer cache changed or is unsafe: {target}"}


    # Clear MO2's persisted current-instance pointer in this exact Skyrim
    # prefix before deleting instance directories.
    try:
        registry_cleanup = _clear_mo2_current_instance(
            Path(proton_path), _steam_root_for_game(Path(game_path), home), resolved_prefix
        )
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        return {
            "ok": False,
            "removed": [],
            "message": f"MO2 registry cleanup failed safely; no MO2 folders were removed: {error}",
        }

    removed = []
    try:
        for target in targets:
            shutil.rmtree(target)
            removed.append({"path": str(target), "kind": "MO2 installation/instance data"})
        for target in installer_targets:
            target.unlink()
            removed.append({"path": str(target), "kind": "Wyrd MO2 installer cache"})
    except OSError as error:
        return {
            "ok": False, "removed": removed,
            "retained_custom_storage": plan.get("retained_custom_storage", []),
            "message": f"MO2 removal stopped after a partial cleanup: {error}",
        }

    # Verify the known MO2 roots are gone before reporting completion.
    followup = inspect_any_skyrim_prefix_mo2_instances(Path(game_path), home)
    remaining = followup.get("instances", []) if followup.get("ok") else []
    installation = followup.get("installation", {}) if followup.get("ok") else {}
    if remaining or installation.get("installed"):
        return {
            "ok": False, "removed": removed,
            "retained_custom_storage": plan.get("retained_custom_storage", []),
            "message": (
                "MO2 cleanup ran, but a follow-up scan still detects MO2 data. "
                "Review the remaining inventory before trying again."
            ),
            "remaining_instances": [item.get("path", item.get("name", "unknown")) for item in remaining],
        }

    return {
        "ok": True,
        "removed": removed,
        "instance_count": plan.get("instance_count", 0),
        "retained_custom_storage": plan.get("retained_custom_storage", []),
        "message": (
            f"Removed MO2 program/data roots and {plan.get('instance_count', 0)} discovered instance(s). "
            "Skyrim's Steam compatdata/489830 prefix, Skyrim game files and saves were preserved."
        ),
    }


def reset_wyrd_mo2(home: Path | None = None, game_path: Path | None = None) -> dict:
    """Remove only the verified Wyrd-installed MO2 program directory.

    Global MO2 instances and all user data are deliberately left in place.
    Wyrd has no instance-registration or storage-ownership system.
    """
    home = (home or Path.home()).expanduser()
    game = Path(game_path).expanduser() if game_path is not None else _game_path_for_wyrd_install(home)
    state = inspect_skyrim_prefix_mo2_installation(game, home)
    if not state.get("installed") or not state.get("managed"):
        return {
            "ok": False,
            "message": state.get("message", "No verified Wyrd-installed MO2 program was found."),
            "removed": [],
        }

    install = Path(state["install"])
    prefix = Path(state["prefix"])
    marker = install / ".wyrd-managed.json"
    executable = install / "ModOrganizer.exe"
    if any(path.is_symlink() for path in (install, prefix, marker, executable)):
        return {"ok": False, "message": "A Wyrd MO2 path is symlinked; removal refused.", "removed": []}
    try:
        resolved_prefix = prefix.resolve(strict=True)
        resolved_install = install.resolve(strict=True)
        resolved_install.relative_to(resolved_prefix)
        metadata = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError, RuntimeError):
        return {
            "ok": False,
            "message": "Wyrd installation ownership or path could not be verified; nothing was removed.",
            "removed": [],
        }
    if (
        not isinstance(metadata, dict)
        or metadata.get("managed_by") != "Wyrd"
        or metadata.get("game_app_id") != APP_ID
        or metadata.get("installation_mode") not in {"skyrim-steam-prefix", "official-windows-installer"}
        or Path(metadata.get("install", "")).expanduser() != install
        or not executable.is_file()
    ):
        return {
            "ok": False,
            "message": "MO2 program directory is not positively identified as Wyrd-installed; nothing was removed.",
            "removed": [],
        }

    # Do not remove global/portable instances or any profiles, mods, downloads,
    # saves, custom storage, or Steam prefix data. The program directory is the
    # only deletion target.
    if install.is_symlink() or not install.is_dir():
        return {"ok": False, "message": "MO2 program directory changed or is unsafe; removal refused.", "removed": []}
    try:
        current = install.resolve(strict=True)
        current.relative_to(resolved_prefix)
    except (OSError, ValueError, RuntimeError):
        return {"ok": False, "message": "MO2 program directory escaped the verified prefix; removal refused.", "removed": []}
    if prefix.is_symlink() or prefix.resolve(strict=True) != resolved_prefix:
        return {"ok": False, "message": "Steam's Skyrim prefix changed during validation; removal refused.", "removed": []}

    try:
        shutil.rmtree(install)
    except OSError as error:
        return {"ok": False, "message": f"MO2 program removal failed: {error}", "removed": []}

    settings_path = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")).expanduser() / "wyrd" / "settings.json"
    try:
        if settings_path.exists() and not settings_path.is_symlink() and settings_path.is_file():
            payload = json.loads(settings_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                payload.pop("selected_mo2_instance_id", None)
                temporary = settings_path.with_suffix(".json.tmp")
                temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
                os.replace(temporary, settings_path)
    except (OSError, ValueError, TypeError):
        # Preferences are not part of the ownership boundary; stale selection
        # data is harmless because discovery is always rebuilt from disk.
        pass

    return {
        "ok": True,
        "removed": [{"path": str(install), "kind": "Wyrd-installed MO2 program"}],
        "message": "The verified Wyrd-installed MO2 program directory was removed. Existing MO2 instances and their profiles, mods, downloads, custom storage, Skyrim's Steam compatdata/489830 prefix, game files and saves were preserved.",
    }

def _game_path_for_wyrd_install(home: Path) -> Path:
    """Recover the recorded Skyrim path from the Wyrd settings file."""
    settings = managed_paths(home)["settings"]
    try:
        payload = json.loads(settings.read_text(encoding="utf-8"))
        game = Path(payload.get("game_path", "")).expanduser()
        return game if game.is_dir() else Path("/__wyrd_missing_game__")
    except (OSError, ValueError, TypeError):
        return Path("/__wyrd_missing_game__")
, re.IGNORECASE)
    in_section = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and "]" in stripped:
            section = stripped[1:stripped.index("]")]
            normalized = section.replace(slash * 2, slash).casefold()
            in_section = normalized == wanted_section
            continue
        if not in_section:
            continue
        match = value_pattern.match(stripped)
        if match:
            raw = match.group(1).strip()
            if raw.startswith(chr(34)) and raw.endswith(chr(34)):
                return raw[1:-1].replace(slash * 2, slash)
            return raw
    return None


def _clear_mo2_current_instance(proton_path: Path, steam_root: Path, prefix: Path) -> dict:
    """Delete only MO2's stale CurrentInstance value from this Proton prefix.

    MO2 stores its last-selected global instance name in HKCU. Deleting the
    instance directory alone leaves that pointer behind and MO2 then reports
    'Instance at ... not found'. Other Mod Organizer Team settings are kept.
    """
    proton = _reject_symlinked_path_components(Path(proton_path).expanduser(), "selected Proton runtime")
    if not proton.is_dir():
        raise RuntimeError("The selected Proton runtime is missing.")
    validation = inspect_proton_build(proton)
    if not validation.get("ok"):
        raise RuntimeError(validation.get("message", "The selected Proton runtime is invalid."))
    resolved_proton = proton.resolve(strict=True)
    resolved_steam = Path(steam_root).resolve(strict=True)
    resolved_prefix = Path(prefix).resolve(strict=True)
    if resolved_prefix != steam_compat_prefix(resolved_steam).resolve(strict=True):
        raise RuntimeError("Refusing to clear MO2 state outside Skyrim's existing AppID 489830 prefix.")
    user_registry = resolved_prefix / "pfx/user.reg"
    existing = _read_wine_registry_value(user_registry, _MO2_GLOBAL_SETTINGS_SECTION, "CurrentInstance")
    if existing is None:
        return {"ok": True, "already_clear": True, "message": "MO2's CurrentInstance registry value was already absent."}

    registry_text = (
        "Windows Registry Editor Version 5.00\\n\\n"
        + r"[HKEY_CURRENT_USER\Software\Mod Organizer Team\Mod Organizer]" + "\\n"
        + '"CurrentInstance"=-' + "\\n"
    )
    reg_file: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", suffix=".reg", delete=False, newline="\\n"
        ) as handle:
            handle.write(registry_text)
            handle.flush()
            reg_file = Path(handle.name)

        env = _runtime_environment(resolved_proton, resolved_steam, resolved_prefix)
        env.update({
            "SteamAppId": APP_ID,
            "SteamGameId": APP_ID,
            "STEAM_COMPAT_APP_ID": APP_ID,
            "STEAM_COMPAT_DATA_PATH": str(resolved_prefix),
        })
        imported = subprocess.run(
            [str(resolved_proton / "proton"), "run", "regedit", "/S", str(reg_file)],
            cwd=str(resolved_steam), env=env, capture_output=True,
            text=True, timeout=120, check=False,
        )
        if imported.returncode != 0:
            details = (imported.stdout + "\\n" + imported.stderr).strip()
            raise RuntimeError(
                "Could not clear MO2's stale CurrentInstance registry value."
                + (" " + details[-2000:] if details else "")
            )

        remaining = _read_wine_registry_value(user_registry, _MO2_GLOBAL_SETTINGS_SECTION, "CurrentInstance")
        if remaining is not None:
            raise RuntimeError(
                "Proton regedit completed, but MO2's CurrentInstance value remains in user.reg: "
                + remaining
            )
        return {
            "ok": True, "already_clear": False,
            "message": r"Cleared HKCU\Software\Mod Organizer Team\Mod Organizer\CurrentInstance.",
        }
    finally:
        if reg_file is not None:
            reg_file.unlink(missing_ok=True)



def remove_mo2_and_instances(game_path: Path, proton_path: Path, home: Path | None = None) -> dict:
    """Remove MO2 program files and all discovered MO2 instance roots.

    Requires MO2 and Skyrim to be stopped. Steam may remain open. The Steam
    AppID 489830 prefix, game files and saves are never deleted. Custom storage
    outside dedicated MO2 roots is returned as retained data.
    """
    home = (home or Path.home()).expanduser()
    quiescence = inspect_downgrade_quiescence(allow_steam=True)
    if not quiescence.get("ok"):
        return {"ok": False, "removed": [], "message": quiescence.get(
            "message", "Close MO2 and Skyrim before removing MO2."
        )}
    plan = inspect_mo2_removal_plan(game_path, home)
    if not plan.get("ok"):
        return {"ok": False, "removed": [], "message": plan.get("message", "MO2 removal preflight failed safely.")}
    targets = [Path(item) for item in plan.get("targets", [])]
    installer_targets = [Path(item) for item in plan.get("installer_targets", [])]
    if not targets and not installer_targets:
        return {
            "ok": False, "removed": [],
            "message": "No MO2 installation or known MO2 instance data was found in Skyrim's AppID 489830 prefix.",
        }

    prefix = Path(plan["prefix"])
    resolved_prefix = prefix.resolve(strict=True)
    # Revalidate every target immediately before deleting anything. No target
    # may be the prefix itself, an ancestor of it, or outside the prefix.
    for target in targets:
        checked = _reject_symlinked_path_components(target, "MO2 removal target")
        resolved = checked.resolve(strict=True)
        if resolved == resolved_prefix or resolved_prefix not in resolved.parents:
            return {"ok": False, "removed": [], "message": f"MO2 removal target escaped Skyrim's prefix: {target}"}
        if resolved.name.casefold() not in {"modorganizer", "mo2"} or not resolved.is_dir():
            return {"ok": False, "removed": [], "message": f"MO2 removal target changed or is unsafe: {target}"}
    for target in installer_targets:
        checked = _reject_symlinked_path_components(target, "MO2 installer cache")
        if checked.is_symlink() or not checked.is_file():
            return {"ok": False, "removed": [], "message": f"MO2 installer cache changed or is unsafe: {target}"}

    removed = []
    try:
        for target in targets:
            shutil.rmtree(target)
            removed.append({"path": str(target), "kind": "MO2 installation/instance data"})
        for target in installer_targets:
            target.unlink()
            removed.append({"path": str(target), "kind": "Wyrd MO2 installer cache"})
    except OSError as error:
        return {
            "ok": False, "removed": removed,
            "retained_custom_storage": plan.get("retained_custom_storage", []),
            "message": f"MO2 removal stopped after a partial cleanup: {error}",
        }

    # Verify the known MO2 roots are gone before reporting completion.
    followup = inspect_any_skyrim_prefix_mo2_instances(Path(game_path), home)
    remaining = followup.get("instances", []) if followup.get("ok") else []
    installation = followup.get("installation", {}) if followup.get("ok") else {}
    if remaining or installation.get("installed"):
        return {
            "ok": False, "removed": removed,
            "retained_custom_storage": plan.get("retained_custom_storage", []),
            "message": (
                "MO2 cleanup ran, but a follow-up scan still detects MO2 data. "
                "Review the remaining inventory before trying again."
            ),
            "remaining_instances": [item.get("path", item.get("name", "unknown")) for item in remaining],
        }

    return {
        "ok": True,
        "removed": removed,
        "instance_count": plan.get("instance_count", 0),
        "retained_custom_storage": plan.get("retained_custom_storage", []),
        "message": (
            f"Removed MO2 program/data roots and {plan.get('instance_count', 0)} discovered instance(s). "
            "Skyrim's Steam compatdata/489830 prefix, Skyrim game files and saves were preserved."
        ),
    }


def reset_wyrd_mo2(home: Path | None = None, game_path: Path | None = None) -> dict:
    """Remove only the verified Wyrd-installed MO2 program directory.

    Global MO2 instances and all user data are deliberately left in place.
    Wyrd has no instance-registration or storage-ownership system.
    """
    home = (home or Path.home()).expanduser()
    game = Path(game_path).expanduser() if game_path is not None else _game_path_for_wyrd_install(home)
    state = inspect_skyrim_prefix_mo2_installation(game, home)
    if not state.get("installed") or not state.get("managed"):
        return {
            "ok": False,
            "message": state.get("message", "No verified Wyrd-installed MO2 program was found."),
            "removed": [],
        }

    install = Path(state["install"])
    prefix = Path(state["prefix"])
    marker = install / ".wyrd-managed.json"
    executable = install / "ModOrganizer.exe"
    if any(path.is_symlink() for path in (install, prefix, marker, executable)):
        return {"ok": False, "message": "A Wyrd MO2 path is symlinked; removal refused.", "removed": []}
    try:
        resolved_prefix = prefix.resolve(strict=True)
        resolved_install = install.resolve(strict=True)
        resolved_install.relative_to(resolved_prefix)
        metadata = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError, RuntimeError):
        return {
            "ok": False,
            "message": "Wyrd installation ownership or path could not be verified; nothing was removed.",
            "removed": [],
        }
    if (
        not isinstance(metadata, dict)
        or metadata.get("managed_by") != "Wyrd"
        or metadata.get("game_app_id") != APP_ID
        or metadata.get("installation_mode") not in {"skyrim-steam-prefix", "official-windows-installer"}
        or Path(metadata.get("install", "")).expanduser() != install
        or not executable.is_file()
    ):
        return {
            "ok": False,
            "message": "MO2 program directory is not positively identified as Wyrd-installed; nothing was removed.",
            "removed": [],
        }

    # Do not remove global/portable instances or any profiles, mods, downloads,
    # saves, custom storage, or Steam prefix data. The program directory is the
    # only deletion target.
    if install.is_symlink() or not install.is_dir():
        return {"ok": False, "message": "MO2 program directory changed or is unsafe; removal refused.", "removed": []}
    try:
        current = install.resolve(strict=True)
        current.relative_to(resolved_prefix)
    except (OSError, ValueError, RuntimeError):
        return {"ok": False, "message": "MO2 program directory escaped the verified prefix; removal refused.", "removed": []}
    if prefix.is_symlink() or prefix.resolve(strict=True) != resolved_prefix:
        return {"ok": False, "message": "Steam's Skyrim prefix changed during validation; removal refused.", "removed": []}

    try:
        shutil.rmtree(install)
    except OSError as error:
        return {"ok": False, "message": f"MO2 program removal failed: {error}", "removed": []}

    settings_path = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")).expanduser() / "wyrd" / "settings.json"
    try:
        if settings_path.exists() and not settings_path.is_symlink() and settings_path.is_file():
            payload = json.loads(settings_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                payload.pop("selected_mo2_instance_id", None)
                temporary = settings_path.with_suffix(".json.tmp")
                temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
                os.replace(temporary, settings_path)
    except (OSError, ValueError, TypeError):
        # Preferences are not part of the ownership boundary; stale selection
        # data is harmless because discovery is always rebuilt from disk.
        pass

    return {
        "ok": True,
        "removed": [{"path": str(install), "kind": "Wyrd-installed MO2 program"}],
        "message": "The verified Wyrd-installed MO2 program directory was removed. Existing MO2 instances and their profiles, mods, downloads, custom storage, Skyrim's Steam compatdata/489830 prefix, game files and saves were preserved.",
    }

def _game_path_for_wyrd_install(home: Path) -> Path:
    """Recover the recorded Skyrim path from the Wyrd settings file."""
    settings = managed_paths(home)["settings"]
    try:
        payload = json.loads(settings.read_text(encoding="utf-8"))
        game = Path(payload.get("game_path", "")).expanduser()
        return game if game.is_dir() else Path("/__wyrd_missing_game__")
    except (OSError, ValueError, TypeError):
        return Path("/__wyrd_missing_game__")
