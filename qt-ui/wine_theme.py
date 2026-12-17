"""Install and apply Wyrd's Nordic Iron & Aged Brass Wine palette."""
from __future__ import annotations

import configparser
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from mo2_registry import _reject_symlinked_path_components
from proton_runtime import _runtime_environment
from steam_prefix import APP_ID, steam_compat_prefix


_THEME_NAME = "Wyrd - Nordic Iron & Aged Brass"
_COLOR_KEYS = {
    "ActiveBorder", "ActiveTitle", "AppWorkSpace", "Background",
    "ButtonAlternativeFace", "ButtonDkShadow", "ButtonFace",
    "ButtonHilight", "ButtonLight", "ButtonShadow", "ButtonText",
    "GradientActiveTitle", "GradientInactiveTitle", "GrayText",
    "Hilight", "HilightText", "HotTrackingColor", "InactiveBorder",
    "InactiveTitle", "InactiveTitleText", "InfoText", "InfoWindow",
    "Menu", "MenuBar", "MenuHilight", "MenuText", "Scrollbar",
    "TitleText", "Window", "WindowFrame", "WindowText",
}


def _parse_theme(path: Path) -> dict[str, str]:
    if path.is_symlink() or not path.is_file():
        raise RuntimeError("The bundled Wyrd theme file is missing or unsafe.")
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    parser.optionxform = str
    try:
        parser.read(path, encoding="utf-8")
        section = parser["Control Panel\\Colors"]
    except (OSError, configparser.Error, KeyError) as error:
        raise RuntimeError(f"The Wyrd theme file is invalid: {error}") from error
    colors = {}
    for key in _COLOR_KEYS:
        value = section.get(key)
        if value is None:
            continue
        parts = value.split()
        if len(parts) != 3 or any(not part.isdigit() or not 0 <= int(part) <= 255 for part in parts):
            raise RuntimeError(f"The Wyrd theme contains an invalid {key} colour.")
        colors[key] = " ".join(str(int(part)) for part in parts)
    if len(colors) < 20:
        raise RuntimeError("The Wyrd theme is incomplete; refusing to install it.")
    return colors


def _validate_prefix(prefix_root: Path, steam_root: Path) -> tuple[Path, Path]:
    prefix = _reject_symlinked_path_components(Path(prefix_root), "Skyrim Steam prefix")
    steam = _reject_symlinked_path_components(Path(steam_root), "Steam root")
    resolved_prefix = prefix.resolve(strict=True)
    resolved_steam = steam.resolve(strict=True)
    expected = steam_compat_prefix(resolved_steam).resolve(strict=True)
    if resolved_prefix != expected:
        raise RuntimeError(f"Theme operation refused: prefix is not Skyrim AppID {APP_ID} compatdata.")
    pfx = resolved_prefix / "pfx"
    user_registry = pfx / "user.reg"
    if pfx.is_symlink() or not pfx.is_dir() or user_registry.is_symlink() or not user_registry.is_file():
        raise RuntimeError("The existing Skyrim Proton user registry is missing or unsafe.")
    return resolved_prefix, pfx


