#!/usr/bin/env python3
"""Trace Wyrd's Skyrim Bethesda Installed Path registry flow.

Default mode is read-only: it records Wyrd's selected game/runtime, the owning
Steam root and AppID 489830 prefix, drive-map checks, system.reg's target key,
and a live Proton regedit export.

Pass --repair to run the same explicit repair function used by the GUI. That
mode requires Skyrim to be closed and an interactive confirmation. It records
the import .reg input and the import/export subprocess results. It never resets
the prefix or touches saves, MO2 instances, profiles, mods, or game files.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from downgrade_preflight import inspect_downgrade_quiescence
from proton_runtime import (
    _runtime_environment,
    _steam_root_for_game,
    inspect_proton_build,
    managed_paths,
)
from skyrim_detection import detect_skyrim
from skyrim_version import read_skyrim_runtime_version
from steam_drive_mapping import discover_wine_game_path, verify_wine_game_path
import steam_game_registry
from steam_prefix import APP_ID, steam_compat_prefix
from wyrd_settings import read_settings


REGISTRY_KEY = (
    r"HKEY_LOCAL_MACHINE\SOFTWARE\WOW6432Node\Bethesda Softworks"
    r"\Skyrim Special Edition"
)
MAX_CAPTURE_BYTES = 256 * 1024
_CAPTURE_ENV_KEYS = (
    "STEAM_COMPAT_CLIENT_INSTALL_PATH",
    "STEAM_COMPAT_DATA_PATH",
    "STEAM_COMPAT_APP_ID",
    "SteamAppId",
    "SteamGameId",
    "PROTON_LOG",
    "PROTON_NO_ESYNC",
    "WINEPREFIX",
)


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    return data.decode("utf-8-sig", errors="replace")


def _file_snapshot(path: Path, *, include_text: bool = True) -> dict:
    """Capture a bounded regular file without following symlinks."""
    snapshot = {
        "path": str(path),
        "exists": path.exists() or path.is_symlink(),
        "is_symlink": path.is_symlink(),
        "is_file": False,
    }
    if path.is_symlink():
        return snapshot
    try:
        if not path.is_file():
            return snapshot
        raw = path.read_bytes()
    except OSError as error:
        snapshot["read_error"] = str(error)
        return snapshot

    snapshot.update({
        "is_file": True,
        "size_bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    })
    if include_text:
        truncated = len(raw) > MAX_CAPTURE_BYTES
        snapshot["text"] = _decode(raw[:MAX_CAPTURE_BYTES])
        snapshot["text_truncated"] = truncated
    return snapshot


def _target_registry_section(path: Path) -> dict:
    """Return only the Bethesda Skyrim section, not the whole system.reg."""
    snapshot = _file_snapshot(path, include_text=False)
    if not snapshot.get("is_file"):
        return snapshot
    try:
        # The Bethesda key can occur well beyond the first 256 KiB of a large
        # Wine system.reg. Scan the complete file, but only retain the target
        # section (plus a few candidate headers) in the diagnostic report.
        decoded = _decode(path.read_bytes())
    except OSError as error:
        snapshot["read_error"] = str(error)
        return snapshot

    target = steam_game_registry._REGISTRY_SECTION
    active = False
    excerpt: list[str] = []
    candidate_headers: list[str] = []
    excerpt_size = 0
    for line in decoded.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and "]" in stripped:
            section = stripped[1:stripped.index("]")]
            normalized = section.replace("\\\\", "\\").casefold()
            prefix = "hkey_local_machine\\"
            if normalized.startswith(prefix):
                normalized = normalized[len(prefix):]
            if ("bethesda" in normalized or "skyrim" in normalized) and len(candidate_headers) < 20:
                candidate_headers.append(stripped[:500])
            active = normalized == target
            if active and excerpt_size < MAX_CAPTURE_BYTES:
                excerpt.append(line)
                excerpt_size += len(line) + 1
            continue
        if active and excerpt_size < MAX_CAPTURE_BYTES:
            excerpt.append(line)
            excerpt_size += len(line) + 1

    target_text = "\n".join(excerpt)
    snapshot["target_section_found"] = bool(excerpt)
    snapshot["target_section_excerpt"] = target_text[:MAX_CAPTURE_BYTES]
    snapshot["excerpt_truncated"] = excerpt_size > MAX_CAPTURE_BYTES
    snapshot["candidate_section_headers"] = candidate_headers
    snapshot["parsed_installed_path"] = steam_game_registry._read_installed_path(path)
    return snapshot


def _captured_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _command_tracer(events: list[dict]):
    """Patch subprocess.run briefly and record only the repair/export calls."""
    real_run = subprocess.run

    def traced_run(command, *args, **kwargs):
        argv = [os.fspath(item) if isinstance(item, os.PathLike) else str(item)
                for item in command]
        event = {
            "argv": argv,
            "cwd": str(kwargs.get("cwd")) if kwargs.get("cwd") is not None else None,
            "timeout_seconds": kwargs.get("timeout"),
            "environment": {
                key: (kwargs.get("env") or os.environ).get(key)
                for key in _CAPTURE_ENV_KEYS
                if (kwargs.get("env") or os.environ).get(key) is not None
            },
        }
        is_regedit = any(Path(part).name.casefold() == "regedit" for part in argv)
        if is_regedit and "/S" in argv:
            import_path = Path(argv[-1])
            event["operation"] = "registry_import"
            event["import_file_before"] = _file_snapshot(import_path)
        elif is_regedit and "/E" in argv:
            export_index = argv.index("/E") + 1
            export_path = Path(argv[export_index]) if export_index < len(argv) else None
            event["operation"] = "registry_export"
            event["export_path"] = str(export_path) if export_path else None
        else:
            event["operation"] = "other_subprocess"

        started = time.monotonic()
        try:
            completed = real_run(command, *args, **kwargs)
        except BaseException as error:
            event["duration_seconds"] = round(time.monotonic() - started, 3)
            event["exception"] = f"{type(error).__name__}: {error}"
            if isinstance(error, subprocess.TimeoutExpired):
                event["timeout_stdout"] = _captured_text(error.stdout)[:16000]
                event["timeout_stderr"] = _captured_text(error.stderr)[:16000]
            if event["operation"] == "registry_export" and event.get("export_path"):
                event["export_file_after"] = _file_snapshot(Path(event["export_path"]))
            events.append(event)
            raise

        event.update({
            "duration_seconds": round(time.monotonic() - started, 3),
            "return_code": completed.returncode,
            "stdout": _captured_text(completed.stdout)[:16000],
            "stderr": _captured_text(completed.stderr)[:16000],
        })
        if event["operation"] == "registry_export" and event.get("export_path"):
            event["export_file_after"] = _file_snapshot(Path(event["export_path"]))
            export_path = Path(event["export_path"])
            if not export_path.is_symlink() and export_path.is_file():
                event["exported_installed_path"] = (
                    steam_game_registry._read_installed_path(export_path)
                )
        events.append(event)
        return completed

    return patch.object(subprocess, "run", traced_run)


def _write_report(report: dict, requested_path: str | None) -> Path:
    if requested_path:
        output = Path(requested_path).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
    else:
        root = managed_paths()["root"]
        if root.is_symlink():
            raise OSError(f"Refusing to write diagnostics through a symlinked Wyrd data root: {root}")
        folder = root / "diagnostics"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        if folder.is_symlink():
            raise OSError(f"Refusing to write diagnostics through a symlink: {folder}")
        output = folder / (
            "skyrim-registry-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + ".json"
        )

    if output.is_symlink():
        raise OSError(f"Refusing to overwrite a symlink: {output}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(output, flags, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        output.unlink(missing_ok=True)
        raise
    return output


def _build_context(args, report: dict) -> dict:
    settings = read_settings()
    detected = detect_skyrim()
    saved_game = settings.get("game_path")
    detected_game = detected.get("game_dir") if detected.get("found") else None
    game_value = args.game or saved_game or detected_game
    proton_value = args.proton or settings.get("proton")

    report["settings"] = {
        "settings_file": str(managed_paths()["settings"]),
        "saved_game_path": saved_game,
        "saved_proton_path": settings.get("proton"),
        "game_path_source": (
            "command_line" if args.game else
            "saved_wyrd_settings" if saved_game else
            "steam_detection" if detected_game else "unavailable"
        ),
        "proton_path_source": "command_line" if args.proton else "saved_wyrd_settings",
    }
    report["steam_detection"] = detected
    if not game_value:
        raise RuntimeError(
            "Skyrim could not be resolved. Open Wyrd once or pass --game /path/to/Skyrim Special Edition."
        )
    if not proton_value:
        raise RuntimeError(
            "No saved Proton selection was found. Select a runtime in Wyrd or pass --proton /path/to/Proton."
        )

    game = Path(game_value).expanduser().resolve(strict=True)
    proton = Path(proton_value).expanduser().resolve(strict=True)
    steam = _steam_root_for_game(game, Path.home()).resolve(strict=True)
    prefix = steam_compat_prefix(steam).resolve(strict=True)
    system_reg = prefix / "pfx" / "system.reg"

    try:
        runtime_version = read_skyrim_runtime_version(game)
    except (OSError, RuntimeError, ValueError) as error:
        runtime_version = None
        report["runtime_version_error"] = str(error)

    mapping = discover_wine_game_path(prefix, game, steam)
    proton_build = inspect_proton_build(proton)
    mapping_verification = None
    if mapping.get("ok") and proton_build.get("ok"):
        mapping_verification = verify_wine_game_path(
            proton, prefix, steam, mapping["windows_game_path"]
        )

    report["paths"] = {
        "game": str(game),
        "game_runtime_version": runtime_version,
        "steam_root": str(steam),
        "steam_prefix": str(prefix),
        "pfx": str(prefix / "pfx"),
        "system_reg": str(system_reg),
        "proton_runtime": str(proton),
        "proton_launcher": str(proton / "proton"),
        "app_id": APP_ID,
    }
    report["proton_build_check"] = proton_build
    report["drive_mapping"] = mapping
    report["drive_mapping_verification"] = mapping_verification
    report["registry_file_before"] = _target_registry_section(system_reg)
    report["read_only_registry_check"] = steam_game_registry.configure_skyrim_se_registry(
        prefix, game, steam, proton,
        mapping.get("windows_game_path") if mapping.get("ok") else None,
    )
    report["process_quiescence"] = inspect_downgrade_quiescence(
        allow_steam=True, allow_mo2=True
    )
    return {
        "game": game,
        "proton": proton,
        "steam": steam,
        "prefix": prefix,
        "system_reg": system_reg,
        "mapping": mapping,
        "mapping_verification": mapping_verification,
    }


def _run_read_only_export(context: dict, report: dict) -> None:
    """Ask Proton to export the one key; this does not import or write registry data."""
    descriptor, raw_path = tempfile.mkstemp(prefix="wyrd-registry-probe-", suffix=".reg")
    os.close(descriptor)
    export_path = Path(raw_path)
    export_path.unlink(missing_ok=True)
    command = [
        str(context["proton"] / "proton"), "run", "regedit", "/E",
        str(export_path), REGISTRY_KEY,
    ]
    env = _runtime_environment(context["proton"], context["steam"], context["prefix"])
    try:
        with _command_tracer(report["subprocess_calls"]):
            completed = subprocess.run(
                command, cwd=str(context["steam"]), env=env,
                capture_output=True, text=True, timeout=120, check=False,
            )
        exported_path = (
            steam_game_registry._read_installed_path(export_path)
            if not export_path.is_symlink() and export_path.is_file() else None
        )
        expected_path = context["mapping"]["windows_game_path"].rstrip("\\") + "\\"
        report["read_only_live_export"] = {
            "return_code": completed.returncode,
            "expected_installed_path": expected_path,
            "exported_installed_path": exported_path,
            "matches_expected_path": bool(
                exported_path and exported_path.casefold() == expected_path.casefold()
            ),
            "export_file": _file_snapshot(export_path),
        }
    finally:
        export_path.unlink(missing_ok=True)


def _run_repair(context: dict, report: dict) -> None:
    quiescence = report["process_quiescence"]
    if not quiescence.get("ok"):
        report["repair"] = {
            "started": False,
            "message": quiescence.get("message", "Skyrim must be closed before repair."),
        }
        return
    if not sys.stdin.isatty():
        report["repair"] = {
            "started": False,
            "message": "Interactive confirmation is required. Run this command in a terminal.",
        }
        return

    print("\nThis will run Wyrd's existing explicit registry repair.")
    print("It changes only Bethesda Installed Path in the existing AppID 489830 prefix.")
    print("It does not reset the prefix or touch saves, MO2 data, or Skyrim game files.")
    if input('Type REPAIR to continue: ').strip() != "REPAIR":
        report["repair"] = {"started": False, "message": "User cancelled; no registry changes were made."}
        return

    report["repair"] = {"started": True}
    with _command_tracer(report["subprocess_calls"]):
        result = steam_game_registry.repair_skyrim_se_registry(
            context["prefix"], context["game"], context["steam"],
            context["proton"], context["mapping"]["windows_game_path"],
        )
    report["repair"]["result"] = result
    report["registry_file_after"] = _target_registry_section(context["system_reg"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", help="Override the Skyrim game directory saved by Wyrd.")
    parser.add_argument("--proton", help="Override the Proton runtime path saved by Wyrd.")
    parser.add_argument(
        "--repair", action="store_true",
        help="Run the real registry repair after safety checks and typing REPAIR.",
    )
    parser.add_argument("--output", help="Write the JSON trace to this path instead of Wyrd's diagnostics folder.")
    args = parser.parse_args()

    report = {
        "tool": "Wyrd Skyrim registry diagnostic",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "host": {
            "platform": platform.platform(),
            "python": sys.version,
            "cwd": os.getcwd(),
        },
        "mode": "explicit_repair_with_trace" if args.repair else "read_only_live_export",
        "subprocess_calls": [],
    }
    exit_code = 0
    try:
        context = _build_context(args, report)
        report["summary"] = {
            "mapping_ok": bool(context["mapping"].get("ok")),
            "proton_path_verification_ok": bool(
                (context["mapping_verification"] or {}).get("ok")
            ),
            "system_reg_installed_path": report["registry_file_before"].get(
                "parsed_installed_path"
            ),
            "processes_safe_for_repair": bool(report["process_quiescence"].get("ok")),
        }
        if not context["mapping"].get("ok"):
            report["operation"] = "stopped_before_proton"
            report["stop_reason"] = context["mapping"].get("message")
            exit_code = 2
        elif not context["mapping_verification"].get("ok"):
            report["operation"] = "stopped_before_proton"
            report["stop_reason"] = (
                context["mapping_verification"].get("message")
                if context["mapping_verification"] else
                "Selected Proton runtime failed its local validation."
            )
            exit_code = 2
        elif not report["process_quiescence"].get("ok"):
            report["operation"] = "stopped_before_proton"
            report["stop_reason"] = report["process_quiescence"].get(
                "message", "Close Skyrim before running Proton diagnostics."
            )
            exit_code = 2
        elif args.repair:
            _run_repair(context, report)
            if not report["repair"].get("result", {}).get("ok", False):
                exit_code = 1
        else:
            _run_read_only_export(context, report)
            read_only_export = report.get("read_only_live_export", {})
            report["summary"]["live_export_matches_expected"] = bool(
                read_only_export.get("matches_expected_path")
            )
            if (
                read_only_export.get("return_code") != 0
                or not read_only_export.get("matches_expected_path")
            ):
                exit_code = 1
    except Exception as error:
        report["fatal_error"] = f"{type(error).__name__}: {error}"
        exit_code = 2

    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    try:
        output = _write_report(report, args.output)
    except OSError as error:
        print(f"Could not write diagnostic report: {error}", file=sys.stderr)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return max(exit_code, 2)

    print(f"\nDiagnostic report written to:\n{output}")
    print(f"Mode: {report['mode']}")
    print(f"Result: {'OK' if exit_code == 0 else 'NEEDS INVESTIGATION'}")
    if report.get("stop_reason"):
        print("Stopped safely: " + report["stop_reason"])
    elif report.get("repair", {}).get("message"):
        print(report["repair"]["message"])
    elif report.get("repair", {}).get("result"):
        print(report["repair"]["result"].get("message", "Repair finished."))
    elif report.get("read_only_live_export"):
        print(
            "Live exported Installed Path: "
            + str(report["read_only_live_export"].get("exported_installed_path") or "(missing)")
        )
    print("Share this JSON report so the command, outputs and registry evidence can be reviewed.")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
