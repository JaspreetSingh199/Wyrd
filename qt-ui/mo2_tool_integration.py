"""Read-only MO2 executable verification and MO2-native tool launching."""
from __future__ import annotations

import os
import re
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from process_monitor import (
    _is_descendant_process, _proc_identity, _proc_start_time,
    detect_mo2_processes, detect_skyrim_processes,
)
from proton_runtime import (
    _runtime_environment, _steam_root_for_game, inspect_proton_build,
    managed_paths,
)


_TOOL_NAMES = {
    "pandora": "Pandora Behaviour Engine",
    "bodyslide": "BodySlide",
    "outfit_studio": "Outfit Studio",
    "texgen": "TexGen",
    "dyndolod": "DynDOLOD",
    "custom": "Custom executable",
}


def _classify_tool(title: str, binary: str) -> str | None:
    """Classify known generators and retain other named Windows executables as custom."""
    title_text = str(title or "").strip().casefold()
    binary_text = str(binary or "").strip()
    binary_name = Path(binary_text.replace("\\", "/")).stem.casefold()
    if not title_text or not binary_text.lower().endswith(".exe"):
        return None
    combined = f"{title_text} {binary_name}"
    if "pandora" in combined and "pandora" in binary_name:
        return "pandora"
    if "bodyslide" in combined and "bodyslide" in binary_name:
        return "bodyslide"
    if ("outfit studio" in combined or "outfitstudio" in combined) and "outfitstudio" in binary_name:
        return "outfit_studio"
    if "texgen" in combined and "texgen" in binary_name:
        return "texgen"
    if "dyndolod" in combined and "dyndolod" in binary_name:
        return "dyndolod"
    return "custom"


def _is_within(path: Path, root: Path) -> bool:
    try:
        Path(path).resolve(strict=True).relative_to(Path(root).resolve(strict=True))
        return True
    except (OSError, ValueError, RuntimeError):
        return False


def _safe_directory(value: str | Path) -> Path | None:
    path = Path(value).expanduser()
    try:
        if path.is_symlink() or not path.is_dir():
            return None
        return path.resolve(strict=True)
    except (OSError, RuntimeError):
        return None


def _windows_path_has_symlink(value: str, prefix_root: Path) -> bool:
    """Reject symlink components below a mapped Proton drive root."""
    raw = str(value or "").strip().strip('"').strip("'")
    if len(raw) < 2 or raw[1] != ":" or not raw[0].isalpha():
        return False
    drive = Path(prefix_root).expanduser() / "pfx/dosdevices" / f"{raw[0].casefold()}:"
    if not drive.is_symlink():
        return False
    try:
        root = drive.resolve(strict=True)
        relative = raw[2:].lstrip("\\/")
        current = root
        for part in relative.replace("/", "\\").split("\\"):
            if not part or part in {".", ".."}:
                continue
            current = current / part
            if current.is_symlink():
                return True
        return False
    except (OSError, RuntimeError):
        return True


def _extract_option_path(arguments: str, option: str) -> str | None:
    """Read -o/-d forms used by the Windows generator tools, preserving spaces."""
    option = re.escape(option)
    pattern = re.compile(
        rf"""(?i)(?:^|\s){option}(?::|=|\s+)\s*(?:"([^"]+)"|'([^']+)'|([^\s]+))"""
    )
    match = pattern.search(str(arguments or ""))
    if not match:
        return None
    return next((group.strip() for group in match.groups() if group), None)


def _has_flag(arguments: str, flag: str) -> bool:
    return bool(re.search(rf"(?i)(?:^|\s){re.escape(flag)}(?:\s|$)", str(arguments or "")))


def _enabled_mod_names(instance: dict, prefix_root: Path) -> tuple[set[str], str | None]:
    profile_path_text = str(instance.get("selected_profile_path") or "")
    if instance.get("selected_profile_status") != "verified" or not profile_path_text:
        return set(), "The selected MO2 profile is not verified."
    profile_path = Path(profile_path_text).expanduser()
    try:
        if profile_path.is_symlink() or not profile_path.is_dir():
            return set(), "The selected MO2 profile folder is missing or unsafe."
        profile_path.resolve(strict=True).relative_to(prefix_root.resolve(strict=True))
        modlist = profile_path / "modlist.txt"
        if modlist.is_symlink() or not modlist.is_file():
            return set(), "The selected profile's modlist.txt is missing or unsafe."
        enabled = set()
        for line in modlist.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            value = line.strip()
            if value.startswith("+") and len(value) > 1:
                enabled.add(value[1:].strip().casefold())
        return enabled, None
    except (OSError, ValueError, RuntimeError) as error:
        return set(), f"Could not verify the selected profile's enabled mods: {error}"


