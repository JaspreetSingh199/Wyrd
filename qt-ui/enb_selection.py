"""ENB library selection for Wyrd-managed MO2 launches.

Importing a package never deploys it. This module stores one explicit,
per-game launch selection and leaves legacy physical-deployment records
read-only. The production launcher uses this selection, never legacy Apply
markers.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

import enb_manager


_SELECTION_SCHEMA = 1
_SELECTION_OWNER = "Wyrd-ENB-LaunchSelection"
_KINDS = ("binaries", "setups")


class EnbSelectionError(RuntimeError):
    """The ENB launch selection or a legacy deployment could not be verified."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _game(game_path: Path) -> Path:
    try:
        return enb_manager._game_root(Path(game_path).expanduser())
    except Exception as error:
        raise EnbSelectionError(f"Skyrim could not be verified for ENB selection: {error}") from error


def _selection_path(game: Path, *, create: bool = False) -> Path:
    try:
        state = enb_manager._game_state_root(game, create=create)
        path = state / "selection.json"
        if path.is_symlink():
            raise EnbSelectionError(f"Wyrd's ENB launch-selection record is a symlink: {path}")
        if path.exists() and not path.is_file():
            raise EnbSelectionError(f"Wyrd's ENB launch-selection path is not a regular file: {path}")
        return path
    except EnbSelectionError:
        raise
    except Exception as error:
        raise EnbSelectionError(f"Could not access Wyrd's ENB launch-selection store safely: {error}") from error


def _inspect_legacy_deployments(game: Path) -> dict:
    """Read old physical Apply records without modifying or deleting them."""
    result = {}
    for kind in _KINDS:
        try:
            state = enb_manager._diagnose_active_state(game, kind)
            record = enb_manager._read_active_record(game, kind)
            result[kind] = {
                "status": state.get("status", "attention"),
                "package_id": record.get("package_id") if record else None,
                "file_count": state.get("file_count", 0),
                "missing_files": list(state.get("missing_files", [])),
                "message": state.get("message", ""),
                "state_record_path": str(enb_manager._active_path(game, kind)),
            }
        except Exception as error:
            result[kind] = {
                "status": "attention",
                "package_id": None,
                "file_count": 0,
                "missing_files": [],
                "message": str(error),
                "state_record_path": str(enb_manager._active_path(game, kind)),
            }
    return result


def _inspect_physical_enb_files(game: Path) -> list[str]:
    """Find common ENB root signatures without following links or changing files."""
    signatures = {
        "d3d11.dll",
        "d3dcompiler_46e.dll",
        "enblocal.ini",
        "enbseries.ini",
        "enbseries",
    }
    try:
        entries = {
            entry.name.casefold(): entry
            for entry in game.iterdir()
        }
    except OSError as error:
        raise EnbSelectionError(
            f"Could not inspect Skyrim's root for pre-existing ENB files: {error}"
        ) from error
    found = []
    for signature in sorted(signatures):
        entry = entries.get(signature.casefold())
        if entry is None:
            continue
        if signature == "enbseries" and entry.is_dir() and not entry.is_symlink():
            # A legacy Apply transaction can leave an empty directory after
            # all owned files were removed. Empty directories do not shadow a
            # virtual lower layer, but nested files or links must be surfaced.
            contains_payload = False

            def fail_on_walk_error(error):
                raise error

            for directory, subdirs, filenames in os.walk(
                entry, topdown=True, followlinks=False, onerror=fail_on_walk_error,
            ):
                current = Path(directory)
                if filenames or any((current / name).is_symlink() for name in subdirs):
                    contains_payload = True
                    break
            if not contains_payload:
                continue
        found.append(
            f"{entry.name} ({'symlink' if entry.is_symlink() else 'present'})"
        )
    return found


def _physical_enb_blocker(game: Path) -> str | None:
    files = _inspect_physical_enb_files(game)
    if not files:
        return None
    return (
        "ENB-related files are already present in the physical Skyrim folder: "
        + ", ".join(files)
        + ". Wyrd will not claim ENB is disabled or layer a virtual preset over them. "
        "Resolve the existing physical installation before using the new virtual ENB workflow."
    )


