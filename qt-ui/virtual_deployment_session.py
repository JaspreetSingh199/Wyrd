"""Session-owned FUSE overlay supervisor for Wyrd's Skyrim launch path.

The outer worker owns the FUSE mount. A nested private mount namespace binds
that view over the original game path, then execs the caller's existing Proton
command. The outer worker keeps the overlay alive until the final live process
leaves the nested namespace.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path, PurePosixPath
from typing import Mapping, Sequence

from virtual_deployment import (
    VirtualDeploymentError,
    _live_pids_in_mount_namespace,
    _mount_namespace_identity,
    _safe_directory,
    _wait_for_mount_namespace_exit,
    build_fuse_overlay_command,
    inspect_virtual_deployment_backend,
)


class VirtualDeploymentSessionError(RuntimeError):
    """A virtual deployment session stopped at a safety boundary."""


def _tool_paths(backend: Mapping) -> dict[str, str]:
    required = ("fuse_overlayfs", "fusermount", "unshare", "mount", "umount")
    values = {}
    for name in required:
        value = backend.get(name)
        if not isinstance(value, str) or not value or not Path(value).is_file():
            raise VirtualDeploymentSessionError(f"Required virtual-deployment tool is unavailable: {name}.")
        values[name] = value
    return values


def validate_launch_environment(environment: Mapping[str, str], expected_prefix: Path | str) -> None:
    """Require the exact established Skyrim SteamCompat launch context."""
    for key in ("SteamAppId", "SteamGameId", "STEAM_COMPAT_APP_ID"):
        if environment.get(key) != "489830":
            raise VirtualDeploymentSessionError(f"Launch environment is missing the expected {key}=489830 value.")
    marker = environment.get("WYRD_LAUNCHED")
    token = environment.get("WYRD_LAUNCH_ID")
    if marker != "1" or not token or "\x00" in token or "\n" in token:
        raise VirtualDeploymentSessionError("Wyrd's unique launch marker is missing or invalid.")
    supplied_prefix = environment.get("STEAM_COMPAT_DATA_PATH")
    if not supplied_prefix:
        raise VirtualDeploymentSessionError("STEAM_COMPAT_DATA_PATH is missing from the launch environment.")
    prefix = _safe_directory(expected_prefix, "Expected Skyrim Steam prefix")
    actual = _safe_directory(supplied_prefix, "STEAM_COMPAT_DATA_PATH")
    if actual != prefix:
        raise VirtualDeploymentSessionError(
            "The launch environment does not point to Skyrim's verified AppID 489830 prefix."
        )


def _atomic_json(path: Path, payload: dict) -> None:
    if path.is_symlink():
        raise VirtualDeploymentSessionError(f"Refusing to write through a symlink: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(temporary, flags, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def create_virtual_session_config(
    storage_root: Path | str,
    game_path: Path | str,
    layers_low_to_high: Sequence[Path | str],
    command: Sequence[str],
    working_directory: Path | str,
    expected_prefix: Path | str,
    *,
    backend: Mapping | None = None,
    expected_executable: str = "SkyrimSE.exe",
    required_overlay_files: Mapping[str, str] | None = None,
    enb_runtime_config_writeback: Mapping | None = None,
) -> dict:
    """Create a fresh, disposable OverlayFS upper/work/mount for one launch.

    Immutable lower payloads (for example, verified SKSE extraction) live
    outside this session. Writable and mounted paths are unique to this
    launch and are removed after all processes leave its private namespace.
    """
    game = _safe_directory(game_path, "Physical Skyrim game directory")
    layers = [_safe_directory(path, "Virtual mod layer") for path in layers_low_to_high]
    # An empty layer list is a valid base-only per-launch overlay when SKSE is disabled.
    cwd = _safe_directory(working_directory, "MO2 working directory")
    prefix = _safe_directory(expected_prefix, "Expected Skyrim Steam prefix")
    if not isinstance(expected_executable, str) or not expected_executable or Path(expected_executable).name != expected_executable:
        raise VirtualDeploymentSessionError("The expected game executable must be a simple file name.")
    if not (game / expected_executable).is_file() or (game / expected_executable).is_symlink():
        raise VirtualDeploymentSessionError(f"The expected game executable is missing or unsafe: {expected_executable}.")

    required_files = {}
    for relative, expected_sha256 in dict(required_overlay_files or {}).items():
        if not isinstance(relative, str) or not relative:
            raise VirtualDeploymentSessionError("A required virtual-overlay file path is invalid.")
        relative_path = PurePosixPath(relative)
        if (
            relative_path.is_absolute()
            or relative_path.as_posix() != relative
            or "\\" in relative
            or ":" in relative
            or any(part in {"", ".", ".."} for part in relative_path.parts)
        ):
            raise VirtualDeploymentSessionError(f"Unsafe required virtual-overlay path: {relative!r}.")
        if (
            not isinstance(expected_sha256, str)
            or len(expected_sha256) != 64
            or any(character not in "0123456789abcdef" for character in expected_sha256)
        ):
            raise VirtualDeploymentSessionError(f"Invalid expected SHA-256 for virtual-overlay file: {relative}.")
        required_files[relative] = expected_sha256

    runtime_writeback = None
    if enb_runtime_config_writeback is not None:
        package_id = enb_runtime_config_writeback.get("package_id")
        paths = enb_runtime_config_writeback.get("paths")
        if (
            not isinstance(package_id, str)
            or len(package_id) != 32
            or any(character not in "0123456789abcdef" for character in package_id)
            or not isinstance(paths, (list, tuple))
            or not paths
        ):
            raise VirtualDeploymentSessionError("The ENB runtime configuration writeback record is invalid.")
        from enb_manager import ENB_GENERATED_CONFIG_PATHS, _safe_relative
        allowed_runtime_paths = {item.casefold() for item in ENB_GENERATED_CONFIG_PATHS}
        checked_paths = []
        for raw in paths:
            try:
                relative = _safe_relative(raw)
            except Exception as error:
                raise VirtualDeploymentSessionError(
                    f"Unsafe ENB runtime configuration writeback path: {raw!r}"
                ) from error
            if (
                relative.casefold() not in allowed_runtime_paths
                or relative not in required_files
                or relative in checked_paths
            ):
                raise VirtualDeploymentSessionError(
                    f"ENB runtime configuration writeback path is not an allowlisted required overlay file: {relative}"
                )
            checked_paths.append(relative)
        runtime_writeback = {"package_id": package_id, "paths": checked_paths}

    args = [str(item) for item in command]
    if not args or not args[0] or any("\x00" in item for item in args):
        raise VirtualDeploymentSessionError("The Proton launch command is empty or contains an invalid argument.")
    executable = Path(args[0]).expanduser()
    try:
        resolved_executable = executable.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise VirtualDeploymentSessionError(
            f"The selected Proton launcher is missing, unsafe, or not executable; it cannot be resolved safely: {error}"
        ) from error
    if not resolved_executable.is_file() or not os.access(resolved_executable, os.X_OK):
        raise VirtualDeploymentSessionError("The selected Proton launcher is missing, unsafe, or not executable.")

    root = Path(storage_root).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    root = _safe_directory(root, "Wyrd virtual-deployment storage")
    game_key = hashlib.sha256(str(game).encode("utf-8")).hexdigest()[:24]
    game_store = root / "games" / game_key
    runs = game_store / "sessions"
    for directory in (game_store, runs):
        if directory.exists() and directory.is_symlink():
            raise VirtualDeploymentSessionError(f"Virtual-deployment storage contains a symlink: {directory}")
        directory.mkdir(parents=True, exist_ok=True)
        _safe_directory(directory, "Virtual-deployment storage directory")

    # Hold the preparation lock from stale-session recovery until the complete
    # launch config is committed. A second Wyrd process cannot reap a session
    # directory that is still being prepared.
    prepare_lock_fd = _acquire_session_lock(game_store / "prepare.lock")
    session_root: Path | None = None
    try:
        recovery = recover_stale_virtual_deployment_sessions(root, game)
        if not recovery.get("ok"):
            raise VirtualDeploymentSessionError(
                recovery.get("message", "A previous Wyrd virtual-deployment session could not be recovered safely.")
            )

        session_id = uuid.uuid4().hex
        session_root = runs / session_id
        session_root.mkdir(mode=0o700)
        upper = session_root / "upper"
        work = session_root / "work"
        mount_point = session_root / "mount"
        for directory in (upper, work, mount_point):
            directory.mkdir(mode=0o700)
        config_path = session_root / "session.json"
        ready_path = session_root / "namespace-ready.json"
        fuse_log = session_root / "fuse-overlayfs.log"
        fuse_process_path = session_root / "fuse-process.json"
        supervisor_process_path = session_root / "supervisor-process.json"
        lock_path = game_store / "active-session.lock"

        selected_backend = dict(backend or inspect_virtual_deployment_backend())
        if not selected_backend.get("available", selected_backend.get("ok", False)):
            raise VirtualDeploymentSessionError(
                selected_backend.get("message", "Rootless FUSE prerequisites are unavailable.")
            )
        tools = _tool_paths(selected_backend)
        overlay_command = build_fuse_overlay_command(
            game, layers, upper, work, mount_point,
            fuse_overlayfs=tools["fuse_overlayfs"],
        )
        config = {
            "schema": 2,
            "managed_by": "Wyrd-VirtualDeploymentSession",
            "session_id": session_id,
            "game_path": str(game),
            "layers_low_to_high": [str(item) for item in layers],
            "upper_dir": str(upper),
            "work_dir": str(work),
            "mount_point": str(mount_point),
            "working_directory": str(cwd),
            "expected_prefix": str(prefix),
            "expected_executable": expected_executable,
            "required_overlay_files": required_files,
            "enb_runtime_config_writeback": runtime_writeback,
            "command": args,
            "tools": tools,
            "ready_path": str(ready_path),
            "fuse_log": str(fuse_log),
            "fuse_process_path": str(fuse_process_path),
            "supervisor_process_path": str(supervisor_process_path),
            "config_path": str(config_path),
            "lock_path": str(lock_path),
            "session_root": str(session_root),
            "overlay_command": overlay_command,
        }
        _atomic_json(config_path, config)
        return {"config": config, "config_path": config_path, "session_root": session_root}
    except BaseException:
        if session_root is not None and session_root.exists() and not session_root.is_symlink():
            shutil.rmtree(session_root, ignore_errors=True)
        raise
    finally:
        os.close(prepare_lock_fd)


def build_session_supervisor_command(
    config_path: Path | str,
    *,
    unshare: str | None = None,
    python_executable: str = sys.executable,
) -> list[str]:
    """Build the outer user+mount namespace command for a launch supervisor."""
    config = Path(config_path).expanduser()
    if config.is_symlink() or not config.is_file():
        raise VirtualDeploymentSessionError("Virtual-deployment session config is missing or unsafe.")
    unshare_path = unshare or shutil.which("unshare")
    if not unshare_path or not Path(unshare_path).is_file():
        raise VirtualDeploymentSessionError("The unshare command is unavailable.")
    return [
        str(unshare_path), "--user", "--map-root-user", "--mount",
        "--propagation", "private", "--",
        python_executable, str(Path(__file__).resolve()),
        "--session-worker", str(config.resolve(strict=True)),
    ]


def start_virtual_deployment_session(
    config_path: Path | str,
    environment: Mapping[str, str],
    *,
    working_directory: Path | str,
    stdout=None,
    stderr=subprocess.STDOUT,
) -> subprocess.Popen:
    """Start the outer session supervisor as a detached Wyrd launch process."""
    config_file = Path(config_path).expanduser()
    if config_file.is_symlink() or not config_file.is_file():
        raise VirtualDeploymentSessionError("Virtual-deployment session config is missing or unsafe.")
    config = json.loads(config_file.read_text(encoding="utf-8"))
    validate_launch_environment(environment, config["expected_prefix"])
    cwd = _safe_directory(working_directory, "Supervisor working directory")
    backend = inspect_virtual_deployment_backend()
    if not backend.get("available"):
        raise VirtualDeploymentSessionError(backend.get("message", "Rootless FUSE prerequisites are unavailable."))
    command = build_session_supervisor_command(
        config_file, unshare=backend["unshare"],
    )
    return subprocess.Popen(
        command, cwd=str(cwd), env=dict(environment),
        stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
        start_new_session=True,
    )


def _load_config(path: Path | str) -> dict:
    config_path = Path(path).expanduser()
    if config_path.is_symlink() or not config_path.is_file():
        raise VirtualDeploymentSessionError("Virtual-deployment session config is missing or unsafe.")
    payload = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("schema") not in {1, 2}:
        raise VirtualDeploymentSessionError("Virtual-deployment session config has an unsupported schema.")
    return payload


def _acquire_session_lock(path: Path) -> int:
    if path.is_symlink():
        raise VirtualDeploymentSessionError("Virtual-deployment session lock is a symlink.")
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as error:
        os.close(descriptor)
        raise VirtualDeploymentSessionError(
            "A virtual Skyrim session is already active for this installation."
        ) from error
    return descriptor


def _proc_snapshot(pid: int) -> dict | None:
    """Read a process identity; distinguish absent PIDs from unreadable live ones."""
    root = Path("/proc") / str(pid)
    try:
        if root.is_symlink() or not root.exists() or not root.is_dir():
            return None
        info = root.stat()
        if info.st_uid != os.getuid():
            return {"pid": pid, "unreadable": True}
        stat_text = (root / "stat").read_text(encoding="utf-8", errors="replace")
        fields = stat_text[stat_text.rfind(")") + 2:].split()
        if len(fields) <= 19:
            return {"pid": pid, "unreadable": True}
        state = fields[0]
        start_time = int(fields[19])
        raw_command = (root / "cmdline").read_bytes()
        argv = [
            item.decode("utf-8", errors="replace")
            for item in raw_command.split(bytes([0])) if item
        ]
        return {
            "pid": pid,
            "state": state,
            "start_time": start_time,
            "argv": argv,
            "unreadable": False,
        }
    except FileNotFoundError:
        return None
    except (OSError, ValueError, IndexError):
        return {"pid": pid, "unreadable": True}


def _wait_for_recorded_process_exit(
    pid: int,
    start_time: int,
    expected_argv: Sequence[Sequence[str]],
    *,
    timeout: float,
    poll_interval: float = 0.05,
) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = _proc_snapshot(pid)
        if current is None or current.get("state") in {"Z", "X"}:
            return True
        if current.get("unreadable"):
            time.sleep(poll_interval)
            continue
        if current["start_time"] != start_time:
            return True
        if current["argv"] not in expected_argv:
            # Same process identity but an unexpected command: do not claim it
            # exited. The session must remain for manual inspection.
            time.sleep(poll_interval)
            continue
        time.sleep(poll_interval)
    return False


def _signal_recorded_fuse_process(pid: int, start_time: int, expected_argv: Sequence[Sequence[str]], signum: int) -> bool:
    """Signal only a process pinned by a pidfd and the recorded session identity."""
    pidfd_open = getattr(os, "pidfd_open", None)
    pidfd_send_signal = getattr(signal, "pidfd_send_signal", None)
    if pidfd_open is None or pidfd_send_signal is None:
        raise VirtualDeploymentSessionError(
            "This Linux/Python runtime lacks pidfd signalling; Wyrd refuses to risk signalling a reused PID."
        )
    try:
        descriptor = pidfd_open(pid, 0)
    except ProcessLookupError:
        return True
    except OSError as error:
        raise VirtualDeploymentSessionError(f"Could not safely open a pidfd for the orphan FUSE worker: {error}") from error
    try:
        current = _proc_snapshot(pid)
        if current is None or current.get("state") in {"Z", "X"}:
            return True
        if current.get("unreadable"):
            raise VirtualDeploymentSessionError("The recorded FUSE process identity is not readable; refusing to signal it.")
        if current["start_time"] != start_time:
            # PID has been reused; pidfd still refers to the new process, but it
            # is deliberately left untouched.
            return True
        if current["argv"] not in expected_argv:
            raise VirtualDeploymentSessionError(
                "The recorded FUSE PID is still alive but its command no longer matches this Wyrd session."
            )
        try:
            pidfd_send_signal(descriptor, signum)
        except ProcessLookupError:
            return True
        return True
    finally:
        os.close(descriptor)


def _terminate_recorded_fuse_process(record: Mapping, config: Mapping) -> bool:
    """Stop only the exact Wyrd FUSE worker recorded for this session."""
    try:
        pid = int(record["pid"])
        start_time = int(record["start_time"])
        worker_argv = [str(item) for item in record["worker_argv"]]
        fuse_argv = [str(item) for item in record["fuse_argv"]]
        session_id = str(config["session_id"])
        config_path = Path(config["config_path"]).resolve(strict=True)
        expected_worker_argv = [
            sys.executable, str(Path(__file__).resolve()),
            "--fuse-worker", str(config_path),
        ]
        expected_fuse_argv = [str(item) for item in config["overlay_command"]]
        if record.get("session_id") != session_id:
            raise VirtualDeploymentSessionError("The orphan FUSE record belongs to another session.")
        if worker_argv != expected_worker_argv or fuse_argv != expected_fuse_argv:
            raise VirtualDeploymentSessionError("The orphan FUSE record does not match the commands in its session config.")
    except (KeyError, TypeError, ValueError, OSError) as error:
        raise VirtualDeploymentSessionError(f"The orphan FUSE process record is invalid: {error}") from error

    expected_argv = (worker_argv, fuse_argv)
    current = _proc_snapshot(pid)
    if current is None or current.get("state") in {"Z", "X"}:
        return True
    if current.get("unreadable"):
        raise VirtualDeploymentSessionError("The orphan FUSE process identity cannot be read; session files were retained.")
    if current["start_time"] != start_time:
        # PID reuse: the recorded worker has exited. Do not signal this PID.
        return True
    if current["argv"] not in expected_argv:
        raise VirtualDeploymentSessionError(
            "The recorded FUSE PID is still alive but no longer matches its session command; refusing cleanup."
        )

    _signal_recorded_fuse_process(pid, start_time, expected_argv, signal.SIGTERM)
    if _wait_for_recorded_process_exit(pid, start_time, expected_argv, timeout=2.0):
        return True
    _signal_recorded_fuse_process(pid, start_time, expected_argv, signal.SIGKILL)
    return _wait_for_recorded_process_exit(pid, start_time, expected_argv, timeout=3.0)

def _find_orphan_fuse_processes(config: Mapping) -> list[dict]:
    """Find pre-recording/legacy FUSE workers by their unique session mount path."""
    expected_fuse = [str(item) for item in config.get("overlay_command", [])]
    if not expected_fuse:
        return []
    expected_worker = [
        sys.executable, str(Path(__file__).resolve()),
        "--fuse-worker", str(Path(config.get("config_path") or (Path(config["session_root"]) / "session.json")).resolve(strict=False)),
    ]
    found = []
    try:
        entries = list(Path("/proc").iterdir())
    except OSError:
        return []
    for entry in entries:
        if not entry.name.isdigit() or entry.is_symlink():
            continue
        snapshot = _proc_snapshot(int(entry.name))
        if snapshot and not snapshot.get("unreadable") and snapshot.get("state") not in {"Z", "X"} and tuple(snapshot["argv"]) in {
            tuple(expected_fuse), tuple(expected_worker)
        }:
            found.append({
                "pid": snapshot["pid"],
                "start_time": snapshot["start_time"],
                "worker_argv": expected_worker,
                "fuse_argv": expected_fuse,
                "session_id": config.get("session_id"),
            })
    return found


def _recover_one_session(session_root: Path, game: Path, runs_root: Path) -> dict:
    """Remove one inactive/crashed session after proving no game process still uses it."""
    if session_root.is_symlink() or not session_root.is_dir():
        raise VirtualDeploymentSessionError(f"A stale session entry is unsafe: {session_root.name}.")
    safe_root = _safe_directory(session_root, "Stale virtual-deployment session")
    safe_runs = _safe_directory(runs_root, "Virtual-deployment sessions directory")
    if safe_root.parent != safe_runs:
        raise VirtualDeploymentSessionError("A stale session resolves outside Wyrd's session directory.")

    config_path = safe_root / "session.json"
    if config_path.is_symlink():
        raise VirtualDeploymentSessionError(f"A stale session config is a symlink: {session_root.name}.")
    if not config_path.is_file():
        # No supervisor can start without a config. This is an interrupted
        # config-creation directory, not a mounted game session.
        shutil.rmtree(safe_root)
        return {"session_id": session_root.name, "removed": True, "reason": "incomplete-config"}

    config = _load_config(config_path)
    if Path(config.get("game_path", "")).resolve(strict=True) != game:
        raise VirtualDeploymentSessionError("A stale session config belongs to a different Skyrim directory.")
    if Path(config.get("session_root", "")).resolve(strict=True) != safe_root:
        raise VirtualDeploymentSessionError("A stale session config points outside its own session directory.")
    if config.get("session_id") not in {None, safe_root.name}:
        raise VirtualDeploymentSessionError("A stale session identifier does not match its directory.")
    if config.get("managed_by") not in {None, "Wyrd-VirtualDeploymentSession"}:
        raise VirtualDeploymentSessionError("A stale session is not identified as Wyrd-owned.")
    # Schema-1 sessions from earlier Wyrd builds did not persist these fields.
    # Derive them only from the already-verified per-game session directory.
    config.setdefault("session_id", safe_root.name)
    config.setdefault("managed_by", "Wyrd-VirtualDeploymentSession")
    config.setdefault("config_path", str(config_path.resolve(strict=True)))

    ready_path = Path(config.get("ready_path", safe_root / "namespace-ready.json"))
    if ready_path.is_symlink():
        raise VirtualDeploymentSessionError("A stale session readiness record is a symlink.")
    if ready_path.is_file():
        try:
            ready = json.loads(ready_path.read_text(encoding="utf-8"))
            identity = (int(ready["namespace_device"]), int(ready["namespace_inode"]))
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise VirtualDeploymentSessionError(f"A stale session readiness record is invalid: {error}") from error
        live_pids = _live_pids_in_mount_namespace(identity)
        if live_pids:
            # The old game/MO2 still has this namespace. Never kill a live
            # game process merely to make a new launch succeed.
            preview = ", ".join(str(pid) for pid in live_pids[:8])
            raise VirtualDeploymentSessionError(
                "A previous Wyrd overlay still has live MO2/game processes "
                f"(PID(s): {preview}). Close that session normally before launching again."
            )

    record_path = Path(config.get("fuse_process_path", safe_root / "fuse-process.json"))
    if record_path.is_symlink():
        raise VirtualDeploymentSessionError("A stale session FUSE process record is a symlink.")
    records = []
    if record_path.is_file():
        try:
            record = json.loads(record_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise VirtualDeploymentSessionError(f"A stale session FUSE record is invalid: {error}") from error
        if not isinstance(record, dict):
            raise VirtualDeploymentSessionError("A stale session FUSE record is not an object.")
        records.append(record)
    else:
        records.extend(_find_orphan_fuse_processes(config))

    for record in records:
        if not _terminate_recorded_fuse_process(record, config):
            raise VirtualDeploymentSessionError(
                "An orphaned FUSE overlay process could not be stopped safely; session files were retained."
            )

    mount_point = Path(config.get("mount_point", ""))
    if mount_point.is_symlink():
        raise VirtualDeploymentSessionError("A stale session mount point is a symlink.")
    if mount_point.exists() and os.path.ismount(mount_point):
        tools = config.get("tools", {})
        fusermount = tools.get("fusermount")
        if not isinstance(fusermount, str) or not Path(fusermount).is_file():
            raise VirtualDeploymentSessionError("A stale mounted overlay has no verified fusermount executable.")
        unmount = subprocess.run(
            [fusermount, "-u", str(mount_point)],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=10, check=False,
        )
        if unmount.returncode != 0 and os.path.ismount(mount_point):
            detail = (unmount.stderr or unmount.stdout or "fusermount returned non-zero").strip()
            raise VirtualDeploymentSessionError("Could not unmount a stale overlay: " + detail[-600:])
    if mount_point.exists() and os.path.ismount(mount_point):
        raise VirtualDeploymentSessionError("A stale overlay is still mounted; session files were retained.")

    # The game or Wyrd may have crashed before normal session cleanup. Once
    # every recorded namespace user is gone and the FUSE mount is unmounted,
    # salvage ENB's explicitly allowlisted runtime config files from the
    # disposable upper before deleting it. Any verification/writeback failure
    # deliberately aborts recovery and retains the entire old session.
    _persist_session_enb_runtime_configs(config)

    shutil.rmtree(safe_root)
    return {"session_id": safe_root.name, "removed": True, "reason": "stale-session-recovered"}


def recover_stale_virtual_deployment_sessions(
    storage_root: Path | str,
    game_path: Path | str,
) -> dict:
    """Before every new Wyrd launch, reap abandoned per-launch overlays safely."""
    lock_fd = None
    try:
        game = _safe_directory(game_path, "Physical Skyrim game directory")
        root_path = Path(storage_root).expanduser()
        if not root_path.exists():
            return {"ok": True, "recovered": [], "message": "No previous virtual-deployment storage exists."}
        root = _safe_directory(root_path, "Wyrd virtual-deployment storage")
        game_key = hashlib.sha256(str(game).encode("utf-8")).hexdigest()[:24]
        game_store = root / "games" / game_key
        runs_root = game_store / "sessions"
        if not game_store.exists():
            return {"ok": True, "recovered": [], "message": "No previous virtual-deployment sessions exist."}
        if game_store.is_symlink() or not game_store.is_dir():
            raise VirtualDeploymentSessionError("The per-game virtual-deployment store is unsafe.")
        if not runs_root.exists():
            return {"ok": True, "recovered": [], "message": "No previous virtual-deployment sessions exist."}
        runs_root = _safe_directory(runs_root, "Virtual-deployment sessions directory")
        lock_fd = _acquire_session_lock(game_store / "active-session.lock")
        recovered = []
        for entry in sorted(runs_root.iterdir(), key=lambda item: item.name):
            recovered.append(_recover_one_session(entry, game, runs_root))
        return {
            "ok": True,
            "recovered": recovered,
            "message": (
                f"Recovered {len(recovered)} abandoned Wyrd overlay session(s)."
                if recovered else "No abandoned Wyrd overlay sessions were found."
            ),
        }
    except Exception as error:
        message = str(error)
        if "already active" in message.lower():
            message = (
                "A Wyrd overlay session is still active for this Skyrim installation. "
                "Close MO2 and Skyrim normally before starting another launch."
            )
        return {"ok": False, "recovered": [], "message": message}
    finally:
        if lock_fd is not None:
            os.close(lock_fd)


def _run_fuse_worker(config_path: Path | str) -> int:
    """Record this worker's PID before exec so a later Wyrd launch can reap it."""
    config_file = Path(config_path).expanduser().resolve(strict=True)
    config = _load_config(config_file)
    command = config.get("overlay_command")
    if not isinstance(command, list) or not command or not all(isinstance(item, str) for item in command):
        raise VirtualDeploymentSessionError("The FUSE worker command is invalid.")
    record_path = Path(config["fuse_process_path"])
    if record_path.is_symlink():
        raise VirtualDeploymentSessionError("The FUSE worker record path is a symlink.")
    snapshot = _proc_snapshot(os.getpid())
    if snapshot is None:
        raise VirtualDeploymentSessionError("Could not record the FUSE worker's process identity.")
    worker_argv = [
        sys.executable, str(Path(__file__).resolve()),
        "--fuse-worker", str(config_file),
    ]
    _atomic_json(record_path, {
        "schema": 1,
        "session_id": config.get("session_id"),
        "pid": os.getpid(),
        "start_time": snapshot["start_time"],
        "worker_argv": worker_argv,
        "fuse_argv": [str(item) for item in command],
    })
    os.execvpe(command[0], command, os.environ.copy())
    return 127