def _validate_generator_arguments(
    tool_id: str, arguments: str, prefix_root: Path, game_path: Path,
    mods_root: Path | None, source_mod: str | None,
) -> tuple[list[str], list[str]]:
    """Return blocking reasons and non-blocking setup reminders for generator args."""
    reasons: list[str] = []
    warnings: list[str] = []
    if tool_id == "pandora":
        raw_output = _extract_option_path(arguments, "-o")
        if not raw_output:
            reasons.append("Pandora requires an explicit -o output path to a dedicated MO2 output mod.")
            return reasons, warnings
        from mo2_instances import _resolve_windows_path
        if _windows_path_has_symlink(raw_output, prefix_root):
            reasons.append("Pandora's output path contains a symlink.")
            return reasons, warnings
        output = _resolve_windows_path(raw_output, prefix_root, game_path)
        if output is None or not output.is_dir() or output.is_symlink():
            reasons.append("Pandora's -o destination must be an existing, verified output folder.")
            return reasons, warnings
        if mods_root is None or not _is_within(output, mods_root):
            reasons.append("Pandora output must be a dedicated folder inside this instance's MO2 Mods directory.")
            return reasons, warnings
        try:
            relative = output.resolve(strict=True).relative_to(mods_root.resolve(strict=True))
        except (OSError, ValueError, RuntimeError):
            reasons.append("Pandora output is not inside the selected instance's MO2 Mods directory.")
            return reasons, warnings
        if len(relative.parts) != 1 or "output" not in output.name.casefold():
            reasons.append("Pandora -o must point to a dedicated top-level MO2 mod folder whose name includes 'Output'.")
        if source_mod and output.name.casefold() == source_mod.casefold():
            reasons.append("Pandora cannot write generated files back into its own source mod.")
        if output.name.casefold() == "overwrite":
            reasons.append("Pandora must not write into MO2's shared Overwrite folder.")
    elif tool_id in {"texgen", "dyndolod"}:
        if not _has_flag(arguments, "-sse"):
            reasons.append(f"{_TOOL_NAMES[tool_id]} must include the -sse game-mode argument.")
        raw_data = _extract_option_path(arguments, "-d")
        if not raw_data:
            reasons.append(f"{_TOOL_NAMES[tool_id]} must include an explicit -d path to Skyrim's Data directory.")
        else:
            from mo2_instances import _resolve_windows_path
            data_path = _resolve_windows_path(raw_data, prefix_root, game_path)
            expected_data = game_path / "Data"
            if data_path is None or not expected_data.is_dir() or data_path.resolve() != expected_data.resolve():
                reasons.append(f"{_TOOL_NAMES[tool_id]} -d must resolve to the detected Skyrim Data directory.")
        raw_output = _extract_option_path(arguments, "-o")
        if not raw_output:
            reasons.append(f"{_TOOL_NAMES[tool_id]} must include an explicit -o staging directory.")
        else:
            from mo2_instances import _resolve_windows_path
            if _windows_path_has_symlink(raw_output, prefix_root):
                reasons.append(f"{_TOOL_NAMES[tool_id]} output path contains a symlink.")
            else:
                output = _resolve_windows_path(raw_output, prefix_root, game_path)
                if output is None or not output.is_dir() or output.is_symlink():
                    reasons.append(f"{_TOOL_NAMES[tool_id]} -o must resolve to an existing staging directory.")
                else:
                    forbidden_roots = [prefix_root, game_path]
                    if mods_root is not None:
                        forbidden_roots.append(mods_root)
                    if any(_is_within(output, root) for root in forbidden_roots):
                        reasons.append(
                            f"{_TOOL_NAMES[tool_id]} staging output must be outside Skyrim, the MO2 prefix and MO2 Mods."
                        )
                    forbidden_parts = {
                        "steamapps", "documents", "desktop", "downloads",
                        "program files", "program files (x86)",
                    }
                    if any(part.casefold() in forbidden_parts for part in output.parts):
                        reasons.append(
                            f"{_TOOL_NAMES[tool_id]} staging output is inside a restricted system folder."
                        )
                    warnings.append(
                        "DynDOLOD/TexGen apply additional Windows-path checks at runtime; Wyrd cannot fully predict those checks from Linux."
                    )
    elif tool_id == "bodyslide":
        warnings.append(
            "Confirm BodySlide's own Game Data Path and Output Path settings point to Skyrim SE and a dedicated MO2 output mod."
        )
    return reasons, warnings


