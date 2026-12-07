"""Experimental rootless FUSE overlay backend for Wyrd virtual deployment.

The first milestone is an isolated smoke test. It never mounts over a real game
directory and never changes Skyrim, Steam, Proton, MO2 or saves.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path, PurePosixPath
from typing import Iterable


class VirtualDeploymentError(RuntimeError):
    """A virtual-deployment operation stopped because a safety check failed."""


def _which(*names: str) -> str | None:
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def _safe_directory(value: Path | str, label: str) -> Path:
    path = Path(value).expanduser()
    if path.is_symlink() or not path.is_dir():
        raise VirtualDeploymentError(f"{label} is missing, is not a directory, or is a symlink: {path}")
    absolute = path.absolute()
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current = current / part
        if current.is_symlink():
            raise VirtualDeploymentError(f"{label} contains a symlinked path component: {current}")
    try:
        return path.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise VirtualDeploymentError(f"{label} could not be resolved safely: {error}") from error


def _option_path(path: Path, label: str) -> str:
    value = str(path)
    if ":" in value or "," in value:
        raise VirtualDeploymentError(
            f"{label} contains ':' or ',' which cannot be represented safely in FUSE overlay options."
        )
    return value



def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_verified_skse_virtual_layer(value: Path | str) -> dict:
    """Load the adjacent Wyrd SKSE layer manifest and verify every payload file."""
    payload = _safe_directory(value, "Staged SKSE payload")
    if payload.name != "payload":
        raise VirtualDeploymentError("The SKSE layer path must point to the staged payload/ directory.")
    layer_root = _safe_directory(payload.parent, "Staged SKSE layer directory")
    manifest_path = layer_root / "layer.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise VirtualDeploymentError("The staged SKSE layer is missing its adjacent layer.json manifest.")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise VirtualDeploymentError(f"The staged SKSE layer manifest could not be read: {error}") from error
    if not isinstance(manifest, dict) or manifest.get("schema") != 1:
        raise VirtualDeploymentError("The staged SKSE layer manifest has an unsupported schema.")
    if manifest.get("managed_by") != "Wyrd-SKSE-VirtualLayer":
        raise VirtualDeploymentError("The staged payload is not identified as a Wyrd-managed SKSE virtual layer.")
    layer_id = manifest.get("layer_id")
    if not isinstance(layer_id, str) or len(layer_id) != 64 or any(c not in "0123456789abcdef" for c in layer_id):
        raise VirtualDeploymentError("The staged SKSE layer manifest has an invalid content identifier.")
    raw_files = manifest.get("files")
    if not isinstance(raw_files, dict) or not raw_files:
        raise VirtualDeploymentError("The staged SKSE layer manifest contains no file records.")

    verified_files = {}
    for relative, record in sorted(raw_files.items()):
        if not isinstance(relative, str) or not isinstance(record, dict):
            raise VirtualDeploymentError("The staged SKSE layer contains an invalid file record.")
        relative_path = PurePosixPath(relative)
        if (not relative or relative_path.is_absolute() or relative_path.as_posix() != relative
                or "\\" in relative or ":" in relative
                or any(part in {"", ".", ".."} for part in relative_path.parts)):
            raise VirtualDeploymentError(f"The staged SKSE layer contains an unsafe relative path: {relative!r}.")
        expected_sha256, expected_size = record.get("sha256"), record.get("size")
        if (not isinstance(expected_sha256, str) or len(expected_sha256) != 64
                or any(c not in "0123456789abcdef" for c in expected_sha256)
                or not isinstance(expected_size, int) or isinstance(expected_size, bool) or expected_size < 0):
            raise VirtualDeploymentError(f"The staged SKSE layer has invalid integrity metadata for {relative}.")
        target = payload
        for component in relative_path.parts:
            target = target / component
            if target.is_symlink():
                raise VirtualDeploymentError(f"The staged SKSE layer contains a symlink: {relative}.")
        if not target.is_file():
            raise VirtualDeploymentError(f"The staged SKSE layer is missing a regular file: {relative}.")
        try:
            target.resolve(strict=True).relative_to(payload)
        except (OSError, RuntimeError, ValueError) as error:
            raise VirtualDeploymentError(f"The staged SKSE layer path escapes its payload: {relative}.") from error
        if target.stat().st_size != expected_size or _sha256_file(target) != expected_sha256:
            raise VirtualDeploymentError(f"The staged SKSE layer failed hash/size verification: {relative}.")
        verified_files[relative] = {"sha256": expected_sha256, "size": expected_size}

    actual_files = set()
    for entry in payload.rglob("*"):
        if entry.is_symlink():
            raise VirtualDeploymentError(f"The staged SKSE payload contains a symlink: {entry.relative_to(payload)}.")
        if entry.is_file():
            actual_files.add(entry.relative_to(payload).as_posix())
    if actual_files != set(verified_files):
        extra, missing = sorted(actual_files - set(verified_files)), sorted(set(verified_files) - actual_files)
        detail = []
        if extra: detail.append("unrecorded: " + ", ".join(extra[:8]))
        if missing: detail.append("missing: " + ", ".join(missing[:8]))
        raise VirtualDeploymentError("The staged SKSE payload file inventory does not match layer.json (" + "; ".join(detail) + ").")
    loader = verified_files.get("skse64_loader.exe")
    if loader is None:
        raise VirtualDeploymentError("The staged SKSE payload does not contain skse64_loader.exe.")
    if not any(PurePosixPath(p).name.lower().startswith("skse64_") and PurePosixPath(p).suffix.lower() == ".dll"
               for p in verified_files):
        raise VirtualDeploymentError("The staged SKSE payload does not contain an SKSE runtime DLL.")

    source_game_path = manifest.get("source_game_path")
    source_manifest_sha256 = manifest.get("source_manifest_sha256")
    runtime = manifest.get("game_runtime")
    distribution = manifest.get("distribution")
    skse_version = manifest.get("skse_version")
    if not all(isinstance(value, str) and value for value in (
        source_game_path, source_manifest_sha256, runtime, distribution, skse_version
    )):
        raise VirtualDeploymentError("The staged SKSE layer manifest is missing its source/runtime identity.")
    if (len(source_manifest_sha256) != 64
            or any(c not in "0123456789abcdef" for c in source_manifest_sha256)):
        raise VirtualDeploymentError("The staged SKSE layer has an invalid source-manifest digest.")
    fingerprint = {
        "game_path": source_game_path,
        "game_runtime": runtime,
        "distribution": distribution,
        "skse_version": skse_version,
        "source_manifest_sha256": source_manifest_sha256,
        "files": verified_files,
    }
    fingerprint_bytes = json.dumps(fingerprint, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if hashlib.sha256(fingerprint_bytes).hexdigest() != layer_id:
        raise VirtualDeploymentError("The staged SKSE layer content identifier does not match its manifest.")

    return {
        "payload_path": str(payload), "layer_id": layer_id, "file_count": len(verified_files),
        "runtime": runtime, "skse_version": skse_version, "distribution": distribution,
        "loader_sha256": loader["sha256"], "files": verified_files,
    }


def _verify_skse_layer_visible(game_view: Path, layer_info: dict) -> int:
    for relative, record in layer_info["files"].items():
        target = game_view.joinpath(*PurePosixPath(relative).parts)
        if target.is_symlink() or not target.is_file():
            raise VirtualDeploymentError(f"The merged game view is missing or has an unsafe SKSE file: {relative}.")
        if target.stat().st_size != record["size"] or _sha256_file(target) != record["sha256"]:
            raise VirtualDeploymentError(f"The merged game view returned incorrect staged SKSE content: {relative}.")
    return len(layer_info["files"])


def _verify_skse_layer_source_unchanged(layer_info: dict) -> None:
    current = _load_verified_skse_virtual_layer(layer_info["payload_path"])
    if current["layer_id"] != layer_info["layer_id"] or current["files"] != layer_info["files"]:
        raise VirtualDeploymentError("The staged SKSE source layer changed during the virtual-deployment smoke test.")


def _skse_layer_summary(layer_info: dict | None) -> dict | None:
    if not layer_info: return None
    return {key: layer_info[key] for key in (
        "layer_id", "file_count", "runtime", "skse_version", "distribution", "payload_path"
    )}


def build_fuse_overlay_command(
    base_dir: Path | str,
    layers_low_to_high: Iterable[Path | str],
    upper_dir: Path | str,
    work_dir: Path | str,
    mount_point: Path | str,
    *,
    fuse_overlayfs: str = "fuse-overlayfs",
) -> list[str]:
    """Build a fuse-overlayfs command; later layers have higher precedence."""
    base = _safe_directory(base_dir, "Game base")
    layers = [_safe_directory(path, "Mod layer") for path in layers_low_to_high]
    upper = _safe_directory(upper_dir, "Writable upper layer")
    work = _safe_directory(work_dir, "Overlay work directory")
    mount = _safe_directory(mount_point, "Mount point")

    # An empty layer list is a valid base-only per-launch overlay. This is
    # used when SKSE has been explicitly disabled or removed; the session
    # still receives its own disposable upper/work/mount directories.
    if len(set(layers)) != len(layers):
        raise VirtualDeploymentError("A virtual mod layer was supplied more than once.")
    if base in layers or upper in layers or work in layers or mount in layers:
        raise VirtualDeploymentError("The game base, writable directories and mount point cannot be mod layers.")
    if len({base, upper, work, mount}) != 4:
        raise VirtualDeploymentError("The game base, upper, work and mount directories must be distinct.")
    source_paths = [base, *layers]
    runtime_paths = [upper, work, mount]
    for runtime_path in runtime_paths:
        for source_path in source_paths:
            if runtime_path in source_path.parents or source_path in runtime_path.parents:
                raise VirtualDeploymentError(
                    "The game base, source layers, writable directories and mount point must not overlap."
                )
    for index, path in enumerate(runtime_paths):
        if any(other in path.parents or path in other.parents for other in runtime_paths[index + 1:]):
            raise VirtualDeploymentError("The upper, work and mount directories must not overlap.")
    if any(work.iterdir()):
        raise VirtualDeploymentError("The FUSE overlay work directory must be empty before mounting.")
    if os.stat(upper).st_dev != os.stat(work).st_dev:
        raise VirtualDeploymentError("The FUSE overlay upper and work directories must be on the same filesystem.")
    if any(mount.iterdir()):
        raise VirtualDeploymentError("The virtual deployment mount point must be empty before mounting.")

    # fuse-overlayfs uses the first lowerdir as the highest-priority layer.
    lower_dirs = list(reversed(layers)) + [base]
    lower_option = ":".join(_option_path(path, "Overlay source path") for path in lower_dirs)
    options = (
        f"lowerdir={lower_option},"
        f"upperdir={_option_path(upper, 'Writable upper path')},"
        f"workdir={_option_path(work, 'Overlay work path')}"
    )
    return [str(fuse_overlayfs), "-f", "-o", options, _option_path(mount, "Mount point")]


def _probe_user_mount_namespace(unshare: str) -> tuple[bool, str]:
    command = [
        unshare, "--user", "--map-root-user", "--mount", "--fork",
        "--propagation", "private", "--", "true",
    ]
    try:
        result = subprocess.run(
            command, stdin=subprocess.DEVNULL, capture_output=True,
            text=True, timeout=6, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, str(error)
    if result.returncode == 0:
        return True, "Unprivileged user and mount namespaces are available."
    detail = (result.stderr or result.stdout or "unshare returned a non-zero status").strip()
    return False, detail[-600:]


def inspect_virtual_deployment_backend() -> dict:
    """Report host prerequisites without mounting or changing any files."""
    if not sys.platform.startswith("linux"):
        return {
            "ok": False, "available": False, "platform": sys.platform,
            "message": "Wyrd virtual deployment currently requires Linux.",
        }

    fuse_overlayfs = _which("fuse-overlayfs")
    fusermount = _which("fusermount3", "fusermount")
    unshare = _which("unshare")
    mount = _which("mount")
    umount = _which("umount")
    fuse_device = Path("/dev/fuse")
    device_available = (
        fuse_device.exists() and fuse_device.is_char_device()
        and os.access(fuse_device, os.R_OK | os.W_OK)
    )
    namespace_available = False
    namespace_detail = "The unshare command is missing."
    if unshare:
        namespace_available, namespace_detail = _probe_user_mount_namespace(unshare)

    missing = []
    if not fuse_overlayfs:
        missing.append("fuse-overlayfs")
    if not fusermount:
        missing.append("fusermount3 (or fusermount)")
    if not unshare:
        missing.append("unshare")
    if not mount:
        missing.append("mount")
    if not umount:
        missing.append("umount")
    if not device_available:
        missing.append("read/write access to /dev/fuse")
    if not namespace_available:
        missing.append("unprivileged user + mount namespaces")

    available = not missing
    return {
        "ok": available, "available": available,
        "platform": platform.platform(), "kernel": platform.release(),
        "fuse_overlayfs": fuse_overlayfs, "fusermount": fusermount,
        "unshare": unshare, "mount": mount, "umount": umount,
        "fuse_device": str(fuse_device),
        "fuse_device_available": device_available,
        "user_mount_namespace_available": namespace_available,
        "namespace_detail": namespace_detail, "missing": missing,
        "message": (
            "Rootless FUSE overlay prerequisites are available."
            if available else
            "Virtual deployment is not ready on this host. Missing: " + ", ".join(missing) + "."
        ),
    }


def _prepare_smoke_fixture(root: Path) -> dict[str, Path]:
    directories = {
        "base": root / "base-game",
        "skse": root / "layer-skse",
        "addon": root / "layer-addon",
        "upper": root / "upper",
        "work": root / "work",
        "mount": root / "merged",
    }
    for directory in directories.values():
        directory.mkdir(parents=True, exist_ok=False)
    (directories["base"] / "SkyrimSE.exe").write_bytes(b"fixture: untouched game executable")
    (directories["base"] / "layer-precedence.txt").write_text("base", encoding="utf-8")
    (directories["base"] / "base-only.txt").write_text("base-only", encoding="utf-8")
    (directories["skse"] / "skse64_loader.exe").write_bytes(b"fixture: SKSE loader layer")
    (directories["skse"] / "layer-precedence.txt").write_text("skse", encoding="utf-8")
    (directories["addon"] / "addon-fixture.txt").write_bytes(b"fixture: additional overlay payload")
    (directories["addon"] / "layer-precedence.txt").write_text("addon", encoding="utf-8")
    return directories


def _ensure_runtime_directory(game_path: Path) -> Path:
    """Return the runtime directory, accepting one already visible in the overlay."""
    runtime_dir = game_path / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    return runtime_dir



def _mount_namespace_identity(pid: int | str, proc_root: Path = Path("/proc")) -> tuple[int, int] | None:
    """Return the device/inode identity of a process's mount namespace."""
    try:
        info = os.stat(Path(proc_root) / str(pid) / "ns/mnt")
    except OSError:
        return None
    return info.st_dev, info.st_ino


