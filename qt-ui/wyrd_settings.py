"""Persistence for Wyrd's user-local GUI preferences.

This module owns only Wyrd settings. It never reads or manages
DepotDownloader's separate .NET Isolated Storage account store.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from proton_runtime import managed_paths

_DEPOTDOWNLOADER_SETTING_DEFAULTS = {
    "depotdownloader_remember_login": False,
    "depotdownloader_remembered_session_ready": False,
    "depotdownloader_latest_job": "",
}


def _read_payload(settings_path: Path) -> dict:
    if settings_path.is_symlink():
        raise OSError("Wyrd settings path is a symlink.")
    try:
        payload = json.loads(settings_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _write_payload(paths: dict[str, Path], payload: dict) -> None:
    config = paths["config"]
    settings = paths["settings"]
    if config.is_symlink() or settings.is_symlink():
        raise OSError("Wyrd settings path is symlinked; refusing to write.")
    config.mkdir(parents=True, exist_ok=True)
    temporary = settings.with_suffix(".tmp")
    if temporary.is_symlink():
        raise OSError("Wyrd temporary settings path is a symlink.")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, settings)
    except BaseException:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def update_settings_fields(fields: dict, home: Path | None = None) -> None:
    """Atomically update a small allowlist of Wyrd-owned, non-secret settings."""
    allowed = {
        "depotdownloader_remember_login",
        "depotdownloader_remembered_session_ready",
        "depotdownloader_latest_job",
    }
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"Unsupported Wyrd setting key(s): {', '.join(sorted(unknown))}")
    cleaned = {}
    for key, value in fields.items():
        if key in {
            "depotdownloader_remember_login",
            "depotdownloader_remembered_session_ready",
        }:
            cleaned[key] = bool(value)
        else:
            if not isinstance(value, str):
                raise ValueError("The latest DepotDownloader job path must be text.")
            cleaned[key] = value
    paths = managed_paths(home)
    payload = _read_payload(paths["settings"])
    payload.update(cleaned)
    payload["updated"] = datetime.now(timezone.utc).isoformat()
    _write_payload(paths, payload)


def write_settings(home: Path | None, proton_path: Path, game_path: Path,
                   xaudio2_compat: bool = False,
) -> None:
    paths = managed_paths(home)
    payload = _read_payload(paths["settings"])
    payload.update({
        "proton": str(proton_path.resolve()),
        "game_path": str(game_path.resolve()),
        "xaudio2_compat": bool(xaudio2_compat),
        "selected_mo2_instance_id": str(payload.get("selected_mo2_instance_id", "")),
        "first_run_completed": bool(payload.get("first_run_completed", False)),
        "updated": datetime.now(timezone.utc).isoformat(),
    })
    for key, value in _DEPOTDOWNLOADER_SETTING_DEFAULTS.items():
        payload.setdefault(key, value)
    _write_payload(paths, payload)


def read_settings(home: Path | None = None) -> dict:
    """Read persisted GUI selections without making or changing any files."""
    settings = managed_paths(home)["settings"]
    try:
        payload = _read_payload(settings)
    except OSError:
        return {}
    result = {}
    for key in ("proton", "game_path"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            result[key] = value
    result["xaudio2_compat"] = bool(payload.get("xaudio2_compat", False))
    result["first_run_completed"] = bool(payload.get("first_run_completed", False))
    selected_instance = payload.get("selected_mo2_instance_id")
    if isinstance(selected_instance, str) and selected_instance.strip():
        result["selected_mo2_instance_id"] = selected_instance.strip()
    result["depotdownloader_remember_login"] = bool(
        payload.get("depotdownloader_remember_login", False)
    )
    result["depotdownloader_remembered_session_ready"] = bool(
        payload.get("depotdownloader_remembered_session_ready", False)
    )
    latest_job = payload.get("depotdownloader_latest_job")
    if isinstance(latest_job, str) and latest_job.strip():
        result["depotdownloader_latest_job"] = latest_job
    return result


def reset_wyrd_settings(home: Path | None = None) -> dict:
    """Clear only Wyrd's GUI preferences; preserve MO2, registry, game and Steam data."""
    paths = managed_paths(home)
    config = paths["config"]
    settings = paths["settings"]
    if config.is_symlink() or settings.is_symlink():
        return {"ok": False, "message": "Wyrd settings path is symlinked; nothing was changed."}
    try:
        config_resolved = config.resolve(strict=True)
        settings.parent.resolve(strict=True)
        if settings.parent.resolve(strict=True) != config_resolved:
            return {"ok": False, "message": "Wyrd settings path is outside its configuration folder."}
        if settings.exists():
            if not settings.is_file():
                return {"ok": False, "message": "Wyrd settings is not a regular file; nothing was changed."}
            settings.unlink()
        return {
            "ok": True,
            "message": "Wyrd preferences cleared. MO2 files, registrations, Skyrim and Steam data were left untouched.",
        }
    except FileNotFoundError:
        return {"ok": True, "message": "Wyrd preferences were already clear."}
    except OSError as error:
        return {"ok": False, "message": f"Could not clear Wyrd settings: {error}"}


def mark_first_run_completed(home: Path | None = None) -> None:
    """Persist that the first-launch choices have been presented."""
    paths = managed_paths(home)
    payload = _read_payload(paths["settings"])
    payload["first_run_completed"] = True
    payload["updated"] = datetime.now(timezone.utc).isoformat()
    _write_payload(paths, payload)