def verify_mo2_tool_entry(
    instance: dict, entry: dict, prefix_root: Path | str, game_path: Path | str,
) -> dict | None:
    """Validate one registered MO2 executable without changing MO2 configuration."""
    title = str(entry.get("title") or "").strip()
    raw_binary = str(entry.get("binary") or "").strip()
    tool_id = _classify_tool(title, raw_binary)
    if tool_id is None:
        return None
    prefix = Path(prefix_root).expanduser()
    game = Path(game_path).expanduser()
    reasons: list[str] = []
    warnings: list[str] = []
    if not title or not raw_binary or not raw_binary.lower().endswith(".exe"):
        reasons.append("The MO2 entry must point to a named Windows executable.")
        return {
            **entry, "tool_id": tool_id, "tool_name": _TOOL_NAMES[tool_id],
            "binary": raw_binary, "run_allowed": False, "verification": "Blocked",
            "reason": "; ".join(reasons), "warnings": warnings,
        }
    if tool_id == "custom":
        binary_name = Path(raw_binary.replace("\\", "/")).name.casefold()
        reserved_names = {
            "skyrimse.exe", "skyrimlauncher.exe", "tesv.exe",
            "skse64_loader.exe", "skse_loader.exe", "skse64.exe", "skse.exe",
        }
        reserved_titles = {"skyrim", "skyrim special edition", "skse", "skse64"}
        if binary_name in reserved_names or title.casefold() in reserved_titles:
            reasons.append(
                "Skyrim and SKSE must be launched through Wyrd's dedicated Skyrim launch controls."
            )
    if _windows_path_has_symlink(raw_binary, prefix):
        reasons.append("The executable path contains a symlink.")
    from mo2_instances import _resolve_windows_path
    binary = _resolve_windows_path(raw_binary, prefix, game)
    if binary is None or not binary.is_file() or binary.is_symlink():
        reasons.append("The registered executable cannot be resolved to a regular file through this Proton prefix.")
    else:
        try:
            binary = binary.resolve(strict=True)
        except (OSError, RuntimeError):
            reasons.append("The registered executable no longer resolves safely.")
    mods_value = (instance.get("storage") or {}).get("mods") or {}
    mods_root = _safe_directory(mods_value.get("path", "")) if mods_value.get("status") == "available" else None
    source_mod = None
    source = "External executable registered in MO2"
    inside_mods = bool(binary and mods_root and _is_within(binary, mods_root))
    instance_root = Path(str(instance.get("path") or "")).expanduser()
    inside_instance = bool(
        binary and not instance_root.is_symlink()
        and instance_root.is_dir() and _is_within(binary, instance_root)
    )
    if binary is not None and _is_within(binary, game):
        reasons.append("Tool executables must not be launched from the physical Skyrim game directory.")
    elif binary is not None and _is_within(binary, prefix) and not inside_mods and not inside_instance:
        reasons.append(
            "The executable is inside the Proton prefix but outside this instance's verified Mods "
            "and instance-managed tool directories."
        )
    elif inside_instance and not inside_mods:
        source = "External tool in selected MO2 instance directory"
    elif inside_mods:
        try:
            relative = binary.relative_to(mods_root)
            source_mod = relative.parts[0] if relative.parts else None
        except ValueError:
            source_mod = None
        if not source_mod or len(relative.parts) < 2:
            reasons.append("The MO2-managed executable is not inside a named mod folder.")
        else:
            enabled_mods, profile_error = _enabled_mod_names(instance, prefix)
            if profile_error:
                reasons.append(profile_error)
            elif source_mod.casefold() not in enabled_mods:
                reasons.append(f"Source mod '{source_mod}' is not enabled in the selected MO2 profile.")
            source = f"Enabled MO2 mod: {source_mod}"
    else:
        profile_path = str(instance.get("selected_profile_path") or "")
        if instance.get("selected_profile_status") != "verified" or not profile_path:
            reasons.append("The selected MO2 profile is not verified; the tool's USVFS context cannot be confirmed.")

    working_directory = str(entry.get("working_directory") or "").strip()
    if working_directory:
        resolved_working = _resolve_windows_path(working_directory, prefix, game)
        if _windows_path_has_symlink(working_directory, prefix):
            reasons.append("MO2's Start in directory contains a symlink.")
        elif resolved_working is None or not resolved_working.is_dir():
            warnings.append("MO2's Start in directory could not be resolved by Wyrd; review it in MO2 before running.")

    if tool_id == "custom":
        warnings.append(
            "Custom executable: Wyrd verifies its file and MO2 profile/mod context, but does not validate "
            "application-specific arguments, output paths or generated files."
        )
    if tool_id == "pandora":
        try:
            from mo2_profile_output import read_executable_output_mod
            configured_output = read_executable_output_mod(instance, prefix, title)
            if configured_output.casefold() != "pandora output":
                reasons.append(
                    "The selected MO2 profile does not route Pandora output to 'Pandora Output'; generated files may go to Overwrite."
                )
        except (OSError, RuntimeError, ValueError) as error:
            reasons.append(f"Could not verify Pandora's profile-specific output mod setting: {error}")
    argument_reasons, argument_warnings = _validate_generator_arguments(
        tool_id, str(entry.get("arguments") or ""), prefix, game, mods_root, source_mod
    )
    reasons.extend(argument_reasons)
    warnings.extend(argument_warnings)
    binary_text = str(binary) if binary is not None else raw_binary
    return {
        **entry,
        "tool_id": tool_id,
        "tool_name": _TOOL_NAMES[tool_id],
        "binary": binary_text,
        "raw_binary": raw_binary,
        "source": source,
        "run_allowed": not reasons,
        "verification": "Verified" if not reasons else "Blocked",
        "reason": "; ".join(dict.fromkeys(reasons)),
        "warnings": list(dict.fromkeys(warnings)),
    }


