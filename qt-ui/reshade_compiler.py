"""Verified native Microsoft D3DCompiler repair for Skyrim's Proton prefix.

ReShade 6.5+ loads d3dcompiler_47.dll from Windows system32 under Wine.
The installer is opt-in, hash-pinned, backs up the previous prefix entry and
supports exact rollback. It never initializes, resets or migrates the prefix.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from proton_runtime import _steam_root_for_game, managed_paths
from steam_prefix import steam_compat_prefix, APP_ID

COMPILER_URL = (
    "https://raw.githubusercontent.com/mozilla/fxc2/master/dll/d3dcompiler_47.dll"
)
COMPILER_SHA256 = (
    "4432bbd1a390874f3f0a503d45cc48d346abc3a8c0213c289f4b615bf0ee84f3"
)
COMPILER_NAME = "d3dcompiler_47.dll"
MAX_COMPILER_BYTES = 16 * 1024 * 1024


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _state_root() -> Path:
    root = managed_paths()["root"]
    reshade = root / "reshade"
    maintenance = reshade / "maintenance"
    for item in (root, reshade, maintenance):
        if item.is_symlink():
            raise OSError(f"Wyrd maintenance path is a symlink: {item}")
    maintenance.mkdir(parents=True, exist_ok=True)
    return maintenance


def _compiler_paths(game_path: Path) -> tuple[Path, Path]:
    game = Path(game_path).expanduser()
    if game.is_symlink() or not game.is_dir():
        raise ValueError("The selected Skyrim game directory is missing or unsafe.")
    steam_root = _steam_root_for_game(game, Path.home())
    prefix = steam_compat_prefix(steam_root)
    system32 = prefix / "pfx" / "drive_c" / "windows" / "system32"

    if prefix.is_symlink():
        raise ValueError("Skyrim's AppID 489830 Proton prefix is a symlink; compiler repair is blocked.")
    current = prefix
    for part in ("pfx", "drive_c", "windows", "system32"):
        current = current / part
        if current.is_symlink():
            raise ValueError(f"Proton prefix path contains a symlink: {current}")
    if not prefix.is_dir() or not system32.is_dir():
        raise ValueError(
            "The existing Skyrim AppID 489830 Proton prefix is not initialized. "
            "Wyrd will not create or initialize it for this repair."
        )
    return prefix, system32 / COMPILER_NAME


def _manifest_path() -> Path:
    return _state_root() / f"skyrim-{APP_ID}-d3dcompiler47.json"


def _load_manifest() -> dict | None:
    path = _manifest_path()
    if path.is_symlink():
        raise OSError("Compiler ownership manifest is a symlink.")
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"Compiler ownership manifest is unreadable: {error}") from error
    if not isinstance(data, dict) or data.get("schema_version") != 1 or data.get("app_id") != APP_ID:
        raise ValueError("Compiler ownership manifest is invalid.")
    return data


def _write_manifest(data: dict) -> None:
    destination = _manifest_path()
    fd, temporary_name = tempfile.mkstemp(prefix=".d3dcompiler-state-", dir=str(destination.parent))
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _validate_compiler(path: Path) -> None:
    if path.is_symlink() or not path.is_file():
        raise ValueError("Downloaded D3DCompiler is missing or is a symlink.")
    if path.stat().st_size < 1024 * 1024 or path.stat().st_size > MAX_COMPILER_BYTES:
        raise ValueError("Downloaded D3DCompiler has an unexpected file size.")
    if _sha256(path) != COMPILER_SHA256:
        raise ValueError("Microsoft D3DCompiler SHA-256 verification failed.")
    with path.open("rb") as stream:
        dos = stream.read(64)
        if len(dos) < 64 or dos[:2] != b"MZ":
            raise ValueError("D3DCompiler is not a valid PE executable.")
        pe_offset = int.from_bytes(dos[60:64], "little")
        if pe_offset < 64 or pe_offset > 1024 * 1024:
            raise ValueError("D3DCompiler has an invalid PE header offset.")
        stream.seek(pe_offset)
        if stream.read(4) != b"PE\x00\x00":
            raise ValueError("D3DCompiler has an invalid PE signature.")
        machine = int.from_bytes(stream.read(2), "little")
    if machine != 0x8664:
        raise ValueError("Downloaded D3DCompiler is not a 64-bit x86-64 DLL.")


def _download_compiler(progress=None) -> Path:
    root = _state_root()
    cached = root / COMPILER_NAME
    if cached.is_symlink():
        raise ValueError("Cached D3DCompiler is a symlink; it was left untouched.")
    if cached.exists():
        if not cached.is_file() or _sha256(cached) != COMPILER_SHA256:
            raise ValueError(
                "A cached D3DCompiler exists but does not match Wyrd's pinned hash. "
                "It was not overwritten."
            )
        _validate_compiler(cached)
        if progress:
            progress(100, "Using the already verified Microsoft compiler download")
        return cached

    request = urllib.request.Request(
        COMPILER_URL, headers={"User-Agent": "Wyrd-ReShade-Maintenance/1.0"}
    )
    fd, temporary_name = tempfile.mkstemp(prefix=".d3dcompiler-download-", dir=str(root))
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as output, urllib.request.urlopen(request, timeout=90) as response:
            total_header = response.headers.get("Content-Length")
            try:
                total = int(total_header) if total_header else 0
            except ValueError:
                total = 0
            received = 0
            while True:
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                received += len(chunk)
                if received > MAX_COMPILER_BYTES:
                    raise ValueError("D3DCompiler download exceeded the 16 MB safety limit.")
                output.write(chunk)
                if progress:
                    percent = min(90, int(received * 90 / total)) if total > 0 else 35
                    progress(percent, f"Downloading Microsoft D3DCompiler ({received // 1024} KB)")
            output.flush()
            os.fsync(output.fileno())
        _validate_compiler(temporary)
        os.chmod(temporary, 0o644)
        os.link(temporary, cached, follow_symlinks=False)
        if progress:
            progress(100, "Microsoft D3DCompiler download verified")
        return cached
    finally:
        temporary.unlink(missing_ok=True)


def inspect_native_compiler(game_path: Path) -> dict:
    try:
        prefix, target = _compiler_paths(game_path)
        manifest = _load_manifest()
        if target.is_symlink():
            current_hash = _sha256(target)
        elif target.is_file():
            current_hash = _sha256(target)
        elif target.exists():
            return {"state": "blocked", "message": "The system32 compiler path is not a regular file."}
        else:
            current_hash = None

        if current_hash == COMPILER_SHA256:
            if manifest and manifest.get("installed_sha256") == current_hash:
                return {
                    "state": "managed_installed",
                    "message": "Wyrd's verified Microsoft D3DCompiler is installed in the Skyrim prefix.",
                    "path": str(target),
                    "prefix": str(prefix),
                    "rollback_available": True,
                }
            return {
                "state": "verified_native",
                "message": "A Microsoft D3DCompiler matching Wyrd's pinned SHA-256 is already present.",
                "path": str(target),
                "prefix": str(prefix),
                "rollback_available": False,
            }

        if manifest:
            return {
                "state": "modified",
                "message": "The compiler file changed after Wyrd installed it. Wyrd will not overwrite or remove the changed file.",
                "path": str(target),
                "prefix": str(prefix),
                "rollback_available": False,
            }

        return {
            "state": "needs_install",
            "message": (
                "The Microsoft compiler is not installed. ReShade 6.5+ may fall back to Proton's "
                "Wine/vkd3d compiler, which does not implement the fastopt attribute used by this preset."
            ),
            "path": str(target),
            "prefix": str(prefix),
            "existing_file": target.is_file() or target.is_symlink(),
            "rollback_available": False,
        }
    except (OSError, RuntimeError, ValueError) as error:
        return {"state": "unavailable", "message": f"Compiler inspection unavailable: {error}"}


def native_compiler_verified(game_path: Path) -> bool:
    """Return True only when the exact pinned native compiler is present in system32."""
    try:
        _prefix, target = _compiler_paths(game_path)
        if target.is_symlink() or not target.is_file():
            return False
        return _sha256(target) == COMPILER_SHA256
    except (OSError, RuntimeError, ValueError):
        return False


def _snapshot_target(target: Path) -> dict:
    if target.is_symlink():
        return {"kind": "symlink", "target": os.readlink(target)}
    if target.is_file():
        return {
            "kind": "file",
            "sha256": _sha256(target),
            "mode": stat.S_IMODE(target.stat().st_mode),
        }
    if target.exists():
        raise ValueError("Existing system32 compiler entry is not a regular file or symlink.")
    return {"kind": "absent"}


def _restore_snapshot(target: Path, original: dict, backup_path: Path | None) -> None:
    kind = original.get("kind")
    if kind == "absent":
        target.unlink(missing_ok=True)
        return
    if kind == "symlink":
        fd, name = tempfile.mkstemp(prefix=".d3dcompiler-restore-", dir=str(target.parent))
        os.close(fd)
        temporary = Path(name)
        temporary.unlink()
        try:
            os.symlink(original["target"], temporary)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return
    if kind == "file":
        if not backup_path or backup_path.is_symlink() or not backup_path.is_file():
            raise ValueError("Original compiler backup is missing.")
        if _sha256(backup_path) != original.get("sha256"):
            raise ValueError("Original compiler backup failed SHA-256 verification.")
        fd, name = tempfile.mkstemp(prefix=".d3dcompiler-restore-", dir=str(target.parent))
        temporary = Path(name)
        try:
            with os.fdopen(fd, "wb") as output, backup_path.open("rb") as source:
                shutil.copyfileobj(source, output)
                output.flush()
                os.fsync(output.fileno())
            os.chmod(temporary, int(original.get("mode", 0o644)))
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return
    raise ValueError("Compiler backup metadata has an unknown original file type.")


def install_native_compiler(game_path: Path, progress=None) -> dict:
    """Install pinned Microsoft x64 D3DCompiler into this game's existing Proton prefix."""
    temporary: Path | None = None
    rollback_path: Path | None = None
    backup_path: Path | None = None
    committed = False
    try:
        prefix, target = _compiler_paths(game_path)
        manifest = _load_manifest()
        snapshot = _snapshot_target(target)
        if snapshot.get("kind") == "file" and snapshot.get("sha256") == COMPILER_SHA256:
            return {"ok": True, "already_installed": True,
                    "message": "The verified Microsoft D3DCompiler is already installed."}
        if manifest:
            raise ValueError(
                "Wyrd has an existing compiler ownership record, but the target no longer matches it. "
                "Restore or inspect the previous installation before replacing it."
            )

        cached = _download_compiler(progress)
        _validate_compiler(cached)
        if progress:
            progress(92, "Backing up the existing prefix compiler entry")

        state_root = _state_root()
        backup_root = state_root / "backups"
        if backup_root.is_symlink():
            raise ValueError("Compiler backup directory is a symlink.")
        backup_root.mkdir(exist_ok=True)
        transaction_id = uuid.uuid4().hex[:12]
        backup_path = backup_root / f"d3dcompiler_47-{transaction_id}.dll"
        original = dict(snapshot)
        if snapshot["kind"] == "file":
            if backup_path.exists() or backup_path.is_symlink():
                raise ValueError("Compiler backup destination already exists.")
            shutil.copy2(target, backup_path)
            if _sha256(backup_path) != snapshot["sha256"]:
                backup_path.unlink(missing_ok=True)
                raise ValueError("Backup verification failed; the prefix was not changed.")
            original["backup_path"] = str(backup_path)

        staged_fd, staged_name = tempfile.mkstemp(
            prefix=".d3dcompiler-install-", dir=str(target.parent)
        )
        temporary = Path(staged_name)
        try:
            with os.fdopen(staged_fd, "wb") as output, cached.open("rb") as source:
                shutil.copyfileobj(source, output)
                output.flush()
                os.fsync(output.fileno())
            os.chmod(temporary, 0o644)
            if _sha256(temporary) != COMPILER_SHA256:
                raise ValueError("Staged D3DCompiler did not match the verified download.")

            if _snapshot_target(target) != snapshot:
                raise ValueError("The prefix compiler changed during installation. No replacement was made.")

            if target.exists() or target.is_symlink():
                fd, rollback_name = tempfile.mkstemp(
                    prefix=".d3dcompiler-transaction-", dir=str(target.parent)
                )
                os.close(fd)
                rollback_path = Path(rollback_name)
                rollback_path.unlink()
                os.replace(target, rollback_path)

            os.replace(temporary, target)
            temporary = None
            if _sha256(target) != COMPILER_SHA256:
                raise ValueError("Installed compiler failed SHA-256 verification.")

            ownership = {
                "schema_version": 1,
                "managed_by": "Wyrd",
                "app_id": APP_ID,
                "game_path": str(Path(game_path).resolve()),
                "prefix": str(prefix.resolve()),
                "target": str(target),
                "source_url": COMPILER_URL,
                "source_sha256": COMPILER_SHA256,
                "installed_sha256": COMPILER_SHA256,
                "installed_at": datetime.now(timezone.utc).isoformat(),
                "original": original,
            }
            try:
                _write_manifest(ownership)
            except BaseException:
                _restore_snapshot(target, original, backup_path)
                raise

            committed = True
            if rollback_path is not None:
                rollback_path.unlink(missing_ok=True)
                rollback_path = None
            if progress:
                progress(100, "Microsoft D3DCompiler installed and verified")
            return {
                "ok": True,
                "message": (
                    "Installed the hash-verified Microsoft 64-bit D3DCompiler into the existing "
                    "Skyrim AppID 489830 Proton prefix. The previous compiler entry was backed up."
                ),
                "path": str(target),
                "backup": str(backup_path) if backup_path else None,
            }
        except BaseException:
            if rollback_path is not None and rollback_path.exists():
                if target.exists() or target.is_symlink():
                    target.unlink()
                os.replace(rollback_path, target)
                rollback_path = None
            raise
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    except (OSError, RuntimeError, ValueError) as error:
        if rollback_path is not None and rollback_path.exists():
            try:
                if target.exists() or target.is_symlink():
                    target.unlink()
                os.replace(rollback_path, target)
            except OSError:
                pass
        if not committed and backup_path is not None:
            try:
                backup_path.unlink(missing_ok=True)
            except OSError:
                pass
        return {"ok": False, "message": f"Could not install Microsoft D3DCompiler safely: {error}"}