def _package_physical_conflicts(game: Path, kind: str, package_id: str, package: dict | None = None) -> list[str]:
    """Reject selected package destinations already present in physical Skyrim."""
    package = package or enb_manager._load_package(kind, package_id, verify=True)
    conflicts = []
    for relative in package["files"]:
        try:
            target = enb_manager._game_target(game, relative)
            if target.exists() or target.is_symlink():
                conflicts.append(f"{relative} (already exists in Skyrim)")
        except Exception as error:
            conflicts.append(f"{relative} ({error})")
    return conflicts


def _legacy_blocker(legacy: dict) -> str | None:
    blocked = []
    for kind, state in legacy.items():
        status = state.get("status")
        if status in {"inactive", "stale_missing"}:
            continue
        label = "ENB binaries" if kind == "binaries" else "ENB preset files"
        blocked.append(
            f"{label}: {state.get('message') or 'a previous physical deployment could not be verified'} "
            f"({state.get('state_record_path', 'legacy state path')})"
        )
    if not blocked:
        return None
    return (
        "A previous physical ENB deployment still has files present or cannot be verified. "
        "Wyrd will not layer a new virtual setup over it. Resolve this legacy deployment first: "
        + " | ".join(blocked)
    )


def assert_no_legacy_physical_enb(game_path: Path) -> dict:
    """Verify that Wyrd's base-only direct launch will not expose a physical ENB install."""
    game = _game(game_path)
    legacy = _inspect_legacy_deployments(game)
    blocker = _legacy_blocker(legacy) or _physical_enb_blocker(game)
    if blocker:
        raise EnbSelectionError(blocker)
    return {"ok": True, "game_path": str(game), "message": "No legacy or physical ENB installation was detected."}


def _read_selection(game: Path) -> dict:
    path = _selection_path(game)
    if path.is_symlink():
        raise EnbSelectionError(f"Wyrd's ENB launch-selection record is a symlink: {path}")
    if not path.exists():
        return {
            "enabled": False,
            "binary_package_id": None,
            "setup_package_id": None,
            "updated_at": None,
            "state_record_path": str(path),
        }
    if not path.is_file():
        raise EnbSelectionError(f"Wyrd's ENB launch-selection record is not a regular file: {path}")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise EnbSelectionError(f"Could not read Wyrd's ENB launch selection: {error}") from error
    if (
        not isinstance(record, dict)
        or record.get("managed_by") != _SELECTION_OWNER
        or record.get("schema") != _SELECTION_SCHEMA
        or record.get("game_path") != str(game)
        or not isinstance(record.get("enabled"), bool)
    ):
        raise EnbSelectionError(
            f"Wyrd's ENB launch-selection record is invalid or belongs to another game: {path}"
        )

    binary_id = record.get("binary_package_id")
    setup_id = record.get("setup_package_id")
    for label, package_id in (("binaries", binary_id), ("setup", setup_id)):
        if package_id is not None and (
            not isinstance(package_id, str)
            or not re.fullmatch(r"[a-f0-9]{32}", package_id)
        ):
            raise EnbSelectionError(f"The selected ENB {label} package identifier is invalid.")
    if record["enabled"] != bool(binary_id or setup_id):
        raise EnbSelectionError("The ENB enabled flag does not match its selected packages.")
    return {
        "enabled": record["enabled"],
        "binary_package_id": binary_id,
        "setup_package_id": setup_id,
        "updated_at": record.get("updated_at"),
        "state_record_path": str(path),
    }