def inspect_mo2_tool_entries(
    instance_record: dict, prefix_root: Path | str, install_root: Path | str,
    game_path: Path | str,
) -> dict:
    """Re-read the selected MO2 instance and verify recognized and custom executable entries."""
    prefix = Path(prefix_root).expanduser()
    install = Path(install_root).expanduser()
    game = Path(game_path).expanduser()
    if prefix.is_symlink() or not (prefix / "pfx/drive_c/users").is_dir():
        return {"ok": False, "entries": [], "message": "The selected Skyrim Proton prefix is missing or unsafe."}
    if install.is_symlink() or not (install / "ModOrganizer.exe").is_file():
        return {"ok": False, "entries": [], "message": "The selected MO2 installation is missing or unsafe."}
    if game.is_symlink() or not game.is_dir() or not (game / "SkyrimSE.exe").is_file():
        return {"ok": False, "entries": [], "message": "The detected Skyrim installation is missing or unsafe."}
    try:
        from mo2_instances import inspect_mo2_instances
        inventory = inspect_mo2_instances(
            prefix, install, require_managed=False, detected_game_path=game
        )
    except Exception as error:
        return {"ok": False, "entries": [], "message": f"Could not re-inspect MO2: {error}"}
    if not inventory.get("ok"):
        return {"ok": False, "entries": [], "message": inventory.get("message", "MO2 inspection failed.")}
    expected_path = Path(instance_record.get("path", "")).expanduser()
    try:
        expected_path = expected_path.resolve(strict=True)
    except (OSError, RuntimeError):
        return {"ok": False, "entries": [], "message": "The selected MO2 instance path is no longer available."}
    matches = []
    for candidate in inventory.get("skyrim_instances", []):
        try:
            if Path(candidate.get("path", "")).resolve(strict=True) == expected_path:
                matches.append(candidate)
        except (OSError, RuntimeError):
            continue
    if len(matches) != 1:
        return {
            "ok": False, "entries": [],
            "message": "The selected Skyrim MO2 instance is missing or ambiguous in the live inventory.",
        }
    instance = matches[0]
    entries = []
    for configured in instance.get("executables", []):
        verified = verify_mo2_tool_entry(instance, configured, prefix, game)
        if verified is not None:
            entries.append(verified)
    entries.sort(key=lambda item: (item["tool_name"].casefold(), item["title"].casefold()))
    return {
        "ok": True, "instance": instance, "entries": entries,
        "message": (
            f"Verified {sum(bool(item['run_allowed']) for item in entries)} of {len(entries)} registered MO2 executable(s)."
            if entries else "No named Windows executable entries are registered in this MO2 instance."
        ),
    }


