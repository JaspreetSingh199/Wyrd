"""Install and verify the Windows .NET Desktop Runtime inside a selected Proton prefix."""
from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from typing import Callable

from proton_runtime import _runtime_environment

DOTNET_DESKTOP_VERSION = "10.0.12"
DOTNET_DESKTOP_URL = (
    "https://download.microsoft.com/download/04376d86-d7a3-4e62-90d5-00c65aad3ed4/"
    "e9e20d44-09a7-4e6e-bc48-511cb8e740c3/windowsdesktop-runtime-10.0.12-win-x64.exe"
)
DOTNET_DESKTOP_SHA256 = "55a67d8476cde95a9cc43a95803b4f54446e7c9251edd22aa6421d4908174ae84"
MAX_INSTALLER_BYTES = 100 * 1024 * 1024


class DotnetRuntimeError(RuntimeError):
    """The required Windows Desktop Runtime could not be safely prepared."""


def _version_tuple(value: str) -> tuple[int, ...] | None:
    try:
        parts = tuple(int(part) for part in value.split("."))
    except (TypeError, ValueError):
        return None
    return parts if len(parts) == 3 else None


def _installed_desktop_runtime(prefix: Path) -> str | None:
    root = prefix / "pfx/drive_c/Program Files/dotnet/shared/Microsoft.WindowsDesktop.App"
    if root.is_symlink() or not root.is_dir():
        return None
    required = _version_tuple(DOTNET_DESKTOP_VERSION)
    found = []
    try:
        for child in root.iterdir():
            if child.is_symlink() or not child.is_dir():
                continue
            version = _version_tuple(child.name)
            if version is not None and version >= required:
                found.append((version, child.name))
    except OSError:
        return None
    return max(found)[1] if found else None


def _download_installer(destination: Path, progress: Callable[[str, int], None] | None) -> None:
    digest = hashlib.sha256()
    total = 0
    request = urllib.request.Request(DOTNET_DESKTOP_URL, headers={"User-Agent": "Wyrd-Mod-Manager"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response, destination.open("xb") as output:
            expected = int(response.headers.get("Content-Length") or 0)
            if response.status != 200:
                raise DotnetRuntimeError(f"Microsoft runtime download returned HTTP {response.status}.")
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_INSTALLER_BYTES:
                    raise DotnetRuntimeError("Microsoft runtime installer exceeded the permitted size.")
                digest.update(chunk)
                output.write(chunk)
                if progress and expected > 0:
                    progress("Downloading Microsoft .NET Desktop Runtime 10.0.12 (x64)…",
                             min(35, 5 + int(total * 30 / expected)))
            output.flush()
            os.fsync(output.fileno())
    except DotnetRuntimeError:
        raise
    except Exception as error:
        raise DotnetRuntimeError(f"Could not download the official Microsoft runtime installer: {error}") from error
    if digest.hexdigest() != DOTNET_DESKTOP_SHA256:
        destination.unlink(missing_ok=True)
        raise DotnetRuntimeError("Microsoft .NET Desktop Runtime installer SHA-256 did not match the pinned Microsoft release.")


def ensure_dotnet_desktop_runtime(
    prefix_root: Path | str,
    proton_path: Path | str,
    steam_root: Path | str,
    progress: Callable[[str, int], None] | None = None,
) -> dict:
    """Ensure .NET Desktop Runtime x64 >= 10.0.12 exists in this Proton prefix."""
    prefix = Path(prefix_root).expanduser()
    proton = Path(proton_path).expanduser()
    steam = Path(steam_root).expanduser()
    if prefix.is_symlink() or not (prefix / "pfx/drive_c/windows").is_dir():
        raise DotnetRuntimeError("The selected Skyrim Proton prefix is missing or unsafe.")
    if proton.is_symlink() or not (proton / "proton").is_file():
        raise DotnetRuntimeError("The selected Proton runtime is missing or unsafe.")
    if not steam.is_dir():
        raise DotnetRuntimeError("The Steam client directory for the selected game could not be verified.")

    installed = _installed_desktop_runtime(prefix)
    if installed:
        if progress:
            progress(f".NET Desktop Runtime {installed} is already installed in this Proton prefix.", 100)
        return {"ok": True, "installed": False, "version": installed}

    windows_temp = prefix / "pfx/drive_c/windows/temp"
    if windows_temp.is_symlink() or not windows_temp.is_dir():
        raise DotnetRuntimeError("The selected Proton prefix has no safe Windows temporary directory.")
    handle = tempfile.NamedTemporaryFile(prefix="wyrd-dotnet-desktop-", suffix=".exe",
                                         dir=windows_temp, delete=False)
    installer = Path(handle.name)
    handle.close()
    windows_installer = "C:\\windows\\temp\\" + installer.name
    try:
        if progress:
            progress("Downloading the official Microsoft .NET Desktop Runtime installer…", 2)
        _download_installer(installer, progress)
        if progress:
            progress("Installing .NET Desktop Runtime into the selected Skyrim Proton prefix…", 45)
        env = _runtime_environment(proton, steam, prefix)
        command = [str(proton / "proton"), "run", windows_installer, "/install", "/quiet", "/norestart"]
        try:
            result = subprocess.run(command, cwd=str(proton), env=env, capture_output=True,
                                    text=True, timeout=900, check=False)
        except subprocess.TimeoutExpired as error:
            raise DotnetRuntimeError("Microsoft .NET Desktop Runtime installation timed out.") from error
        except OSError as error:
            raise DotnetRuntimeError(f"Could not start the Microsoft runtime installer through Proton: {error}") from error
        if result.returncode not in (0, 3010):
            details = (result.stdout + "\\n" + result.stderr).strip()
            raise DotnetRuntimeError(
                f"Microsoft .NET Desktop Runtime installer failed with exit code {result.returncode}."
                + (f"\\n{details[-3000:]}" if details else "")
            )
        if progress:
            progress("Verifying .NET Desktop Runtime installation in the Proton prefix…", 90)
        installed = _installed_desktop_runtime(prefix)
        if not installed:
            raise DotnetRuntimeError(
                "The Microsoft installer completed but .NET Desktop Runtime 10.0.12 (x64) "
                "could not be verified in this Proton prefix."
            )
        if progress:
            progress(f".NET Desktop Runtime {installed} is ready.", 100)
        return {"ok": True, "installed": True, "version": installed}
    finally:
        installer.unlink(missing_ok=True)