def install_wyrd_theme(prefix_root: Path, steam_root: Path, theme_source: Path) -> dict:
    """Copy the passive theme asset into the verified Skyrim prefix."""
    try:
        _, pfx = _validate_prefix(prefix_root, steam_root)
        _parse_theme(theme_source)
        target_root = pfx / "drive_c/windows/resources/themes/Wyrd"
        current = pfx
        for part in Path("drive_c/windows/resources/themes/Wyrd").parts:
            current = current / part
            if current.is_symlink():
                raise RuntimeError("Theme destination contains a symlink; refusing to write.")
            if current.exists() and not current.is_dir():
                raise RuntimeError("Theme destination contains a non-directory path.")
        target_root.mkdir(parents=True, exist_ok=True)
        destination = target_root / "wyrd-nordic-brass.theme"
        if destination.is_symlink():
            raise RuntimeError("Existing theme destination is a symlink.")
        payload = Path(theme_source).read_bytes()
        if destination.exists() and destination.read_bytes() != payload:
            raise RuntimeError("A different file already exists at the Wyrd theme destination; it was not overwritten.")
        if not destination.exists():
            temporary = destination.with_suffix(".theme.tmp")
            if temporary.is_symlink():
                raise RuntimeError("Temporary theme destination is a symlink.")
            temporary.write_bytes(payload)
            os.replace(temporary, destination)
        if destination.read_bytes() != payload:
            raise RuntimeError("Installed theme did not pass byte-for-byte verification.")
        return {"ok": True, "path": str(destination), "message": "Wyrd theme installed and verified in Skyrim's existing Proton prefix."}
    except (OSError, ValueError, RuntimeError) as error:
        return {"ok": False, "message": str(error)}