def _configured_instance_from_process(command: list[str]) -> str | None:
    for index, value in enumerate(command):
        if value == "--instance" and index + 1 < len(command):
            return command[index + 1]
        if value.startswith("--instance="):
            return value.split("=", 1)[1]
    return None


def detect_mo2_tool_processes(
    expected_binary: str | Path, prefix_root: Path | str, *,
    launch_token: str | None = None, ancestor_pid: int | None = None,
    ancestor_start_time: int | None = None, min_start_time: int | None = None,
    include_existing: bool = False, proc_root: Path = Path("/proc"),
) -> dict:
    """Find a matching tool process in the exact prefix, with optional launch attribution."""
    expected_name = Path(str(expected_binary).replace("\\", "/")).name.casefold()
    try:
        expected_prefix = str(Path(prefix_root).expanduser().resolve(strict=True))
        entries = list(Path(proc_root).iterdir())
    except (OSError, RuntimeError) as error:
        return {"ok": False, "processes": [], "message": f"Could not inspect tool processes: {error}"}
    ancestor_identity = _proc_identity(ancestor_pid, proc_root) if ancestor_pid else {}
    ancestor_valid = bool(
        ancestor_pid and ancestor_start_time is not None
        and ancestor_identity.get("start_time") == ancestor_start_time
    )
    found = []
    for entry in entries:
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        try:
            raw_argv = (entry / "cmdline").read_bytes()
            argv = [
                part.decode("utf-8", errors="replace")
                for part in raw_argv.split(bytes([0])) if part
            ]
            comm = (entry / "comm").read_text(encoding="utf-8", errors="replace").strip()
            exe = os.readlink(entry / "exe")
            stat_text = (entry / "stat").read_text(encoding="utf-8")
            stat_fields = stat_text[stat_text.rfind(")") + 2:].split()
            if len(stat_fields) < 20 or stat_fields[0] in {"Z", "X"}:
                continue
            start_time = int(stat_fields[19])
        except (OSError, ValueError, IndexError):
            continue
        names = {
            Path(value.replace("\\", "/").strip('"')).name.casefold()
            for value in argv if value.strip()
        }
        names.add(Path(exe.replace("\\", "/")).name.casefold())
        names.add(comm.casefold())
        if expected_name not in names:
            continue
        try:
            raw_env = (entry / "environ").read_bytes()
        except OSError:
            continue
        variables = {}
        for item in raw_env.split(bytes([0])):
            if b"=" not in item:
                continue
            key, value = item.split(b"=", 1)
            variables[key.decode("utf-8", errors="replace")] = value.decode("utf-8", errors="replace")
        compat = variables.get("STEAM_COMPAT_DATA_PATH")
        try:
            prefix_match = bool(compat) and str(Path(compat).expanduser().resolve(strict=True)) == expected_prefix
        except (OSError, RuntimeError):
            prefix_match = False
        token_match = bool(
            launch_token and variables.get("WYRD_LAUNCHED") == "1"
            and variables.get("WYRD_LAUNCH_ID") == launch_token and prefix_match
        )
        descendant_match = bool(
            prefix_match and ancestor_valid and ancestor_pid
            and (min_start_time is None or start_time >= min_start_time)
            and _is_descendant_process(pid, ancestor_pid, proc_root)
        )
        if include_existing:
            attributed = prefix_match
        else:
            attributed = token_match or descendant_match
        if not attributed:
            continue
        identity = _proc_identity(pid, proc_root)
        found.append({
            "pid": pid, "binary": expected_name, "start_time": identity.get("start_time"),
            "ppid": identity.get("ppid"),
            "attribution": "launch-token" if token_match else "MO2-process-tree" if descendant_match else "prefix",
        })
    found.sort(key=lambda item: item["pid"])
    return {
        "ok": True, "processes": found,
        "message": f"Found {len(found)} matching {expected_name} process(es).",
    }