def restore_previous_compiler(game_path: Path) -> dict:
    """Restore the exact previous system32 file or symlink after verifying Wyrd ownership."""
    try:
        prefix, target = _compiler_paths(game_path)
        manifest = _load_manifest()
        if not manifest:
            raise ValueError("No Wyrd-managed compiler installation was found.")
        if Path(manifest.get("target", "")).resolve() != target.resolve():
            raise ValueError("Compiler ownership record points to a different prefix.")
        if manifest.get("prefix") != str(prefix.resolve()):
            raise ValueError("Compiler ownership record does not match the current Skyrim prefix.")
        if target.is_symlink() or not target.is_file() or _sha256(target) != manifest.get("installed_sha256"):
            raise ValueError("The installed compiler changed; Wyrd will not overwrite it during rollback.")

        original = manifest.get("original", {})
        backup_text = original.get("backup_path")
        backup = Path(backup_text) if backup_text else None
        if backup:
            root = _state_root().resolve()
            if backup.parent.is_symlink() or backup.is_symlink() or not backup.is_file():
                raise ValueError("Original compiler backup is missing or unsafe.")
            if backup.parent.resolve() != (root / "backups").resolve():
                raise ValueError("Original compiler backup path is outside Wyrd's backup folder.")
        _restore_snapshot(target, original, backup)
        _manifest_path().unlink()
        return {
            "ok": True,
            "message": (
                "Restored the previous Proton D3DCompiler entry. "
                "The Skyrim prefix was not reset and other prefix files were left untouched."
            ),
        }
    except (OSError, RuntimeError, ValueError) as error:
        return {"ok": False, "message": f"Could not restore the previous compiler safely: {error}"}
