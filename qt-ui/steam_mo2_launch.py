"""MO2 and Skyrim launch adapters using Skyrim's existing Steam Proton prefix."""
from __future__ import annotations

import json
import os
import re
import stat
import tempfile
import subprocess
import uuid
from pathlib import Path

from proton_runtime import _runtime_environment, _steam_root_for_game, inspect_proton_build, managed_paths
from mo2_instances import inspect_mo2_instances
from steam_prefix import APP_ID, steam_compat_prefix
from steam_mo2_discovery import (
    inspect_skyrim_prefix_mo2_installation,
    inspect_external_skyrim_prefix_mo2_installation,
)
from mo2_targets import inspect_skyrim_launch_targets
from reshade_installer import reshade_launch_override
from reshade_compiler import native_compiler_verified
from skse_virtual_layer import prepare_skse_virtual_layer
import enb_manager
from enb_virtual_layer import (
    load_enb_runtime_config_overrides,
    prepare_enb_virtual_layers,
)
from virtual_layer_contract import verify_virtual_layer_stack, VirtualLayerContractError
from process_monitor import detect_mo2_processes, detect_skyrim_processes
from virtual_deployment import inspect_virtual_deployment_backend, _load_verified_skse_virtual_layer
from virtual_deployment_session import (
    create_virtual_session_config,
    start_virtual_deployment_session,
)