def _live_pids_in_mount_namespace(
    namespace_identity: tuple[int, int],
    proc_root: Path = Path("/proc"),
) -> list[int]:
    """List non-zombie processes that still hold one exact mount namespace."""
    found = []
    try:
        entries = list(Path(proc_root).iterdir())
    except OSError:
        return found
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            namespace_info = os.stat(entry / "ns/mnt")
            if (namespace_info.st_dev, namespace_info.st_ino) != namespace_identity:
                continue
            stat_text = (entry / "stat").read_text(encoding="utf-8")
            fields = stat_text[stat_text.rfind(")") + 2:].split()
            state = fields[0] if fields else ""
            if state not in {"Z", "X"}:
                found.append(int(entry.name))
        except (OSError, ValueError, IndexError):
            continue
    return sorted(found)


def _wait_for_mount_namespace_exit(
    namespace_identity: tuple[int, int],
    timeout: float | None,
    proc_root: Path = Path("/proc"),
    poll_interval: float = 0.05,
) -> bool:
    """Wait until no live process retains the recorded mount namespace.

    A None timeout is an intentional unbounded wait: unmounting while even one
    game/MO2 process still owns the private namespace would invalidate its view.
    """
    deadline = None if timeout is None else time.monotonic() + max(0.0, timeout)
    while True:
        if not _live_pids_in_mount_namespace(namespace_identity, proc_root):
            return True
        if deadline is not None and time.monotonic() >= deadline:
            return False
        time.sleep(max(0.01, poll_interval))