def _read_exported_colors(path: Path) -> dict[str, str]:
    """Read Wine regedit exports, tolerating UTF-16 and root-key aliases.

    The caller exports only HKCU\\Control Panel\\Colors, so known colour
    values can be parsed regardless of whether Wine writes the section as
    HKEY_CURRENT_USER or its underlying HKEY_USERS alias.
    """
    if path.is_symlink() or not path.is_file():
        return {}
    try:
        payload = path.read_bytes()
        if payload.startswith((b"\xff\xfe", b"\xfe\xff")) or payload.count(b"\x00") > max(2, len(payload) // 8):
            text = payload.decode("utf-16" if payload.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-16-le", errors="replace")
        else:
            text = payload.decode("utf-8-sig", errors="replace")
    except (OSError, UnicodeError):
        return {}
    colors = {}
    for line in text.splitlines():
        match = re.match(r'^"([^"]+)"="([^"]*)"$', line.strip())
        if match and match.group(1) in _COLOR_KEYS:
            colors[match.group(1)] = match.group(2)
    return colors


def set_wyrd_theme(prefix_root: Path, steam_root: Path, proton_path: Path,
                   theme_source: Path, *, decoration_only: bool = False) -> dict:
    """Back up the live user registry, apply the Wyrd palette and verify by export."""
    import_path = export_path = backup_path = None
    try:
        prefix, pfx = _validate_prefix(prefix_root, steam_root)
        colors = _parse_theme(theme_source)
        if decoration_only:
            keys = {"ActiveBorder", "ActiveTitle", "GradientActiveTitle", "GradientInactiveTitle", "InactiveBorder", "InactiveTitle", "InactiveTitleText", "TitleText", "WindowFrame"}
            colors = {key: value for key, value in colors.items() if key in keys}
        proton = Path(proton_path).expanduser()
        launcher = proton / "proton"
        if proton.is_symlink() or launcher.is_symlink() or not launcher.is_file() or not os.access(launcher, os.X_OK):
            raise RuntimeError("Selected Proton runtime launcher is missing or unsafe.")
        user_registry = pfx / "user.reg"
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup_family = "wyrd-decorations-backup" if decoration_only else "wyrd-theme-backup"
        backup_path = user_registry.with_name(f"user.reg.{backup_family}-{stamp}")
        if backup_path.exists() or backup_path.is_symlink():
            raise RuntimeError("A registry backup with the generated name already exists.")
        shutil.copy2(user_registry, backup_path)
        if backup_path.read_bytes() != user_registry.read_bytes():
            backup_path.unlink(missing_ok=True)
            raise RuntimeError("Could not verify the byte-for-byte registry backup; no theme was applied.")

        env = _runtime_environment(proton, Path(steam_root).resolve(), prefix)
        env.update({"SteamAppId": APP_ID, "SteamGameId": APP_ID,
                    "STEAM_COMPAT_APP_ID": APP_ID, "STEAM_COMPAT_DATA_PATH": str(prefix)})
        # Use Wine's native reg.exe command rather than regedit's .reg parser.
        # This avoids silent import failures across registry-file encodings.
        for key, value in sorted(colors.items()):
            added = subprocess.run(
                [str(launcher), "runinprefix", "reg.exe", "add",
                 r"HKCU\Control Panel\Colors",
                 "/v", key, "/t", "REG_SZ", "/d", value, "/f"],
                cwd=str(steam_root), env=env, capture_output=True,
                text=True, timeout=120, check=False,
            )
            if added.returncode != 0:
                details = (added.stdout + "\n" + added.stderr).strip()
                raise RuntimeError(
                    f"Proton could not set Wine colour value {key}."
                    + (" " + details[-1200:] if details else "")
                    + " The original user.reg backup was retained."
                )
        query = subprocess.run(
            [str(launcher), "runinprefix", "reg.exe", "query",
             r"HKCU\Control Panel\Colors"],
            cwd=str(steam_root), env=env, capture_output=True,
            text=True, timeout=120, check=False,
        )
        query_output = (query.stdout + "\n" + query.stderr).strip()
        missing_from_query = [
            key for key, value in colors.items()
            if not re.search(rf"^\s*{re.escape(key)}\s+REG_SZ\s+{re.escape(value)}\s*$",
                             query_output, re.IGNORECASE | re.MULTILINE)
        ]
        if query.returncode != 0 or missing_from_query:
            raise RuntimeError(
                "Proton reg.exe did not expose the requested values in this prefix. "
                f"Query exit code: {query.returncode}; missing: {', '.join(missing_from_query[:8]) or 'none'}; "
                f"output: {query_output[-1800:]!r}. "
                "The original user.reg backup was retained."
            )
        with tempfile.NamedTemporaryFile(suffix=".reg", delete=False) as handle:
            export_path = Path(handle.name)
        export_path.unlink(missing_ok=True)
        exported = subprocess.run(
            [str(launcher), "runinprefix", "regedit", "/E", str(export_path),
             r"HKEY_CURRENT_USER\Control Panel\Colors"],
            cwd=str(steam_root), env=env, capture_output=True, text=True,
            timeout=120, check=False,
        )
        if exported.returncode != 0:
            details = (exported.stdout + "\n" + exported.stderr).strip()
            raise RuntimeError("Wyrd colours were written, but Wine could not export them for verification." + (" " + details[-1500:] if details else ""))
        actual = _read_exported_colors(export_path)
        mismatches = [key for key, value in colors.items() if actual.get(key) != value]
        if mismatches:
            exported_preview = export_path.read_bytes()[:512]
            raise RuntimeError(
                "Wine registry verification failed for: " + ", ".join(mismatches[:8])
                + ". Parsed colour values: " + ", ".join(sorted(actual)[:12])
                + ". Export preview (bytes): " + repr(exported_preview)
                + ". The original user.reg backup was retained."
            )
        return {"ok": True, "backup": str(backup_path), "message": "Wyrd Nordic Iron & Aged Brass colours applied and verified. Restart Windows applications in this prefix to see the changes."}
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        return {"ok": False, "message": str(error), "backup": str(backup_path) if backup_path and backup_path.exists() else ""}
    finally:
        for temporary in (import_path, export_path):
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def _is_valid_wine_registry_backup(path: Path) -> bool:
    """Accept only actual Wine registry files, never .restored marker files."""
    if path.is_symlink() or not path.is_file() or path.name.endswith(".restored"):
        return False
    try:
        with path.open("rb") as handle:
            header = handle.readline(256).strip()
        return header == b"WINE REGISTRY Version 2"
    except OSError:
        return False


def revert_wyrd_theme(prefix_root: Path, steam_root: Path, *, decoration_only: bool = False, backup_path: Path | None = None) -> dict:
    """Restore the newest valid unused registry backup; never treat markers as backups."""
    safety_backup = None
    try:
        _prefix, pfx = _validate_prefix(prefix_root, steam_root)
        registry = pfx / "user.reg"
        backup_pattern = "user.reg.wyrd-decorations-backup-*" if decoration_only else "user.reg.wyrd-theme-backup-*"
        candidates = sorted(
            (p for p in registry.parent.glob(backup_pattern)
             if _is_valid_wine_registry_backup(p)
             and not Path(str(p) + ".restored").exists()),
            key=lambda p: p.name, reverse=True,
        )
        if backup_path is not None:
            selected = Path(backup_path).expanduser()
            if selected.is_symlink() or selected.resolve(strict=True).parent != registry.parent.resolve(strict=True):
                raise RuntimeError("Selected Wine registry backup is outside the validated AppID 489830 prefix.")
            if selected not in candidates:
                raise RuntimeError("Selected Wine registry backup is invalid, already restored, or has the wrong backup type.")
            backup = selected
        else:
            if not candidates:
                raise RuntimeError(
                    "No valid unused WINE REGISTRY Version 2 backup was found. "
                    "No registry files were changed."
                )
            backup = candidates[0]
        payload = backup.read_bytes()
        if not _is_valid_wine_registry_backup(backup):
            raise RuntimeError("Selected backup failed Wine registry header validation.")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        safety_backup = registry.with_name(f"user.reg.wyrd-theme-before-revert-{stamp}")
        shutil.copy2(registry, safety_backup)
        if safety_backup.read_bytes() != registry.read_bytes():
            raise RuntimeError("Could not verify the pre-revert safety backup.")
        temporary = registry.with_name(f"user.reg.wyrd-theme-restore-{stamp}.tmp")
        marker = Path(str(backup) + ".restored")
        try:
            with temporary.open("xb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, registry)
            if registry.read_bytes() != payload or not _is_valid_wine_registry_backup(registry):
                raise RuntimeError("Restored registry failed Wine header and byte-for-byte verification.")
            # Marker is metadata only and is never eligible as a registry backup.
            with marker.open("x", encoding="ascii") as handle:
                handle.write(stamp + "\\n")
                handle.flush()
                os.fsync(handle.fileno())
        except Exception:
            rollback = registry.with_name(f"user.reg.wyrd-theme-rollback-{stamp}.tmp")
            with rollback.open("xb") as handle:
                handle.write(safety_backup.read_bytes())
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(rollback, registry)
            raise
        finally:
            temporary.unlink(missing_ok=True)
        return {"ok": True, "backup": str(safety_backup),
                "message": f"Restored and verified valid Wine registry from {backup.name}. All backups were retained."}
    except (OSError, ValueError, RuntimeError) as error:
        return {"ok": False, "backup": str(safety_backup) if safety_backup and safety_backup.exists() else "",
                "message": str(error)}



def revert_mo2_wine_appearance(prefix_root: Path, steam_root: Path, *, backup_path: Path | None = None) -> dict:
    """Restore the newest valid unused registry backup; never treat markers as backups."""
    safety_backup = None
    try:
        _prefix, pfx = _validate_prefix(prefix_root, steam_root)
        registry = pfx / "user.reg"
        candidates = sorted(
            (p for p in registry.parent.glob("user.reg.wyrd-mo2-appearance-backup-*")
             if _is_valid_wine_registry_backup(p)
             and not Path(str(p) + ".restored").exists()),
            key=lambda p: p.name, reverse=True,
        )
        if backup_path is not None:
            selected = Path(backup_path).expanduser()
            if selected.is_symlink() or selected.resolve(strict=True).parent != registry.parent.resolve(strict=True):
                raise RuntimeError("Selected MO2 appearance backup is outside the validated AppID 489830 prefix.")
            if selected not in candidates:
                raise RuntimeError("Selected MO2 appearance backup is invalid or already restored.")
            backup = selected
        else:
            if not candidates:
                raise RuntimeError(
                    "No valid unused MO2 font-fix registry backup was found. "
                    "No registry files were changed."
                )
            backup = candidates[0]
        payload = backup.read_bytes()
        if not _is_valid_wine_registry_backup(backup):
            raise RuntimeError("Selected backup failed Wine registry header validation.")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        safety_backup = registry.with_name(f"user.reg.wyrd-mo2-appearance-before-revert-{stamp}")
        shutil.copy2(registry, safety_backup)
        if safety_backup.read_bytes() != registry.read_bytes():
            raise RuntimeError("Could not verify the pre-revert safety backup.")
        temporary = registry.with_name(f"user.reg.wyrd-mo2-appearance-restore-{stamp}.tmp")
        marker = Path(str(backup) + ".restored")
        try:
            with temporary.open("xb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, registry)
            if registry.read_bytes() != payload or not _is_valid_wine_registry_backup(registry):
                raise RuntimeError("Restored registry failed Wine header and byte-for-byte verification.")
            # Marker is metadata only and is never eligible as a registry backup.
            with marker.open("x", encoding="ascii") as handle:
                handle.write(stamp + "\\n")
                handle.flush()
                os.fsync(handle.fileno())
        except Exception:
            rollback = registry.with_name(f"user.reg.wyrd-mo2-appearance-rollback-{stamp}.tmp")
            with rollback.open("xb") as handle:
                handle.write(safety_backup.read_bytes())
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(rollback, registry)
            raise
        finally:
            temporary.unlink(missing_ok=True)
        return {"ok": True, "backup": str(safety_backup),
                "message": f"Restored and verified pre-font-fix Wine registry from {backup.name}. All backups were retained."}
    except (OSError, ValueError, RuntimeError) as error:
        return {"ok": False, "backup": str(safety_backup) if safety_backup and safety_backup.exists() else "",
                "message": str(error)}


def apply_mo2_wine_appearance(prefix_root: Path, steam_root: Path,
                              proton_path: Path) -> dict:
    """Set prefix-wide font substitution and compact Wine title-bar metrics."""
    backup_path = import_path = export_path = None
    try:
        prefix, pfx = _validate_prefix(prefix_root, steam_root)
        proton = Path(proton_path).expanduser()
        launcher = proton / "proton"
        if proton.is_symlink() or launcher.is_symlink() or not launcher.is_file() or not os.access(launcher, os.X_OK):
            raise RuntimeError("Selected Proton runtime launcher is missing or unsafe.")
        registry = pfx / "user.reg"
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup_path = registry.with_name(f"user.reg.wyrd-mo2-appearance-backup-{stamp}")
        shutil.copy2(registry, backup_path)
        if backup_path.read_bytes() != registry.read_bytes():
            backup_path.unlink(missing_ok=True)
            raise RuntimeError("Could not verify the MO2 appearance safety backup.")
        reg_text = (
            "Windows Registry Editor Version 5.00\n\n"
            r"[HKEY_LOCAL_MACHINE\Software\Microsoft\Windows NT\CurrentVersion\FontSubstitutes]" + "\n"
            '"MS Shell Dlg 2"="Noto Sans"\n\n'
            r"[HKEY_CURRENT_USER\Control Panel\Desktop\WindowMetrics]" + "\n"
            '"CaptionHeight"="-300"\n'
            '"CaptionWidth"="-300"\n'
        )
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".reg", delete=False, newline="\n") as handle:
            handle.write(reg_text)
            handle.flush()
            import_path = Path(handle.name)
        env = _runtime_environment(proton, Path(steam_root).resolve(), prefix)
        env.update({"SteamAppId": APP_ID, "SteamGameId": APP_ID,
                    "STEAM_COMPAT_APP_ID": APP_ID, "STEAM_COMPAT_DATA_PATH": str(prefix)})
        imported = subprocess.run([str(launcher), "runinprefix", "regedit", "/S", str(import_path)],
                                  cwd=str(steam_root), env=env, capture_output=True,
                                  text=True, timeout=120, check=False)
        if imported.returncode != 0:
            details = (imported.stdout + "\n" + imported.stderr).strip()
            raise RuntimeError("Wine could not apply the MO2 font/title-bar settings." + (" " + details[-1200:] if details else ""))
        with tempfile.NamedTemporaryFile(suffix=".reg", delete=False) as handle:
            export_path = Path(handle.name)
        export_path.unlink(missing_ok=True)
        exported = subprocess.run([str(launcher), "runinprefix", "regedit", "/E", str(export_path),
                                   r"HKEY_LOCAL_MACHINE\Software\Microsoft\Windows NT\CurrentVersion\FontSubstitutes"],
                                  cwd=str(steam_root), env=env, capture_output=True,
                                  text=True, timeout=120, check=False)
        if exported.returncode != 0:
            raise RuntimeError("Font substitutions were imported, but Wine could not export the machine-wide FontSubstitutes key for verification.")
        # Wine regedit /E writes a UTF-16 registry file (normally UTF-16LE with BOM).
        # UTF-8 decoding inserts NULs between characters and hides valid values.
        exported_bytes = export_path.read_bytes()
        if exported_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
            exported_text = exported_bytes.decode("utf-16")
        else:
            exported_text = exported_bytes.decode("utf-8-sig", errors="replace")
        if '"MS Shell Dlg 2"="Noto Sans"' not in exported_text:
            diagnostic = exported_text.strip()[-1200:] or "<empty registry export>"
            raise RuntimeError(
                "Wine did not retain the Noto Sans font substitutions in the machine-wide registry key. "
                "The original user.reg backup was retained. Exported registry data: " + repr(diagnostic)
            )
        return {"ok": True, "backup": str(backup_path),
                "message": "Applied prefix-wide Noto Sans modern dialog-font substitution and compact Wine title-bar metrics. The modern MS Shell Dlg 2 mapping is Noto Sans; Wine retains its legacy MS Shell Dlg mapping (Tahoma). These settings affect Windows applications running in this Skyrim Proton prefix, including MO2 and Skyrim. Restart them to see the font change. Caption button artwork is controlled by Wine's visual-style renderer and is not replaced by these settings."}
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        return {"ok": False, "message": str(error),
                "backup": str(backup_path) if backup_path and backup_path.exists() else ""}
    finally:
        for temporary in (import_path, export_path):
            if temporary is not None:
                temporary.unlink(missing_ok=True)

def open_proton_winecfg(prefix_root: Path, steam_root: Path,
                        proton_path: Path) -> dict:
    """Open Wine Configuration through the selected Proton in Skyrim's prefix.

    This is a read/configuration UI launch only: it never creates, resets or
    replaces the existing compatdata prefix.
    """
    try:
        prefix, _pfx = _validate_prefix(prefix_root, steam_root)
        proton = Path(proton_path).expanduser()
        launcher = proton / "proton"
        if (proton.is_symlink() or launcher.is_symlink()
                or not launcher.is_file() or not os.access(launcher, os.X_OK)):
            raise RuntimeError("Selected Proton runtime launcher is missing or unsafe.")
        env = _runtime_environment(proton, Path(steam_root).resolve(), prefix)
        env.update({
            "SteamAppId": APP_ID,
            "SteamGameId": APP_ID,
            "STEAM_COMPAT_APP_ID": APP_ID,
            "STEAM_COMPAT_DATA_PATH": str(prefix),
        })
        process = subprocess.Popen(
            [str(launcher), "runinprefix", "winecfg"],
            cwd=str(steam_root), env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True,
        )
        return {
            "ok": True,
            "message": "Opened Wine Configuration through the selected Proton runtime in Skyrim's existing AppID 489830 prefix.",
            "pid": process.pid,
        }
    except (OSError, ValueError, RuntimeError) as error:
        return {"ok": False, "message": str(error)}
