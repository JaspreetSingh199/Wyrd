"""Minimal, ownership-tracked official ReShade installer for Skyrim SE.

V1 intentionally installs only the official 64-bit D3D11 proxy. It refuses to
overwrite an existing dxgi.dll and removes the proxy only while its content
still matches Wyrd's installation manifest.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable

from proton_runtime import managed_paths

RESHADE_VERSION = "6.8.0"
RESHADE_SETUP_URL = (
    "https://reshade.me/downloads/ReShade_Setup_6.8.0.exe"
)
RESHADE_SETUP_SHA256 = (
    "207aea16205fbf952bc8fe1879966672454cf04002e7ad34237c7990a5b3c0b4"
)

RESHADE_ADDON_SETUP_URL = (
    "https://reshade.me/downloads/ReShade_Setup_6.8.0_Addon.exe"
)
RESHADE_ADDON_SETUP_SHA256 = (
    "afe4c8f13048306307983b8b3d41d5bf00a86820440b0e57dea10950e1176445"
)
RESHADE_PROXY = "dxgi.dll"
RESHADE_PAYLOAD = "ReShade64.dll"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _game_root(game_path: Path) -> Path:
    game = Path(game_path).expanduser()
    if game.is_symlink() or not game.is_dir():
        raise ValueError("Skyrim game directory is missing or unsafe.")
    resolved = game.resolve(strict=True)
    exe = resolved / "SkyrimSE.exe"
    if exe.is_symlink() or not exe.is_file():
        raise ValueError("SkyrimSE.exe was not found in the selected game directory.")
    with exe.open("rb") as stream:
        dos = stream.read(64)
        if len(dos) < 64 or dos[:2] != b"MZ":
            raise ValueError("SkyrimSE.exe is not a valid Windows PE executable.")
        pe_offset = struct.unpack_from("<I", dos, 60)[0]
        stream.seek(pe_offset)
        if stream.read(4) != b"PE\x00\x00":
            raise ValueError("SkyrimSE.exe has an invalid PE signature.")
        machine = struct.unpack("<H", stream.read(2))[0]
    if machine != 0x8664:
        raise ValueError("This initial ReShade installer supports 64-bit Skyrim SE only.")
    return resolved


def _manifest_path(game: Path) -> Path:
    root = managed_paths()["root"]
    state_dir = root / "reshade"
    if root.is_symlink() or state_dir.is_symlink():
        raise OSError("Wyrd ReShade state directory is a symlink; refusing state access.")
    key = hashlib.sha256(str(game.resolve()).encode("utf-8")).hexdigest()[:16]
    return state_dir / f"skyrim-{key}.json"


def _load_manifest(game: Path) -> dict | None:
    path = _manifest_path(game)
    if path.is_symlink() or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("game_path") != str(game.resolve()):
        return None
    return data


def _write_manifest(path: Path, payload: dict) -> None:
    if path.parent.is_symlink():
        raise OSError("Wyrd ReShade state directory is a symlink.")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise OSError("Wyrd ReShade manifest is a symlink.")
    fd, temp_name = tempfile.mkstemp(prefix=".reshade-state-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _verified_install(game: Path, manifest: dict | None) -> bool:
    if not manifest or manifest.get("proxy") != RESHADE_PROXY:
        return False
    proxy = game / RESHADE_PROXY
    if proxy.is_symlink() or not proxy.is_file():
        return False
    try:
        return _sha256_file(proxy) == manifest.get("installed_sha256")
    except OSError:
        return False


def inspect_reshade_installation(game_path: Path) -> dict:
    try:
        game = _game_root(game_path)
        manifest = _load_manifest(game)
        installed = _verified_install(game, manifest)
        proxy = game / RESHADE_PROXY
        if installed:
            return {
                "state": "installed", "version": manifest.get("version", RESHADE_VERSION),
                "variant": manifest.get("variant", "unknown"),
                "addon_support": bool(manifest.get("addon_support", manifest.get("variant") == "addon")),
                "proxy": str(proxy), "message": "Wyrd-managed ReShade runtime is installed and its DLL hash matches.",
            }
        if proxy.is_symlink():
            return {"state": "blocked", "message": "dxgi.dll is a symlink; Wyrd will not replace it."}
        if proxy.exists():
            return {
                "state": "unmanaged_file",
                "message": "dxgi.dll already exists but is not verified as Wyrd-managed. It will not be overwritten.",
            }
        return {"state": "not_installed", "message": "No dxgi.dll is present; the official runtime can be installed."}
    except (OSError, ValueError) as error:
        return {"state": "error", "message": str(error)}


def _notify_progress(callback: Callable[[str], None] | None, message: str) -> None:
    if callback is None:
        return
    try:
        callback(message)
    except Exception:
        pass


def _extract_payload(
    installer: Path,
    destination: Path,
    progress_callback: Callable[[str], None] | None = None,
) -> None:
    if not zipfile.is_zipfile(installer):
        raise ValueError("The downloaded official setup file is not a ZIP-based ReShade package.")
    _notify_progress(progress_callback, "Inspecting the official ReShade installer payload…")
    with zipfile.ZipFile(installer) as archive:
        matches = [
            item for item in archive.infolist()
            if not item.is_dir() and Path(item.filename).name == RESHADE_PAYLOAD
        ]
        if not matches:
            raise ValueError("Official setup package did not contain ReShade64.dll.")
        item = min(matches, key=lambda entry: len(Path(entry.filename).parts))
        _notify_progress(progress_callback, "Extracting the verified ReShade runtime DLL…")
        with archive.open(item) as source, destination.open("xb") as target:
            while True:
                chunk = source.read(1024 * 1024)
                if not chunk:
                    break
                target.write(chunk)
            target.flush()
            os.fsync(target.fileno())


def install_official_reshade(
    game_path: Path,
    variant: str = "standard",
    progress_callback: Callable[[str], None] | None = None,
) -> dict:
    """Install or safely switch the official standard or full add-on-support build."""
    packages = {
        "standard": (RESHADE_SETUP_URL, RESHADE_SETUP_SHA256,
                     f"ReShade_Setup_{RESHADE_VERSION}.exe"),
        "addon": (RESHADE_ADDON_SETUP_URL, RESHADE_ADDON_SETUP_SHA256,
                  f"ReShade_Setup_{RESHADE_VERSION}_Addon.exe"),
    }
    if variant not in packages:
        return {"ok": False, "message": "Unknown ReShade runtime variant."}
    setup_url, setup_hash, installer_name = packages[variant]
    _notify_progress(progress_callback, "Checking Skyrim and the existing ReShade ownership record…")
    game = _game_root(game_path)
    state = inspect_reshade_installation(game)
    if state["state"] == "installed" and state.get("variant") == variant:
        return {"ok": True, "already_installed": True, **state}
    replacing_owned = state["state"] == "installed" and _verified_install(game, _load_manifest(game))
    if state["state"] != "not_installed" and not replacing_owned:
        return {"ok": False, **state}

    paths = managed_paths()
    cache_dir = paths["root"] / "reshade" / "downloads"
    if paths["root"].is_symlink() or cache_dir.is_symlink():
        return {"ok": False, "message": "Wyrd ReShade download cache is symlinked; installation refused."}
    cache_dir.mkdir(parents=True, exist_ok=True)
    installer = cache_dir / installer_name
    if installer.is_symlink():
        return {"ok": False, "message": "Cached ReShade installer is a symlink; installation refused."}

    backup_path: Path | None = None
    payload_temp: Path | None = None
    destination = game / RESHADE_PROXY
    try:
        if installer.is_file() and _sha256_file(installer) != setup_hash:
            installer.unlink()
        if not installer.is_file():
            _notify_progress(progress_callback, "Connecting to the official ReShade download…")
            request = urllib.request.Request(
                setup_url, headers={"User-Agent": "Wyrd-ReShade/1.0"}
            )
            fd, temp_name = tempfile.mkstemp(prefix=".reshade-download-", dir=str(cache_dir))
            os.close(fd)
            try:
                with urllib.request.urlopen(request, timeout=90) as response, open(temp_name, "wb") as target:
                    received = 0
                    last_reported_mib = 0
                    try:
                        content_length = int(response.headers.get("Content-Length", "0"))
                    except (TypeError, ValueError):
                        content_length = 0
                    last_percent = -1
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        received += len(chunk)
                        if received > 16 * 1024 * 1024:
                            raise ValueError("Official ReShade installer exceeds the 16 MB limit.")
                        target.write(chunk)
                        if content_length > 0:
                            percent = min(100, int(received * 100 / content_length))
                            if percent != last_percent:
                                _notify_progress(progress_callback, f"Downloading ReShade installer… {percent}%")
                                last_percent = percent
                        else:
                            received_mib = received // (1024 * 1024)
                            if received_mib > last_reported_mib:
                                _notify_progress(progress_callback, f"Downloading ReShade installer… {received_mib} MiB")
                                last_reported_mib = received_mib
                    target.flush()
                    os.fsync(target.fileno())
                _notify_progress(progress_callback, "Verifying the official ReShade installer SHA-256…")
                if _sha256_file(Path(temp_name)) != setup_hash:
                    raise ValueError("Official ReShade installer SHA-256 verification failed.")
                os.replace(temp_name, installer)
            except BaseException:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass
                raise
        if _sha256_file(installer) != setup_hash:
            raise ValueError("Cached ReShade installer failed SHA-256 verification.")

        _notify_progress(progress_callback, "Preparing the ReShade runtime payload…")
        fd, payload_name = tempfile.mkstemp(prefix=".reshade-payload-", dir=str(game))
        os.close(fd)
        payload_temp = Path(payload_name)
        payload_temp.unlink()
        _extract_payload(installer, payload_temp, progress_callback=progress_callback)
        with payload_temp.open("rb") as stream:
            dos = stream.read(64)
            if len(dos) < 64 or dos[:2] != b"MZ":
                raise ValueError("Extracted ReShade payload is not a valid PE DLL.")
            pe_offset = struct.unpack_from("<I", dos, 60)[0]
            stream.seek(pe_offset)
            if stream.read(4) != b"PE\x00\x00":
                raise ValueError("Extracted ReShade payload has an invalid PE signature.")
            machine = struct.unpack("<H", stream.read(2))[0]
        if machine != 0x8664:
            raise ValueError("Official package payload is not a 64-bit ReShade DLL.")
        os.chmod(payload_temp, 0o644)
        installed_hash = _sha256_file(payload_temp)

        # A variant switch is allowed only for a DLL whose current hash is
        # verified against Wyrd's own manifest. Preserve a rollback hard link
        # until the replacement manifest has been committed.
        _notify_progress(progress_callback, "Validating ReShade architecture and preparing a reversible install…")
        if replacing_owned:
            previous_manifest = _load_manifest(game) or {}
            fd, backup_name = tempfile.mkstemp(prefix=".reshade-backup-", dir=str(game))
            os.close(fd)
            backup_path = Path(backup_name)
            backup_path.unlink()
            os.link(destination, backup_path, follow_symlinks=False)
            if _sha256_file(backup_path) != previous_manifest.get("installed_sha256"):
                raise ValueError("The existing Wyrd-managed ReShade DLL changed during the variant switch; it was left untouched.")
            os.replace(payload_temp, destination)
        else:
            os.link(payload_temp, destination, follow_symlinks=False)
            payload_temp.unlink()

        manifest = {
            "schema_version": 1,
            "game_path": str(game),
            "version": RESHADE_VERSION,
            "variant": variant,
            "addon_support": variant == "addon",
            "graphics_api": "dx11",
            "proxy": RESHADE_PROXY,
            "installed_sha256": installed_hash,
            "installer_sha256": setup_hash,
        }
        try:
            _write_manifest(_manifest_path(game), manifest)
        except BaseException:
            if backup_path is not None and backup_path.exists():
                os.replace(backup_path, destination)
                backup_path = None
            elif destination.is_file() and not destination.is_symlink() and _sha256_file(destination) == installed_hash:
                destination.unlink()
            raise
        if backup_path is not None:
            backup_path.unlink(missing_ok=True)
            backup_path = None

        _notify_progress(progress_callback, "Saving the ReShade runtime ownership record…")
        description = "full add-on support" if variant == "addon" else "standard"
        return {
            "ok": True, "already_installed": False,
            "message": (
                f"Official ReShade {RESHADE_VERSION} ({description}) installed as {RESHADE_PROXY}. "
                "Wyrd will enable the DXGI Proton override for Skyrim launches."
            ),
            "version": RESHADE_VERSION, "variant": variant,
            "addon_support": variant == "addon", "proxy": str(destination),
        }
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        return {"ok": False, "message": f"ReShade installation failed safely: {error}"}
    finally:
        if payload_temp is not None:
            payload_temp.unlink(missing_ok=True)
        if backup_path is not None:
            backup_path.unlink(missing_ok=True)

def remove_official_reshade(game_path: Path) -> dict:
    """Remove only the exact proxy binary installed and still owned by Wyrd."""
    try:
        game = _game_root(game_path)
        manifest_path = _manifest_path(game)
        manifest = _load_manifest(game)
        if not manifest:
            return {"ok": False, "message": "No valid Wyrd ReShade installation record was found; nothing was removed."}
        if not _verified_install(game, manifest):
            return {"ok": False, "message": "The ReShade DLL changed or its ownership cannot be verified; it was left untouched."}
        (game / RESHADE_PROXY).unlink()
        if manifest_path.is_symlink():
            return {"ok": False, "message": "Manifest became a symlink; runtime removed but state file was retained."}
        manifest_path.unlink(missing_ok=True)
        return {"ok": True, "message": "Wyrd-managed ReShade proxy removed. Other game files and the Proton prefix were left untouched."}
    except (OSError, ValueError) as error:
        return {"ok": False, "message": f"ReShade removal failed safely: {error}"}


def reshade_launch_override(game_path: Path) -> str | None:
    """Return the Proton DLL override only for a hash-verified Wyrd install."""
    try:
        game = _game_root(game_path)
        manifest = _load_manifest(game)
        if _verified_install(game, manifest):
            return "dxgi=n,b"
    except (OSError, ValueError):
        pass
    return None
