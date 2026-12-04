"""Steam appmanifest update-protection and exact original-manifest restore.

This is an explicitly requested best-effort Steam metadata workaround, not a
Valve-supported update lock. Steam must be fully closed before either action.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from downgrade_preflight import inspect_downgrade_quiescence
from proton_runtime import managed_paths
from skyrim_depot_catalog import STEAM_APP_ID, STEAM_DEPOT_IDS


# Verified against SteamDB's public branch/depot pages on 2026-12-03.
# These are the currently published public-build identifiers, deliberately
# distinct from the older depot manifests used for the selected downgrade.
CURRENT_PUBLIC_BUILD_ID = "24914197"
CURRENT_PUBLIC_BUILD_CHECKED = "2026-12-03"
CURRENT_PUBLIC_DEPOTS: dict[str, dict[str, str]] = {
    "489831": {"manifest": "4940892828028256588", "size": "7492390909"},
    "489832": {"manifest": "5728778377666085157", "size": "8566183335"},
    "489833": {"manifest": "4886117324142477814", "size": "37157144"},
}


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _steamapps_for_game(
    game_directory: Path, *, require_manifest: bool = True
) -> tuple[Path, Path]:
    game = Path(game_directory).expanduser()
    if game.is_symlink() or not game.is_dir():
        raise RuntimeError("The detected Skyrim directory is missing or symlinked.")
    resolved_game = game.resolve(strict=True)
    steamapps = resolved_game.parent.parent
    if (
        steamapps.name.casefold() != "steamapps"
        or resolved_game.parent.name.casefold() != "common"
        or not steamapps.is_dir()
    ):
        raise RuntimeError("The Skyrim installation is not directly inside a Steam steamapps/common library.")
    if steamapps.is_symlink():
        raise RuntimeError("The Steam library's steamapps directory is symlinked.")
    manifest = steamapps / f"appmanifest_{STEAM_APP_ID}.acf"
    if manifest.is_symlink():
        raise RuntimeError(f"Steam's appmanifest for AppID {STEAM_APP_ID} is symlinked.")
    if require_manifest and not manifest.is_file():
        raise RuntimeError(f"Steam's appmanifest for AppID {STEAM_APP_ID} is missing.")
    return steamapps.resolve(strict=True), manifest


def _tokenize_vdf(text: str) -> list[str]:
    tokens: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char.isspace():
            index += 1
            continue
        if text.startswith("//", index):
            newline = text.find("\n", index)
            index = len(text) if newline < 0 else newline + 1
            continue
        if char in "{}":
            tokens.append(char)
            index += 1
            continue
        if char != '"':
            raise RuntimeError(
                f"Unsupported unquoted token in Steam appmanifest at character {index}."
            )
        index += 1
        value: list[str] = []
        while index < len(text):
            char = text[index]
            if char == '"':
                index += 1
                break
            if char == "\\":
                index += 1
                if index >= len(text):
                    raise RuntimeError("Steam appmanifest ends with an incomplete escape.")
                escaped = text[index]
                if escaped in {'"', "\\"}:
                    value.append(escaped)
                else:
                    value.extend(["\\", escaped])
                index += 1
                continue
            value.append(char)
            index += 1
        else:
            raise RuntimeError("Steam appmanifest contains an unterminated quoted string.")
        tokens.append("".join(value))
    return tokens


def _parse_vdf(text: str) -> dict[str, Any]:
    tokens = _tokenize_vdf(text)
    index = 0

    def parse_object(nested: bool) -> dict[str, Any]:
        nonlocal index
        result: dict[str, Any] = {}
        while index < len(tokens):
            token = tokens[index]
            if token == "}":
                if not nested:
                    raise RuntimeError("Steam appmanifest has an unexpected closing brace.")
                index += 1
                return result
            if token == "{":
                raise RuntimeError("Steam appmanifest has an unexpected opening brace.")
            key = token
            if key in result:
                raise RuntimeError(f"Steam appmanifest contains a duplicate key: {key}")
            index += 1
            if index >= len(tokens):
                raise RuntimeError(f"Steam appmanifest has no value for key: {key}")
            value_token = tokens[index]
            if value_token == "{":
                index += 1
                result[key] = parse_object(True)
            elif value_token == "}":
                raise RuntimeError(f"Steam appmanifest has an invalid value for key: {key}")
            else:
                result[key] = value_token
                index += 1
        if nested:
            raise RuntimeError("Steam appmanifest contains an unterminated object.")
        return result

    result = parse_object(False)
    if index != len(tokens):
        raise RuntimeError("Steam appmanifest contains trailing unparsed data.")
    return result


def _quote_vdf(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _serialize_vdf(root: dict[str, Any]) -> str:
    lines: list[str] = []

    def emit(key: str, value: Any, depth: int) -> None:
        indent = "\t" * depth
        lines.append(f"{indent}{_quote_vdf(str(key))}")
        if isinstance(value, dict):
            lines[-1] += ""
            lines.append(f"{indent}{{")
            for child_key, child_value in value.items():
                emit(str(child_key), child_value, depth + 1)
            lines.append(f"{indent}}}")
        elif isinstance(value, str):
            # Scalar keys use one-line KeyValues formatting.
            lines[-1] += f"\t{_quote_vdf(value)}"
        else:
            raise RuntimeError(f"Unsupported value type in Steam appmanifest key {key!r}.")

    for key, value in root.items():
        emit(str(key), value, 0)
    return "\n".join(lines) + "\n"


def _write_atomic(path: Path, data: bytes, mode: int) -> None:
    if path.is_symlink() or not path.parent.is_dir() or path.parent.is_symlink():
        raise RuntimeError("Steam appmanifest path or parent directory became unsafe.")
    temporary = path.with_name(f".{path.name}.wyrd-{uuid.uuid4().hex}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    # Always create the temporary with owner-write permission. The final
    # manifest may itself be read-only; apply its requested mode only after
    # the atomic replacement has completed.
    descriptor = os.open(temporary, flags, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        os.chmod(path, mode & 0o777)
        directory_fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except BaseException:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _backup_root() -> Path:
    root = managed_paths()["root"]
    if root.is_symlink():
        raise RuntimeError("Wyrd's data directory is symlinked; refusing to back up the Steam manifest.")
    parent = root / "downgrader" / "manifest-backups"
    for component in (root / "downgrader", parent):
        if component.is_symlink():
            raise RuntimeError(f"Wyrd manifest backup directory is symlinked: {component}")
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    return parent.resolve(strict=True)


def _verify_all_closed() -> None:
    state = inspect_downgrade_quiescence()
    if not state.get("ok"):
        raise RuntimeError(
            state.get("message", "Steam, MO2 and Skyrim must be fully closed before changing the manifest.")
        )


def _manifest_counter(app_state: dict[str, Any], key: str) -> int:
    """Read a non-negative Steam byte counter, failing closed on malformed data."""
    value = str(app_state.get(key, "0"))
    if not value.isdigit():
        raise RuntimeError(
            f"Steam appmanifest contains an invalid {key} value ({value!r}); "
            "Wyrd cannot safely determine whether an update is pending."
        )
    return int(value)


def _validate_no_pending_update(steamapps: Path, app_state: dict[str, Any]) -> None:
    """Reject incomplete update work, not completed byte counters left in the ACF.

    Steam can retain the final download/staging totals after an operation has
    completed. The counters are therefore compared as pairs instead of requiring
    every field to be zero. Live Steam processes are checked separately before
    this function is reached.
    """
    for relative in (
        Path("downloading") / STEAM_APP_ID,
        Path("temp") / STEAM_APP_ID,
    ):
        candidate = steamapps / relative
        if candidate.exists() or candidate.is_symlink():
            raise RuntimeError(
                f"Steam has an existing update/download workspace at {candidate}. "
                "Wyrd will not delete or alter it; resolve the pending update manually first."
            )

    bytes_to_download = _manifest_counter(app_state, "BytesToDownload")
    bytes_downloaded = _manifest_counter(app_state, "BytesDownloaded")
    if bytes_downloaded < bytes_to_download:
        raise RuntimeError(
            "Steam appmanifest reports an incomplete download "
            f"({bytes_downloaded} of {bytes_to_download} bytes). "
            "Wyrd will not patch the manifest."
        )

    bytes_to_stage = _manifest_counter(app_state, "BytesToStage")
    bytes_staged = _manifest_counter(app_state, "BytesStaged")
    if bytes_staged < bytes_to_stage:
        raise RuntimeError(
            "Steam appmanifest reports incomplete staging "
            f"({bytes_staged} of {bytes_to_stage} bytes). "
            "Wyrd will not patch the manifest."
        )

    staging_size = _manifest_counter(app_state, "StagingSize")
    if staging_size:
        raise RuntimeError(
            f"Steam appmanifest reports StagingSize={staging_size}; "
            "a staging workspace may still be active. Wyrd will not patch it."
        )

    scheduled_update = _manifest_counter(app_state, "ScheduledAutoUpdate")
    if scheduled_update:
        raise RuntimeError(
            f"Steam appmanifest reports ScheduledAutoUpdate={scheduled_update}. "
            "Resolve the scheduled update before continuing."
        )

    installed_build = str(app_state.get("buildid", "")).strip()
    target_build = str(app_state.get("TargetBuildID", "")).strip()
    if installed_build and target_build and installed_build != target_build:
        raise RuntimeError(
            f"Steam appmanifest target build {target_build} differs from installed build "
            f"{installed_build}; an update may be pending. Wyrd will not patch it."
        )


def protect_skyrim_manifest(game_directory: Path) -> dict:
    """Back up and patch appmanifest_489830.acf to the current public build.

    The installed game files are not modified. The ACF is made read-only after
    its backup and atomic replacement, but Steam can still override this
    unofficial protection. Never call while Steam is running.
    """
    _verify_all_closed()
    steamapps, manifest_path = _steamapps_for_game(game_directory)
    original_bytes = manifest_path.read_bytes()
    original_mode = stat.S_IMODE(manifest_path.stat(follow_symlinks=False).st_mode)
    try:
        text = original_bytes.decode("utf-8-sig")
        document = _parse_vdf(text)
    except (UnicodeDecodeError, RuntimeError) as error:
        raise RuntimeError(f"Could not safely parse Steam's appmanifest: {error}") from error

    app_state = document.get("AppState")
    if not isinstance(app_state, dict):
        raise RuntimeError("Steam appmanifest is missing its AppState object.")
    if str(app_state.get("appid", "")) != STEAM_APP_ID:
        raise RuntimeError("The selected appmanifest does not identify Skyrim Special Edition.")
    if str(app_state.get("installdir", "")) != Path(game_directory).name:
        raise RuntimeError("Steam appmanifest installdir does not match the detected Skyrim folder.")
    _validate_no_pending_update(steamapps, app_state)
    if str(app_state.get("StateFlags", "")) != "4":
        raise RuntimeError(
            f"Steam appmanifest StateFlags is {app_state.get('StateFlags', 'missing')}, not fully installed (4). "
            "Wyrd will not patch an incomplete or transitional installation."
        )

    installed_depots = app_state.get("InstalledDepots")
    if not isinstance(installed_depots, dict):
        raise RuntimeError("Steam appmanifest has no InstalledDepots object.")
    extra_depots = set(installed_depots) - set(STEAM_DEPOT_IDS)
    missing_depots = set(STEAM_DEPOT_IDS) - set(installed_depots)
    if extra_depots:
        raise RuntimeError(
            "This Skyrim installation has additional installed depots "
            f"({', '.join(sorted(extra_depots))}), likely language or optional depots. "
            "Wyrd's update-protection catalog currently covers only the three standard English depots."
        )
    if missing_depots:
        raise RuntimeError(
            "Steam appmanifest is missing expected Skyrim depots: "
            + ", ".join(sorted(missing_depots))
        )
    for depot_id in STEAM_DEPOT_IDS:
        entry = installed_depots.get(depot_id)
        if not isinstance(entry, dict):
            raise RuntimeError(f"Steam appmanifest has an invalid InstalledDepots entry for {depot_id}.")

    backup_root = _backup_root()
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_directory = backup_root / f"{timestamp}-{uuid.uuid4().hex[:10]}"
    backup_directory.mkdir(mode=0o700, parents=False, exist_ok=False)
    backup_file = backup_directory / manifest_path.name
    metadata_file = backup_directory / "backup.json"
    try:
        shutil.copy2(manifest_path, backup_file, follow_symlinks=False)
        backup_bytes = backup_file.read_bytes()
        if _sha256_bytes(backup_bytes) != _sha256_bytes(original_bytes):
            raise RuntimeError("Steam manifest backup did not match the original file.")
        backup_metadata = {
            "schema_version": 1,
            "app_id": STEAM_APP_ID,
            "manifest_path": str(manifest_path),
            "original_mode": original_mode,
            "original_sha256": _sha256_bytes(original_bytes),
            "backup_file": str(backup_file),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "current_public_build_id": CURRENT_PUBLIC_BUILD_ID,
            "current_public_build_checked": CURRENT_PUBLIC_BUILD_CHECKED,
            "current_public_depots": CURRENT_PUBLIC_DEPOTS,
        }
        metadata_file.write_text(json.dumps(backup_metadata, indent=2) + "\n", encoding="utf-8")
        os.chmod(metadata_file, 0o600)

        app_state["StateFlags"] = "4"
        app_state["SizeOnDisk"] = str(
            sum(int(values["size"]) for values in CURRENT_PUBLIC_DEPOTS.values())
        )
        app_state["buildid"] = CURRENT_PUBLIC_BUILD_ID
        app_state["TargetBuildID"] = CURRENT_PUBLIC_BUILD_ID
        app_state["BytesToDownload"] = "0"
        app_state["BytesDownloaded"] = "0"
        app_state["BytesToStage"] = "0"
        app_state["BytesStaged"] = "0"
        app_state["ScheduledAutoUpdate"] = "0"
        app_state["AutoUpdateBehavior"] = "1"
        for depot_id, values in CURRENT_PUBLIC_DEPOTS.items():
            entry = installed_depots[depot_id]
            entry["manifest"] = values["manifest"]
            entry["size"] = values["size"]

        patched_bytes = _serialize_vdf(document).encode("utf-8")
        _write_atomic(manifest_path, patched_bytes, 0o444)
        if stat.S_IMODE(manifest_path.stat().st_mode) & 0o222:
            raise RuntimeError("Steam appmanifest was updated but could not be made read-only.")
        reread = _parse_vdf(manifest_path.read_text(encoding="utf-8"))
        verify_state = reread.get("AppState")
        if (
            not isinstance(verify_state, dict)
            or verify_state.get("buildid") != CURRENT_PUBLIC_BUILD_ID
            or verify_state.get("TargetBuildID") != CURRENT_PUBLIC_BUILD_ID
            or verify_state.get("AutoUpdateBehavior") != "1"
            or not isinstance(verify_state.get("InstalledDepots"), dict)
            or any(
                not isinstance(verify_state["InstalledDepots"].get(depot_id), dict)
                or verify_state["InstalledDepots"][depot_id].get("manifest") != values["manifest"]
                or verify_state["InstalledDepots"][depot_id].get("size") != values["size"]
                for depot_id, values in CURRENT_PUBLIC_DEPOTS.items()
            )
        ):
            raise RuntimeError("Steam appmanifest verification after patching failed.")
        return {
            "ok": True,
            "backup_directory": str(backup_directory),
            "manifest_path": str(manifest_path),
            "build_id": CURRENT_PUBLIC_BUILD_ID,
            "build_checked": CURRENT_PUBLIC_BUILD_CHECKED,
            "read_only": True,
            "protected_sha256": _sha256_bytes(patched_bytes),
            "message": (
                f"Steam manifest protected on a best-effort basis. Steam now sees public build "
                f"{CURRENT_PUBLIC_BUILD_ID}; the original ACF is backed up at {backup_directory}. "
                "The patched file is read-only. This is not a guaranteed Steam update lock."
            ),
        }
    except BaseException as error:
        try:
            if backup_file.is_file() and _sha256_bytes(backup_file.read_bytes()) == _sha256_bytes(original_bytes):
                _write_atomic(manifest_path, original_bytes, original_mode)
        except OSError as restore_error:
            raise RuntimeError(
                f"Manifest patch failed ({error}) and restoring the original ACF also failed "
                f"({restore_error}). Original backup: {backup_directory}"
            ) from restore_error
        raise



def verify_skyrim_manifest_protection(game_directory: Path, protection: dict) -> dict:
    """Revalidate active Steam update protection immediately before Apply.

    Checks the live manifest contents, expected public build/depot metadata,
    read-only mode, absence of pending Steam update work, and the exact original
    ACF backup. This remains best-effort; it cannot stop Steam from overriding
    or replacing files after Wyrd exits.
    """
    _verify_all_closed()
    if not isinstance(protection, dict) or not protection.get("active"):
        raise RuntimeError("No active Steam manifest protection is recorded for this job.")
    steamapps, manifest_path = _steamapps_for_game(game_directory)
    recorded_path = Path(str(protection.get("manifest_path", ""))).expanduser()
    if not recorded_path or recorded_path.resolve(strict=False) != manifest_path.resolve(strict=False):
        raise RuntimeError("The protected Steam appmanifest path no longer matches this Skyrim installation.")
    if not manifest_path.is_file() or manifest_path.is_symlink():
        raise RuntimeError("Steam's Skyrim appmanifest is missing or symlinked.")
    mode = stat.S_IMODE(manifest_path.stat(follow_symlinks=False).st_mode)
    if mode & 0o222:
        raise RuntimeError("Steam's appmanifest is writable again; update protection is no longer active.")
    live_bytes = manifest_path.read_bytes()
    expected_hash = str(protection.get("protected_sha256", "")).strip()
    if not expected_hash:
        raise RuntimeError(
            "The saved protection record has no protected-manifest fingerprint. "
            "Restore the original appmanifest and run Protect Steam Manifest again before Apply."
        )
    if _sha256_bytes(live_bytes) != expected_hash:
        raise RuntimeError(
            "Steam's appmanifest changed after Wyrd protected it. Steam may have updated or rewritten "
            "the installation metadata; re-check Steam before applying."
        )
    try:
        document = _parse_vdf(live_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, RuntimeError) as error:
        raise RuntimeError(f"Could not verify the protected Steam appmanifest: {error}") from error
    app_state = document.get("AppState")
    if not isinstance(app_state, dict):
        raise RuntimeError("The protected appmanifest has no AppState object.")
    if str(app_state.get("appid", "")) != STEAM_APP_ID:
        raise RuntimeError("The protected appmanifest does not identify Skyrim AppID 489830.")
    if str(app_state.get("installdir", "")) != Path(game_directory).name:
        raise RuntimeError("The protected appmanifest no longer points at the detected Skyrim directory.")
    if str(app_state.get("StateFlags", "")) != "4":
        raise RuntimeError("Steam's appmanifest no longer reports a fully installed game.")
    build_id = str(protection.get("build_id", "")).strip()
    if build_id != CURRENT_PUBLIC_BUILD_ID:
        raise RuntimeError(
            "The recorded protection uses a stale public build identifier. Restore the original manifest "
            "and refresh Wyrd's public-build catalog before applying."
        )
    if (
        str(app_state.get("buildid", "")) != build_id
        or str(app_state.get("TargetBuildID", "")) != build_id
        or str(app_state.get("AutoUpdateBehavior", "")) != "1"
    ):
        raise RuntimeError("The live appmanifest no longer matches Wyrd's protected build settings.")
    _validate_no_pending_update(steamapps, app_state)
    installed_depots = app_state.get("InstalledDepots")
    if not isinstance(installed_depots, dict) or set(installed_depots) != set(STEAM_DEPOT_IDS):
        raise RuntimeError("The live appmanifest's installed depot set changed after protection.")
    for depot_id, expected in CURRENT_PUBLIC_DEPOTS.items():
        entry = installed_depots.get(depot_id)
        if (
            not isinstance(entry, dict)
            or str(entry.get("manifest", "")) != expected["manifest"]
            or str(entry.get("size", "")) != expected["size"]
        ):
            raise RuntimeError(f"Steam depot {depot_id} no longer matches the protected manifest state.")

    backup_value = protection.get("backup_directory")
    if not backup_value:
        raise RuntimeError("The original Steam appmanifest backup path is missing.")
    backup_directory = Path(str(backup_value)).expanduser()
    if backup_directory.is_symlink() or not backup_directory.is_dir():
        raise RuntimeError("The original Steam appmanifest backup directory is missing or symlinked.")
    backup_directory = backup_directory.resolve(strict=True)
    try:
        backup_directory.relative_to(_backup_root())
    except ValueError as error:
        raise RuntimeError("The original Steam appmanifest backup is outside Wyrd's managed backup directory.") from error
    backup_file = backup_directory / manifest_path.name
    metadata_file = backup_directory / "backup.json"
    if (
        backup_file.is_symlink() or metadata_file.is_symlink()
        or not backup_file.is_file() or not metadata_file.is_file()
    ):
        raise RuntimeError("The original Steam appmanifest backup is incomplete.")
    try:
        metadata = json.loads(metadata_file.read_text(encoding="utf-8"))
        original_bytes = backup_file.read_bytes()
    except (OSError, ValueError) as error:
        raise RuntimeError(f"Could not read the original appmanifest backup: {error}") from error
    if (
        not isinstance(metadata, dict)
        or metadata.get("schema_version") != 1
        or metadata.get("app_id") != STEAM_APP_ID
        or Path(str(metadata.get("manifest_path", ""))).resolve() != manifest_path.resolve()
        or _sha256_bytes(original_bytes) != metadata.get("original_sha256")
    ):
        raise RuntimeError("The original Steam appmanifest backup failed its metadata or SHA-256 check.")

    return {
        "ok": True,
        "manifest_path": str(manifest_path),
        "build_id": build_id,
        "protected_sha256": _sha256_bytes(live_bytes),
        "backup_directory": str(backup_directory),
        "message": "Steam manifest protection is still intact and no pending update work was detected.",
    }



def restore_original_skyrim_manifest(
    game_directory: Path,
    backup_directory: Path,
) -> dict:
    """Restore the exact backed-up ACF bytes and its original Linux mode."""
    _verify_all_closed()
    _steamapps, manifest_path = _steamapps_for_game(
        game_directory, require_manifest=False
    )
    backup_root = _backup_root()
    candidate = Path(backup_directory).expanduser()
    if candidate.is_symlink() or not candidate.is_dir():
        raise RuntimeError("The selected Steam manifest backup is missing or symlinked.")
    resolved = candidate.resolve(strict=True)
    try:
        resolved.relative_to(backup_root)
    except ValueError as error:
        raise RuntimeError("The selected manifest backup is outside Wyrd's managed backup directory.") from error

    metadata_file = resolved / "backup.json"
    backup_file = resolved / manifest_path.name
    if (
        metadata_file.is_symlink() or backup_file.is_symlink()
        or not metadata_file.is_file() or not backup_file.is_file()
    ):
        raise RuntimeError("The selected Steam manifest backup is missing, non-regular or symlinked.")
    try:
        metadata = json.loads(metadata_file.read_text(encoding="utf-8"))
        original_bytes = backup_file.read_bytes()
    except (OSError, ValueError) as error:
        raise RuntimeError(f"Could not read the original Steam manifest backup: {error}") from error
    if (
        not isinstance(metadata, dict)
        or metadata.get("schema_version") != 1
        or metadata.get("app_id") != STEAM_APP_ID
        or Path(str(metadata.get("manifest_path", ""))).resolve() != manifest_path.resolve()
        or _sha256_bytes(original_bytes) != metadata.get("original_sha256")
    ):
        raise RuntimeError("Steam manifest backup metadata or SHA-256 verification failed.")
    try:
        mode = int(metadata["original_mode"])
    except (KeyError, TypeError, ValueError) as error:
        raise RuntimeError("Steam manifest backup does not record a valid original file mode.") from error
    if mode < 0 or mode > 0o777:
        raise RuntimeError("Steam manifest backup contains an invalid original file mode.")

    # Validate the original content before replacing Steam's live metadata.
    document = _parse_vdf(original_bytes.decode("utf-8-sig"))
    app_state = document.get("AppState")
    if not isinstance(app_state, dict) or str(app_state.get("appid", "")) != STEAM_APP_ID:
        raise RuntimeError("The backed-up manifest does not identify Skyrim Special Edition.")
    _write_atomic(manifest_path, original_bytes, mode)
    return {
        "ok": True,
        "manifest_path": str(manifest_path),
        "restored_backup_directory": str(resolved),
        "message": (
            f"Original Steam appmanifest restored from {resolved}. "
            "Steam's automatic-update state is back to the saved original values."
        ),
    }