def _run_namespace_hold_worker(game_path: Path, delay: float, skse_loader_sha256: str) -> dict:
    """Act as a detached game process that continues using the private view."""
    time.sleep(max(0.0, delay))
    expected = {
        "SkyrimSE.exe": b"fixture: untouched game executable",
        "addon-fixture.txt": b"fixture: additional overlay payload",
    }
    for relative, payload in expected.items():
        if (game_path / relative).read_bytes() != payload:
            raise VirtualDeploymentError(
                f"The surviving namespace process lost its virtual game view for {relative}."
            )
    if _sha256_file(game_path / "skse64_loader.exe") != skse_loader_sha256:
        raise VirtualDeploymentError("The surviving namespace process lost the staged SKSE loader content.")
    runtime_dir = _ensure_runtime_directory(game_path)
    (runtime_dir / "after-launcher-exit.ini").write_text(
        "[runtime]\nnamespace_survived_launcher=true\n", encoding="utf-8",
    )
    return {"ok": True}


def _run_session_bind_smoke_worker(
    game_path: Path,
    merged_path: Path,
    upper_path: Path,
    mount: str,
    ready_path: Path,
    holder_delay: float,
    skse_loader_sha256: str,
) -> dict:
    """Start a namespace child that outlives this short-lived launch helper."""
    result = subprocess.run(
        [mount, "--bind", str(merged_path), str(game_path)],
        stdin=subprocess.DEVNULL, capture_output=True, text=True,
        timeout=5, check=False,
    )
    if result.returncode != 0 or not os.path.ismount(game_path):
        detail = (result.stderr or result.stdout or "bind mount failed").strip()
        raise VirtualDeploymentError(
            "Could not prepare the private session game path: " + detail[-600:]
        )

    if (game_path / "SkyrimSE.exe").read_bytes() != b"fixture: untouched game executable":
        raise VirtualDeploymentError("The private session did not see the base game executable.")
    if _sha256_file(game_path / "skse64_loader.exe") != skse_loader_sha256:
        raise VirtualDeploymentError("The private session did not see the verified SKSE loader content.")
    if (game_path / "addon-fixture.txt").read_bytes() != b"fixture: additional overlay payload":
        raise VirtualDeploymentError("The private session did not see the additional overlay layer.")

    runtime_dir = _ensure_runtime_directory(game_path)
    (runtime_dir / "launcher-helper.ini").write_text(
        "[runtime]\nlauncher_helper=true\n", encoding="utf-8",
    )
    holder_command = [
        sys.executable, str(Path(__file__).resolve()),
        "--_namespace-hold-worker", str(game_path), str(holder_delay), skse_loader_sha256,
    ]
    holder = subprocess.Popen(
        holder_command, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    namespace_identity = _mount_namespace_identity(os.getpid())
    if namespace_identity is None:
        holder.terminate()
        raise VirtualDeploymentError("Could not identify the private session mount namespace.")
    ready_path.write_text(json.dumps({
        "namespace_device": namespace_identity[0],
        "namespace_inode": namespace_identity[1],
        "holder_pid": holder.pid,
    }), encoding="utf-8")
    return {
        "ok": True,
        "holder_pid": holder.pid,
        "namespace_identity": list(namespace_identity),
    }


def _run_bind_smoke_worker(
    game_path: Path, merged_path: Path, upper_path: Path,
    mount: str, umount: str, skse_loader_sha256: str,
) -> dict:
    """Check that an inner mount namespace sees the overlay at the original game path."""
    mounted = False
    failure = None
    checks = []
    try:
        if not os.path.ismount(merged_path):
            raise VirtualDeploymentError("The inherited FUSE view is not mounted in the bind-test namespace.")
        result = subprocess.run(
            [mount, "--bind", str(merged_path), str(game_path)],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=5, check=False,
        )
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "bind mount failed").strip()
            raise VirtualDeploymentError("Could not bind the virtual view over the fixture game path: " + detail[-600:])
        mounted = True
        if not os.path.ismount(game_path):
            raise VirtualDeploymentError("The original game path is not a mount point inside the private namespace.")

        expected = {
            "SkyrimSE.exe": b"fixture: untouched game executable",
            "addon-fixture.txt": b"fixture: additional overlay payload",
            "layer-precedence.txt": b"runtime override",
        }
        for relative, payload in expected.items():
            if (game_path / relative).read_bytes() != payload:
                raise VirtualDeploymentError(f"The game-path bind view returned unexpected content for {relative}.")
            checks.append(relative)
        if _sha256_file(game_path / "skse64_loader.exe") != skse_loader_sha256:
            raise VirtualDeploymentError("The bound game view returned incorrect SKSE loader content.")
        checks.append("skse64_loader.exe")

        runtime_dir = _ensure_runtime_directory(game_path)
        bound_write = runtime_dir / "bound-view.ini"
        bound_write.write_text("[runtime]\nbind_view=true\n", encoding="utf-8")
        upper_copy = upper_path / "runtime" / "bound-view.ini"
        if upper_copy.read_text(encoding="utf-8") != bound_write.read_text(encoding="utf-8"):
            raise VirtualDeploymentError(
                "Writes through the original game path did not reach the FUSE upper layer."
            )
        checks.append("original-game-path-write-to-upper")
    except Exception as error:
        failure = str(error)
    finally:
        if mounted:
            result = subprocess.run(
                [umount, str(game_path)],
                stdin=subprocess.DEVNULL, capture_output=True, text=True,
                timeout=5, check=False,
            )
            if result.returncode != 0 and os.path.ismount(game_path):
                detail = (result.stderr or result.stdout or "umount failed").strip()
                failure = (failure + "; " if failure else "") + "Could not remove the private game-path bind mount: " + detail[-600:]

    if os.path.ismount(game_path):
        failure = (failure + "; " if failure else "") + "The private game-path bind mount is still present."
    return {"ok": failure is None, "checks": checks, "message": failure or "Nested private bind-mount view passed."}