def inspect_enb_launch_selection(game_path: Path) -> dict:
    """Return saved selection, package verification and read-only legacy safety."""
    game = _game(game_path)
    legacy = _inspect_legacy_deployments(game)
    try:
        physical_enb_files = _inspect_physical_enb_files(game)
        physical_scan_error = None
    except Exception as error:
        physical_enb_files = []
        physical_scan_error = f"Could not verify whether ENB files remain in Skyrim: {error}"
    blocker = _legacy_blocker(legacy) or physical_scan_error
    if blocker is None and physical_enb_files:
        blocker = (
            "ENB-related files are already present in the physical Skyrim folder: "
            + ", ".join(physical_enb_files)
            + ". Wyrd will not claim ENB is disabled or layer a virtual preset over them. "
            "Resolve the existing physical installation before using the new virtual ENB workflow."
        )
    try:
        selection = _read_selection(game)
    except Exception as error:
        try:
            state_path = str(enb_manager._game_state_root(game) / "selection.json")
        except Exception:
            state_path = "Wyrd's ENB selection path could not be resolved"
        return {
            "ok": False,
            "game_path": str(game),
            "enabled": False,
            "binary_package_id": None,
            "setup_package_id": None,
            "selected_packages": {},
            "legacy": legacy,
            "can_disable": False,
            "physical_enb_files": physical_enb_files,
            "state_record_path": state_path,
            "message": str(error),
        }

    selected_packages = {}
    package_error = None
    for kind, key in (("binaries", "binary_package_id"), ("setups", "setup_package_id")):
        package_id = selection[key]
        if package_id:
            try:
                package = enb_manager._load_package(kind, package_id, verify=True)
                conflicts = _package_physical_conflicts(game, kind, package_id, package)
                if conflicts:
                    package_error = (
                        f"The selected ENB {kind} package overlaps files already present in the physical Skyrim folder: "
                        + "; ".join(conflicts[:8])
                        + ". Wyrd will not layer it over a possible physical ENB installation."
                    )
                    selected_packages[kind] = {
                        "package_id": package_id,
                        "name": package.get("name") or "ENB package",
                        "file_count": len(package["files"]),
                        "physical_conflicts": conflicts,
                    }
                    break
                selected_packages[kind] = {
                    "package_id": package_id,
                    "name": package.get("name") or "ENB package",
                    "file_count": len(package["files"]),
                }
            except Exception as error:
                package_error = (
                    f"The selected ENB {kind} package is no longer verified: {error}"
                )
                break

    if blocker:
        message = blocker
        ready = False
        can_disable = bool(selection["enabled"])
    elif package_error:
        message = package_error + (
            " Use Disable ENB to clear the saved launch selection, or repair the package."
            if selection["enabled"] else ""
        )
        ready = False
        can_disable = bool(selection["enabled"])
    else:
        message = (
            "ENB is enabled for Wyrd-managed MO2 launches."
            if selection["enabled"] else
            "ENB is disabled. Imported packages remain in the library."
        )
        ready = True
        can_disable = bool(selection["enabled"])

    return {
        "ok": ready,
        "game_path": str(game),
        **selection,
        "selected_packages": selected_packages,
        "legacy": legacy,
        "physical_enb_files": physical_enb_files,
        "can_disable": can_disable,
        "message": message,
    }

def load_enb_launch_selection(game_path: Path) -> dict:
    """Return only a verified selection suitable for production launch composition."""
    result = inspect_enb_launch_selection(game_path)
    if not result.get("ok"):
        raise EnbSelectionError(result.get("message", "The ENB launch selection could not be verified."))
    return result


def _write_selection(game: Path, *, enabled: bool, binary_id: str | None, setup_id: str | None) -> dict:
    path = _selection_path(game, create=True)
    payload = {
        "managed_by": _SELECTION_OWNER,
        "schema": _SELECTION_SCHEMA,
        "game_path": str(game),
        "enabled": bool(enabled),
        "binary_package_id": binary_id if enabled else None,
        "setup_package_id": setup_id if enabled else None,
        "updated_at": _utc_now(),
    }
    enb_manager._write_json_atomic(path, payload)
    verified = _read_selection(game)
    if (
        verified["enabled"] != payload["enabled"]
        or verified["binary_package_id"] != payload["binary_package_id"]
        or verified["setup_package_id"] != payload["setup_package_id"]
    ):
        raise EnbSelectionError(
            f"The ENB launch selection could not be verified after saving: {path}"
        )
    return {
        **verified,
        "ok": True,
        "message": (
            "ENB launch selection saved. Skyrim's physical files were not changed."
            if enabled else
            "ENB disabled for future Wyrd-managed MO2 launches. No files were removed from Skyrim."
        ),
    }


