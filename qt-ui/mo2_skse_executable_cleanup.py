"""Remove stale SKSE custom-executable entries from the selected Skyrim MO2 instances.

Only binaries whose resolved parent is the exact detected Skyrim game directory
are eligible. MO2 configuration files are backed up before an atomic rewrite.
"""
from __future__ import annotations

import configparser
import hashlib
import os
import re
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from downgrade_preflight import inspect_downgrade_quiescence
from mo2_instances import _resolve_windows_path
from path_utils import is_path_within
from proton_runtime import _steam_root_for_game
from steam_mo2_discovery import inspect_any_skyrim_prefix_mo2_instances
from steam_prefix import steam_compat_prefix


_SKSE_BINARIES = {"skse64_loader.exe", "skse_loader.exe"}
_MAX_EXECUTABLES = 512


def _quiescence_check() -> dict:
    """Require MO2 and Skyrim to be closed before touching MO2 settings."""
    result = inspect_downgrade_quiescence(allow_steam=True)
    if not result.get("ok"):
        return {
            "ok": False,
            "message": result.get(
                "message", "Close MO2 and Skyrim before cleaning MO2's SKSE entry."
            ),
        }
    return {"ok": True, "message": result.get("message", "MO2 and Skyrim are closed.")}


def _parse_custom_executable_records(text: str) -> tuple[dict[int, dict[str, str]], bool]:
    """Parse QSettings' flat or nested customExecutables array without rewriting it."""
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str.lower
    try:
        parser.read_string(text)
    except configparser.Error as error:
        raise ValueError(f"MO2 configuration is not a valid INI file: {error}") from error

    flat_records: dict[int, dict[str, str]] = {}
    nested_records: dict[int, dict[str, str]] = {}
    array_size: int | None = None
    has_array_section = False

    for section_name in parser.sections():
        section = parser[section_name]
        if section_name.casefold() == "customexecutables":
            has_array_section = True
            raw_size = section.get("size")
            if raw_size is not None:
                try:
                    array_size = int(raw_size.strip())
                except ValueError as error:
                    raise ValueError("MO2 customExecutables array has an invalid size.") from error
            for key, value in section.items():
                if key == "size":
                    continue
                match = re.fullmatch(r"[\\/]*([0-9]+)[\\/]+(.+)", key)
                if match:
                    index = int(match.group(1))
                    field = match.group(2).strip().casefold()
                    flat_records.setdefault(index, {})[field] = value.strip()
        normalized = re.sub(r"\\+", "/", section_name).casefold()
        nested_match = re.fullmatch(r"customexecutables/([0-9]+)", normalized)
        if nested_match:
            has_array_section = True
            index = int(nested_match.group(1))
            nested_records[index] = {
                key.casefold(): value.strip() for key, value in section.items()
            }

    records = dict(flat_records)
    for index, values in nested_records.items():
        records.setdefault(index, {}).update(values)

    if array_size is not None:
        if array_size < 0 or array_size > _MAX_EXECUTABLES:
            raise ValueError(f"MO2 customExecutables array size is out of range: {array_size}.")
        if array_size == 0:
            if records:
                raise ValueError(
                    "MO2 customExecutables has entries but declares size 0; refusing an ambiguous edit."
                )
            return {}, has_array_section
        expected = set(range(1, array_size + 1))
        if (
            not expected.issubset(records)
            or any(index < 1 or index > array_size for index in records)
        ):
            raise ValueError(
                "MO2 customExecutables array is sparse or inconsistent; refusing to rewrite it."
            )
        records = {index: records[index] for index in sorted(expected)}
    else:
        if flat_records:
            raise ValueError(
                "MO2 customExecutables flat array has no size; refusing to rewrite it."
            )
        if records:
            indexes = sorted(records)
            if indexes != list(range(1, len(indexes) + 1)):
                raise ValueError(
                    "MO2 customExecutables nested array is sparse; refusing to rewrite it."
                )

    return records, has_array_section


