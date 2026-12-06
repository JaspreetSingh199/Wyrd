"""Experimental rootless FUSE overlay backend for Wyrd virtual deployment.

The first milestone is an isolated smoke test. It never mounts over a real game
directory and never changes Skyrim, Steam, Proton, MO2 or saves.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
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

    if not layers:
        raise VirtualDeploymentError("At least one virtual mod layer is required.")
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
        "enb": root / "layer-enb",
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
    (directories["enb"] / "d3d11.dll").write_bytes(b"fixture: ENB binary layer")
    (directories["enb"] / "layer-precedence.txt").write_text("enb", encoding="utf-8")
    return directories


def _ensure_runtime_directory(game_path: Path) -> Path:
    """Return the runtime directory, accepting one already visible in the overlay."""
    runtime_dir = game_path / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    return runtime_dir


def _run_bind_smoke_worker(game_path: Path, merged_path: Path, upper_path: Path, mount: str, umount: str) -> dict:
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
            "skse64_loader.exe": b"fixture: SKSE loader layer",
            "d3d11.dll": b"fixture: ENB binary layer",
            "layer-precedence.txt": b"runtime override",
        }
        for relative, payload in expected.items():
            if (game_path / relative).read_bytes() != payload:
                raise VirtualDeploymentError(f"The game-path bind view returned unexpected content for {relative}.")
            checks.append(relative)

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
) -> dict:
    fixture = _prepare_smoke_fixture(root)
    command = build_fuse_overlay_command(
        fixture["base"], [fixture["skse"], fixture["enb"]],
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
            "skse64_loader.exe": b"fixture: SKSE loader layer",
            "d3d11.dll": b"fixture: ENB binary layer",
            "base-only.txt": b"base-only",
            "layer-precedence.txt": b"enb",
        }
        for relative, payload in expected.items():
            if (fixture["mount"] / relative).read_bytes() != payload:
                raise VirtualDeploymentError(f"Layered view returned unexpected content for {relative}.")
            checks.append(relative)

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
        if (fixture["enb"] / "layer-precedence.txt").read_text(encoding="utf-8") != "enb":
            raise VirtualDeploymentError("The ENB source layer was changed by a write through the virtual view.")
        checks.extend(["runtime-write-to-upper", "copy-up-without-source-modification"])

        bind_command = [
            unshare, "--mount", "--fork", "--propagation", "private",
            sys.executable, str(Path(__file__).resolve()),
            "--_bind-smoke-worker", str(fixture["base"]),
            str(fixture["mount"]), str(fixture["upper"]), mount, umount,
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
        if (fixture["enb"] / "layer-precedence.txt").read_text(encoding="utf-8") != "enb":
            raise VirtualDeploymentError("The ENB source layer changed during the nested bind-mount test.")
        checks.append("physical-game-path-restored")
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

    still_mounted = os.path.ismount(fixture["mount"])
    if still_mounted:
        failure = (failure + "; " if failure else "") + "The temporary FUSE mount is still present."
    log_tail = log_path.read_text(encoding="utf-8", errors="replace")[-1200:] if log_path.exists() else ""
    return {
        "ok": failure is None, "checks": checks,
        "mounted": mounted, "cleanly_unmounted": not still_mounted,
        "message": (
            "Isolated FUSE overlay passed: base + SKSE + ENB layers, nested private game-path bind mount, writable upper layer and cleanup verified."
            if failure is None else failure
        ),
        "log_tail": log_tail,
    }


def run_virtual_deployment_smoke_test(timeout: int = 35) -> dict:
    """Exercise FUSE layering inside a disposable, private user/mount namespace."""
    backend = inspect_virtual_deployment_backend()
    if not backend.get("available"):
        return {
            "ok": False, "backend": backend,
            "message": backend.get("message", "Virtual deployment prerequisites are unavailable."),
            "game_files_changed": False,
        }

    with tempfile.TemporaryDirectory(prefix="wyrd-virtual-deployment-") as temporary:
        root = Path(temporary)
        worker_command = [
            sys.executable, str(Path(__file__).resolve()),
            "--_smoke-worker", str(root),
            str(backend["fuse_overlayfs"]), str(backend["fusermount"]),
            str(backend["unshare"]), str(backend["mount"]), str(backend["umount"]),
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
            }
        except OSError as error:
            return {
                "ok": False, "backend": backend,
                "message": f"Could not start the isolated FUSE smoke test: {error}",
                "game_files_changed": False,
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
        if result.returncode != 0 and worker.get("ok"):
            worker["ok"] = False
            worker["message"] = "The isolated smoke-test worker exited unexpectedly."
        return worker


def _main() -> int:
    parser = argparse.ArgumentParser(description="Probe Wyrd's experimental rootless virtual-deployment backend.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--probe", action="store_true", help="Inspect Linux/FUSE tools without mounting.")
    group.add_argument("--smoke-test", action="store_true", help="Run a disposable layered FUSE test in a private namespace.")
    group.add_argument("--_smoke-worker", nargs=6, metavar=("ROOT", "FUSE_OVERLAYFS", "FUSERMOUNT", "UNSHARE", "MOUNT", "UMOUNT"))
    group.add_argument("--_bind-smoke-worker", nargs=5, metavar=("GAME_PATH", "MERGED_PATH", "UPPER_PATH", "MOUNT", "UMOUNT"))
    args = parser.parse_args()

    if args._bind_smoke_worker:
        try:
            result = _run_bind_smoke_worker(
                Path(args._bind_smoke_worker[0]), Path(args._bind_smoke_worker[1]),
                Path(args._bind_smoke_worker[2]), args._bind_smoke_worker[3],
                args._bind_smoke_worker[4],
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
            )
        except Exception as error:
            result = {"ok": False, "message": str(error), "game_files_changed": False}
        print(json.dumps(result, sort_keys=True))
        return 0 if result.get("ok") else 1

    result = inspect_virtual_deployment_backend() if args.probe else run_virtual_deployment_smoke_test()
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(_main())