def launch_mo2_tool(
    instance_record: dict, expected_entry: dict, prefix_root: Path | str,
    install_root: Path | str, game_path: Path | str, proton_path: Path | str,
    steam_root_path: Path | str | None = None, log_path: Path | str | None = None,
    home: Path | None = None,
) -> dict:
    """Launch a verified registered executable through MO2's CLI; never run its binary directly."""
    prefix = Path(prefix_root).expanduser()
    install = Path(install_root).expanduser()
    game = Path(game_path).expanduser()
    proton = Path(proton_path).expanduser()
    if any(path.is_symlink() for path in (prefix, install, game, proton)):
        return {"ok": False, "message": "A selected MO2/Proton/game path is a symlink; tool launch was refused."}
    if not prefix.is_dir() or not install.is_dir() or not game.is_dir() or not proton.is_dir():
        return {"ok": False, "message": "The selected MO2, Proton, game or prefix directory is unavailable."}
    mo2_exe = install / "ModOrganizer.exe"
    if mo2_exe.is_symlink() or not mo2_exe.is_file():
        return {"ok": False, "message": "The selected MO2 executable is missing or unsafe."}
    validation = inspect_proton_build(proton)
    if not validation.get("ok"):
        return {"ok": False, "message": validation.get("message", "The selected Proton runtime is invalid.")}
    live = inspect_mo2_tool_entries(instance_record, prefix, install, game)
    if not live.get("ok"):
        return {"ok": False, "message": live.get("message", "MO2 tool verification failed.")}
    wanted_title = str(expected_entry.get("title") or "").strip()
    wanted_binary = str(expected_entry.get("binary") or "")
    matches = [
        item for item in live.get("entries", [])
        if item.get("title") == wanted_title
        and str(item.get("binary") or "") == wanted_binary
    ]
    if len(matches) != 1:
        return {"ok": False, "message": "The selected MO2 tool registration changed or became ambiguous. Refresh and verify again."}
    selected = matches[0]
    if not selected.get("run_allowed"):
        return {"ok": False, "message": selected.get("reason") or "The selected MO2 tool entry is not safe to run."}

    game_processes = detect_skyrim_processes(prefix)
    if not game_processes.get("ok"):
        return {
            "ok": False,
            "message": "Wyrd could not verify whether Skyrim/SKSE is running; generator launch was refused.",
        }
    active_game = [
        item for item in game_processes.get("processes", [])
        if item.get("prefix_attributed")
    ]
    if active_game:
        return {"ok": False, "message": "Close Skyrim/SKSE before running a generator in this MO2 prefix."}

    mo2_scan = detect_mo2_processes(prefix)
    if not mo2_scan.get("ok"):
        return {
            "ok": False,
            "message": "Wyrd could not inspect MO2 processes in this prefix; refusing to risk starting a second MO2 instance.",
        }
    running_mo2 = mo2_scan.get("processes", [])
    if len(running_mo2) > 1:
        return {"ok": False, "message": "More than one MO2 process is active in this prefix; the target instance is ambiguous."}
    mo2_pid = mo2_start_time = None
    if running_mo2:
        process = running_mo2[0]
        active_instance = _configured_instance_from_process(process.get("command") or [])
        if active_instance != str(live["instance"].get("name") or ""):
            return {
                "ok": False,
                "message": (
                    "MO2 is already open, but Wyrd cannot prove it is the selected instance. "
                    "Close MO2 or open the selected instance before running this tool."
                ),
            }
        mo2_pid = int(process["pid"])
        mo2_start_time = process.get("start_time")

    duplicate = detect_mo2_tool_processes(
        selected["binary"], prefix, include_existing=True
    )
    if not duplicate.get("ok"):
        return {
            "ok": False,
            "message": "Wyrd could not verify whether this generator is already running; launch was refused.",
        }
    if duplicate.get("processes"):
        return {"ok": False, "message": "This tool is already running in the selected MO2 prefix; wait for it to exit before starting another run."}

    steam_root = Path(steam_root_path).expanduser() if steam_root_path else None
    if steam_root is None:
        try:
            steam_root = _steam_root_for_game(game, home or Path.home())
        except RuntimeError as error:
            return {"ok": False, "message": str(error)}
    if not steam_root.is_dir():
        return {"ok": False, "message": "The Steam client directory for the selected Proton runtime is unavailable."}

    env = _runtime_environment(proton, steam_root, prefix)
    env["STEAM_COMPAT_DATA_PATH"] = str(prefix.resolve(strict=True))
    env["SteamAppId"] = "489830"
    env["SteamGameId"] = "489830"
    env["STEAM_COMPAT_APP_ID"] = "489830"
    launch_token = uuid.uuid4().hex
    env["WYRD_LAUNCHED"] = "1"
    env["WYRD_LAUNCH_ID"] = launch_token
    command = [
        str(proton / "proton"), "run", str(mo2_exe),
        "--instance", str(live["instance"].get("name") or ""),
        "run", "--executable", wanted_title,
    ]
    if log_path is not None:
        diagnostics = Path(log_path).expanduser()
    else:
        logs_root = managed_paths(home)["root"] / "logs"
        if logs_root.is_symlink():
            return {"ok": False, "message": "Wyrd's diagnostics folder is a symlink; launch was refused."}
        try:
            logs_root.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            return {"ok": False, "message": f"Could not prepare the MO2 tool log folder: {error}"}
        diagnostics = logs_root / f"mo2-tool-{launch_token}.log"
    if diagnostics.parent.is_symlink() or diagnostics.is_symlink():
        return {"ok": False, "message": "The selected MO2 tool log path is unsafe."}
    try:
        diagnostics.parent.mkdir(parents=True, exist_ok=True)
        started_after_ticks = int(time.monotonic() * os.sysconf("SC_CLK_TCK"))
        with diagnostics.open("a", encoding="utf-8") as log:
            log.write("\n=== Wyrd MO2 tool handoff ===\n")
            log.write(f"timestamp: {datetime.now(timezone.utc).isoformat()}\n")
            log.write(f"instance: {live['instance'].get('name')}\n")
            log.write(f"profile: {live['instance'].get('selected_profile')}\n")
            log.write(f"tool: {selected['tool_name']}\nexecutable_title: {wanted_title}\n")
            log.write(f"binary: {selected['binary']}\nsource: {selected['source']}\n")
            log.write("command: " + repr(command) + "\n")
            log.write("MO2 owns executable arguments and USVFS for this launch.\n")
            log.flush()
            process = subprocess.Popen(
                command, cwd=str(install), env=env, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
            )
            log.write(f"wrapper_pid: {process.pid}\n")
            log.flush()
    except OSError as error:
        return {"ok": False, "message": f"Could not start the MO2 tool handoff: {error}"}
    return {
        "ok": True, "wrapper_pid": process.pid,
        "wrapper_start_time": _proc_start_time(process.pid),
        "mo2_pid": mo2_pid, "mo2_start_time": mo2_start_time,
        "launch_token": launch_token, "started_after_ticks": started_after_ticks,
        "started_at": time.monotonic(), "instance_name": live["instance"].get("name"),
        "profile_name": live["instance"].get("selected_profile"),
        "tool_id": selected["tool_id"], "tool_name": selected["tool_name"],
        "title": wanted_title, "binary": selected["binary"],
        "prefix_root": str(prefix.resolve()), "log_path": str(diagnostics),
        "state": "launching", "process_seen": False,
        "message": (
            f"Requested '{wanted_title}' through MO2. Wyrd is waiting to verify the tool process; "
            "the Proton wrapper starting is not proof that the generator launched."
        ),
    }
