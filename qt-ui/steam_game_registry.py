"""Read-only verification of Skyrim's Bethesda registry installation path."""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path

from mo2_registry import _reject_symlinked_path_components
from mo2_instances import _resolve_windows_path
from steam_prefix import APP_ID, steam_compat_prefix
from proton_runtime import _runtime_environment


_REGISTRY_SECTION = (
    "software\\wow6432node\\bethesda softworks\\skyrim special edition"
)


def _read_installed_path(system_registry: Path) -> str | None:
    """Read Skyrim's Installed Path directly from Wine's system.reg.

    This is deliberately filesystem-only. Refresh must never start Wine,
    Proton, regedit, or wineserver as a side effect.
    """
    if system_registry.is_symlink() or not system_registry.is_file():
        return None
    try:
        lines = system_registry.read_text(
            encoding="utf-8", errors="replace"
        ).splitlines()
    except OSError:
        return None

    in_target_section = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and "]" in stripped:
            section = stripped[1:stripped.index("]")]
            normalized = section.replace("\\\\", "\\").casefold()
            in_target_section = normalized == _REGISTRY_SECTION
            continue
        if not in_target_section:
            continue
        match = re.match(r'^"Installed Path"="(.*)"$', stripped)
        if match:
            return match.group(1).replace("\\\\", "\\")
    return None


def repair_skyrim_se_registry(
    prefix_root: Path, game_path: Path, steam_root: Path,
    proton_path: Path, windows_game_path: str,
) -> dict:
    """Explicitly repair and read back Skyrim's Bethesda Installed Path value.

    This operation is never called by refresh. It touches only the one
    Installed Path value in Skyrim AppID 489830's existing system registry.
    """
    reg_path: Path | None = None
    try:
        prefix = _reject_symlinked_path_components(Path(prefix_root), "Steam compatdata prefix")
        game = _reject_symlinked_path_components(Path(game_path), "Skyrim game")
        steam = _reject_symlinked_path_components(Path(steam_root), "Steam client root")
        proton = Path(proton_path).expanduser()
        resolved_prefix = prefix.resolve(strict=True)
        resolved_steam = steam.resolve(strict=True)
        if resolved_prefix != steam_compat_prefix(resolved_steam).resolve(strict=True):
            raise RuntimeError("Registry repair refused: prefix is not Skyrim AppID 489830 compatdata.")
        resolved_game = game.resolve(strict=True)
        if not (resolved_game / "SkyrimSE.exe").is_file():
            raise RuntimeError("SkyrimSE.exe is missing from the detected game directory.")
        proton_launcher = proton / "proton"
        if proton.is_symlink() or proton_launcher.is_symlink() or not proton_launcher.is_file():
            raise RuntimeError("Selected Proton runtime or launcher is missing or unsafe.")
        pfx = resolved_prefix / "pfx"
        system_registry = pfx / "system.reg"
        if pfx.is_symlink() or not pfx.is_dir():
            raise RuntimeError("Skyrim's existing Proton pfx directory is missing or unsafe.")
        if system_registry.is_symlink() or not system_registry.is_file():
            raise RuntimeError("Skyrim's existing system.reg is missing or unsafe; no registry repair was attempted.")
        if not re.match(r"^[A-Za-z]:\\", windows_game_path):
            raise RuntimeError("A dynamically discovered Windows game path is required.")
        mapped = _resolve_windows_path(windows_game_path, resolved_prefix)
        if mapped != resolved_game:
            raise RuntimeError("Discovered Windows path does not resolve to the detected Skyrim directory.")

        windows_path = windows_game_path.rstrip("\\") + "\\"
        escaped_path = windows_path.replace("\\", "\\\\")
        registry_text = (
            "Windows Registry Editor Version 5.00\n\n"
            "[HKEY_LOCAL_MACHINE\\\\SOFTWARE\\\\WOW6432Node\\\\Bethesda Softworks\\\\Skyrim Special Edition]\n"
            f'"Installed Path"="{escaped_path}"\n'
        )
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", suffix=".reg", delete=False, newline="\n"
        ) as handle:
            handle.write(registry_text)
            handle.flush()
            reg_path = Path(handle.name)

        env = _runtime_environment(proton, resolved_steam, resolved_prefix)
        env.update({
            "SteamAppId": APP_ID, "SteamGameId": APP_ID,
            "STEAM_COMPAT_APP_ID": APP_ID,
            "STEAM_COMPAT_DATA_PATH": str(resolved_prefix),
        })
        imported = subprocess.run(
            [str(proton / "proton"), "run", "regedit", "/S", str(reg_path)],
            cwd=str(resolved_steam), env=env, capture_output=True,
            text=True, timeout=120, check=False,
        )
        if imported.returncode != 0:
            details = (imported.stdout + "\n" + imported.stderr).strip()
            raise RuntimeError(
                "Proton regedit failed to repair Skyrim's Installed Path."
                + (" " + details[-2000:] if details else "")
            )

        # Use regedit's native export operation for read-back. The Proton
        # "reg query" command can exit successfully while emitting no value
        # in some runtimes, which is not evidence that the registry is empty.
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", suffix=".reg", delete=False, newline="\n"
        ) as export_handle:
            export_path = Path(export_handle.name)
        try:
            exported = subprocess.run(
                [
                    str(proton / "proton"), "run", "regedit", "/E",
                    str(export_path),
                    r"HKEY_LOCAL_MACHINE\\SOFTWARE\\WOW6432Node\\Bethesda Softworks\\Skyrim Special Edition",
                ],
                cwd=str(resolved_steam), env=env, capture_output=True,
                text=True, timeout=120, check=False,
            )
            if exported.returncode != 0:
                details = (exported.stdout + "\\n" + exported.stderr).strip()
                raise RuntimeError(
                    "Registry repair ran, but Proton regedit could not export the Installed Path for verification."
                    + (" " + details[-2000:] if details else "")
                )
            exported_value = _read_installed_path(export_path)
            if not exported_value or exported_value.casefold() != windows_path.casefold():
                raise RuntimeError(
                    "Registry repair could not be verified through Proton regedit. "
                    f"Expected {windows_path}; exported value: {exported_value or '(missing)'}"
                )
        finally:
            export_path.unlink(missing_ok=True)

        persisted = _read_installed_path(resolved_prefix / "pfx/system.reg")
        if not persisted or persisted.casefold() != windows_path.casefold():
            raise RuntimeError("Registry repair did not persist the expected value in system.reg.")
        return {
            "ok": True, "already_configured": False,
            "registry_key": r"HKLM\SOFTWARE\WOW6432Node\Bethesda Softworks\Skyrim Special Edition",
            "value": "Installed Path", "windows_path": windows_path,
            "message": "Repaired and verified Skyrim's Bethesda Installed Path in the existing Steam prefix.",
        }
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        return {"ok": False, "message": str(error)}
    finally:
        if reg_path is not None:
            reg_path.unlink(missing_ok=True)


