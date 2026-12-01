"""Skyrim full-downgrade UI orchestration.

SteamCMD credentials are handled in its own terminal. The game replacement is
always a separate, explicit, backup-preserving transaction.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QInputDialog, QMessageBox

from downgrade_preflight import inspect_downgrade_quiescence
from proton_runtime import managed_paths
from skyrim_depot_catalog import get_downgrade_target, supported_downgrade_targets
from skyrim_downgrade_transaction import (
    apply_staged_downgrade,
    prepare_staging_directory,
    restore_game_backup,
)
from skyrim_version import read_skyrim_runtime_version
from steamcmd_downloader import (
    ensure_steamcmd,
    inspect_depot_download,
    start_depot_download_terminal,
)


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
            "tools": root / "tools",
            "steamcmd": root / "tools" / "steamcmd",
            "data": root / "downgrader",
            "sessions": root / "downgrader" / "sessions",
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
            self._downgrader_set_status(message, error=True)
            QMessageBox.warning(self, operation, message)
            self._refresh_downgrader_summary()
            return

        result = payload.get("result", {})
        if operation == "Install SteamCMD":
            message = (
                "Valve SteamCMD is ready at " + result.get("path", "")
                if result.get("ok") else result.get("message", "SteamCMD installation failed.")
            )
        elif operation == "Prepare downgrade":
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
            "downgrader_install_button",
            "downgrader_download_button",
            "downgrader_stage_button",
            "downgrader_apply_button",
            "downgrader_restore_button",
            "downgrader_target_picker",
            "downgrader_username_input",
        ):
            control = getattr(self, name, None)
            if control is not None:
                control.setEnabled(enabled)

    def install_downgrader_steamcmd(self) -> None:
        paths = self._downgrader_paths()
        self._run_downgrader_worker(
            "Install SteamCMD",
            lambda: ensure_steamcmd(paths["steamcmd"]),
        )

    def start_skyrim_downgrade_download(self) -> None:
        game = self._downgrader_game_path()
        if game is None:
            QMessageBox.warning(self, "Skyrim Downgrader", "A verified Skyrim SE installation was not detected.")
            return
        target_key = self.downgrader_target_picker.currentData()
        username = self.downgrader_username_input.text().strip()
        if not username:
            QMessageBox.warning(self, "Steam account", "Enter your Steam account username. Wyrd never asks for your password or Steam Guard code.")
            return

        current_version = read_skyrim_runtime_version(game)
        target = get_downgrade_target(target_key)
        if current_version == target.executable_version:
            QMessageBox.information(self, "Skyrim Downgrader", "Skyrim is already on the selected runtime.")
            return
        if not self._downgrader_preflight():
            return

        paths = self._downgrader_paths()
        try:
            result = start_depot_download_terminal(
                paths["steamcmd"],
                paths["sessions"],
                username,
                target_key,
            )
            state = {
                "game_directory": str(game),
                "source_version": current_version,
                "target_key": target_key,
                "target_version": target.executable_version,
                "download_status_path": result["status_path"],
                "stage_directory": None,
                "backup_directory": None,
            }
            self._save_downgrader_session(state)
        except Exception as error:
            QMessageBox.warning(self, "Skyrim Downgrader", str(error))
            self._downgrader_set_status(str(error), error=True)
            return

        self._downgrader_set_status(
            "SteamCMD opened in " + result["terminal"] + ". Enter credentials directly in that terminal."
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
        if not target_key or state.get("game_directory") != str(game):
            QMessageBox.warning(self, "Skyrim Downgrader", "No matching Wyrd download session was found. Start a new download.")
            return

        paths = self._downgrader_paths()

        def prepare():
            inspected = inspect_depot_download(
                paths["steamcmd"],
                target_key,
                Path(state["download_status_path"]),
            )
            if not inspected.get("ok"):
                raise RuntimeError(inspected.get("message", "SteamCMD depot download is incomplete."))
            depot_paths = {
                key: Path(value)
                for key, value in inspected["depot_directories"].items()
            }
            staged = prepare_staging_directory(game, depot_paths, target_key)
            updated = {
                **state,
                "stage_directory": staged["stage_directory"],
                "target_version": staged["target_version"],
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
        target = get_downgrade_target(target_key)
        current_version = read_skyrim_runtime_version(game)
        answer = QMessageBox.warning(
            self,
            "Replace Skyrim game files?",
            "Wyrd is about to replace the complete Skyrim Special Edition game folder.\n\n"
            f"Current runtime: {current_version or 'Unknown'}\n"
            f"Target runtime: {target.executable_version}\n"
            f"Game folder: {game}\n"
            "A complete backup will be kept beside the game folder.\n\n"
            "Steam, MO2 and Skyrim must remain closed. This does not modify the "
            "AppID 489830 Proton prefix or saves. Steam may later update the game "
            "unless you manage its update policy yourself.\n\n"
            "Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        def apply():
            result = apply_staged_downgrade(
                game,
                Path(stage_value),
                target_key,
                confirmed=True,
            )
            self._save_downgrader_session({
                **state,
                "stage_directory": None,
                "backup_directory": result["backup_directory"],
                "installed_version": result["installed_version"],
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
        paths = self._downgrader_paths()
        executable = paths["steamcmd"] / "steamcmd.sh"
        marker = paths["steamcmd"] / ".wyrd-managed.json"
        steamcmd_ready = (
            not paths["steamcmd"].is_symlink()
            and executable.is_file()
            and os.access(executable, os.X_OK)
            and marker.is_file()
            and not marker.is_symlink()
        )
        self.downgrader_install_button.setText(
            "Verify SteamCMD" if steamcmd_ready else "Install SteamCMD"
        )
        self.downgrader_install_button.setEnabled(True)
        session = {}
        try:
            session = self._load_downgrader_session()
        except RuntimeError as error:
            self._downgrader_set_status(str(error), error=True)

        target = session.get("target_version")
        stage = session.get("stage_directory")
        stage_ready = bool(stage and Path(stage).is_dir() and not Path(stage).is_symlink())
        self.downgrader_download_button.setEnabled(bool(game and steamcmd_ready))
        self.downgrader_stage_button.setEnabled(bool(game and session.get("download_status_path")))
        self.downgrader_apply_button.setEnabled(bool(game and stage_ready and target))
        backups_exist = bool(game and any(
            not path.is_symlink() and path.is_dir()
            and path.name.startswith(f"{game.name} (Wyrd backup ")
            and read_skyrim_runtime_version(path)
            for path in game.parent.iterdir()
        ))
        self.downgrader_restore_button.setEnabled(backups_exist)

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
        status = state.get("download_status_path")
        if status:
            result = inspect_depot_download(
                self._downgrader_paths()["steamcmd"],
                state.get("target_key", ""),
                Path(status),
            )
            self._downgrader_set_status(result.get("message", "Downgrade session restored."))