def _run_smoke_worker(
    root: Path,
    fuse_overlayfs: str,
    fusermount: str,
    unshare: str,
    mount: str,
    umount: str,
    skse_layer_path: str = "",
) -> dict:
    fixture = _prepare_smoke_fixture(root)
    skse_layer_info = _load_verified_skse_virtual_layer(skse_layer_path) if skse_layer_path else None
    skse_layer = Path(skse_layer_info["payload_path"]) if skse_layer_info else fixture["skse"]
    skse_loader_sha256 = (
        skse_layer_info["loader_sha256"] if skse_layer_info
        else hashlib.sha256(b"fixture: SKSE loader layer").hexdigest()
    )
    command = build_fuse_overlay_command(
        fixture["base"], [skse_layer, fixture["addon"]],
        fixture["upper"], fixture["work"], fixture["mount"],
        fuse_overlayfs=fuse_overlayfs,
    )
    log_path = root / "fuse-overlayfs.log"
    mount_process = None
    mounted = False
    failure = None
    checks = []
    try:
        with log_path.open("w", encoding="utf-8") as log:
            mount_process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=log,
                stderr=subprocess.STDOUT, start_new_session=True,
            )
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if mount_process.poll() is not None:
                detail = log_path.read_text(encoding="utf-8", errors="replace")[-1000:]
                raise VirtualDeploymentError("fuse-overlayfs exited before mounting. " + detail)
            try:
                if os.path.ismount(fixture["mount"]) and (fixture["mount"] / "SkyrimSE.exe").is_file():
                    mounted = True
                    break
            except OSError:
                pass
            time.sleep(0.1)
        if not mounted:
            raise VirtualDeploymentError("Timed out waiting for the isolated FUSE overlay to mount.")

        expected = {
            "SkyrimSE.exe": b"fixture: untouched game executable",
            "addon-fixture.txt": b"fixture: additional overlay payload",
            "base-only.txt": b"base-only",
            "layer-precedence.txt": b"addon",
        }
        for relative, payload in expected.items():
            if (fixture["mount"] / relative).read_bytes() != payload:
                raise VirtualDeploymentError(f"Layered view returned unexpected content for {relative}.")
            checks.append(relative)
        if _sha256_file(fixture["mount"] / "skse64_loader.exe") != skse_loader_sha256:
            raise VirtualDeploymentError("Layered view returned incorrect SKSE loader content.")
        checks.append("skse64_loader.exe")
        if skse_layer_info:
            visible_count = _verify_skse_layer_visible(fixture["mount"], skse_layer_info)
            checks.append(f"staged-skse-files-visible-{visible_count}")

        runtime_config = fixture["mount"] / "runtime" / "generated.ini"
        runtime_config.parent.mkdir()
        runtime_config.write_text("[runtime]\ncreated_in_virtual_view=true\n", encoding="utf-8")
        if (fixture["upper"] / "runtime" / "generated.ini").read_text(encoding="utf-8") != runtime_config.read_text(encoding="utf-8"):
            raise VirtualDeploymentError("A new runtime file was not written to the isolated upper layer.")

        precedence = fixture["mount"] / "layer-precedence.txt"
        precedence.write_text("runtime override", encoding="utf-8")
        if (fixture["upper"] / "layer-precedence.txt").read_text(encoding="utf-8") != "runtime override":
            raise VirtualDeploymentError("A modified layered file was not copied into the isolated upper layer.")
        if (fixture["base"] / "layer-precedence.txt").read_text(encoding="utf-8") != "base":
            raise VirtualDeploymentError("The original game base was changed by a write through the virtual view.")
        if (fixture["skse"] / "layer-precedence.txt").read_text(encoding="utf-8") != "skse":
            raise VirtualDeploymentError("The SKSE source layer was changed by a write through the virtual view.")
        if (fixture["addon"] / "layer-precedence.txt").read_text(encoding="utf-8") != "addon":
            raise VirtualDeploymentError("The additional overlay source layer was changed by a write through the virtual view.")
        checks.extend(["runtime-write-to-upper", "copy-up-without-source-modification"])

        bind_command = [
            unshare, "--mount", "--fork", "--propagation", "private",
            sys.executable, str(Path(__file__).resolve()),
            "--_bind-smoke-worker", str(fixture["base"]),
            str(fixture["mount"]), str(fixture["upper"]), mount, umount,
            skse_loader_sha256,
        ]
        bind_result = subprocess.run(
            bind_command, stdin=subprocess.DEVNULL, capture_output=True,
            text=True, timeout=15, check=False,
        )
        try:
            bind_report = json.loads(bind_result.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            detail = (bind_result.stderr or bind_result.stdout or "Bind worker returned no report.").strip()
            raise VirtualDeploymentError("Nested bind-mount test failed: " + detail[-1000:])
        if bind_result.returncode != 0 or not bind_report.get("ok"):
            raise VirtualDeploymentError("Nested bind-mount test failed: " + bind_report.get("message", "unknown error"))
        checks.extend(bind_report.get("checks", []))
        if (fixture["base"] / "layer-precedence.txt").read_text(encoding="utf-8") != "base":
            raise VirtualDeploymentError("The physical game base was not restored after the nested namespace exited.")
        if (fixture["skse"] / "layer-precedence.txt").read_text(encoding="utf-8") != "skse":
            raise VirtualDeploymentError("The SKSE source layer changed during the nested bind-mount test.")
        if (fixture["addon"] / "layer-precedence.txt").read_text(encoding="utf-8") != "addon":
            raise VirtualDeploymentError("The additional overlay source layer changed during the nested bind-mount test.")

        checks.append("physical-game-path-restored")

        # The launch helper exits while a detached child still uses the
        # private game path. The parent must retain the FUSE mount until the
        # final process releases that mount namespace.
        ready_path = root / "namespace-session.json"
        session_command = [
            unshare, "--mount", "--fork", "--propagation", "private", "--",
            sys.executable, str(Path(__file__).resolve()),
            "--_session-bind-smoke-worker", str(fixture["base"]),
            str(fixture["mount"]), str(fixture["upper"]), mount,
            str(ready_path), "2.0", skse_loader_sha256,
        ]
        session_result = subprocess.run(
            session_command, stdin=subprocess.DEVNULL, capture_output=True,
            text=True, timeout=12, check=False,
        )
        try:
            session_report = json.loads(session_result.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            detail = (session_result.stderr or session_result.stdout or "Session worker returned no report.").strip()
            raise VirtualDeploymentError("Mount-namespace lifetime test failed: " + detail[-1000:])
        if session_result.returncode != 0 or not session_report.get("ok"):
            raise VirtualDeploymentError(
                "Mount-namespace lifetime test failed: "
                + session_report.get("message", "unknown error")
            )

        namespace_identity = tuple(session_report["namespace_identity"])
        holder_pid = int(session_report["holder_pid"])
        live_namespace_pids = _live_pids_in_mount_namespace(namespace_identity)
        if holder_pid not in live_namespace_pids:
            raise VirtualDeploymentError(
                "The detached session process did not retain its private mount namespace after the launch helper exited."
            )
        if not os.path.ismount(fixture["mount"]):
            raise VirtualDeploymentError("The FUSE mount did not remain available while the session process was alive.")
        checks.append("session-namespace-outlives-launch-helper")

        if not _wait_for_mount_namespace_exit(namespace_identity, timeout=8):
            remaining = _live_pids_in_mount_namespace(namespace_identity)
            raise VirtualDeploymentError(
                "The private session mount namespace did not close after its last child exited: "
                + ", ".join(str(pid) for pid in remaining[:12])
            )
        after_exit = fixture["upper"] / "runtime" / "after-launcher-exit.ini"
        if not after_exit.is_file():
            raise VirtualDeploymentError(
                "The surviving session process could not write through the original game path after its launcher exited."
            )
        if (fixture["base"] / "layer-precedence.txt").read_text(encoding="utf-8") != "base":
            raise VirtualDeploymentError("The session lifetime test modified the physical game base.")
        checks.extend([
            "session-process-writes-after-launcher-exit",
            "session-namespace-released-after-last-process",
        ])
    except Exception as error:
        failure = str(error)
    finally:
        if mount_process is not None:
            try:
                unmount = subprocess.run(
                    [fusermount, "-u", str(fixture["mount"])],
                    stdin=subprocess.DEVNULL, capture_output=True,
                    text=True, timeout=5, check=False,
                )
                if unmount.returncode != 0 and os.path.ismount(fixture["mount"]):
                    detail = (unmount.stderr or unmount.stdout or "fusermount returned a non-zero status").strip()
                    failure = (failure + "; " if failure else "") + "Unmount failed: " + detail[-500:]
            except (OSError, subprocess.TimeoutExpired) as error:
                failure = (failure + "; " if failure else "") + f"Unmount failed: {error}"
            try:
                mount_process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                mount_process.terminate()
                try:
                    mount_process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    mount_process.kill()
                    mount_process.wait(timeout=2)

    # Exercise the production session supervisor itself with disposable files.
    # The inner launch helper exits quickly; its detached child holds the
    # private namespace and writes through the original game path afterwards.
    if failure is None:
        try:
            from virtual_deployment_session import (
                create_virtual_session_config,
                run_virtual_deployment_session,
            )

            supervisor_root = root / "session-supervisor-fixture"
            supervisor_root.mkdir()
            (supervisor_root / "fixture").mkdir()
            supervisor_game = _prepare_smoke_fixture(supervisor_root / "fixture")
            prefix = supervisor_root / "compatdata" / "489830"
            install = supervisor_root / "mo2-install"
            prefix.mkdir(parents=True)
            install.mkdir()
            storage = supervisor_root / "wyrd-storage"
            backend = {
                "available": True,
                "fuse_overlayfs": fuse_overlayfs,
                "fusermount": fusermount,
                "unshare": unshare,
                "mount": mount,
                "umount": umount,
            }
            supervisor_script = Path(__file__).with_name("virtual_deployment_session.py").resolve()
            session = create_virtual_session_config(
                storage, supervisor_game["base"],
                [skse_layer, supervisor_game["addon"]],
                [
                    sys.executable, str(supervisor_script),
                    "--_session-test-launcher", str(supervisor_game["base"]), "1.5",
                skse_loader_sha256,
                ],
                install, prefix, backend=backend,
            )
            session_config = dict(session["config"])
            session_config["config_path"] = str(session["config_path"])
            smoke_environment = os.environ.copy()
            smoke_environment.update({
                "SteamAppId": "489830",
                "SteamGameId": "489830",
                "STEAM_COMPAT_APP_ID": "489830",
                "STEAM_COMPAT_DATA_PATH": str(prefix.resolve()),
                "WYRD_LAUNCHED": "1",
                "WYRD_LAUNCH_ID": "virtual-session-smoke",
            })
            supervisor_report = run_virtual_deployment_session(
                session_config, environment=smoke_environment,
            )
            if not supervisor_report.get("ok"):
                raise VirtualDeploymentError(
                    "Session supervisor smoke failed: "
                    + supervisor_report.get("message", "unknown error")
                )
            persisted = (
                Path(session["config"]["upper_dir"])
                / "runtime" / "supervisor-after-launcher-exit.ini"
            )
            if not persisted.is_file():
                raise VirtualDeploymentError(
                    "The detached child could not write to the persistent upper layer after its launcher exited."
                )
            if not supervisor_report.get("cleanly_unmounted"):
                raise VirtualDeploymentError("The session supervisor did not cleanly unmount its FUSE view.")
            checks.extend([
                "session-supervisor-mounted-fuse",
                "session-supervisor-bound-original-game-path",
                "session-supervisor-waited-after-launcher-exit",
                "session-supervisor-retained-post-launcher-write",
                "session-supervisor-cleanly-unmounted",
            ])
        except Exception as error:
            failure = (failure + "; " if failure else "") + str(error)

    if failure is None and skse_layer_info:
        try:
            _verify_skse_layer_source_unchanged(skse_layer_info)
            checks.append("staged-skse-source-unchanged")
        except Exception as error:
            failure = str(error)

    still_mounted = os.path.ismount(fixture["mount"])
    if still_mounted:
        failure = (failure + "; " if failure else "") + "The temporary FUSE mount is still present."
    log_tail = log_path.read_text(encoding="utf-8", errors="replace")[-1200:] if log_path.exists() else ""
    return {
        "ok": failure is None, "checks": checks,
        "mounted": mounted, "cleanly_unmounted": not still_mounted,
        "skse_layer": _skse_layer_summary(skse_layer_info),
        "message": (
            "FUSE overlay and session-owned supervisor passed: layered view, nested game-path bind, launcher-exit survival, persistent upper write and cleanup verified."
            if failure is None else failure
        ),
        "log_tail": log_tail,
    }


def run_virtual_deployment_smoke_test(
    timeout: int = 35,
    skse_layer_path: Path | str | None = None,
) -> dict:
    """Exercise disposable FUSE layering, optionally with a verified staged SKSE payload."""
    skse_layer_info = None
    if skse_layer_path is not None:
        try:
            skse_layer_info = _load_verified_skse_virtual_layer(skse_layer_path)
        except Exception as error:
            return {"ok": False, "message": str(error), "game_files_changed": False, "skse_layer": None}
    backend = inspect_virtual_deployment_backend()
    if not backend.get("available"):
        return {
            "ok": False, "backend": backend,
            "message": backend.get("message", "Virtual deployment prerequisites are unavailable."),
            "game_files_changed": False,
            "skse_layer": _skse_layer_summary(skse_layer_info),
        }

    with tempfile.TemporaryDirectory(prefix="wyrd-virtual-deployment-") as temporary:
        root = Path(temporary)
        worker_command = [
            sys.executable, str(Path(__file__).resolve()),
            "--_smoke-worker", str(root),
            str(backend["fuse_overlayfs"]), str(backend["fusermount"]),
            str(backend["unshare"]), str(backend["mount"]), str(backend["umount"]),
            str(skse_layer_info["payload_path"]) if skse_layer_info else "",
        ]
        command = [
            str(backend["unshare"]), "--user", "--map-root-user",
            "--mount", "--fork", "--propagation", "private", "--",
            *worker_command,
        ]
        try:
            result = subprocess.run(
                command, stdin=subprocess.DEVNULL, capture_output=True,
                text=True, timeout=timeout, check=False,
            )
        except subprocess.TimeoutExpired:
            return {
                "ok": False, "backend": backend,
                "message": "The isolated FUSE smoke test timed out. Its temporary directory was removed; no game files were touched.",
                "game_files_changed": False,
                "skse_layer": _skse_layer_summary(skse_layer_info),
            }
        except OSError as error:
            return {
                "ok": False, "backend": backend,
                "message": f"Could not start the isolated FUSE smoke test: {error}",
                "game_files_changed": False,
                "skse_layer": _skse_layer_summary(skse_layer_info),
            }

        try:
            worker = json.loads(result.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            detail = (result.stderr or result.stdout or "The smoke-test worker returned no report.").strip()
            return {
                "ok": False, "backend": backend,
                "message": detail[-1200:], "game_files_changed": False,
            }
        worker["backend"] = backend
        worker["game_files_changed"] = False
        worker["skse_layer"] = _skse_layer_summary(skse_layer_info)
        if result.returncode != 0 and worker.get("ok"):
            worker["ok"] = False
            worker["message"] = "The isolated smoke-test worker exited unexpectedly."
        return worker


def _main() -> int:
    parser = argparse.ArgumentParser(description="Probe Wyrd's experimental rootless virtual-deployment backend.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--probe", action="store_true", help="Inspect Linux/FUSE tools without mounting.")
    group.add_argument("--smoke-test", action="store_true", help="Run a disposable layered FUSE test in a private namespace.")
    group.add_argument("--_smoke-worker", nargs=7, metavar=("ROOT", "FUSE_OVERLAYFS", "FUSERMOUNT", "UNSHARE", "MOUNT", "UMOUNT", "SKSE_LAYER"))
    group.add_argument("--_bind-smoke-worker", nargs=6, metavar=("GAME_PATH", "MERGED_PATH", "UPPER_PATH", "MOUNT", "UMOUNT", "SKSE_LOADER_SHA256"))
    group.add_argument("--_session-bind-smoke-worker", nargs=7, metavar=("GAME_PATH", "MERGED_PATH", "UPPER_PATH", "MOUNT", "READY_PATH", "HOLDER_SECONDS", "SKSE_LOADER_SHA256"))
    group.add_argument("--_namespace-hold-worker", nargs=3, metavar=("GAME_PATH", "SECONDS", "SKSE_LOADER_SHA256"))
    parser.add_argument("--skse-layer", help="Verify and include a Wyrd-staged SKSE payload in the isolated smoke test.")
    args = parser.parse_args()

    if args._namespace_hold_worker:
        try:
            result = _run_namespace_hold_worker(
                Path(args._namespace_hold_worker[0]),
                float(args._namespace_hold_worker[1]),
                args._namespace_hold_worker[2],
            )
        except Exception as error:
            result = {"ok": False, "message": str(error)}
        print(json.dumps(result, sort_keys=True))
        return 0 if result.get("ok") else 1

    if args._session_bind_smoke_worker:
        try:
            result = _run_session_bind_smoke_worker(
                Path(args._session_bind_smoke_worker[0]),
                Path(args._session_bind_smoke_worker[1]),
                Path(args._session_bind_smoke_worker[2]),
                args._session_bind_smoke_worker[3],
                Path(args._session_bind_smoke_worker[4]),
                float(args._session_bind_smoke_worker[5]),
                args._session_bind_smoke_worker[6],
            )
        except Exception as error:
            result = {"ok": False, "message": str(error)}
        print(json.dumps(result, sort_keys=True))
        return 0 if result.get("ok") else 1

    if args._bind_smoke_worker:
        try:
            result = _run_bind_smoke_worker(
                Path(args._bind_smoke_worker[0]), Path(args._bind_smoke_worker[1]),
                Path(args._bind_smoke_worker[2]), args._bind_smoke_worker[3],
                args._bind_smoke_worker[4], args._bind_smoke_worker[5],
            )
        except Exception as error:
            result = {"ok": False, "message": str(error)}
        print(json.dumps(result, sort_keys=True))
        return 0 if result.get("ok") else 1

    if args._smoke_worker:
        try:
            result = _run_smoke_worker(
                Path(args._smoke_worker[0]), args._smoke_worker[1], args._smoke_worker[2],
                args._smoke_worker[3], args._smoke_worker[4], args._smoke_worker[5],
                args._smoke_worker[6],
            )
        except Exception as error:
            result = {"ok": False, "message": str(error), "game_files_changed": False}
        print(json.dumps(result, sort_keys=True))
        return 0 if result.get("ok") else 1

    result = inspect_virtual_deployment_backend() if args.probe else run_virtual_deployment_smoke_test(
        skse_layer_path=args.skse_layer,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(_main())
