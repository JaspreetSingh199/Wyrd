"""Skyrim full-downgrade UI orchestration through the signed-in Steam client.

Wyrd copies Steam Console commands but never handles credentials or writes to
Steam-owned depot content. The game replacement remains a separate,
explicit, backup-preserving transaction.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from PySide6.QtCore import QThread, Signal, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QInputDialog, QMessageBox

from downgrade_preflight import inspect_downgrade_quiescence
from proton_runtime import managed_paths
from skyrim_depot_catalog import get_downgrade_target, supported_downgrade_targets
from skyrim_downgrade_transaction import (
    apply_staged_downgrade,
    inspect_download_space,
    inspect_download_space_volumes,
    preview_backup_directory,
    prepare_staging_directory,
    restore_game_backup,
)
from skyrim_version import read_skyrim_runtime_version
from steam_client_downloader import (
    STEAM_DEPOT_IDS,
    steam_client_content_root_volumes,
    initial_steam_depot_progress,
    inspect_steam_client_depots,
    steam_console_commands,
    validate_steam_depot_progress,
    inspect_steam_cef_shared_context,
    capture_steam_cef_spew,
)
from steam_client_launcher import launch_steam_client, steam_client_running


def _format_downgrader_bytes(byte_count: int) -> str:
    value = float(max(0, byte_count))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.2f} {unit}"
        value /= 1024
    return f"{value:.2f} TiB"


def format_steam_spew_event_report(result: dict) -> str:
    """Format only allowlisted event metadata; never expose event payload text."""
    samples = result.get("event_samples", [])
    if not isinstance(samples, list):
        samples = []
    lines = [
        "Event samples (relative to capture start):",
        "Seq  Time (ms)  Channel  Category",
    ]
    for sample in samples[:128]:
        if not isinstance(sample, dict):
            continue
        sequence = sample.get("sequence")
        elapsed = sample.get("elapsed_ms")
        channel = sample.get("channel")
        category = sample.get("category")
        if not isinstance(sequence, int) or isinstance(sequence, bool):
            continue
        if not isinstance(elapsed, (int, float)) or isinstance(elapsed, bool):
            continue
        if channel not in {"backend", "console"}:
            continue
        if not isinstance(category, str) or category not in {
            "assert", "error", "warning", "info", "input", "unknown",
            "log", "debug", "other",
        }:
            continue
        lines.append(f"{sequence:>3}  {elapsed:>9.3f}  {channel:<7}  {category}")
    if len(lines) == 2:
        lines.append("(No event samples.)")
    lines.append(
        "Samples truncated: " + ("yes" if result.get("event_samples_truncated") is True else "no")
    )
    lines.append(
        "Listener cleanup: " + (
            "confirmed" if result.get("unregistered") is True else "not confirmed"
        )
    )
    return "\n".join(lines)


class DowngraderWorker(QThread):
    """Run file and network operations away from the Qt UI thread."""
    completed = Signal(object)

    def __init__(self, operation, parent=None):
        super().__init__(parent)
        self.operation = operation

    def run(self):
        try:
            self.completed.emit({"ok": True, "result": self.operation()})
        except Exception as error:
            self.completed.emit({
                "ok": False,
                "message": str(error),
                "error_type": type(error).__name__,
            })


class DowngraderWorkflowMixin:
    def _downgrader_paths(self) -> dict[str, Path]:
        root = managed_paths()["root"]
        return {
            "root": root,
            "data": root / "downgrader",
            "state": root / "downgrader" / "session.json",
        }

    def _load_downgrader_session(self) -> dict:
        path = self._downgrader_paths()["state"]
        if path.is_symlink():
            raise RuntimeError("The saved Skyrim downgrade session is a symlink; refusing to read it.")
        if not path.is_file():
            return {}
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise RuntimeError(f"Could not read the saved Skyrim downgrade session: {error}") from error
        if not isinstance(value, dict) or value.get("managed_by") != "Wyrd":
            raise RuntimeError("The saved Skyrim downgrade session is not a valid Wyrd record.")
        if value.get("download_provider") == "steam-client-console":
            try:
                get_downgrade_target(value.get("target_key"))
            except (TypeError, ValueError) as error:
                raise RuntimeError("The saved Steam Client download target is invalid.") from error
            if not isinstance(value.get("game_directory"), str) or not value["game_directory"]:
                raise RuntimeError("The saved Steam Client download has no verified game path.")
            try:
                value["depot_progress"] = validate_steam_depot_progress(
                    value["target_key"],
                    value.get("depot_progress"),
                    legacy_commands_copied=value.get("commands_copied"),
                )
            except (TypeError, ValueError) as error:
                raise RuntimeError(f"The saved Steam depot progress is invalid: {error}") from error
            value.pop("commands_copied", None)
        return value

    def _save_downgrader_session(self, value: dict) -> None:
        paths = self._downgrader_paths()
        root = paths["root"]
        if root.is_symlink():
            raise RuntimeError("Wyrd's data directory is a symlink; refusing to save downgrade state.")
        paths["data"].mkdir(parents=True, exist_ok=True)
        state_path = paths["state"]
        if state_path.is_symlink():
            raise RuntimeError("The Skyrim downgrade session file is a symlink.")
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".session-", suffix=".tmp", dir=str(paths["data"])
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump({"managed_by": "Wyrd", **value}, stream, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, state_path)
        finally:
            temporary.unlink(missing_ok=True)

    def _downgrader_game_path(self) -> Path | None:
        game = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game:
            return None
        path = Path(game).expanduser()
        if path.is_symlink() or not path.is_dir() or not (path / "SkyrimSE.exe").is_file():
            return None
        return path.resolve()

    def _downgrader_set_status(self, message: str, error: bool = False) -> None:
        self.downgrader_status_label.setText(message)
        self.downgrader_status_label.setProperty("statusError", bool(error))
        self.downgrader_status_label.style().unpolish(self.downgrader_status_label)
        self.downgrader_status_label.style().polish(self.downgrader_status_label)
        self._log("Downgrader: " + message)


    def check_steam_automation_support(self) -> None:
        """Inspect the Steam Console bridge with read-only loopback CDP evaluation."""
        self._downgrader_set_status(
            "Inspecting Steam SharedJSContext with read-only CEF/CDP checks…"
        )
        try:
            result = inspect_steam_cef_shared_context()
        except Exception as error:
            message = f"Steam CEF capability check failed safely: {type(error).__name__}."
            self._downgrader_set_status(message, error=True)
            QMessageBox.warning(self, "Steam automation support", message)
            return

        message = result.get("message", "Steam CEF support could not be determined.")
        self._downgrader_set_status(message, error=not bool(result.get("ok")))
        QMessageBox.information(
            self,
            "Steam automation support",
            message + "\n\nNo Steam Console command was executed.",
        )


    def test_steam_spew_listener(self) -> None:
        """Temporarily observe output categories without retaining Steam log text."""
        operation = "Listen for Steam output (15s)"
        self._run_downgrader_worker(
            operation,
            lambda: capture_steam_cef_spew(duration_seconds=15),
        )
        self._downgrader_set_status(
            "Listening for 15 seconds. Switch to Steam Console and run the read-only "
            "query 'find download_depot'. Wyrd separately counts backend spew and CEF Console events."
        )

    def _downgrader_preflight(self) -> bool:
        result = inspect_downgrade_quiescence()
        if not result["ok"]:
            QMessageBox.warning(self, "Close Steam and Mod Organizer 2", result["message"])
            self._downgrader_set_status(result["message"], error=True)
            return False
        return True

    def _run_downgrader_worker(self, operation_name: str, operation) -> None:
        active = getattr(self, "_downgrader_worker", None)
        if active is not None and active.isRunning():
            QMessageBox.information(self, "Downgrader", "A Downgrader operation is already running.")
            return
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "Downgrader", "Wait for the current Wyrd operation to finish.")
            return

        self._downgrader_active_operation = operation_name
        self._downgrader_set_status(operation_name + "…")
        self.downgrader_progress.setRange(0, 0)
        self.downgrader_progress.show()
        self.downgrader_actions_enabled(False)
        worker = DowngraderWorker(operation, self)
        self._downgrader_worker = worker
        self._downgrader_pending_result = None
        worker.completed.connect(self._downgrader_worker_result)
        worker.finished.connect(self._downgrader_worker_finished)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _downgrader_worker_result(self, payload: dict) -> None:
        self._downgrader_pending_result = payload

    def _downgrader_worker_finished(self) -> None:
        payload = getattr(self, "_downgrader_pending_result", None) or {
            "ok": False, "message": "The Downgrader worker ended without a result."
        }
        self._downgrader_worker = None
        self._downgrader_pending_result = None
        self.downgrader_progress.setRange(0, 100)
        self.downgrader_progress.setValue(0)
        self.downgrader_progress.hide()
        self.downgrader_actions_enabled(True)
        self._downgrader_worker = None
        operation = getattr(self, "_downgrader_active_operation", "Operation")
        if not payload.get("ok"):
            message = payload.get("message", "The operation failed.")
            self._refresh_downgrader_summary()
            self._downgrader_set_status(message, error=True)
            QMessageBox.warning(self, operation, message)
            return

        result = payload.get("result", {})
        if operation == "Listen for Steam output (15s)":
            message = result.get(
                "message",
                "The Steam output listener finished without a diagnostic summary.",
            )
            # Refresh the rest of the Downgrader first. Its normal status text
            # must not overwrite this diagnostic result.
            self._refresh_downgrader_summary()
            self._downgrader_set_status(message, error=not result.get("ok", False))
            details = format_steam_spew_event_report(result)
            dialog = QMessageBox(self)
            dialog.setWindowTitle("Steam output listener result")
            dialog.setIcon(QMessageBox.Information)
            dialog.setText(message)
            dialog.setDetailedText(details)
            dialog.exec()
            return

        if operation == "Prepare downgrade":
            message = result.get("message", "Staging complete.")
        elif operation == "Apply downgrade":
            message = result.get("message", "Downgrade applied.")
        elif operation == "Restore Skyrim":
            message = result.get("message", "Backup restored.")
        else:
            message = result.get("message", operation + " completed.")
        self._downgrader_set_status(message, error=not result.get("ok", True))
        if result.get("ok") is False:
            QMessageBox.warning(self, operation, message)
        self._refresh_downgrader_summary()

    def downgrader_actions_enabled(self, enabled: bool) -> None:
        for name in (
            "downgrader_download_button",
            "downgrader_automation_probe_button",
            "downgrader_spew_probe_button",
            "downgrader_stage_button",
            "downgrader_apply_button",
            "downgrader_restore_button",
            "downgrader_target_picker",
        ):
            control = getattr(self, name, None)
            if control is not None:
                control.setEnabled(enabled)
        for controls in (
            getattr(self, "downgrader_depot_copy_buttons", {}).values(),
            getattr(self, "downgrader_depot_complete_buttons", {}).values(),
        ):
            for control in controls:
                control.setEnabled(enabled)


    def _open_steam_console_when_ready(self) -> None:
        """Launch Steam if needed, then open its Console without another user click."""
        try:
            result = launch_steam_client()
        except RuntimeError as error:
            QMessageBox.warning(self, "Steam download", str(error))
            self._downgrader_set_status(str(error), error=True)
            return

        if result.get("action") == "open-console":
            self._steam_console_pending = False
            try:
                session = self._load_downgrader_session()
                progress = validate_steam_depot_progress(
                    session["target_key"],
                    session.get("depot_progress"),
                    legacy_commands_copied=session.get("commands_copied"),
                )
                completed = sum(item["complete"] for item in progress.values())
            except (RuntimeError, ValueError, TypeError, KeyError):
                completed = 0
            if completed >= 3:
                message = (
                    "Steam Console opened. All three depots are confirmed complete; "
                    "finish any remaining Steam activity, then close Steam and verify the depots."
                )
            else:
                message = (
                    f"Steam Console opened. {completed}/3 depots confirmed complete. "
                    "Use the visible numbered command rows to copy and confirm each depot."
                )
            self._downgrader_set_status(message)
            self._refresh_downgrader_summary()
            return

        self._steam_console_pending = True
        self._downgrader_set_status(
            "Starting Steam… Wyrd will open its Console automatically when the client is ready."
        )
        timer = QTimer(self)
        attempts = {"count": 0}

        def wait_for_client():
            attempts["count"] += 1
            if steam_client_running():
                timer.stop()
                self._steam_console_wait_timer = None
                self._downgrader_set_status(
                    "Steam is ready. Opening its Console…"
                )
                QTimer.singleShot(1200, self._open_steam_console_when_ready)
                return
            if attempts["count"] >= 120:
                timer.stop()
                self._steam_console_wait_timer = None
                self._steam_console_pending = False
                message = (
                    "Steam did not become ready within 60 seconds. Open Steam manually, "
                    "then click 'Start / resume download' to continue."
                )
                self._downgrader_set_status(message, error=True)
                self._refresh_downgrader_summary()
                QMessageBox.warning(self, "Steam startup timed out", message)

        timer.timeout.connect(wait_for_client)
        self._steam_console_wait_timer = timer
        timer.start(500)

    def start_skyrim_downgrade_download(self) -> None:
        game = self._downgrader_game_path()
        if game is None:
            message = (
                "A verified Skyrim SE installation was not detected. Run Refresh in Wyrd "
                "and confirm that the game appears in the Launch page before downloading."
            )
            QMessageBox.warning(self, "Skyrim Downgrader", message)
            self._downgrader_set_status(message, error=True)
            return

        target_key = self.downgrader_target_picker.currentData()
        current_version = read_skyrim_runtime_version(game)
        target = get_downgrade_target(target_key)
        if current_version == target.executable_version:
            QMessageBox.information(
                self, "Skyrim Downgrader",
                "Skyrim is already on the selected runtime.",
            )
            return

        # Steam is allowed to be open or closed here. MO2 and Skyrim must
        # remain closed while depot files are being downloaded.
        preflight = inspect_downgrade_quiescence(allow_steam=True)
        if not preflight["ok"]:
            QMessageBox.warning(self, "Steam download preflight", preflight["message"])
            self._downgrader_set_status(preflight["message"], error=True)
            return

        try:
            existing = self._load_downgrader_session()
        except RuntimeError as error:
            QMessageBox.warning(self, "Steam download", str(error))
            self._downgrader_set_status(str(error), error=True)
            return

        if existing.get("download_provider") == "steam-client-console":
            if (
                existing.get("game_directory") != str(game)
                or existing.get("target_key") != target_key
            ):
                QMessageBox.warning(
                    self,
                    "Download already in progress",
                    "A depot download session already exists for another target or game path. "
                    "Continue that session, or finish verification before starting another.",
                )
                return
            # Recheck current disk space on every resume. A previous session's
            # successful preflight is not a reservation of filesystem blocks.
            try:
                volumes = steam_client_content_root_volumes(game)
                space = inspect_download_space_volumes(
                    game, target.estimated_download_gb, volumes,
                )
            except (OSError, RuntimeError, ValueError) as error:
                space = {"ok": False, "message": str(error)}
            if not space.get("ok"):
                message = space.get(
                    "message",
                    "Current free space is insufficient to safely resume the depot download.",
                )
                self._downgrader_set_status(message, error=True)
                QMessageBox.warning(self, "Steam download space check", message)
                return

            progress = validate_steam_depot_progress(
                target_key,
                existing.get("depot_progress"),
                legacy_commands_copied=existing.get("commands_copied"),
            )
            existing["depot_progress"] = progress
            existing.pop("commands_copied", None)
            self._save_downgrader_session(existing)
            completed = sum(item["complete"] for item in progress.values())
            self._downgrader_set_status(
                f"Resuming Skyrim {target.executable_version} depot download "
                f"({completed}/3 depots confirmed complete). Opening Steam Console…"
            )
            self._open_steam_console_when_ready()
            self._refresh_downgrader_summary()
            return

        # Before starting a new Steam download, conservatively reserve the
        # estimated depot payload plus a full staging-copy proxy and safety margin.
        # A second exact depot-size check runs immediately before staging.
        try:
            volumes = steam_client_content_root_volumes(game)
            space = inspect_download_space_volumes(
                game, target.estimated_download_gb, volumes,
            )
        except (OSError, RuntimeError, ValueError) as error:
            space = {"ok": False, "message": str(error)}
        if not space.get("ok"):
            message = space.get("message", "Disk-space preflight failed.")
            self._downgrader_set_status(message, error=True)
            QMessageBox.warning(self, "Insufficient disk space", message)
            return
        self._downgrader_set_status(space.get("message", "Disk-space preflight passed."))

        commands = steam_console_commands(target_key)
        first_command = commands[0]["command"]
        try:
            self._save_downgrader_session({
                "game_directory": str(game),
                "source_version": current_version,
                "target_key": target_key,
                "target_version": target.executable_version,
                "download_provider": "steam-client-console",
                "depot_progress": initial_steam_depot_progress(
                    target_key, first_command_copied=True
                ),
                "stage_directory": None,
                "backup_directory": None,
            })
        except Exception as error:
            QMessageBox.warning(self, "Skyrim Downgrader", str(error))
            self._downgrader_set_status(str(error), error=True)
            return

        QGuiApplication.clipboard().setText(first_command)
        self._downgrader_set_status(
            f"Starting Skyrim {target.executable_version} download. "
            "Depot command 1/3 is copied; Steam Console will open automatically."
        )
        self._open_steam_console_when_ready()
        self._refresh_downgrader_summary()

    def copy_skyrim_depot_command(self, depot_id: str) -> None:
        """Copy one visible depot command, enforcing previous-depot completion."""
        try:
            state = self._load_downgrader_session()
        except RuntimeError as error:
            QMessageBox.warning(self, "Steam Client download", str(error))
            return
        if state.get("download_provider") != "steam-client-console":
            QMessageBox.information(
                self, "Steam Client download",
                "Start / resume download first.",
            )
            return

        try:
            commands = steam_console_commands(state.get("target_key", ""))
            progress = validate_steam_depot_progress(
                state["target_key"],
                state.get("depot_progress"),
                legacy_commands_copied=state.get("commands_copied"),
            )
        except (TypeError, ValueError) as error:
            QMessageBox.warning(self, "Steam Client download", str(error))
            return

        command_by_id = {item["depot_id"]: item for item in commands}
        if depot_id not in command_by_id:
            QMessageBox.warning(self, "Steam Client download", f"Unknown Skyrim depot: {depot_id}")
            return
        index = STEAM_DEPOT_IDS.index(depot_id)
        if index and not progress[STEAM_DEPOT_IDS[index - 1]]["complete"]:
            QMessageBox.information(
                self,
                "Depot sequence",
                f"Confirm depot {STEAM_DEPOT_IDS[index - 1]} is complete before copying depot {depot_id}.",
            )
            return
        if progress[depot_id]["complete"]:
            QMessageBox.information(
                self, "Depot already complete",
                f"Depot {depot_id} is already marked complete.",
            )
            return

        progress[depot_id]["copied"] = True
        state["depot_progress"] = progress
        state.pop("commands_copied", None)
        try:
            self._save_downgrader_session(state)
        except Exception as error:
            QMessageBox.warning(self, "Steam Client download", str(error))
            self._downgrader_set_status(str(error), error=True)
            return

        command = command_by_id[depot_id]["command"]
        QGuiApplication.clipboard().setText(command)
        self._downgrader_set_status(
            f"Depot {depot_id} command copied. Paste it into Steam Console and wait "
            "for 'Depot download complete', then mark this row complete."
        )
        self._open_steam_console_when_ready()
        self._refresh_downgrader_summary()

    def confirm_skyrim_depot_complete(self, depot_id: str) -> None:
        """Record the user's confirmation that Steam completed one depot."""
        try:
            state = self._load_downgrader_session()
        except RuntimeError as error:
            QMessageBox.warning(self, "Steam Client download", str(error))
            return
        if state.get("download_provider") != "steam-client-console":
            QMessageBox.information(
                self, "Steam Client download",
                "Start / resume download first.",
            )
            return

        try:
            commands = steam_console_commands(state.get("target_key", ""))
            progress = validate_steam_depot_progress(
                state["target_key"],
                state.get("depot_progress"),
                legacy_commands_copied=state.get("commands_copied"),
            )
        except (TypeError, ValueError) as error:
            QMessageBox.warning(self, "Steam Client download", str(error))
            return

        depot_ids = [item["depot_id"] for item in commands]
        if depot_id not in progress:
            QMessageBox.warning(self, "Steam Client download", f"Unknown Skyrim depot: {depot_id}")
            return
        index = depot_ids.index(depot_id)
        if index and not progress[depot_ids[index - 1]]["complete"]:
            QMessageBox.information(
                self,
                "Depot sequence",
                f"Confirm depot {depot_ids[index - 1]} is complete first.",
            )
            return
        if not progress[depot_id]["copied"]:
            QMessageBox.information(
                self,
                "Copy depot command first",
                f"Copy and run the command for depot {depot_id} before marking it complete.",
            )
            return
        if progress[depot_id]["complete"]:
            QMessageBox.information(
                self, "Depot already complete",
                f"Depot {depot_id} is already marked complete.",
            )
            return

        answer = QMessageBox.question(
            self,
            "Confirm depot download",
            f"Did Steam Console print 'Depot download complete' for depot {depot_id}? "
            "Only confirm after the full depot download has finished.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        progress[depot_id]["complete"] = True
        state["depot_progress"] = progress
        state.pop("commands_copied", None)
        try:
            self._save_downgrader_session(state)
        except Exception as error:
            QMessageBox.warning(self, "Steam Client download", str(error))
            self._downgrader_set_status(str(error), error=True)
            return

        completed = sum(item["complete"] for item in progress.values())
        self._downgrader_set_status(
            f"Depot {depot_id} confirmed complete ({completed}/3). "
            "The next numbered command is now available."
            if completed < 3 else
            "All three depots confirmed complete. Close Steam, then choose Verify depots & stage."
        )
        self._refresh_downgrader_summary()

    def prepare_skyrim_downgrade(self) -> None:
        game = self._downgrader_game_path()
        if game is None:
            QMessageBox.warning(self, "Skyrim Downgrader", "A verified Skyrim SE installation was not detected.")
            return
        try:
            state = self._load_downgrader_session()
        except RuntimeError as error:
            QMessageBox.warning(self, "Skyrim Downgrader", str(error))
            return
        target_key = state.get("target_key")
        try:
            progress = validate_steam_depot_progress(
                target_key,
                state.get("depot_progress"),
                legacy_commands_copied=state.get("commands_copied"),
            )
        except (TypeError, ValueError) as error:
            QMessageBox.warning(self, "Skyrim Downgrader", str(error))
            return
        incomplete = [depot_id for depot_id, item in progress.items() if not item["complete"]]
        if (
            state.get("download_provider") != "steam-client-console"
            or not target_key
            or state.get("game_directory") != str(game)
            or incomplete
        ):
            missing = ", ".join(incomplete) if incomplete else "unknown depot state"
            QMessageBox.warning(
                self,
                "Skyrim Downgrader",
                "Confirm that all three visible depot rows show Complete before preparing "
                f"the downgrade. Still incomplete: {missing}.",
            )
            return
        if not self._downgrader_preflight():
            return

        answer = QMessageBox.question(
            self,
            "Verify Steam downloads",
            "Have all three depot commands printed 'Depot download complete', and have you "
            "closed Steam? Wyrd cannot read Steam Console output directly. It will inspect "
            "the downloaded folders and verify the staged Skyrim executable version.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        def prepare():
            # Recheck free space on the resolved depot output filesystem after
            # Steam is closed and before hashing/copying any Steam-owned files.
            volumes = steam_client_content_root_volumes(game)
            space = inspect_download_space_volumes(
                game, target.estimated_download_gb, volumes,
            )
            if not space.get("ok"):
                raise RuntimeError(space.get("message", "Steam depot-cache volume preflight failed."))
            inspected = inspect_steam_client_depots(game, target_key)
            if not inspected.get("ok"):
                raise RuntimeError(inspected.get("message", "Steam Client depot download is incomplete."))
            content_root = Path(inspected["content_root"]).resolve(strict=True)
            registered_candidates = steam_client_content_root_candidates(game)
            matched_candidate = None
            for candidate in registered_candidates:
                if candidate.is_symlink() or not candidate.exists():
                    continue
                if candidate.resolve(strict=True) == content_root:
                    matched_candidate = candidate
                    break
            if matched_candidate is None:
                raise RuntimeError(
                    "The verified depot content root is not one of the registered Steam library candidates. "
                    "Wyrd will not stage from an unexpected location."
                )
            depot_paths = {
                key: Path(value)
                for key, value in inspected["depot_directories"].items()
            }
            staged = prepare_staging_directory(game, depot_paths, target_key)
            updated = {
                **state,
                "stage_directory": staged["stage_directory"],
                "target_version": staged["target_version"],
                "verified_content_root": str(content_root),
                "verified_content_candidate": str(matched_candidate),
                "depot_space_preflight": space.get("download_volumes", {}),
                "stage_size_bytes": staged["size_bytes"],
                "stage_file_count": staged["file_count"],
                "stage_space_required_bytes": staged.get("required_bytes"),
                "stage_space_available_bytes": staged.get("available_bytes_before_staging"),
            }
            self._save_downgrader_session(updated)
            return staged

        self._run_downgrader_worker("Prepare downgrade", prepare)

    def apply_skyrim_downgrade(self) -> None:
        game = self._downgrader_game_path()
        if game is None:
            QMessageBox.warning(self, "Skyrim Downgrader", "A verified Skyrim SE installation was not detected.")
            return
        if not self._downgrader_preflight():
            return
        try:
            state = self._load_downgrader_session()
        except RuntimeError as error:
            QMessageBox.warning(self, "Skyrim Downgrader", str(error))
            return
        target_key = state.get("target_key")
        stage_value = state.get("stage_directory")
        if not target_key or not stage_value or state.get("game_directory") != str(game):
            QMessageBox.warning(self, "Skyrim Downgrader", "Prepare and verify the target files before applying the downgrade.")
            return
        stage = Path(stage_value).expanduser()
        if stage.is_symlink() or not stage.is_dir():
            QMessageBox.warning(
                self, "Skyrim Downgrader",
                "The verified Wyrd staging directory is missing or unsafe. Prepare the depot files again.",
            )
            return
        target = get_downgrade_target(target_key)
        current_version = read_skyrim_runtime_version(game)
        staged_version = read_skyrim_runtime_version(stage)
        if staged_version != target.executable_version:
            QMessageBox.warning(
                self, "Skyrim Downgrader",
                f"The staged executable reports {staged_version or 'unknown'}, not {target.executable_version}. Apply is blocked.",
            )
            return
        try:
            backup_preview = preview_backup_directory(game)
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(self, "Skyrim Downgrader", f"Could not determine a safe backup destination: {error}")
            return

        stage_bytes = state.get("stage_size_bytes")
        stage_files = state.get("stage_file_count")
        size_text = (
            f"{stage_bytes / (1024 ** 3):.2f} GiB"
            if isinstance(stage_bytes, int) and stage_bytes >= 0
            else "Not recorded (the executable version will still be re-verified)"
        )
        file_text = (
            f"{stage_files:,}"
            if isinstance(stage_files, int) and stage_files >= 0
            else "Not recorded"
        )
        stage_space_required = state.get("stage_space_required_bytes")
        stage_space_available = state.get("stage_space_available_bytes")
        if (
            isinstance(stage_space_required, int) and stage_space_required >= 0
            and isinstance(stage_space_available, int) and stage_space_available >= 0
        ):
            space_text = (
                f"Staging preflight: {_format_downgrader_bytes(stage_space_required)} required "
                f"(payload plus safety reserve); "
                f"{_format_downgrader_bytes(stage_space_available)} was free before staging.\n"
            )
        else:
            space_text = "Staging preflight: exact depot payload and a safety reserve were checked before staging.\n"

        answer = QMessageBox.warning(
            self,
            "Apply Skyrim Downgrade?",
            "Wyrd is ready to replace the complete Skyrim Special Edition game folder.\n\n"
            f"CURRENT RUNTIME: {current_version or 'Unknown'}\n"
            f"TARGET RUNTIME: {target.executable_version}\n\n"
            f"GAME FOLDER:\n{game}\n\n"
            f"VERIFIED STAGING FOLDER:\n{stage}\n"
            f"Staged payload: {size_text} across {file_text} files\n"
            f"{space_text}\n"
            f"FULL BACKUP DESTINATION:\n{backup_preview}\n"
            "The entire current game folder, including root-level third-party files, will be retained there.\n\n"
            "The deployment uses same-filesystem directory renames; it does not make another copy of the staged payload. "
            "The original backup remains on disk until you explicitly remove or restore it.\n\n"
            "Steam, MO2 and Skyrim must remain closed. This does not modify the AppID 489830 Proton prefix or saves. "
            "Steam may later replace the downgraded files unless you manage its update policy yourself.\n\n"
            "Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        def apply():
            result = apply_staged_downgrade(
                game,
                stage,
                target_key,
                confirmed=True,
                backup_directory=backup_preview,
            )
            self._save_downgrader_session({
                **state,
                "stage_directory": None,
                "backup_directory": result["backup_directory"],
                "installed_version": result["installed_version"],
                "download_provider": None,
            })
            return result

        self._run_downgrader_worker("Apply downgrade", apply)

    def restore_skyrim_backup(self) -> None:
        game = self._downgrader_game_path()
        if game is None:
            QMessageBox.warning(self, "Skyrim Downgrader", "A verified Skyrim SE installation was not detected.")
            return
        if not self._downgrader_preflight():
            return

        backups = []
        for candidate in sorted(game.parent.iterdir(), key=lambda item: item.name.casefold()):
            if candidate.is_symlink() or not candidate.is_dir():
                continue
            if not candidate.name.startswith(f"{game.name} (Wyrd backup "):
                continue
            version = read_skyrim_runtime_version(candidate)
            if version:
                backups.append((candidate, version))
        if not backups:
            QMessageBox.information(self, "Restore Skyrim", "No verified Wyrd Skyrim backup was found beside the game folder.")
            return

        labels = [f"{version} — {path.name}" for path, version in backups]
        selected, accepted = QInputDialog.getItem(
            self, "Restore Skyrim backup", "Choose the original Skyrim version to restore:",
            labels, 0, False,
        )
        if not accepted:
            return
        backup, version = backups[labels.index(selected)]
        current_version = read_skyrim_runtime_version(game)
        answer = QMessageBox.warning(
            self,
            "Restore Skyrim backup?",
            f"Restore Skyrim {version}?\n\n"
            f"Current runtime: {current_version or 'Unknown'}\n"
            f"Backup: {backup}\n"
            "The current game folder will also be retained beside the installation.\n\n"
            "Steam, MO2 and Skyrim must remain closed. Wyrd will not touch the "
            "AppID 489830 Proton prefix or saves. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        def restore():
            result = restore_game_backup(
                game, backup, expected_version=version, confirmed=True
            )
            try:
                state = self._load_downgrader_session()
            except RuntimeError:
                state = {}
            self._save_downgrader_session({
                **state,
                "stage_directory": None,
                "backup_directory": None,
                "restored_version": result["restored_version"],
                "retained_current_directory": result["retained_current_directory"],
                "download_provider": None,
            })
            return result

        self._run_downgrader_worker("Restore Skyrim", restore)

    def _refresh_downgrader_summary(self) -> None:
        if not hasattr(self, "downgrader_runtime_label"):
            return
        game = self._downgrader_game_path()
        runtime = read_skyrim_runtime_version(game) if game else None
        self.downgrader_runtime_label.setText(
            f"Detected runtime: {runtime or 'Unavailable'}"
            if game else "Skyrim SE has not been detected."
        )

        session = {}
        try:
            session = self._load_downgrader_session()
        except RuntimeError as error:
            self._downgrader_set_status(str(error), error=True)

        target = session.get("target_version")
        saved_target_key = session.get("target_key")
        if saved_target_key:
            saved_index = self.downgrader_target_picker.findData(saved_target_key)
            if saved_index >= 0 and self.downgrader_target_picker.currentIndex() != saved_index:
                self.downgrader_target_picker.setCurrentIndex(saved_index)

        stage = session.get("stage_directory")
        stage_ready = bool(stage and Path(stage).is_dir() and not Path(stage).is_symlink())
        provider_ready = session.get("download_provider") == "steam-client-console"
        download_active = bool(provider_ready and session.get("target_key"))
        selected_target = session.get("target_key") if download_active else self.downgrader_target_picker.currentData()
        commands = steam_console_commands(selected_target)
        if download_active:
            try:
                progress = validate_steam_depot_progress(
                    selected_target,
                    session.get("depot_progress"),
                    legacy_commands_copied=session.get("commands_copied"),
                )
            except (TypeError, ValueError) as error:
                self._downgrader_set_status(
                    f"Saved depot progress is invalid: {error}", error=True
                )
                progress = initial_steam_depot_progress(selected_target)
                download_active = False
        else:
            progress = initial_steam_depot_progress(selected_target)

        completed_count = sum(item["complete"] for item in progress.values())
        copied_count = sum(item["copied"] for item in progress.values())
        all_depots_complete = bool(download_active and completed_count == len(commands))
        steam_waiting = bool(getattr(self, "_steam_console_pending", False))

        # Keep all three exact commands visible. Each row has independent copy
        # and completion controls, with sequential prerequisites enforced below.
        previous_complete = True
        for command_info in commands:
            depot_id = command_info["depot_id"]
            depot_state = progress[depot_id]
            self.downgrader_depot_command_fields[depot_id].setText(command_info["command"])
            copy_enabled = bool(
                game and download_active and previous_complete
                and not depot_state["complete"] and not steam_waiting
            )
            complete_enabled = bool(
                game and download_active and depot_state["copied"]
                and not depot_state["complete"] and previous_complete
                and not steam_waiting
            )
            self.downgrader_depot_copy_buttons[depot_id].setEnabled(copy_enabled)
            self.downgrader_depot_complete_buttons[depot_id].setEnabled(complete_enabled)

            if depot_state["complete"]:
                state_text = "Complete"
                state_tooltip = "Steam reported this depot download complete and you confirmed it."
            elif depot_state["copied"]:
                state_text = "Awaiting completion"
                state_tooltip = "Run the visible command in Steam Console and mark complete when Steam reports success."
            elif not download_active:
                state_text = "Not started"
                state_tooltip = "Start / resume download to activate this command."
            elif not previous_complete:
                state_text = "Locked"
                state_tooltip = "Confirm the previous depot complete before copying this command."
            else:
                state_text = "Ready"
                state_tooltip = "Copy this command into Steam Console."
            status_label = self.downgrader_depot_status_labels[depot_id]
            status_label.setText(state_text)
            status_label.setToolTip(state_tooltip)
            self.downgrader_depot_copy_buttons[depot_id].setToolTip(
                f"Copy the complete command for depot {depot_id}."
                if copy_enabled else state_tooltip
            )
            self.downgrader_depot_complete_buttons[depot_id].setToolTip(
                f"Confirm depot {depot_id} after Steam prints 'Depot download complete'."
                if complete_enabled else state_tooltip
            )
            previous_complete = depot_state["complete"]

        # Start / resume remains available until a verified staging directory exists.
        self.downgrader_download_button.setEnabled(bool(not stage_ready and not steam_waiting))
        if not game:
            download_tooltip = (
                "Skyrim SE is not currently detected. Refresh Wyrd's environment scan "
                "or check the Skyrim installation before downloading."
            )
        elif steam_waiting:
            download_tooltip = "Steam is starting. Wyrd will open its Console automatically."
        elif stage_ready:
            download_tooltip = "A verified staging directory already exists. Apply it or restore a retained backup."
        elif download_active:
            download_tooltip = "Resume the existing depot session and reopen Steam Console without resetting completed rows."
        else:
            download_tooltip = (
                "Starts Steam if needed, opens its Console automatically, and copies the first "
                "depot command. The three numbered commands remain visible below."
            )
        self.downgrader_download_button.setToolTip(download_tooltip)

        self.downgrader_target_picker.setEnabled(bool(not download_active and not stage_ready))
        quiescence = inspect_downgrade_quiescence()
        safe_for_game_swap = bool(quiescence.get("ok"))
        stage_enabled = bool(
            game and all_depots_complete and not stage_ready and safe_for_game_swap
        )
        self.downgrader_stage_button.setEnabled(stage_enabled)
        if not game:
            stage_tooltip = "Requires a detected Skyrim SE installation."
        elif not download_active or completed_count < 3:
            pending = [depot_id for depot_id, item in progress.items() if not item["complete"]]
            stage_tooltip = "Confirm these depot rows complete first: " + ", ".join(pending)
        elif stage_ready:
            stage_tooltip = "A verified staging directory already exists."
        elif not safe_for_game_swap:
            stage_tooltip = quiescence.get("message", "Close Steam, MO2 and Skyrim before staging.")
        else:
            stage_tooltip = "Verifies all three depot folders and builds a separate staging directory."
        self.downgrader_stage_button.setToolTip(stage_tooltip)

        apply_enabled = bool(game and stage_ready and target and safe_for_game_swap)
        self.downgrader_apply_button.setEnabled(apply_enabled)
        if not game:
            apply_tooltip = "Requires a detected Skyrim SE installation."
        elif not stage_ready:
            apply_tooltip = "Verify and stage all three depot downloads before applying."
        elif not safe_for_game_swap:
            apply_tooltip = quiescence.get("message", "Close Steam, MO2 and Skyrim before applying.")
        else:
            apply_tooltip = "Replaces the complete game folder with the verified staged version. A full backup is retained."
        self.downgrader_apply_button.setToolTip(apply_tooltip)

        backups_exist = bool(game and any(
            not path.is_symlink() and path.is_dir()
            and path.name.startswith(f"{game.name} (Wyrd backup ")
            and read_skyrim_runtime_version(path)
            for path in game.parent.iterdir()
        ))
        self.downgrader_restore_button.setEnabled(bool(backups_exist and safe_for_game_swap))
        if not backups_exist:
            restore_tooltip = "No valid Wyrd game backup was detected."
        elif not safe_for_game_swap:
            restore_tooltip = quiescence.get("message", "Close Steam, MO2 and Skyrim before restoring.")
        else:
            restore_tooltip = "Restores a previously retained original Skyrim game folder."
        self.downgrader_restore_button.setToolTip(restore_tooltip)

        if not steam_waiting:
            if stage_ready:
                status = f"Verified staging directory ready for Skyrim {target or 'target runtime'}."
            elif all_depots_complete:
                status = (
                    "All three depot downloads are confirmed complete. Close Steam, then verify depots and stage."
                )
            elif download_active:
                status = (
                    f"Skyrim {target or 'target runtime'} download: "
                    f"{completed_count}/3 depots confirmed complete, "
                    f"{copied_count}/3 commands copied."
                )
            elif game:
                status = (
                    f"Ready to download Skyrim {runtime or 'version unknown'}. "
                    "Select a target and press Start / resume download."
                )
            else:
                status = (
                    "Skyrim SE was not detected. Refresh the environment scan or verify the game "
                    "installation; Start / resume download will explain the detection failure."
                )
            self._downgrader_set_status(status, error=not bool(game) and not bool(download_active))

    def refresh_downgrader_state(self) -> None:
        self._refresh_downgrader_summary()
        try:
            state = self._load_downgrader_session()
        except RuntimeError as error:
            self._downgrader_set_status(str(error), error=True)
            return
        if not state:
            return
        target = state.get("target_version", "unknown target")
        stage = state.get("stage_directory")
        if stage and Path(stage).is_dir():
            self._downgrader_set_status(f"Verified staging directory ready for Skyrim {target}.")
            return
        if state.get("download_provider") == "steam-client-console":
            try:
                progress = validate_steam_depot_progress(
                    state.get("target_key", ""),
                    state.get("depot_progress"),
                    legacy_commands_copied=state.get("commands_copied"),
                )
            except (TypeError, ValueError) as error:
                self._downgrader_set_status(
                    f"Saved depot progress is invalid: {error}", error=True
                )
                return
            completed = sum(item["complete"] for item in progress.values())
            copied = sum(item["copied"] for item in progress.values())
            pending = next(
                (depot_id for depot_id, item in progress.items() if not item["complete"]),
                None,
            )
            if completed == 3:
                self._downgrader_set_status(
                    "All three depots are confirmed complete. Close Steam, then verify depots and stage."
                )
            else:
                self._downgrader_set_status(
                    f"Steam Console session restored for Skyrim {target}: "
                    f"{completed}/3 depots complete, {copied}/3 commands copied. "
                    f"Continue with the visible command row for depot {pending}."
                )