def _wait_for_fuse_mount(process: subprocess.Popen, mount_point: Path, expected_executable: str, timeout: float = 12.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise VirtualDeploymentSessionError("fuse-overlayfs exited before the virtual game view mounted.")
        try:
            if os.path.ismount(mount_point) and (mount_point / expected_executable).is_file():
                return
        except OSError:
            pass
        time.sleep(0.05)
    raise VirtualDeploymentSessionError("Timed out waiting for the FUSE virtual game view to mount.")


def _write_namespace_ready(
    path: Path,
    identity: tuple[int, int],
    verified_overlay_files: Mapping[str, str] | None = None,
) -> None:
    _atomic_json(path, {
        "namespace_device": identity[0],
        "namespace_inode": identity[1],
        "verified_overlay_files": dict(verified_overlay_files or {}),
    })


def _verify_required_overlay_files(game: Path, required_files: Mapping[str, str]) -> dict[str, str]:
    """Verify each expected SKSE file is visible at the bound game path."""
    if not isinstance(required_files, Mapping):
        raise VirtualDeploymentSessionError("The required virtual-overlay file inventory is invalid.")
    verified = {}
    for relative, expected_sha256 in sorted(required_files.items()):
        if not isinstance(relative, str) or not relative:
            raise VirtualDeploymentSessionError("A required virtual-overlay file path is invalid.")
        relative_path = PurePosixPath(relative)
        if (
            relative_path.is_absolute()
            or relative_path.as_posix() != relative
            or "\\" in relative
            or ":" in relative
            or any(part in {"", ".", ".."} for part in relative_path.parts)
        ):
            raise VirtualDeploymentSessionError(f"Unsafe required virtual-overlay path: {relative!r}.")
        if (
            not isinstance(expected_sha256, str)
            or len(expected_sha256) != 64
            or any(character not in "0123456789abcdef" for character in expected_sha256)
        ):
            raise VirtualDeploymentSessionError(f"Invalid expected SHA-256 for virtual-overlay file: {relative}.")
        target = game.joinpath(*relative_path.parts)
        if target.is_symlink() or not target.is_file():
            raise VirtualDeploymentSessionError(
                f"The private Skyrim overlay does not expose the required file to MO2: {relative}."
            )
        try:
            target.resolve(strict=True).relative_to(game.resolve(strict=True))
        except (OSError, RuntimeError, ValueError) as error:
            raise VirtualDeploymentSessionError(
                f"The required virtual-overlay file resolves outside Skyrim: {relative}."
            ) from error
        digest = hashlib.sha256()
        with target.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        actual_sha256 = digest.hexdigest()
        if actual_sha256 != expected_sha256:
            raise VirtualDeploymentSessionError(
                f"The private Skyrim overlay exposes unexpected contents for {relative}."
            )
        verified[relative] = actual_sha256
    return verified


def _run_exec_worker(config_path: Path | str) -> int:
    """Bind the merged game view at its original path, then exec Proton in-place."""
    config = _load_config(config_path)
    game = _safe_directory(config["game_path"], "Physical Skyrim game directory")
    merged = _safe_directory(config["mount_point"], "Merged virtual game view")
    ready = Path(config["ready_path"])
    tools = _tool_paths(config["tools"])
    executable = config["expected_executable"]
    if not os.path.ismount(merged):
        raise VirtualDeploymentSessionError("The inherited FUSE game view is not mounted in the child namespace.")
    result = subprocess.run(
        [tools["mount"], "--bind", str(merged), str(game)],
        stdin=subprocess.DEVNULL, capture_output=True, text=True,
        timeout=8, check=False,
    )
    if result.returncode != 0 or not os.path.ismount(game):
        detail = (result.stderr or result.stdout or "bind mount failed").strip()
        raise VirtualDeploymentSessionError("Could not bind the virtual view over Skyrim's original path: " + detail[-800:])
    if not (game / executable).is_file():
        raise VirtualDeploymentSessionError("The bound game path does not contain the expected Skyrim executable.")

    # Verify the actual files visible through the private game-path bind mount
    # before starting Proton/MO2. This catches a mounted overlay whose SKSE
    # loader/runtime payload is not visible at the path MO2 resolves via Z:.
    required_files = config.get("required_overlay_files", {})
    verified_overlay_files = _verify_required_overlay_files(game, required_files)

    identity = _mount_namespace_identity(os.getpid())
    if identity is None:
        raise VirtualDeploymentSessionError("Could not identify the private game mount namespace.")
    if ready.exists() and ready.is_symlink():
        raise VirtualDeploymentSessionError("The namespace readiness path is a symlink.")
    _write_namespace_ready(ready, identity, verified_overlay_files)
    command = config.get("command")
    if not isinstance(command, list) or not command or not all(isinstance(item, str) for item in command):
        raise VirtualDeploymentSessionError("The configured Proton command is invalid.")
    os.execvpe(command[0], command, os.environ.copy())
    return 127


def _persist_session_enb_runtime_configs(config: Mapping) -> list[str]:
    """Persist only the four ENB manager-approved config paths from a finished upper."""
    specification = config.get("enb_runtime_config_writeback")
    if specification is None:
        return []
    if not isinstance(specification, Mapping):
        raise VirtualDeploymentSessionError("The ENB runtime configuration writeback record is invalid.")
    package_id = specification.get("package_id")
    paths = specification.get("paths")
    if (
        not isinstance(package_id, str)
        or len(package_id) != 32
        or any(character not in "0123456789abcdef" for character in package_id)
        or not isinstance(paths, list)
    ):
        raise VirtualDeploymentSessionError("The ENB runtime configuration writeback record is invalid.")
    from enb_manager import ENB_GENERATED_CONFIG_PATHS, _safe_relative
    from enb_virtual_layer import persist_enb_runtime_config_snapshot

    allowed = {item.casefold() for item in ENB_GENERATED_CONFIG_PATHS}
    game = _safe_directory(config["game_path"], "ENB runtime config game directory")
    session_root = _safe_directory(config["session_root"], "ENB runtime config session directory")
    upper = _safe_directory(config["upper_dir"], "ENB runtime config session upper")
    try:
        upper.relative_to(session_root)
    except ValueError as error:
        raise VirtualDeploymentSessionError("The ENB runtime config upper is outside its session directory.") from error

    persisted = []
    seen = set()
    for raw in paths:
        try:
            relative = _safe_relative(raw)
        except Exception as error:
            raise VirtualDeploymentSessionError(
                f"Unsafe ENB runtime configuration writeback path: {raw!r}"
            ) from error
        if relative.casefold() not in allowed or relative in seen:
            raise VirtualDeploymentSessionError(
                f"ENB runtime configuration writeback path is not allowlisted: {relative}"
            )
        seen.add(relative)
        source = upper.joinpath(*PurePosixPath(relative).parts)
        cursor = upper
        for part in PurePosixPath(relative).parts:
            cursor = cursor / part
            if cursor.is_symlink():
                raise VirtualDeploymentSessionError(
                    f"ENB runtime configuration upper contains a symlink: {relative}"
                )
        if not source.exists():
            continue
        if not source.is_file():
            raise VirtualDeploymentSessionError(
                f"ENB runtime configuration upper entry is not a regular file: {relative}"
            )
        try:
            persist_enb_runtime_config_snapshot(game, package_id, relative, source)
        except Exception as error:
            raise VirtualDeploymentSessionError(
                f"Could not safely persist ENB runtime configuration {relative}: {error}"
            ) from error
        persisted.append(relative)
    return persisted


def _cleanup_completed_session_directory(
    config: Mapping,
    *,
    namespace_identity: tuple[int, int] | None,
    mount_still_present: bool,
    child_process: subprocess.Popen | None,
) -> bool:
    """Delete only this session's transient files after its mount/users are gone."""
    if mount_still_present:
        return False
    if namespace_identity is not None:
        if _live_pids_in_mount_namespace(namespace_identity):
            return False
    else:
        if child_process is not None and child_process.poll() is None:
            return False
        ready_path = Path(config.get("ready_path", ""))
        # A readiness file with an unreadable/invalid namespace identity must
        # be retained for next-launch recovery rather than guessed safe.
        if ready_path.exists():
            return False

    session_root = Path(config.get("session_root", ""))
    expected_parent = Path(config["lock_path"]).parent / "sessions"
    safe_session_root = _safe_directory(session_root, "Virtual-deployment session directory")
    safe_parent = _safe_directory(expected_parent, "Virtual-deployment sessions directory")
    if (
        safe_session_root.parent != safe_parent
        or session_root.name != config.get("session_id")
        or config.get("managed_by") != "Wyrd-VirtualDeploymentSession"
    ):
        raise VirtualDeploymentSessionError("The session directory does not match its verified Wyrd ownership record.")
    _persist_session_enb_runtime_configs(config)
    shutil.rmtree(safe_session_root)
    return True


def run_virtual_deployment_session(
    config: Mapping,
    *,
    environment: Mapping[str, str] | None = None,
    readiness_timeout: float = 15.0,
    poll_interval: float = 0.1,
) -> dict:
    """Own the FUSE mount until all live processes leave the child namespace.

    This function runs inside the outer private user+mount namespace. It never
    resets the prefix or changes the physical game directory.
    """
    lock_fd = None
    fuse_process = None
    child_process = None
    namespace_identity = None
    mounted = False
    checks = []
    failure = None
    exit_code = None
    env = dict(environment if environment is not None else os.environ)
    try:
        game = _safe_directory(config["game_path"], "Physical Skyrim game directory")
        layers = [_safe_directory(path, "Virtual mod layer") for path in config["layers_low_to_high"]]
        upper = _safe_directory(config["upper_dir"], "Persistent writable upper layer")
        work = _safe_directory(config["work_dir"], "Overlay work directory")
        mount_point = _safe_directory(config["mount_point"], "FUSE mount point")
        cwd = _safe_directory(config["working_directory"], "MO2 working directory")
        prefix = _safe_directory(config["expected_prefix"], "Expected Skyrim Steam prefix")
        validate_launch_environment(env, prefix)
        expected_executable = str(config["expected_executable"])
        if Path(expected_executable).name != expected_executable:
            raise VirtualDeploymentSessionError("The expected Skyrim executable name is invalid.")
        if not (game / expected_executable).is_file():
            raise VirtualDeploymentSessionError("The physical Skyrim executable is missing.")
        tools = _tool_paths(config["tools"])
        overlay_command = build_fuse_overlay_command(
            game, layers, upper, work, mount_point,
            fuse_overlayfs=tools["fuse_overlayfs"],
        )
        lock_fd = _acquire_session_lock(Path(config["lock_path"]))
        ready = Path(config["ready_path"])
        if ready.is_symlink():
            raise VirtualDeploymentSessionError("The namespace readiness path is a symlink.")
        ready.unlink(missing_ok=True)

        fuse_log_path = Path(config["fuse_log"])
        if fuse_log_path.is_symlink():
            raise VirtualDeploymentSessionError("The FUSE diagnostic log path is a symlink.")
        fuse_log_path.parent.mkdir(parents=True, exist_ok=True)
        with fuse_log_path.open("a", encoding="utf-8") as fuse_log:
            fuse_worker_command = [
                sys.executable, str(Path(__file__).resolve()),
                "--fuse-worker", str(config["config_path"]),
            ]
            fuse_process = subprocess.Popen(
                fuse_worker_command, stdin=subprocess.DEVNULL,
                stdout=fuse_log, stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        _wait_for_fuse_mount(fuse_process, mount_point, expected_executable)
        mounted = True
        checks.append("fuse-overlay-mounted")

        outer_namespace = _mount_namespace_identity(os.getpid())
        inner_command = [
            tools["unshare"], "--mount", "--propagation", "private", "--",
            sys.executable, str(Path(__file__).resolve()),
            "--exec-worker", str(config.get("config_path", "")),
        ]
        # The in-memory config is used by the smoke worker; production configs
        # retain their exact file path for this nested exec.
        if not config.get("config_path"):
            raise VirtualDeploymentSessionError("Session config path is missing from the supervisor request.")
        child_process = subprocess.Popen(
            inner_command, cwd=str(cwd), env=env,
            stdin=subprocess.DEVNULL,
        )

        ready_deadline = time.monotonic() + readiness_timeout
        while time.monotonic() < ready_deadline:
            if ready.is_file() and not ready.is_symlink():
                ready_data = json.loads(ready.read_text(encoding="utf-8"))
                namespace_identity = (
                    int(ready_data["namespace_device"]),
                    int(ready_data["namespace_inode"]),
                )
                expected_overlay_files = config.get("required_overlay_files", {})
                verified_overlay_files = ready_data.get("verified_overlay_files", {})
                if verified_overlay_files != expected_overlay_files:
                    raise VirtualDeploymentSessionError(
                        "The child namespace did not report the expected verified SKSE overlay file inventory."
                    )
                if expected_overlay_files:
                    checks.append("skse-loader-and-runtime-visible-in-private-game-namespace")
                break
            if child_process.poll() is not None:
                raise VirtualDeploymentSessionError(
                    "The private game namespace exited before reporting that the view was bound."
                )
            time.sleep(poll_interval)
        if namespace_identity is None:
            raise VirtualDeploymentSessionError("Timed out waiting for the private game namespace to bind Skyrim.")
        actual_identity = _mount_namespace_identity(child_process.pid)
        if actual_identity is not None and actual_identity != namespace_identity:
            raise VirtualDeploymentSessionError("The Proton child did not retain the verified private mount namespace.")
        if actual_identity is None and child_process.poll() is None:
            raise VirtualDeploymentSessionError("The live Proton child mount namespace could not be verified.")
        # The launcher can exit immediately after spawning MO2/Wine. In that
        # case its PID may already be gone, but the ready record still names
        # the namespace retained by those detached child processes.
        if outer_namespace == namespace_identity:
            raise VirtualDeploymentSessionError("The game path bind mount was not isolated in a private child namespace.")
        checks.append("private-game-path-bound")

        exit_code = child_process.wait()
        checks.append("proton-command-exited")
        # A short-lived Proton launcher may have started MO2, Wine, or Skyrim.
        # Keep FUSE alive until all of those processes release this namespace.
        if not _wait_for_mount_namespace_exit(namespace_identity, timeout=None, poll_interval=poll_interval):
            raise VirtualDeploymentSessionError("The private game mount namespace did not release cleanly.")
        checks.append("all-session-processes-exited")
    except Exception as error:
        failure = str(error)
        if child_process is not None and child_process.poll() is None:
            child_process.terminate()
            try:
                child_process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child_process.kill()
                child_process.wait(timeout=3)
        if namespace_identity is not None:
            _wait_for_mount_namespace_exit(namespace_identity, timeout=None, poll_interval=poll_interval)
    finally:
        if fuse_process is not None and os.path.ismount(config.get("mount_point", "")):
            try:
                unmount = subprocess.run(
                    [config["tools"]["fusermount"], "-u", str(config["mount_point"])],
                    stdin=subprocess.DEVNULL, capture_output=True,
                    text=True, timeout=10, check=False,
                )
                if unmount.returncode != 0 and os.path.ismount(config["mount_point"]):
                    detail = (unmount.stderr or unmount.stdout or "fusermount returned a non-zero status").strip()
                    failure = (failure + "; " if failure else "") + "FUSE unmount failed: " + detail[-800:]
            except (OSError, subprocess.TimeoutExpired) as error:
                failure = (failure + "; " if failure else "") + f"FUSE unmount failed: {error}"
        if fuse_process is not None:
            try:
                fuse_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                fuse_process.terminate()
                try:
                    fuse_process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    fuse_process.kill()
                    fuse_process.wait(timeout=3)
        mount_still_present = os.path.ismount(config.get("mount_point", ""))
        if mount_still_present:
            failure = (failure + "; " if failure else "") + "The FUSE mount remains present after supervisor cleanup."
        try:
            if _cleanup_completed_session_directory(
                config,
                namespace_identity=namespace_identity,
                mount_still_present=mount_still_present,
                child_process=child_process,
            ):
                checks.append("session-owned-overlay-directories-removed")
            else:
                failure = (failure + "; " if failure else "") + (
                    "Session-owned overlay directories were retained because the mount or a session process may still be active."
                )
        except (OSError, RuntimeError, ValueError, VirtualDeploymentSessionError) as error:
            failure = (failure + "; " if failure else "") + f"Session directory cleanup was deferred: {error}"
        if lock_fd is not None:
            os.close(lock_fd)

    return {
        "ok": failure is None and exit_code == 0,
        "exit_code": exit_code,
        "checks": checks,
        "mounted": mounted,
        "cleanly_unmounted": not os.path.ismount(config.get("mount_point", "")),
        "message": failure or (
            "Virtual deployment session completed and the overlay was cleanly unmounted."
            if exit_code == 0 else
            f"The Proton command exited with status {exit_code}."
        ),
    }


def _run_session_worker(config_path: Path | str) -> int:
    config = _load_config(config_path)
    config["config_path"] = str(Path(config_path).resolve(strict=True))

    def terminate_cleanly(signum, _frame):
        raise VirtualDeploymentSessionError(
            f"The Wyrd overlay supervisor received termination signal {signum}."
        )

    previous_handlers = {}
    for signum in (signal.SIGTERM, signal.SIGINT):
        try:
            previous_handlers[signum] = signal.signal(signum, terminate_cleanly)
        except (ValueError, OSError):
            pass
    try:
        report = run_virtual_deployment_session(config)
    finally:
        for signum, handler in previous_handlers.items():
            signal.signal(signum, handler)
    print(json.dumps(report, sort_keys=True))
    return 0 if report.get("ok") else 1


def _run_session_test_launcher(game_path: Path, delay: float, skse_loader_sha256: str) -> int:
    command = [
        sys.executable, str(Path(__file__).resolve()),
        "--_session-test-holder", str(game_path), str(delay), skse_loader_sha256,
    ]
    subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, start_new_session=True,
    )
    return 0


def _run_session_test_holder(game_path: Path, delay: float, skse_loader_sha256: str) -> int:
    time.sleep(max(0.0, delay))
    expected = {
        "SkyrimSE.exe": b"fixture: untouched game executable",
        "d3d11.dll": b"fixture: ENB binary layer",
    }
    for relative, payload in expected.items():
        if (game_path / relative).read_bytes() != payload:
            raise VirtualDeploymentSessionError(
                f"The detached session process lost its virtual game view for {relative}."
            )
    if hashlib.sha256((game_path / "skse64_loader.exe").read_bytes()).hexdigest() != skse_loader_sha256:
        raise VirtualDeploymentSessionError("The detached session process lost the verified SKSE loader content.")
    runtime = game_path / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    (runtime / "supervisor-after-launcher-exit.ini").write_text(
        "[runtime]\nsession_survived_launcher=true\n", encoding="utf-8",
    )
    return 0


def _main() -> int:
    parser = argparse.ArgumentParser(description="Wyrd virtual-deployment session supervisor.")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--session-worker")
    modes.add_argument("--exec-worker")
    modes.add_argument("--fuse-worker")
    modes.add_argument("--_session-test-launcher", nargs=3)
    modes.add_argument("--_session-test-holder", nargs=3)
    args = parser.parse_args()
    try:
        if args.session_worker:
            return _run_session_worker(args.session_worker)
        if args.exec_worker:
            return _run_exec_worker(args.exec_worker)
        if args.fuse_worker:
            return _run_fuse_worker(args.fuse_worker)
        if args._session_test_launcher:
            return _run_session_test_launcher(
                Path(args._session_test_launcher[0]), float(args._session_test_launcher[1]),
                args._session_test_launcher[2],
            )
        return _run_session_test_holder(
            Path(args._session_test_holder[0]), float(args._session_test_holder[1]),
            args._session_test_holder[2],
        )
    except Exception as error:
        print(json.dumps({"ok": False, "message": str(error)}, sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(_main())