def set_enb_launch_package(game_path: Path, kind: str, package_id: str | None) -> dict:
    """Set or clear one package slot for Wyrd-managed MO2 launches; never deploy physically."""
    if kind not in _KINDS:
        raise EnbSelectionError("Unknown ENB package type.")
    game = _game(game_path)
    legacy = _inspect_legacy_deployments(game)
    blocker = _legacy_blocker(legacy) or _physical_enb_blocker(game)
    if blocker:
        raise EnbSelectionError(blocker)
    package = None
    if package_id is not None:
        try:
            package = enb_manager._load_package(kind, package_id, verify=True)
            conflicts = _package_physical_conflicts(game, kind, package_id, package)
            if conflicts:
                raise EnbSelectionError(
                    f"The selected ENB {kind} package overlaps files already present in the physical Skyrim folder: "
                    + "; ".join(conflicts[:8])
                    + ". Wyrd will not layer it over a possible physical ENB installation."
                )
        except EnbSelectionError:
            raise
        except Exception as error:
            raise EnbSelectionError(f"The selected ENB {kind} package could not be verified: {error}") from error
    current = _read_selection(game)
    binary_id = current["binary_package_id"]
    setup_id = current["setup_package_id"]
    if kind == "binaries":
        binary_id = package_id
    else:
        setup_id = package_id
    result = _write_selection(
        game, enabled=bool(binary_id or setup_id),
        binary_id=binary_id, setup_id=setup_id,
    )
    result["selected_package"] = {
        "kind": kind,
        "package_id": package_id,
        "name": (package.get("name") or "ENB package") if package else None,
    }
    if package is None:
        result["message"] = (
            f"Cleared the ENB {kind} selection for Wyrd-managed MO2 launches. "
            "Other ENB selections were preserved. No Skyrim files were changed."
        )
    else:
        result["message"] = (
            f"Selected {package.get('name') or 'ENB package'} for Wyrd-managed MO2 launches. "
            "No files were copied to Skyrim."
        )
    return result


def disable_enb_for_launch(game_path: Path) -> dict:
    """Clear both virtual ENB selections without touching legacy physical files."""
    game = _game(game_path)
    return _write_selection(game, enabled=False, binary_id=None, setup_id=None)


def remove_enb_launch_package(game_path: Path, kind: str, package_id: str) -> dict:
    """Delete a verified library package only when no launch or legacy record owns it."""
    if kind not in _KINDS:
        raise EnbSelectionError("Unknown ENB package type.")
    game = _game(game_path)
    legacy = _inspect_legacy_deployments(game)
    blocker = _legacy_blocker(legacy) or _physical_enb_blocker(game)
    if blocker:
        raise EnbSelectionError(blocker)
    selection = _read_selection(game)
    selected_id = selection["binary_package_id"] if kind == "binaries" else selection["setup_package_id"]
    if selection["enabled"] and selected_id == package_id:
        raise EnbSelectionError(
            "This package is selected for Wyrd-managed MO2 launches. Select another package or disable ENB before removing it."
        )
    # Keep a package referenced by a legacy, now-absent deployment record so
    # the original library and recovery metadata remain inspectable.
    for legacy_kind, state in legacy.items():
        if state.get("package_id") == package_id:
            raise EnbSelectionError(
                f"This package is referenced by the preserved legacy {legacy_kind} state record. "
                "It was left untouched."
            )
    try:
        enb_manager._load_package(kind, package_id, verify=True)
        package_root = enb_manager._package_path(kind, package_id)
        if package_root.is_symlink() or not package_root.is_dir():
            raise EnbSelectionError("The selected ENB package storage path is missing or unsafe.")
        shutil.rmtree(package_root)
    except EnbSelectionError:
        raise
    except Exception as error:
        raise EnbSelectionError(f"Could not remove the selected ENB package safely: {error}") from error
    return {"ok": True, "message": "Removed the verified ENB package from Wyrd's library."}