def configure_skyrim_se_registry(prefix_root: Path, game_path: Path,
                                 steam_root: Path, proton_path: Path,
                                 windows_game_path: str | None = None) -> dict:
    """Verify the existing registry path without modifying the Steam prefix.

    The legacy function name and arguments are retained for callers. Registry
    provisioning is intentionally not performed during refresh: repairing it
    requires a separately initiated operation, never an implicit Wine launch.
    """
    try:
        prefix = _reject_symlinked_path_components(Path(prefix_root), "Steam compatdata prefix")
        game = _reject_symlinked_path_components(Path(game_path), "Skyrim game")
        steam = _reject_symlinked_path_components(Path(steam_root), "Steam client root")
        resolved_prefix = prefix.resolve(strict=True)
        resolved_steam = steam.resolve(strict=True)
        if resolved_prefix != steam_compat_prefix(resolved_steam).resolve(strict=True):
            raise RuntimeError("Registry verification refused: prefix is not Skyrim AppID 489830 compatdata.")
        resolved_game = game.resolve(strict=True)
        if not (resolved_game / "SkyrimSE.exe").is_file():
            raise RuntimeError("SkyrimSE.exe is missing from the detected game directory.")
        if not windows_game_path:
            raise RuntimeError("A dynamically discovered Proton game path is required; no drive letter is assumed.")
        mapped = _resolve_windows_path(windows_game_path, resolved_prefix)
        if mapped != resolved_game:
            raise RuntimeError("Generated Wine game path does not resolve to the detected Skyrim directory.")

        windows_path = windows_game_path.rstrip("\\") + "\\"
        system_registry = resolved_prefix / "pfx/system.reg"
        existing_path = _read_installed_path(system_registry)
        if not existing_path:
            raise RuntimeError(
                "Skyrim's Bethesda Installed Path registry value is missing. "
                "Refresh did not start Proton or modify the Steam prefix."
            )
        if existing_path.casefold() != windows_path.casefold():
            raise RuntimeError(
                "Skyrim's Bethesda Installed Path registry value does not match the detected game. "
                "Refresh did not start Proton or modify the Steam prefix."
            )
        return {
            "ok": True, "already_configured": True,
            "registry_key": r"HKLM\SOFTWARE\WOW6432Node\Bethesda Softworks\Skyrim Special Edition",
            "value": "Installed Path", "windows_path": windows_game_path,
            "message": "Skyrim registry path matches; verified read-only without starting Proton.",
        }
    except (OSError, ValueError, RuntimeError) as error:
        return {"ok": False, "message": str(error)}