def _resolve_binary(raw_binary: str, prefix: Path, game: Path) -> Path | None:
    """Resolve a MO2 Windows binary path, allowing only its missing final leaf."""
    raw = (raw_binary or "").strip()
    if not raw:
        return None
    resolved = _resolve_windows_path(
        raw, prefix, game, allow_missing_leaf=True
    )
    if resolved is not None:
        return resolved
    # Some MO2 instances persist an absolute Linux path rather than a Wine
    # drive path. It is still accepted only when its resolved parent is the
    # exact detected game directory.
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        return None
    try:
        if candidate.is_symlink() or candidate.exists():
            return candidate.resolve(strict=True)
        parent = candidate.parent.resolve(strict=True)
        return parent / candidate.name
    except (OSError, RuntimeError):
        return None


def _matching_skse_indexes(
    records: dict[int, dict[str, str]], prefix: Path, game: Path
) -> set[int]:
    removed = set()
    game_root = game.resolve(strict=True)
    for index, record in records.items():
        raw_binary = record.get("binary", "")
        resolved = _resolve_binary(raw_binary, prefix, game)
        if resolved is None or resolved.name.casefold() not in _SKSE_BINARIES:
            continue
        try:
            if resolved.parent.resolve(strict=True) == game_root:
                removed.add(index)
        except (OSError, RuntimeError):
            continue
    return removed


def _rewrite_without_indexes(
    text: str,
    records: dict[int, dict[str, str]],
    removed_indexes: set[int],
) -> str:
    """Remove selected array records and compact remaining QSettings indexes."""
    old_indexes = sorted(records)
    remaining = [index for index in old_indexes if index not in removed_indexes]
    index_map = {old: new for new, old in enumerate(remaining, start=1)}
    new_size = len(remaining)

    output: list[str] = []
    in_flat_array = False
    drop_nested_section = False
    for line in text.splitlines(keepends=True):
        newline = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
        body = line[:-len(newline)] if newline else line
        section_match = re.match(r"^(\s*)\[([^\]]+)\](.*)$", body)
        if section_match:
            drop_nested_section = False
            section_name = section_match.group(2).strip()
            if section_name.casefold() == "customexecutables":
                in_flat_array = True
                output.append(line)
                continue
            in_flat_array = False
            nested_match = re.fullmatch(
                r"(customExecutables)([\\/]+)([0-9]+)", section_name,
                flags=re.IGNORECASE,
            )
            if nested_match:
                old_index = int(nested_match.group(3))
                if old_index in removed_indexes:
                    drop_nested_section = True
                    continue
                new_index = index_map.get(old_index)
                if new_index is None:
                    raise ValueError(
                        f"MO2 custom executable section {old_index} could not be safely reindexed."
                    )
                rewritten_section = (
                    nested_match.group(1) + nested_match.group(2) + str(new_index)
                )
                output.append(
                    section_match.group(1) + "[" + rewritten_section + "]"
                    + section_match.group(3) + newline
                )
                continue
            output.append(line)
            continue

        if drop_nested_section:
            continue

        if in_flat_array:
            size_match = re.match(r"^(\s*size\s*=\s*)([0-9]+)(.*)$", body, flags=re.IGNORECASE)
            if size_match:
                output.append(
                    size_match.group(1) + str(new_size) + size_match.group(3) + newline
                )
                continue
            key_match = re.match(
                r"^(\s*)([\\/]*)([0-9]+)([\\/]+)([^=]+?)(\s*=\s*)(.*)$",
                body,
            )
            if key_match:
                old_index = int(key_match.group(3))
                if old_index in removed_indexes:
                    continue
                new_index = index_map.get(old_index)
                if new_index is None:
                    raise ValueError(
                        f"MO2 custom executable index {old_index} could not be safely reindexed."
                    )
                output.append(
                    key_match.group(1) + key_match.group(2) + str(new_index)
                    + key_match.group(4) + key_match.group(5)
                    + key_match.group(6) + key_match.group(7) + newline
                )
                continue
        output.append(line)

    return "".join(output)


