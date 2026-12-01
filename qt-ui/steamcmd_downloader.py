"""Valve SteamCMD bootstrap and interactive depot-download handoff for Wyrd.

Credentials are typed into SteamCMD in a user-visible terminal. Wyrd never
accepts, stores, logs or forwards a Steam password or Steam Guard code.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from mo2_registry import _reject_symlinked_path_components
from skyrim_depot_catalog import (
    STEAM_APP_ID,
    STEAM_DEPOT_IDS,
    get_downgrade_target,
)

STEAMCMD_URL = "https://steamcdn-a.akamaihd.net/client/installer/steamcmd_linux.tar.gz"
MAX_STEAMCMD_ARCHIVE_BYTES = 250 * 1024 * 1024


def _safe_absolute(path: Path, label: str) -> Path:
    return _reject_symlinked_path_components(Path(path), label)


def _extract_tar_safely(archive_path: Path, destination: Path) -> None:
    """Extract only regular files and directories; reject links and unsafe paths."""
    total_size = 0
    with tarfile.open(archive_path, "r:gz") as archive:
        for member in archive.getmembers():
            relative = PurePosixPath(member.name)
            if relative.is_absolute() or ".." in relative.parts:
                raise RuntimeError(f"SteamCMD archive contains an unsafe path: {member.name}")
            if member.issym() or member.islnk() or not (member.isdir() or member.isfile()):
                raise RuntimeError(
                    f"SteamCMD archive contains an unsupported entry: {member.name}"
                )
            total_size += member.size
            if total_size > 1024 * 1024 * 1024:
                raise RuntimeError("SteamCMD archive expands beyond the 1 GiB safety limit.")

            target = destination.joinpath(*relative.parts)
            try:
                target.resolve(strict=False).relative_to(destination.resolve(strict=True))
            except (OSError, ValueError):
                raise RuntimeError(f"SteamCMD archive path escapes its staging directory: {member.name}")

            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue

            target.parent.mkdir(parents=True, exist_ok=True)
            source = archive.extractfile(member)
            if source is None:
                raise RuntimeError(f"Could not read SteamCMD archive member: {member.name}")
            with source, target.open("xb") as output:
                shutil.copyfileobj(source, output)
            target.chmod(member.mode & 0o777)


def ensure_steamcmd(
    installation_directory: Path,
    progress_callback=None,
) -> dict:
    """Install Valve SteamCMD into a new Wyrd-owned directory without sudo."""
    install_dir = _safe_absolute(installation_directory, "SteamCMD installation")
    marker = install_dir / ".wyrd-managed.json"
    executable = install_dir / "steamcmd.sh"

    if install_dir.exists():
        if install_dir.is_symlink():
            raise RuntimeError("Refusing a symlinked SteamCMD installation directory.")
        if not marker.is_file():
            raise RuntimeError(
                f"SteamCMD directory already exists but is not marked as Wyrd-managed: {install_dir}"
            )
        try:
            metadata = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise RuntimeError("SteamCMD ownership marker is invalid; existing files were left untouched.") from error
        if metadata.get("managed_by") != "Wyrd":
            raise RuntimeError("SteamCMD directory is not marked as Wyrd-managed; existing files were left untouched.")
        if executable.is_file() and os.access(executable, os.X_OK):
            return {"ok": True, "path": str(install_dir), "executable": str(executable), "installed": False}
        raise RuntimeError(
            "Wyrd's SteamCMD installation is incomplete. It was left untouched; repair must be explicit."
        )

    _safe_absolute(install_dir.parent, "SteamCMD parent")
    install_dir.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".steamcmd-stage-", dir=str(install_dir.parent)))
    archive_path = install_dir.parent / f".steamcmd-{uuid.uuid4().hex}.tar.gz"
    try:
        request = urllib.request.Request(
            STEAMCMD_URL,
            headers={"User-Agent": "Wyrd Skyrim Modding Environment"},
        )
        downloaded = 0
        with urllib.request.urlopen(request, timeout=60) as response, archive_path.open("xb") as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                downloaded += len(chunk)
                if downloaded > MAX_STEAMCMD_ARCHIVE_BYTES:
                    raise RuntimeError("SteamCMD download exceeded the expected archive size limit.")
                output.write(chunk)
                if progress_callback:
                    progress_callback(downloaded, "Downloading Valve SteamCMD…")
        if downloaded == 0:
            raise RuntimeError("Valve SteamCMD download was empty.")

        _extract_tar_safely(archive_path, stage)
        staged_executable = stage / "steamcmd.sh"
        staged_binary = stage / "linux32" / "steamcmd"
        if not staged_executable.is_file() or not staged_binary.is_file():
            raise RuntimeError("Valve SteamCMD archive did not contain its expected Linux launcher and binary.")
        staged_executable.chmod(staged_executable.stat().st_mode | 0o111)
        staged_binary.chmod(staged_binary.stat().st_mode | 0o111)
        (stage / ".wyrd-managed.json").write_text(
            json.dumps({
                "managed_by": "Wyrd",
                "purpose": "SteamCMD for Skyrim SE depot downloads",
                "source": STEAMCMD_URL,
                "created": datetime.now(timezone.utc).isoformat(),
            }, indent=2),
            encoding="utf-8",
        )
        stage.rename(install_dir)
        return {
            "ok": True,
            "path": str(install_dir),
            "executable": str(install_dir / "steamcmd.sh"),
            "installed": True,
        }
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    finally:
        archive_path.unlink(missing_ok=True)


def steamcmd_arguments(
    steamcmd_directory: Path,
    username: str,
    target_key: str,
) -> list[str]:
    """Return argv for SteamCMD; only the username is included, never a password."""
    user = username.strip()
    if not user or "\n" in user or "\r" in user:
        raise ValueError("Enter a valid Steam account username.")
    executable = _safe_absolute(steamcmd_directory, "SteamCMD directory") / "steamcmd.sh"
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise RuntimeError(f"SteamCMD is not installed or executable: {executable}")
    target = get_downgrade_target(target_key)

    arguments = [str(executable), "+login", user]
    for depot_id, manifest_id in target.manifests:
        arguments.extend(["+download_depot", STEAM_APP_ID, depot_id, manifest_id])
    arguments.append("+quit")
    return arguments


def _terminal_invocation(script_path: Path) -> tuple[str, list[str]]:
    script = str(script_path)
    candidates = [
        ("konsole", lambda binary: [binary, "--separate", "-e", "/bin/bash", script]),
        ("gnome-terminal", lambda binary: [binary, "--wait", "--", "/bin/bash", script]),
        ("kitty", lambda binary: [binary, "--", "/bin/bash", script]),
        ("alacritty", lambda binary: [binary, "-e", "/bin/bash", script]),
        ("xfce4-terminal", lambda binary: [binary, "--disable-server", "--command", shlex.join(["/bin/bash", script])]),
        ("xterm", lambda binary: [binary, "-e", "/bin/bash", script]),
        ("foot", lambda binary: [binary, "/bin/bash", script]),
        ("x-terminal-emulator", lambda binary: [binary, "-e", "/bin/bash", script]),
    ]
    for name, build in candidates:
        binary = shutil.which(name)
        if binary:
            return name, build(binary)
    raise RuntimeError(
        "No supported desktop terminal was found. Install Konsole, GNOME Terminal, "
        "Kitty, Alacritty, XFCE Terminal, xterm, or another supported terminal."
    )


def start_depot_download_terminal(
    steamcmd_directory: Path,
    session_directory: Path,
    username: str,
    target_key: str,
) -> dict:
    """Open SteamCMD in a terminal so the user authenticates directly with Valve."""
    steamcmd_dir = _safe_absolute(steamcmd_directory, "SteamCMD directory")
    session_dir = _safe_absolute(session_directory, "downgrade session directory")
    session_dir.mkdir(parents=True, exist_ok=True)
    session_dir = _safe_absolute(session_dir, "downgrade session directory")

    arguments = steamcmd_arguments(steamcmd_dir, username, target_key)
    session_id = uuid.uuid4().hex
    script_path = session_dir / f"steamcmd-{target_key}-{session_id}.sh"
    status_path = session_dir / f"steamcmd-{target_key}-{session_id}.status"
    temporary_status = status_path.with_suffix(".status.tmp")
    lock_path = steamcmd_dir / ".wyrd-skyrim-depot-download.lock"

    # SteamCMD overlays depot files in its content cache. Remove only the
    # three Wyrd-managed Skyrim depot directories so stale files from a prior
    # target cannot leak into the next staged game.
    content_root = steamcmd_dir / "linux32" / "steamapps" / "content" / f"app_{STEAM_APP_ID}"
    _safe_absolute(content_root, "SteamCMD Skyrim content directory")
    content_root.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as error:
        raise RuntimeError(
            "A Skyrim SteamCMD download is already active or was interrupted. "
            "Do not start another download until the previous terminal has finished."
        ) from error
    with os.fdopen(descriptor, "w", encoding="utf-8") as lock:
        lock.write(json.dumps({"session": session_id, "target": target_key}))

    try:
        for depot_id in STEAM_DEPOT_IDS:
            depot = content_root / f"depot_{depot_id}"
            _safe_absolute(depot, f"SteamCMD depot {depot_id}")
            if depot.is_symlink():
                raise RuntimeError(f"SteamCMD depot path is a symlink: {depot}")
            if depot.exists():
                if not depot.is_dir():
                    raise RuntimeError(f"SteamCMD depot path is not a directory: {depot}")
                shutil.rmtree(depot)
    except BaseException:
        lock_path.unlink(missing_ok=True)
        raise

    # shlex.join keeps the username and every argument a single shell argument.
    command = shlex.join(arguments)
    script = (
        "#!/usr/bin/env bash\n"
        "set +e\n"
        f"{command}\n"
        "steamcmd_exit=$?\n"
        f"printf '%s\\n' \"$steamcmd_exit\" > {shlex.quote(str(temporary_status))}\n"
        f"mv -- {shlex.quote(str(temporary_status))} {shlex.quote(str(status_path))}\n"
        f"rm -f -- {shlex.quote(str(lock_path))}\n"
        "if [ \"$steamcmd_exit\" -eq 0 ]; then\n"
        "  echo 'SteamCMD finished. Return to Wyrd to verify the downloaded depots.'\n"
        "else\n"
        "  echo \"SteamCMD exited with code $steamcmd_exit. Review the output above.\"\n"
        "fi\n"
        "read -r -p 'Press Enter to close this terminal…' _\n"
        "exit \"$steamcmd_exit\"\n"
    )
    try:
        descriptor = os.open(script_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700)
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(script)
        terminal_name, command_line = _terminal_invocation(script_path)
        process = subprocess.Popen(
            command_line,
            cwd=str(steamcmd_dir),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except (OSError, RuntimeError) as error:
        script_path.unlink(missing_ok=True)
        lock_path.unlink(missing_ok=True)
        if isinstance(error, RuntimeError):
            raise
        raise RuntimeError(f"Could not open {terminal_name}: {error}") from error

    return {
        "ok": True,
        "terminal": terminal_name,
        "terminal_pid": process.pid,
        "script_path": str(script_path),
        "status_path": str(status_path),
        "download_directory": str(content_root),
        "lock_path": str(lock_path),
        "target_version": get_downgrade_target(target_key).executable_version,
        "message": (
            "SteamCMD opened in a separate terminal. Enter your password and Steam Guard "
            "details there; Wyrd does not collect them."
        ),
    }


def inspect_depot_download(
    steamcmd_directory: Path,
    target_key: str,
    status_path: Path | None = None,
) -> dict:
    """Inspect SteamCMD's result and return the depot folders needed for staging."""
    steamcmd_dir = _safe_absolute(steamcmd_directory, "SteamCMD directory")
    target = get_downgrade_target(target_key)
    content_root = steamcmd_dir / "linux32" / "steamapps" / "content" / f"app_{STEAM_APP_ID}"
    try:
        _safe_absolute(content_root, "SteamCMD Skyrim content directory")
    except RuntimeError as error:
        return {"ok": False, "state": "failed", "message": str(error)}
    depot_directories = {
        depot_id: content_root / f"depot_{depot_id}"
        for depot_id in STEAM_DEPOT_IDS
    }

    exit_code = None
    lock_path = steamcmd_dir / ".wyrd-skyrim-depot-download.lock"
    if lock_path.is_symlink():
        return {"ok": False, "state": "failed", "message": "SteamCMD download lock is a symlink."}
    if status_path is not None:
        try:
            status_file = _safe_absolute(Path(status_path), "SteamCMD status file")
        except RuntimeError as error:
            return {"ok": False, "state": "failed", "message": str(error)}
        if status_file.is_symlink():
            return {"ok": False, "state": "failed", "message": "SteamCMD status file is a symlink."}
        if not status_file.is_file():
            return {
                "ok": False,
                "state": "running" if lock_path.is_file() else "not_ready",
                "message": (
                    "Waiting for SteamCMD to finish in its terminal."
                    if lock_path.is_file() else "No completed SteamCMD session was found."
                ),
            }
        try:
            exit_code = int(status_file.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return {"ok": False, "state": "failed", "message": "SteamCMD status file is unreadable."}
        if exit_code != 0:
            return {
                "ok": False,
                "state": "failed",
                "exit_code": exit_code,
                "message": f"SteamCMD exited with code {exit_code}. Review its terminal output.",
            }
        if lock_path.exists():
            return {
                "ok": False,
                "state": "running",
                "message": "SteamCMD finished its command and is closing the terminal session.",
            }

    missing = []
    for depot_id, path in depot_directories.items():
        try:
            _safe_absolute(path, f"SteamCMD depot {depot_id}")
        except RuntimeError as error:
            return {"ok": False, "state": "failed", "message": str(error)}
        if path.is_symlink():
            return {"ok": False, "state": "failed", "message": f"SteamCMD depot {depot_id} is a symlink."}
        if not path.is_dir():
            missing.append(depot_id)
            continue
        entries = list(path.rglob("*"))
        if any(item.is_symlink() for item in entries):
            return {"ok": False, "state": "failed", "message": f"SteamCMD depot {depot_id} contains symlinks."}
        if not any(item.is_file() for item in entries):
            missing.append(depot_id)
    if missing:
        return {
            "ok": False,
            "state": "incomplete" if exit_code == 0 else "not_ready",
            "missing_depots": missing,
            "message": "SteamCMD has not produced every required depot directory.",
        }

    return {
        "ok": True,
        "state": "complete",
        "target_version": target.executable_version,
        "depot_directories": {key: str(value) for key, value in depot_directories.items()},
        "message": f"All depot directories for Skyrim {target.executable_version} are present.",
    }