def launch_skyrim_direct_in_skyrim_prefix(
    proton_path: Path,
    game_path: Path,
    *,
    home: Path | None = None,
    steam_root_path: Path | None = None,
) -> dict:
    """Launch unmodded Skyrim in a fresh base-only OverlayFS session.

    This is Wyrd's unmodded baseline button. It bypasses MO2, but retains the
    selected Proton build and Skyrim's existing Steam AppID 489830 prefix.
    Steam's own Play button is a separate native entry point and is not wrapped
    by this Wyrd-managed namespace.
    """
    home = (home or Path.home()).expanduser()
    proton = Path(proton_path).expanduser()
    try:
        game = Path(game_path).expanduser().resolve(strict=True)
        executable = game / "SkyrimSE.exe"
        if executable.is_symlink() or not executable.is_file():
            return {"ok": False, "message": "SkyrimSE.exe is missing or unsafe; the direct launch was refused."}
        validation = inspect_proton_build(proton)
        if not validation.get("ok"):
            return {"ok": False, "message": validation.get("message", "Selected Proton build is invalid.")}
        steam_root = (
            Path(steam_root_path).expanduser().resolve(strict=True)
            if steam_root_path is not None
            else _steam_root_for_game(game, home).resolve(strict=True)
        )
        if not steam_root.is_dir():
            return {"ok": False, "message": "The associated Steam installation is missing or unsafe."}
        prefix = steam_compat_prefix(steam_root)
        if prefix.is_symlink() or not prefix.is_dir():
            return {
                "ok": False,
                "message": (
                    "Skyrim's existing AppID 489830 compatibility prefix is missing or unsafe. "
                    "Wyrd will not create or reset it for a direct launch."
                ),
            }

        mo2_scan = detect_mo2_processes(prefix)
        if not mo2_scan.get("ok"):
            return {
                "ok": False,
                "message": mo2_scan.get("message", "Could not verify MO2 process state."),
            }
        if mo2_scan.get("processes"):
            return {
                "ok": False,
                "message": "Close MO2 normally before starting the unmodded Skyrim session.",
            }
        game_scan = detect_skyrim_processes(prefix)
        if not game_scan.get("ok"):
            return {
                "ok": False,
                "message": game_scan.get("message", "Could not verify Skyrim process state."),
            }
        if game_scan.get("processes"):
            return {
                "ok": False,
                "message": "Skyrim is already running in AppID 489830; close it normally before starting another session.",
            }

        env = _runtime_environment(proton, steam_root, prefix)
        launch_token = uuid.uuid4().hex
        env.update({
            "SteamAppId": APP_ID,
            "SteamGameId": APP_ID,
            "STEAM_COMPAT_APP_ID": APP_ID,
            "STEAM_COMPAT_DATA_PATH": str(prefix.resolve()),
            "WYRD_LAUNCHED": "1",
            "WYRD_LAUNCH_ID": launch_token,
        })
        command = [str(proton / "proton"), "run", str(executable)]
        session = create_base_only_virtual_session(
            game, home, command, game, prefix,
        )
        diagnostics = managed_paths(home)["root"] / "logs" / "skyrim-launch.log"
        diagnostics.parent.mkdir(parents=True, exist_ok=True)
        with diagnostics.open("a", encoding="utf-8") as log:
            log.write("\n=== Wyrd unmodded Skyrim launch (SteamCompat AppID 489830) ===\n")
            log.write(f"runtime: {proton}\nprefix: {prefix}\nlaunch_id: {launch_token}\n")
            log.write("virtual_skse_layer: none (fresh base-only OverlayFS session)\n")
            log.write("virtual_session_config: " + str(session["session"]["config_path"]) + "\n")
            log.write("command: " + json.dumps(command) + "\n")
            log.flush()
            process = start_virtual_deployment_session(
                session["session"]["config_path"],
                env,
                working_directory=game,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            log.write(f"wrapper_pid: {process.pid}\n")
            log.write("wrapper_kind: virtual-deployment supervisor (base-only)\n")
            log.flush()
        return {
            "ok": True,
            "pid": process.pid,
            "prefix": str(prefix.resolve()),
            "launch_token": launch_token,
            "log_path": str(diagnostics),
            "virtual_deployment": True,
            "virtual_layer_id": None,
            "message": (
                "Started unmodded Skyrim through the selected Proton build in a fresh base-only "
                "OverlayFS session. The temporary overlay will be removed after Skyrim and its "
                "child processes exit."
            ),
        }
    except Exception as error:
        return {
            "ok": False,
            "game_files_changed": False,
            "message": f"Could not start unmodded Skyrim in a fresh OverlayFS session: {error}",
        }


def launch_external_mo2_in_skyrim_prefix(proton_path: Path, game_path: Path,
                                          home: Path | None = None,
                                          instance_name: str | None = None,
                                          xaudio2_compat: bool = False) -> dict:
    """Launch an existing unowned MO2 installation without adopting or modifying it."""
    home = (home or Path.home()).expanduser()
    proton = Path(proton_path).expanduser()
    game = Path(game_path).expanduser()
    validation = inspect_proton_build(proton)
    if not validation.get("ok"):
        return {"ok": False, "message": validation.get("message", "Selected Proton build is invalid.")}
    state = inspect_external_skyrim_prefix_mo2_installation(game, home)
    if not state.get("installed") or state.get("managed"):
        return {"ok": False, "message": state.get("message", "External MO2 installation is unavailable.")}
    prefix, install = Path(state["prefix"]), Path(state["install"])
    executable = Path(state["executable"])
    if (prefix.is_symlink() or install.is_symlink() or executable.is_symlink()
            or not executable.is_file() or not install.is_dir()):
        return {"ok": False, "message": "External MO2 paths changed or became unsafe after discovery; launch was refused."}
    try:
        executable.resolve(strict=True).relative_to(install.resolve(strict=True))
    except (OSError, ValueError, RuntimeError):
        return {"ok": False, "message": "External MO2 executable resolves outside its installation directory; launch was refused."}
    inventory = inspect_mo2_instances(
        prefix, install, require_managed=False, detected_game_path=game,
    )
    if not inventory.get("ok"):
        return {"ok": False, "message": inventory.get("message", "Could not inspect external MO2 instances.")}
    candidates = inventory.get("skyrim_instances", [])
    if instance_name is None:
        if len(candidates) == 1:
            instance_name = candidates[0]["name"]
        elif candidates:
            return {"ok": False, "needs_instance_selection": True,
                    "instances": [item["name"] for item in candidates],
                    "message": "Choose an MO2 Skyrim instance before launching."}
        else:
            return {"ok": False, "message": "No Skyrim Special Edition MO2 instance was found."}
    if instance_name not in [item["name"] for item in candidates]:
        return {"ok": False, "message": "The selected Skyrim MO2 instance is not present in the external installation."}
    steam_root = Path(state["steam_root"])
    env = _runtime_environment(proton, steam_root, prefix)
    env.update({
        "SteamAppId": APP_ID, "SteamGameId": APP_ID,
        "STEAM_COMPAT_APP_ID": APP_ID,
        "STEAM_COMPAT_DATA_PATH": str(prefix.resolve()),
    })
    if xaudio2_compat:
        current = env.get("WINEDLLOVERRIDES", "")
        overrides = [item for item in current.split(";")
                     if item and not item.lower().startswith("xaudio2_7=")]
        overrides.append("xaudio2_7=n,b")
        env["WINEDLLOVERRIDES"] = ";".join(overrides)
    # ReShade 6.5+ needs the native Microsoft compiler on Proton for effects
    # using HLSL attributes such as fastopt. Enable it only when Wyrd verifies
    # the exact pinned DLL in this game's AppID 489830 system32 directory.
    if native_compiler_verified(game):
        current = env.get("WINEDLLOVERRIDES", "")
        overrides = [item for item in current.split(";")
                     if item and not item.lower().startswith("d3dcompiler_47=")]
        overrides.append("d3dcompiler_47=n,b")
        env["WINEDLLOVERRIDES"] = ";".join(overrides)
    diagnostics = managed_paths(home)["root"] / "logs" / "skyrim-launch.log"
    try:
        diagnostics.parent.mkdir(parents=True, exist_ok=True)
        with diagnostics.open("a", encoding="utf-8") as log:
            log.write("\n=== Wyrd external MO2 launch (Steam AppID 489830) ===\n")
            log.write(f"instance: {instance_name}\ncommand: {json.dumps([str(proton / 'proton'), 'run', str(executable), '--instance', instance_name])}\n")
            log.flush()
            process = subprocess.Popen(
                [str(proton / "proton"), "run", str(executable),
                 "--instance", instance_name],
                cwd=str(install), env=env, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
            )
            log.write(f"wrapper_pid: {process.pid}\n")
            log.flush()
    except OSError as error:
        return {"ok": False, "message": f"Could not launch existing MO2: {error}"}
    return {"ok": True, "pid": process.pid, "managed": False,
            "prefix": str(prefix.resolve()), "instance": instance_name,
            "message": f"Started externally managed MO2 instance '{instance_name}' through Skyrim's Steam prefix. Existing MO2 files were not changed by Wyrd."}


def launch_mo2_in_skyrim_prefix(proton_path: Path, game_path: Path,
                                home: Path | None = None,
                                instance_name: str | None = None,
                                xaudio2_compat: bool = False) -> dict:
    """Launch verified MO2 using Skyrim's Steam AppID prefix and selected Proton."""
    home = (home or Path.home()).expanduser()
    proton = Path(proton_path).expanduser()
    game = Path(game_path).expanduser()
    validation = inspect_proton_build(proton)
    if not validation.get("ok"):
        return {"ok": False, "message": validation.get("message", "Selected Proton build is invalid.")}
    state = inspect_skyrim_prefix_mo2_installation(game, home)
    if not state.get("installed"):
        return {"ok": False, "message": state.get("message", "Wyrd-managed MO2 is not installed.")}
    steam_root = Path(state["steam_root"])
    prefix = Path(state["prefix"])
    install = Path(state["install"])
    executable = Path(state["executable"])
    inventory = inspect_mo2_instances(prefix, install, detected_game_path=game)
    if not inventory.get("ok"):
        return {"ok": False, "message": inventory.get("message", "Could not inspect MO2 instances in Skyrim's prefix.")}
    candidates = inventory.get("skyrim_instances", [])
    if instance_name is None:
        if len(candidates) == 1:
            instance_name = candidates[0]["name"]
        elif candidates:
            return {"ok": False, "needs_instance_selection": True,
                    "instances": [item["name"] for item in candidates],
                    "message": "Choose an MO2 Skyrim instance before launching."}
        else:
            return {"ok": False, "message": "No Skyrim Special Edition MO2 instance was found. Create one in MO2 first."}
    if instance_name not in [item["name"] for item in candidates]:
        return {"ok": False, "message": "The selected Skyrim MO2 instance is not verified in Skyrim's prefix."}
    env = _runtime_environment(proton, steam_root, prefix)
    env.update({
        "SteamAppId": APP_ID, "SteamGameId": APP_ID,
        "STEAM_COMPAT_APP_ID": APP_ID,
        "STEAM_COMPAT_DATA_PATH": str(prefix.resolve()),
    })
    if xaudio2_compat:
        current = env.get("WINEDLLOVERRIDES", "")
        overrides = [item for item in current.split(";")
                     if item and not item.lower().startswith("xaudio2_7=")]
        overrides.append("xaudio2_7=n,b")
        env["WINEDLLOVERRIDES"] = ";".join(overrides)
    # ReShade 6.5+ needs the native Microsoft compiler on Proton for effects
    # using HLSL attributes such as fastopt. Enable it only when Wyrd verifies
    # the exact pinned DLL in this game's AppID 489830 system32 directory.
    if native_compiler_verified(game):
        current = env.get("WINEDLLOVERRIDES", "")
        overrides = [item for item in current.split(";")
                     if item and not item.lower().startswith("d3dcompiler_47=")]
        overrides.append("d3dcompiler_47=n,b")
        env["WINEDLLOVERRIDES"] = ";".join(overrides)
    diagnostics = managed_paths(home)["root"] / "logs" / "skyrim-launch.log"
    try:
        diagnostics.parent.mkdir(parents=True, exist_ok=True)
        with diagnostics.open("a", encoding="utf-8") as log:
            log.write("\n=== Wyrd MO2 launch (Steam AppID 489830) ===\n")
            log.write(f"instance: {instance_name}\ncommand: {json.dumps([str(proton / 'proton'), 'run', str(executable), '--instance', instance_name])}\n")
            log.flush()
            process = subprocess.Popen(
                [str(proton / "proton"), "run", str(executable), "--instance", instance_name],
                cwd=str(install), env=env, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
            )
            log.write(f"wrapper_pid: {process.pid}\n")
            log.flush()
    except OSError as error:
        return {"ok": False, "message": f"Could not start MO2 in Skyrim's Proton prefix: {error}"}
    return {
        "ok": True, "pid": process.pid, "prefix": str(prefix.resolve()),
        "instance": instance_name,
        "message": f"Started the Proton wrapper for MO2 instance '{instance_name}' in Skyrim's Steam prefix. MO2 process startup is not yet independently confirmed.",
    }




def _persist_mo2_selected_profile(instance: dict, profile_name: str, prefix: Path) -> None:
    """Persist Wyrd's chosen profile in this verified instance's General settings."""
    if not profile_name or any(char in profile_name for char in "\r\n"):
        raise ValueError("The selected MO2 profile name is invalid.")
    config_value = instance.get("config")
    if not config_value:
        raise RuntimeError("The selected MO2 instance has no verified ModOrganizer.ini path.")
    config = Path(config_value).expanduser()
    if config.is_symlink() or not config.is_file():
        raise RuntimeError("The selected MO2 instance configuration is missing or unsafe.")
    resolved_config = config.resolve(strict=True)
    resolved_prefix = prefix.resolve(strict=True)
    try:
        resolved_config.relative_to(resolved_prefix)
    except ValueError as error:
        raise RuntimeError("The selected MO2 configuration is outside Skyrim's verified Proton prefix.") from error

    original = config.read_text(encoding="utf-8-sig")
    section = re.search(r"(?ims)^\s*\[General\]\s*\r?\n(.*?)(?=^\s*\[|\Z)", original)
    if section is None:
        raise RuntimeError("The selected MO2 configuration has no General section.")
    general = section.group(1)
    setting = "selected_profile=@ByteArray(" + profile_name + ")"
    key = re.compile(r"(?im)^\s*selected_profile\s*=.*$")
    if key.search(general):
        updated_general = key.sub(setting, general, count=1)
    else:
        updated_general = general.rstrip("\r\n") + "\n" + setting + "\n"
    updated = original[:section.start(1)] + updated_general + original[section.end(1):]
    if updated == original:
        return

    mode = stat.S_IMODE(config.stat().st_mode)
    fd, temporary_name = tempfile.mkstemp(prefix=".ModOrganizer.ini.", dir=str(config.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(updated)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary_name, mode)
        os.replace(temporary_name, config)
    except Exception:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise



def create_skse_virtual_session(
    game_path: Path,
    home: Path,
    command: list[str],
    working_directory: Path,
    expected_prefix: Path,
) -> dict:
    """Build one verified OverlayFS session from the enabled SKSE and ENB layers.

    SKSE keeps its existing preparation and manifest format. ENB uses the
    existing package manager's active selections; its archive importer and
    package hashes remain the source of truth. ENB's four runtime-mutable
    configuration files are snapshotted from the verified active game files
    so a launch does not silently revert user/ENB-generated settings.
    """
    game = Path(game_path).expanduser().resolve(strict=True)
    prefix = Path(expected_prefix).expanduser().resolve(strict=True)

    # Resolve the current SKSE state first. An explicit user removal is a
    # supported disabled state; any other preparation/verification failure
    # remains fatal and never silently falls back to an incomplete mod stack.
    staged = prepare_skse_virtual_layer(game)
    skse_disabled = bool(
        staged.get("state") == "disabled" or staged.get("disabled_by_user")
    )
    skse_payload = None
    layer_info = None
    if not skse_disabled:
        if not staged.get("ok"):
            raise RuntimeError(staged.get(
                "message", "The exact-runtime SKSE virtual layer could not be prepared."
            ))
        skse_payload = Path(staged["layer_path"]).expanduser().resolve(strict=True)
        layer_info = _load_verified_skse_virtual_layer(skse_payload)
        manifest_path = skse_payload.parent / "layer.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if Path(manifest.get("source_game_path", "")).resolve(strict=True) != game:
            raise RuntimeError("The SKSE payload belongs to a different Skyrim game directory.")
        if (
            layer_info.get("layer_id") != staged.get("layer_id")
            or layer_info.get("file_count") != int(staged.get("file_count", -1))
            or layer_info.get("runtime") != staged.get("runtime")
            or layer_info.get("skse_version") != staged.get("skse_version")
        ):
            raise RuntimeError("The SKSE layer identity changed between preparation and launch verification.")

    # The ENB manager's active records are the user's explicit enable/disable
    # choices. Inventory verifies every active on-disk file before any layer
    # is prepared; saved but inactive packages are never injected.
    binary_state = enb_manager.inspect_enb_manager(game, "binaries")
    if not binary_state.get("ok"):
        raise RuntimeError(
            binary_state.get("message", "Could not verify active ENB binary state.")
        )
    setup_state = enb_manager.inspect_enb_manager(game, "setups")
    if not setup_state.get("ok"):
        raise RuntimeError(
            setup_state.get("message", "Could not verify active ENB setup state.")
        )
    for kind, inventory in (("binaries", binary_state), ("setups", setup_state)):
        active_state = inventory.get("active_state") or {
            "status": "active" if inventory.get("active_package_id") else "inactive",
        }
        if active_state.get("status") not in {"inactive", "active"}:
            raise RuntimeError(
                f"ENB {kind} active state needs attention: "
                + active_state.get("message", "Wyrd could not verify the active deployment.")
            )

    binary_package_id = binary_state.get("active_package_id")
    setup_package_id = setup_state.get("active_package_id")
    runtime_config_overrides = {}
    runtime_config_sources = {}
    if setup_package_id:
        active_setup = enb_manager._load_active(game, "setups")
        if not active_setup or active_setup.get("package_id") != setup_package_id:
            raise RuntimeError("The active ENB setup changed while its launch layer was being prepared.")
        mutable_paths = {item.casefold() for item in enb_manager.ENB_GENERATED_CONFIG_PATHS}
        runtime_config_overrides = {
            relative: dict(info)
            for relative, info in active_setup["files"].items()
            if relative.casefold() in mutable_paths
        }
        # Runtime config snapshots produced by a previous completed overlay
        # take precedence over the older physical active files. Both sources
        # remain hash-verified and scoped to this exact saved setup package.
        persisted_configs = load_enb_runtime_config_overrides(game, setup_package_id)
        for relative, info in persisted_configs.get("files", {}).items():
            runtime_config_overrides[relative] = dict(info)
            runtime_config_sources[relative] = persisted_configs["sources"][relative]

    enb_result = {"layers": [], "payload_paths": []}
    if binary_package_id or setup_package_id:
        enb_result = prepare_enb_virtual_layers(
            game,
            binary_package_id=binary_package_id,
            setup_package_id=setup_package_id,
            runtime_config_overrides=runtime_config_overrides,
            runtime_config_sources=runtime_config_sources,
        )

    runtime_writeback = None
    if setup_package_id:
        setup_layer = next(
            (item for item in enb_result.get("layers", []) if item.get("layer_type") == "enb-setups"),
            None,
        )
        if setup_layer is not None:
            mutable_paths = {item.casefold() for item in enb_manager.ENB_GENERATED_CONFIG_PATHS}
            writeback_paths = [
                relative for relative in setup_layer.get("files", {})
                if relative.casefold() in mutable_paths
            ]
            if writeback_paths:
                runtime_writeback = {
                    "package_id": setup_package_id,
                    "paths": writeback_paths,
                }

    layer_payloads = []
    if skse_payload is not None:
        layer_payloads.append(skse_payload)
    layer_payloads.extend(enb_result.get("payload_paths", []))
    try:
        stack = verify_virtual_layer_stack(
            layer_payloads,
            expected_game_path=game,
        )
    except VirtualLayerContractError as error:
        raise RuntimeError(f"The combined SKSE/ENB virtual layer stack was refused: {error}") from error

    # If the user explicitly disabled SKSE and no ENB package is active,
    # retain the existing caller-owned base-only fallback. Otherwise one
    # session owns the complete (possibly ENB-only) lower-layer stack.
    if skse_disabled and not layer_payloads:
        return {
            "disabled": True,
            "skse_disabled": True,
            "message": staged.get(
                "message",
                "SKSE was explicitly removed. Use a base-only overlay for non-SKSE launches.",
            ),
            "enb_layers": [],
            "layer_stack": stack,
        }

    backend = inspect_virtual_deployment_backend()
    if not backend.get("available"):
        raise RuntimeError(backend.get("message", "Rootless FUSE virtual deployment is unavailable."))

    session = create_virtual_session_config(
        managed_paths(home)["root"] / "virtual-deployment",
        game,
        stack["payload_paths"],
        command,
        working_directory,
        prefix,
        backend=backend,
        required_overlay_files=stack["required_overlay_files"],
        enb_runtime_config_writeback=runtime_writeback,
    )
    return {
        "disabled": skse_disabled,
        "skse_disabled": skse_disabled,
        "session": session,
        "backend": backend,
        "layer": ({
            "path": skse_payload,
            "layer_id": layer_info["layer_id"],
            "file_count": layer_info["file_count"],
            "runtime": layer_info["runtime"],
            "skse_version": layer_info["skse_version"],
            "loader_sha256": layer_info["loader_sha256"],
            "required_file_count": len(layer_info["files"]),
        } if layer_info else None),
        "enb_layers": enb_result.get("layers", []),
        "layer_stack": stack,
    }


def create_base_only_virtual_session(
    game_path: Path,
    home: Path,
    command: list[str],
    working_directory: Path,
    expected_prefix: Path,
) -> dict:
    """Create a fresh base-only OverlayFS session with no SKSE lower layer."""
    game = Path(game_path).expanduser().resolve(strict=True)
    prefix = Path(expected_prefix).expanduser().resolve(strict=True)
    backend = inspect_virtual_deployment_backend()
    if not backend.get("available"):
        raise RuntimeError(backend.get("message", "Rootless FUSE virtual deployment is unavailable."))
    session = create_virtual_session_config(
        managed_paths(home)["root"] / "virtual-deployment",
        game,
        [],
        command,
        working_directory,
        prefix,
        backend=backend,
        required_overlay_files={},
    )
    return {
        "session": session,
        "backend": backend,
        "layer": None,
    }


def launch_skyrim_via_mo2_in_skyrim_prefix(
    proton_path: Path, game_path: Path, instance_name: str,
    executable_title: str, expected_binary: Path | str,
    *, prefix_path: Path | None = None, install_root: Path | None = None,
    steam_root_path: Path | None = None, xaudio2_compat: bool = False,
    profile_name: str | None = None, home: Path | None = None,
) -> dict:
    """Launch a verified MO2 Skyrim target using the established Steam-prefix context.

    This is the single Skyrim launch adapter for registered environments. It
    deliberately builds the same Steam AppID environment used by
    launch_mo2_in_skyrim_prefix(), including SteamAppId, SteamGameId,
    STEAM_COMPAT_APP_ID and STEAM_COMPAT_DATA_PATH. It never creates or resets
    the Steam prefix.
    """
    home = (home or Path.home()).expanduser()
    game = Path(game_path).expanduser()
    proton = Path(proton_path).expanduser()
    if game.is_symlink() or not game.is_dir():
        return {"ok": False, "message": "Skyrim game directory is missing or unsafe."}
    if proton.is_symlink() or not proton.is_dir():
        return {"ok": False, "message": "Selected Proton runtime is missing or unsafe."}
    validation = inspect_proton_build(proton)
    if not validation.get("ok"):
        return {"ok": False, "message": validation.get("message", "Selected Proton build is invalid.")}

    try:
        steam_root = Path(steam_root_path).expanduser() if steam_root_path else _steam_root_for_game(game, home)
        expected_prefix = steam_compat_prefix(steam_root)
        prefix = Path(prefix_path).expanduser() if prefix_path else expected_prefix
        if prefix.is_symlink() or not prefix.is_dir():
            return {"ok": False, "message": "Skyrim's existing Steam compatdata prefix is missing or unsafe."}
        if prefix.resolve(strict=True) != expected_prefix.resolve(strict=True):
            return {"ok": False, "message": "Registered prefix does not match Skyrim's existing Steam AppID 489830 prefix."}
        if not (prefix / "pfx/drive_c/users").is_dir():
            return {"ok": False, "message": "Skyrim's Steam Proton prefix is not initialized."}
        install = Path(install_root).expanduser() if install_root else prefix / "pfx/drive_c/Modding/MO2"
        executable = install / "ModOrganizer.exe"
        if install.is_symlink() or not install.is_dir() or executable.is_symlink() or not executable.is_file():
            return {"ok": False, "message": "Registered MO2 installation is missing or unsafe."}
        executable.resolve(strict=True).relative_to(install.resolve(strict=True))
        prefix.resolve(strict=True).relative_to(steam_root.resolve(strict=True))
    except (OSError, ValueError, RuntimeError) as error:
        return {"ok": False, "message": f"Steam compatibility paths could not be verified: {error}"}

    # Re-read the instance inventory at the launch boundary. The caller's
    # UI scan can become stale while the user chooses an executable or confirms.
    inventory = inspect_mo2_instances(
        prefix, install, require_managed=False, detected_game_path=game,
    )
    if not inventory.get("ok"):
        return {
            "ok": False,
            "message": inventory.get("message", "Could not re-verify MO2 instances before launch."),
        }
    selected_instance = next(
        (item for item in inventory.get("skyrim_instances", [])
         if item.get("name") == instance_name), None
    )
    if selected_instance is None:
        return {"ok": False, "message": "The selected MO2 instance is no longer present in the verified inventory."}
    if profile_name is not None and profile_name not in selected_instance.get("profiles", []):
        return {"ok": False, "message": "The selected MO2 profile is no longer present in the verified profile list."}
    targets = inspect_skyrim_launch_targets(
        prefix, game, instance_name=instance_name, install_root=install,
        require_managed=False,
    )
    if not targets.get("ok"):
        return {"ok": False, "message": targets.get("message", "Could not inspect the selected MO2 instance.")}
    wanted = Path(expected_binary).expanduser()
    matches = [
        item for item in targets.get("targets", [])
        if item.get("title") == executable_title
        and Path(item.get("binary", "")).resolve() == wanted.resolve()
    ]
    if len(matches) != 1 or wanted.is_symlink():
        return {"ok": False, "message": "Selected Skyrim executable is no longer uniquely verified in this MO2 instance."}
    selected_target = matches[0]
    is_skse_loader_target = wanted.name.casefold() == "skse64_loader.exe"
    if is_skse_loader_target:
        try:
            if wanted.resolve(strict=False).parent != game.resolve(strict=True):
                raise ValueError("loader is not beside SkyrimSE.exe")
        except (OSError, ValueError, RuntimeError) as error:
            return {
                "ok": False,
                "game_files_changed": False,
                "message": f"The selected SKSE loader path is not the verified Skyrim game root: {error}",
            }
        if not wanted.is_file() and not selected_target.get("requires_virtual_skse"):
            return {
                "ok": False,
                "game_files_changed": False,
                "message": "The selected SKSE loader is missing and was not identified as a safe virtual-only MO2 target.",
            }
    elif not wanted.is_file():
        return {
            "ok": False,
            "game_files_changed": False,
            "message": "The selected MO2 executable is missing from the verified game directory.",
        }
    if profile_name is not None:
        try:
            _persist_mo2_selected_profile(selected_instance, profile_name, prefix)
        except (OSError, ValueError, RuntimeError) as error:
            return {"ok": False, "message": f"Could not remember the selected MO2 profile safely: {error}"}

    env = _runtime_environment(proton, steam_root, prefix)
    env.update({
        "SteamAppId": APP_ID, "SteamGameId": APP_ID,
        "STEAM_COMPAT_APP_ID": APP_ID,
        "STEAM_COMPAT_DATA_PATH": str(prefix.resolve()),
    })
    current_overrides = env.get("WINEDLLOVERRIDES", "")
    overrides = [item for item in current_overrides.split(";") if item]
    if xaudio2_compat:
        overrides = [
            item for item in overrides
            if not item.lower().startswith("xaudio2_7=")
        ]
        overrides.append("xaudio2_7=n,b")

    # Native compiler override is added only while the installed DLL matches
    # Wyrd's pinned Microsoft binary hash. Other user DLL overrides survive.
    if native_compiler_verified(game):
        overrides = [
            item for item in overrides
            if not item.lower().startswith("d3dcompiler_47=")
        ]
        overrides.append("d3dcompiler_47=n,b")

    # Enable ReShade only when its Wyrd-owned proxy is still hash-verified.
    # Keep the existing SteamCompat context and merge, rather than replace,
    # other Proton DLL overrides (including the user's XAudio2 compatibility).
    reshade_override = reshade_launch_override(game)
    if reshade_override:
        overrides = [
            item for item in overrides
            if not item.lower().startswith("dxgi=")
        ]
        overrides.append(reshade_override)
    if overrides:
        env["WINEDLLOVERRIDES"] = ";".join(overrides)

    launch_token = uuid.uuid4().hex
    env["WYRD_LAUNCHED"] = "1"
    env["WYRD_LAUNCH_ID"] = launch_token
    command = [
        str(proton / "proton"), "run", str(executable), "--logs",
    ]
    # A portable instance is selected by the ModOrganizer.ini beside the
    # executable. Passing its display label to --instance makes MO2 search
    # for a global instance with that name under AppData instead.
    if not selected_instance.get("is_portable"):
        command.extend(["--instance", instance_name])
    if profile_name is not None:
        command.extend(["--profile", profile_name])
    command.extend(["run", "--executable", executable_title])
    mo2_scan = detect_mo2_processes(prefix)
    if not mo2_scan.get("ok"):
        return {
            "ok": False,
            "game_files_changed": False,
            "message": mo2_scan.get("message", "Could not verify whether MO2 is already running."),
        }
    if mo2_scan.get("processes"):
        return {
            "ok": False,
            "message": (
                "Close the existing MO2 window for Skyrim's AppID 489830 before starting a new Wyrd-managed overlay session. "
                "An already-running MO2 process cannot be moved into the private mount namespace."
            ),
        }
    try:
        virtual_result = create_skse_virtual_session(
            game, home, command, install, prefix,
        )
    except Exception as error:
        return {
            "ok": False,
            "game_files_changed": False,
            "message": f"Could not prepare the verified SKSE/ENB OverlayFS session: {error}",
        }
    skse_disabled = bool(virtual_result.get("disabled"))
    if skse_disabled and is_skse_loader_target:
        return {
            "ok": False,
            "game_files_changed": False,
            "message": (
                "The SKSE virtual layer was explicitly removed. Wyrd will not restore it automatically. "
                "Use Download && Extract SKSE in Modding Tools to re-enable SKSE, or select SkyrimSE.exe to launch without SKSE."
            ),
        }
    if skse_disabled and not virtual_result.get("session"):
        try:
            virtual_result = create_base_only_virtual_session(
                game, home, command, install, prefix,
            )
        except Exception as error:
            return {
                "ok": False,
                "game_files_changed": False,
                "message": f"Could not create the fresh base-only OverlayFS session: {error}",
            }
    virtual_session = virtual_result.get("session")
    virtual_layer = virtual_result.get("layer")
    diagnostics = managed_paths(home)["root"] / "logs" / "skyrim-launch.log"
    try:
        diagnostics.parent.mkdir(parents=True, exist_ok=True)
        with diagnostics.open("a", encoding="utf-8") as log:
            log.write("\n=== Wyrd SteamCompat Skyrim launch ===\n")
            log.write(
                f"instance: {instance_name}\n"
                f"profile: {profile_name or 'MO2 saved selection'}\n"
                f"executable: {executable_title}\n"
            )
            log.write(
                f"binary: {wanted}\n"
                f"working_directory: {matches[0].get('working_directory') or wanted.parent}\n"
                f"arguments: {matches[0].get('arguments', '')}\n"
                f"audio_mode: {'xaudio2_compat' if xaudio2_compat else 'default'}\n"
                f"reshade_dxgi_override: {'enabled' if reshade_override else 'disabled'}\n"
                f"virtual_skse: {'disabled by user' if skse_disabled else 'enabled'}\n"
            )
            log.write("command: " + json.dumps(command) + "\n")
            log.write("SteamAppId: 489830\n")
            if virtual_layer:
                log.write(
                    "virtual_skse_layer: "
                    + json.dumps({
                        "layer_id": virtual_layer["layer_id"],
                        "file_count": virtual_layer["file_count"],
                        "required_file_count": virtual_layer["required_file_count"],
                        "loader_sha256": virtual_layer["loader_sha256"],
                        "runtime": virtual_layer["runtime"],
                        "skse_version": virtual_layer["skse_version"],
                        "path": str(virtual_layer["path"]),
                    })
                    + "\n"
                )
            else:
                log.write("virtual_skse_layer: disabled by user\n")
            enb_log = [
                {
                    "layer_type": item.get("layer_type"),
                    "layer_id": item.get("layer_id"),
                    "file_count": item.get("file_count"),
                    "path": item.get("payload_path"),
                }
                for item in virtual_result.get("enb_layers", [])
            ]
            log.write("virtual_enb_layers: " + json.dumps(enb_log) + "\n")
            log.write("virtual_layer_order: " + json.dumps(
                virtual_result.get("layer_stack", {}).get("layer_types", [])
            ) + "\n")
            log.write("virtual_session_config: " + str(virtual_session["config_path"]) + "\n")
            log.flush()
            process = start_virtual_deployment_session(
                virtual_session["config_path"], env,
                working_directory=install,
                stdout=log, stderr=subprocess.STDOUT,
            )
            wrapper_kind = "virtual-deployment supervisor"
            log.write(f"wrapper_pid: {process.pid}\n")
            log.write(f"wrapper_kind: {wrapper_kind}\n")
            log.flush()
    except (OSError, RuntimeError, ValueError) as error:
        return {
            "ok": False,
            "virtual_deployment_requested": True,
            "message": (
                f"Could not start the isolated modded virtual session: {error}"
            ),
        }
    return {
        "ok": True, "pid": process.pid, "prefix": str(prefix.resolve()),
        "instance": instance_name, "profile": profile_name, "launch_token": launch_token,
        "log_path": str(diagnostics),
        "virtual_deployment": bool(virtual_session),
        "skse_disabled": skse_disabled,
        "virtual_layer_id": virtual_layer["layer_id"] if virtual_layer else None,
        "virtual_layer_path": str(virtual_layer["path"]) if virtual_layer else None,
        "virtual_enb_layer_ids": [
            item["layer_id"] for item in virtual_result.get("enb_layers", [])
        ],
        "virtual_layer_order": virtual_result.get("layer_stack", {}).get("layer_types", []),
        "message": (
            (
                f"Started '{executable_title}' through MO2 with ENB virtual layers; SKSE is explicitly disabled. "
                "The per-launch overlay will be deleted after MO2 and its child processes exit."
            ) if skse_disabled and virtual_result.get("enb_layers") else
            (
                f"Started '{executable_title}' through MO2 in a fresh base-only OverlayFS session because SKSE was explicitly removed. "
                "The temporary overlay will be deleted after MO2 and its child processes exit."
            ) if skse_disabled else
            (
                f"Started '{executable_title}' through MO2 with the verified SKSE and any active ENB virtual layers. "
                "The per-launch overlay will be deleted after MO2 and its child processes exit."
            )
        ),
    }