def _write_backup(config_path: Path, original: bytes) -> Path:
    digest = hashlib.sha256(original).hexdigest()[:10]
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = config_path.with_name(
        f"{config_path.name}.wyrd-backup-{timestamp}-{digest}"
    )
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(backup, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(original)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        backup.unlink(missing_ok=True)
        raise
    return backup


def _atomic_replace(config_path: Path, content: bytes, mode: int) -> None:
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{config_path.name}.wyrd-", dir=str(config_path.parent)
    )
    temporary = Path(temporary_name)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, config_path)
        directory_fd = os.open(config_path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        temporary.unlink(missing_ok=True)


def _validated_config_path(
    raw_path: str, prefix: Path
) -> Path:
    config_path = Path(raw_path).expanduser()
    if config_path.is_symlink() or not config_path.is_file():
        raise OSError(f"MO2 configuration is missing or is a symlink: {config_path}")
    prefix = Path(prefix).resolve(strict=True)
    lexical_path = Path(os.path.abspath(config_path))
    try:
        lexical_path.relative_to(prefix)
    except ValueError as error:
        raise OSError(
            "MO2 configuration path is outside Skyrim's validated AppID 489830 prefix."
        ) from error
    parent = lexical_path.parent
    while parent != prefix:
        if parent.is_symlink():
            raise OSError(f"MO2 instance path contains a symlink: {parent}")
        next_parent = parent.parent
        if next_parent == parent:
            raise OSError("MO2 configuration path could not be bounded by the validated prefix.")
        parent = next_parent
    resolved = config_path.resolve(strict=True)
    if not is_path_within(resolved, prefix):
        raise OSError("MO2 configuration resolves outside Skyrim's validated AppID 489830 prefix.")
    return resolved


def cleanup_mo2_skse_executables(game_path: Path, home: Path | None = None) -> dict:
    """Remove exact-game SKSE executable entries from known MO2 instances.

    MO2 and Skyrim must be closed. Every affected ModOrganizer.ini receives an
    exact byte-for-byte backup before its customExecutables array is rewritten.
    Unrelated entries, profiles, mods, downloads and game files are preserved.
    """
    try:
        game = Path(game_path).expanduser()
        if game.is_symlink() or not game.is_dir():
            raise OSError("The detected Skyrim game directory is missing or unsafe.")
        game = game.resolve(strict=True)
        steam_root = _steam_root_for_game(game, (home or Path.home()).expanduser())
        prefix = steam_compat_prefix(steam_root)
        if prefix.is_symlink() or not prefix.is_dir():
            raise OSError("Skyrim's existing AppID 489830 prefix is missing or unsafe.")
        prefix = prefix.resolve(strict=True)
        prefix.relative_to(Path(steam_root).resolve(strict=True))

        quiescence = _quiescence_check()
        if not quiescence.get("ok"):
            return {**quiescence, "removed_count": 0, "updated_config_count": 0, "backup_paths": []}

        inventory = inspect_any_skyrim_prefix_mo2_instances(game, home)
        if not inventory.get("ok"):
            return {
                "ok": False, "removed_count": 0, "updated_config_count": 0,
                "backup_paths": [],
                "message": inventory.get(
                    "message", "MO2 instances could not be inspected safely."
                ),
            }
        if inventory.get("errors"):
            return {
                "ok": False, "removed_count": 0, "updated_config_count": 0,
                "backup_paths": [],
                "message": "MO2 discovery reported configuration errors; no entries were changed: "
                + "; ".join(str(item) for item in inventory["errors"]),
            }

        plans = []
        seen_configs = set()
        for instance in inventory.get("instances", []):
            raw_config = instance.get("config")
            if not raw_config:
                continue
            config_path = _validated_config_path(raw_config, prefix)
            config_key = str(config_path)
            if config_key in seen_configs:
                continue
            seen_configs.add(config_key)
            original = config_path.read_bytes()
            try:
                text = original.decode("utf-8-sig")
            except UnicodeDecodeError as error:
                raise ValueError(
                    f"MO2 configuration is not UTF-8 and was left untouched: {config_path}"
                ) from error
            records, has_array = _parse_custom_executable_records(text)
            if not has_array or not records:
                continue
            removed_indexes = _matching_skse_indexes(records, prefix, game)
            if not removed_indexes:
                continue
            updated_text = _rewrite_without_indexes(text, records, removed_indexes)
            if updated_text == text:
                raise ValueError(
                    f"MO2 SKSE entries were identified but the configuration rewrite was empty: {config_path}"
                )
            bom = b"\xef\xbb\xbf" if original.startswith(b"\xef\xbb\xbf") else b""
            updated = bom + updated_text.encode("utf-8")
            metadata = config_path.stat()
            plans.append({
                "path": config_path,
                "original": original,
                "updated": updated,
                "mode": stat.S_IMODE(metadata.st_mode),
                "removed_count": len(removed_indexes),
            })

        if not plans:
            return {
                "ok": True, "removed_count": 0, "updated_config_count": 0,
                "backup_paths": [],
                "message": "No MO2 custom executable points to an SKSE loader in this Skyrim installation. No MO2 files were changed.",
            }

        # Create every backup before changing any configuration.
        backups = []
        for plan in plans:
            backups.append(_write_backup(plan["path"], plan["original"]))
        applied = []
        try:
            for plan in plans:
                quiescence = _quiescence_check()
                if not quiescence.get("ok"):
                    raise RuntimeError(quiescence.get("message", "MO2 or Skyrim became active."))
                if _validated_config_path(str(plan["path"]), prefix) != plan["path"]:
                    raise RuntimeError(
                        f"MO2 configuration path changed during cleanup: {plan['path']}"
                    )
                if plan["path"].read_bytes() != plan["original"]:
                    raise RuntimeError(
                        f"MO2 configuration changed during cleanup; refusing to overwrite it: {plan['path']}"
                    )
                _atomic_replace(plan["path"], plan["updated"], plan["mode"])
                applied.append(plan)
        except Exception as error:
            rollback_errors = []
            rollback_quiescence = _quiescence_check()
            if rollback_quiescence.get("ok"):
                for plan in reversed(applied):
                    try:
                        if plan["path"].read_bytes() == plan["updated"]:
                            _atomic_replace(plan["path"], plan["original"], plan["mode"])
                        else:
                            rollback_errors.append(
                                f"Configuration changed after Wyrd's update: {plan['path']}"
                            )
                    except Exception as rollback_error:
                        rollback_errors.append(f"{plan['path']}: {rollback_error}")
            else:
                rollback_errors.append(
                    "MO2 or Skyrim became active; automatic rollback was not attempted."
                )
            detail = f"MO2 SKSE cleanup stopped safely: {error}"
            if rollback_errors:
                detail += " Rollback needs attention: " + "; ".join(rollback_errors)
            detail += " Backups: " + ", ".join(str(path) for path in backups)
            return {
                "ok": False, "removed_count": 0,
                "updated_config_count": len(applied),
                "backup_paths": [str(path) for path in backups],
                "message": detail,
            }

        removed_count = sum(plan["removed_count"] for plan in plans)
        return {
            "ok": True, "removed_count": removed_count,
            "updated_config_count": len(plans),
            "backup_paths": [str(path) for path in backups],
            "message": (
                f"Removed {removed_count} stale SKSE custom executable entr"
                f"{'y' if removed_count == 1 else 'ies'} from {len(plans)} MO2 instance configuration(s). "
                "Exact ModOrganizer.ini backups were saved beside each changed file. "
                "Unrelated MO2 entries and the physical Skyrim directory were preserved."
            ),
        }
    except Exception as error:
        return {
            "ok": False, "removed_count": 0, "updated_config_count": 0,
            "backup_paths": [],
            "message": f"MO2 SKSE executable cleanup refused safely: {error}",
        }
