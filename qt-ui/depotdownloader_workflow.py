"""DepotDownloader-backed Skyrim downgrader UI workflow."""
from __future__ import annotations

import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QThread, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QMessageBox

from depotdownloader import (
    discover_game_backups,
    read_job_record,
    write_job_record,
)
from depotdownloader_workers import DepotDownloadWorker, DowngradeStageWorker
from downgrade_preflight import inspect_downgrade_quiescence
from skyrim_depot_catalog import supported_downgrade_targets
from skyrim_downgrade_transaction import (
    apply_staged_downgrade,
    preview_backup_directory,
    restore_game_backup,
)
from wyrd_settings import update_settings_fields


class DepotDownloaderWorkflowMixin:
    def _load_downgrader_state(self) -> None:
        self._downgrader_worker: DepotDownloadWorker | None = None
        self._downgrader_stage_worker: DowngradeStageWorker | None = None
        self._downgrade_job_directory: Path | None = None
        self._downgrade_job_record: dict | None = None
        self._downgrader_qr_dismissed = False
        self._downgrader_qr_show_button.setVisible(False)
        self._downgrader_remember_checkbox.setChecked(
            bool(self._saved_settings.get("depotdownloader_remember_login", False))
        )
        latest = self._saved_settings.get("depotdownloader_latest_job", "")
        if latest:
            try:
                self._downgrade_job_directory = Path(latest)
                self._downgrade_job_record = read_job_record(self._downgrade_job_directory)
                self._downgrader_status_label.setText(
                    f"Last job: {self._downgrade_job_record.get('target_key')} · "
                    f"{self._downgrade_job_record.get('status', 'unknown')}"
                )
            except (OSError, RuntimeError, ValueError) as error:
                self._downgrader_status_label.setText(
                    f"Previous job unavailable: {error}"
                )
        self._refresh_downgrader_backups()
        self._update_downgrader_controls()

    def _save_downgrader_remember_preference(self, checked: bool) -> None:
        self._saved_settings["depotdownloader_remember_login"] = bool(checked)
        if not checked:
            # Even if settings persistence fails, the current Wyrd session must
            # not reuse a previously remembered DepotDownloader login.
            self._saved_settings["depotdownloader_remembered_session_ready"] = False
        try:
            update_settings_fields({
                "depotdownloader_remember_login": bool(checked),
                **({"depotdownloader_remembered_session_ready": False} if not checked else {}),
            })
        except OSError as error:
            self._downgrader_status_label.setText(
                f"Could not save Steam-login preference: {error}. The current session will still honor the checkbox."
            )

    def _show_downgrader_qr_pending(self) -> None:
        current = self._downgrader_qr_image.pixmap()
        if current is None or current.isNull():
            self._downgrader_qr_image.setText("Preparing Steam QR…")
        self._downgrader_qr_status.setText(
            "Steam has started or refreshed a sign-in challenge. Waiting for the QR matrix…"
        )
        if not self._downgrader_qr_dismissed:
            self._downgrader_login_host.show_qr_overlay(True)
        self._downgrader_qr_show_button.setVisible(self._downgrader_qr_dismissed)

    def _render_downgrader_qr(self, rows: object) -> None:
        try:
            if not isinstance(rows, list) or len(rows) < 42 or len(rows) % 2:
                raise ValueError("The QR matrix was empty or incomplete.")
            # QRCoder's ASCII renderer doubles both dimensions: every QR
            # module row is printed twice and every module is two characters
            # wide. Collapse the duplicate line pairs back to the true matrix.
            module_count = len(rows) // 2
            if any(
                not isinstance(row, str)
                or len(row) != module_count * 2
                or any(
                    row[index:index + 2] not in {"██", "  "}
                    for index in range(0, len(row), 2)
                )
                for row in rows
            ):
                raise ValueError("The QR matrix dimensions or module characters were inconsistent.")
            module_rows = []
            for row_index in range(0, len(rows), 2):
                if rows[row_index] != rows[row_index + 1]:
                    raise ValueError("QRCoder's duplicated QR rows did not match.")
                module_rows.append(rows[row_index])

            quiet_zone = 4
            pixels_per_module = max(1, min(4, 224 // (module_count + quiet_zone * 2)))
            image_size = (module_count + quiet_zone * 2) * pixels_per_module
            image = QImage(image_size, image_size, QImage.Format.Format_RGB32)
            image.fill(QColor("#ffffff"))

            painter = QPainter(image)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#111111"))
            for y, row in enumerate(module_rows):
                for x in range(module_count):
                    if row[x * 2:x * 2 + 2] == "██":
                        painter.drawRect(
                            (x + quiet_zone) * pixels_per_module,
                            (y + quiet_zone) * pixels_per_module,
                            pixels_per_module,
                            pixels_per_module,
                        )
            painter.end()

            pixmap = QPixmap.fromImage(image).scaled(
                224, 224,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.FastTransformation,
            )
            self._downgrader_qr_image.setText("")
            self._downgrader_qr_image.setPixmap(pixmap)
            self._downgrader_qr_status.setText(
                "QR ready. Scan it with the Steam mobile app and approve the sign-in."
            )
            if not self._downgrader_qr_dismissed:
                self._downgrader_login_host.show_qr_overlay(True)
            self._downgrader_qr_show_button.setVisible(self._downgrader_qr_dismissed)
        except (TypeError, ValueError, RuntimeError) as error:
            self._show_downgrader_qr_error(
                f"Wyrd couldn't render DepotDownloader's QR matrix: {error}"
            )

    def _show_downgrader_qr_error(self, message: str) -> None:
        self._downgrader_qr_image.setPixmap(QPixmap())
        self._downgrader_qr_image.setText("QR unavailable")
        self._downgrader_qr_status.setText(message)
        if not self._downgrader_qr_dismissed:
            self._downgrader_login_host.show_qr_overlay(True)
        self._downgrader_qr_show_button.setVisible(self._downgrader_qr_dismissed)

    def _dismiss_downgrader_qr(self) -> None:
        """Hide the in-page QR overlay without stopping or invalidating login."""
        self._downgrader_qr_dismissed = True
        self._downgrader_login_host.show_qr_overlay(False)
        self._downgrader_qr_show_button.setVisible(True)

    def _reopen_downgrader_qr(self) -> None:
        """Reopen the latest QR image while DepotDownloader is waiting for auth."""
        worker = self._downgrader_worker
        if worker is None or not worker.isRunning():
            return
        self._downgrader_qr_dismissed = False
        self._downgrader_qr_show_button.setVisible(False)
        self._downgrader_login_host.show_qr_overlay(True)

    def _hide_downgrader_qr(self) -> None:
        self._downgrader_qr_dismissed = False
        self._downgrader_login_host.show_qr_overlay(False)
        self._downgrader_qr_show_button.setVisible(False)
        self._downgrader_qr_image.setPixmap(QPixmap())
        self._downgrader_qr_image.setText("Waiting for QR…")

    def _downgrader_authenticated(self, persistent_session_requested: bool) -> None:
        self._hide_downgrader_qr()
        if persistent_session_requested:
            try:
                update_settings_fields({
                    "depotdownloader_remembered_session_ready": True,
                })
                self._saved_settings["depotdownloader_remembered_session_ready"] = True
                self._log(
                    "DepotDownloader authenticated; remembered-session reuse is enabled "
                    "by the user's explicit preference."
                )
            except OSError as error:
                self._downgrader_status_label.setText(
                    f"Steam sign-in succeeded, but Wyrd could not save the session preference: {error}"
                )

    def _update_downgrader_controls(self) -> None:
        download_worker = self._downgrader_worker
        stage_worker = self._downgrader_stage_worker
        running = bool(
            (download_worker is not None and download_worker.isRunning())
            or (stage_worker is not None and stage_worker.isRunning())
        )
        record = self._downgrade_job_record or {}
        staged = record.get("status") == "staged" and bool(record.get("stage_directory"))
        applied = record.get("status") == "applied"
        downloaded = record.get("status") in {"downloaded", "staged", "applied"}
        self._downgrader_download_button.setEnabled(
            not running and bool(self.game_state.get("found"))
        )
        self._downgrader_cancel_button.setEnabled(
            download_worker is not None and download_worker.isRunning()
        )
        self._downgrader_stage_button.setEnabled(not running and downloaded and not staged and not applied)
        self._downgrader_apply_button.setEnabled(not running and staged and not applied)
        self._downgrader_remember_checkbox.setEnabled(not running)
        self._downgrader_target_combo.setEnabled(not running)
        self._downgrader_restore_button.setEnabled(
            not running and self._downgrader_backup_combo.count() > 0
        )

    def _append_downgrader_output(self, value: str) -> None:
        if not value:
            return
        edit = self._downgrader_output
        from PySide6.QtGui import QTextCursor
        edit.moveCursor(QTextCursor.MoveOperation.End)
        edit.insertPlainText(value)
        edit.ensureCursorVisible()

    def _start_depot_download(self) -> None:
        if self._downgrader_worker and self._downgrader_worker.isRunning():
            return
        if self._downgrader_stage_worker and self._downgrader_stage_worker.isRunning():
            return
        if self.worker and self.worker.isRunning():
            QMessageBox.warning(
                self, "Wyrd is busy",
                "Wait for the current MO2 operation to finish before starting a Skyrim download.",
            )
            return
        if not self.game_state.get("found"):
            QMessageBox.warning(self, "Skyrim unavailable", "Refresh Wyrd and detect Skyrim before downloading.")
            return

        game_path = Path(self.game_state.get("game_dir", "")).expanduser()
        if game_path.is_symlink() or not game_path.is_dir() or not (game_path / "SkyrimSE.exe").is_file():
            QMessageBox.warning(
                self, "Skyrim path unavailable",
                "Wyrd's detected Skyrim directory is missing, symlinked, or has no SkyrimSE.exe. "
                "No download was started.",
            )
            return
        quiescence = inspect_downgrade_quiescence(allow_steam=True)
        if not quiescence.get("ok"):
            QMessageBox.warning(
                self, "Close MO2 and Skyrim",
                quiescence.get("message", "Close MO2 and Skyrim before downloading."),
            )
            return

        target_key = str(self._downgrader_target_combo.currentData())
        target = next(
            (item for item in supported_downgrade_targets() if item.key == target_key),
            None,
        )
        if target is None:
            QMessageBox.warning(self, "Unsupported target", "Select one of Wyrd's supported Skyrim versions.")
            return
        data_root = Path(os.environ.get(
            "XDG_DATA_HOME", str(Path.home() / ".local/share")
        )).expanduser() / "wyrd"
        try:
            data_root.mkdir(parents=True, exist_ok=True)
            free_gib = shutil.disk_usage(data_root).free / (1024 ** 3)
        except OSError as error:
            QMessageBox.warning(
                self, "Download location unavailable",
                f"Wyrd could not check or access its download location:\n{data_root}\n\n{error}",
            )
            return
        required_gib = target.estimated_download_gb * 1.25
        if free_gib < required_gib:
            QMessageBox.warning(
                self, "Not enough download space",
                f"The selected target is estimated at {target.estimated_download_gb} GB, "
                f"plus a 25% reserve. Wyrd found {free_gib:.1f} GiB free where downloads are stored.",
            )
            return

        remember = self._downgrader_remember_checkbox.isChecked()
        session_ready = bool(self._saved_settings.get("depotdownloader_remembered_session_ready", False))
        login_description = (
            "Wyrd will try the remembered DepotDownloader session."
            if remember and session_ready else
            "Wyrd will show a QR code for Steam mobile approval and request a persistent session."
            if remember else
            "Wyrd will show a QR code for Steam mobile approval. Remembered-session reuse is off."
        )
        answer = QMessageBox.question(
            self,
            f"Download Skyrim {target.key}",
            f"Download all three pinned Skyrim depots for version {target.key}?\n\n"
            f"Estimated transfer: about {target.estimated_download_gb} GB.\n"
            f"Free space in the Wyrd download location: {free_gib:.1f} GiB.\n\n"
            f"{login_description}\n\n"
            "The payload will be stored in a new Wyrd job folder. This does not modify "
            "the installed game, Steam depot cache, Proton prefix, MO2 data or saves.\n\n"
            "Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        self._hide_downgrader_qr()
        self._downgrader_output.clear()
        self._downgrader_progress.setRange(0, 0)
        self._downgrader_status_label.setText(
            "Preparing the pinned downloader and allocating a new job workspace…"
        )
        worker = DepotDownloadWorker(
            target_key,
            remember_login=remember,
            remembered_session_ready=session_ready,
        )
        worker.output.connect(self._append_downgrader_output)
        worker.status.connect(self._downgrader_status_label.setText)
        worker.qr_pending.connect(self._show_downgrader_qr_pending)
        worker.qr_ready.connect(self._render_downgrader_qr)
        worker.qr_error.connect(self._show_downgrader_qr_error)
        worker.authenticated.connect(self._downgrader_authenticated)
        worker.completed.connect(self._depot_download_completed)
        worker.finished.connect(self._downgrader_thread_finished)
        self._downgrader_worker = worker
        self._update_downgrader_controls()
        worker.start()

    def _cancel_depot_download(self) -> None:
        worker = self._downgrader_worker
        if worker is None or not worker.isRunning():
            return
        answer = QMessageBox.question(
            self, "Cancel depot download",
            "Stop only the DepotDownloader process and keep its incomplete Wyrd job folder?\n\n"
            "Steam, MO2, Skyrim and their files will not be terminated or modified.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            worker.cancel()
            self._downgrader_status_label.setText("Stopping DepotDownloader…")

    def _depot_download_completed(self, result: dict) -> None:
        self._hide_downgrader_qr()
        if result.get("remembered_session_retry_with_qr"):
            self._saved_settings["depotdownloader_remembered_session_ready"] = False
            try:
                update_settings_fields({
                    "depotdownloader_remembered_session_ready": False,
                })
                result["message"] = (
                    result.get("message", "Remembered Steam login was rejected.")
                    + "\nThe remembered-session attempt did not complete. Retry with the checkbox "
                      "still selected; Wyrd will request a fresh QR approval."
                )
            except OSError:
                result["message"] = (
                    result.get("message", "Remembered Steam login was rejected.")
                    + "\nWyrd could not update its remembered-session marker; retry with QR manually."
                )
        if result.get("job_directory"):
            try:
                self._downgrade_job_directory = Path(result["job_directory"])
                if result.get("ok"):
                    self._downgrade_job_record = read_job_record(self._downgrade_job_directory)
                else:
                    try:
                        self._downgrade_job_record = read_job_record(self._downgrade_job_directory)
                    except (OSError, RuntimeError, ValueError):
                        self._downgrade_job_record = None
                settings_update = {
                    "depotdownloader_latest_job": str(self._downgrade_job_directory),
                }
                if result.get("remembered_session_retry_with_qr"):
                    settings_update["depotdownloader_remembered_session_ready"] = False
                update_settings_fields(settings_update)
                self._saved_settings["depotdownloader_latest_job"] = str(self._downgrade_job_directory)
            except (OSError, RuntimeError, ValueError) as error:
                self._downgrader_status_label.setText(
                    f"Download result received, but Wyrd could not load the job record: {error}"
                )
        self._downgrader_progress.setRange(0, 1)
        self._downgrader_progress.setValue(1 if result.get("ok") else 0)
        self._downgrader_status_label.setText(result.get("message", "DepotDownloader finished."))
        self._update_downgrader_controls()
        if result.get("ok"):
            self._append_downgrader_output(
                "\n\nWyrd validation passed. The installed Skyrim game has not been changed.\n"
            )
            self._refresh_downgrader_backups()
            QMessageBox.information(self, "Depot download complete", result.get("message", "All depots were downloaded and validated."))
        elif not result.get("cancelled"):
            QMessageBox.warning(self, "Depot download incomplete", result.get("message", "The download did not complete."))
        else:
            self._append_downgrader_output("\nDownload cancelled. Incomplete files were retained in the job folder.\n")

    def _start_downgrade_staging(self) -> None:
        if not self._downgrade_job_directory or not self._downgrade_job_record:
            return
        if self._downgrader_worker and self._downgrader_worker.isRunning():
            return
        if self._downgrader_stage_worker and self._downgrader_stage_worker.isRunning():
            return
        if not self.game_state.get("found"):
            QMessageBox.warning(self, "Skyrim unavailable", "Refresh Wyrd and detect Skyrim before staging.")
            return
        # Staging operates beside the live game installation; require all
        # Steam, MO2 and Skyrim processes to be closed at this boundary.
        quiescence = inspect_downgrade_quiescence()
        if not quiescence.get("ok"):
            QMessageBox.warning(
                self, "Close Steam, MO2 and Skyrim",
                quiescence.get("message", "Close Steam, MO2 and Skyrim before staging."),
            )
            return
        answer = QMessageBox.question(
            self, "Verify and stage Skyrim",
            "Wyrd will revalidate the downloaded depot files, check free space beside the game, "
            "and build a separate staging directory.\n\n"
            "The installed Skyrim folder, Steam prefix and saves will not be changed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        worker = DowngradeStageWorker(
            self._downgrade_job_directory,
            Path(self.game_state["game_dir"]),
        )
        worker.status.connect(self._downgrader_status_label.setText)
        worker.completed.connect(self._downgrade_staging_completed)
        worker.finished.connect(self._downgrader_thread_finished)
        self._downgrader_stage_worker = worker
        self._downgrader_progress.setRange(0, 0)
        self._downgrader_status_label.setText("Starting staging verification…")
        self._update_downgrader_controls()
        worker.start()

    def _downgrade_staging_completed(self, result: dict) -> None:
        if result.get("ok") and self._downgrade_job_directory:
            try:
                self._downgrade_job_record = read_job_record(self._downgrade_job_directory)
            except (OSError, RuntimeError, ValueError) as error:
                result = {
                    "ok": False,
                    "message": f"Staging completed but its job record could not be reloaded: {error}",
                }
            self._append_downgrader_output(
                "\n\n" + result.get("message", "Staging verified.") + "\n"
            )
        self._downgrader_progress.setRange(0, 1)
        self._downgrader_progress.setValue(1 if result.get("ok") else 0)
        self._downgrader_status_label.setText(result.get("message", "Staging finished."))
        self._update_downgrader_controls()
        if result.get("ok"):
            QMessageBox.information(self, "Staging ready", result.get("message", "Verified staging is ready."))
        else:
            QMessageBox.warning(self, "Staging refused", result.get("message", "Staging was refused."))

    def _apply_skyrim_downgrade(self) -> None:
        record = self._downgrade_job_record or {}
        if not self._downgrade_job_directory or not record.get("stage_directory"):
            QMessageBox.warning(self, "No verified stage", "Download and verify a target before applying it.")
            return
        quiescence = inspect_downgrade_quiescence()
        if not quiescence.get("ok"):
            QMessageBox.warning(
                self, "Close Steam, MO2 and Skyrim",
                quiescence.get("message", "Steam, MO2 and Skyrim must be closed before Apply."),
            )
            return
        game = Path(self.game_state.get("game_dir", "")).expanduser()
        try:
            backup = preview_backup_directory(game)
        except (OSError, RuntimeError) as error:
            QMessageBox.warning(self, "Apply preflight failed", str(error))
            return
        target = str(record.get("target_executable_version", "unknown"))
        answer = QMessageBox.warning(
            self,
            "Apply Skyrim downgrade",
            f"Replace the installed Skyrim game with verified version {target}?\n\n"
            f"The complete current game folder will be moved to:\n{backup}\n\n"
            "This is a game-folder replacement, not a Proton-prefix reset. Wyrd will not "
            "touch AppID 489830 compatdata, saves, MO2 instances or Steam settings.\n\n"
            "Steam, MO2 and Skyrim must be closed. Continue only if you want to replace "
            "the live Skyrim installation.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = apply_staged_downgrade(
                game,
                Path(record["stage_directory"]),
                str(record["target_key"]),
                confirmed=True,
                backup_directory=backup,
            )
            record["status"] = "applied"
            record["backup_directory"] = result["backup_directory"]
            record["applied_at"] = datetime.now(timezone.utc).isoformat()
            self._downgrade_job_record = record
            self._downgrader_status_label.setText(result["message"])
            self._log("Skyrim downgrade applied and installed executable version verified.")
            try:
                write_job_record(self._downgrade_job_directory, record)
            except (OSError, RuntimeError) as metadata_error:
                result["message"] += (
                    "\n\nThe game swap succeeded, but Wyrd could not update the job record: "
                    + str(metadata_error)
                )
            QMessageBox.information(self, "Skyrim downgrade complete", result["message"])
        except (OSError, RuntimeError, ValueError) as error:
            self._downgrader_status_label.setText(f"Apply failed safely: {error}")
            QMessageBox.critical(self, "Skyrim downgrade failed", str(error))
        self._refresh_downgrader_backups()
        self._update_downgrader_controls()

    def _refresh_downgrader_backups(self) -> None:
        combo = self._downgrader_backup_combo
        selected = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        game_value = self.game_state.get("game_dir")
        if game_value:
            for item in discover_game_backups(Path(game_value)):
                combo.addItem(
                    f"Skyrim {item['version']} · {Path(item['path']).name}",
                    item["path"],
                )
        if selected:
            index = combo.findData(selected)
            if index >= 0:
                combo.setCurrentIndex(index)
        combo.blockSignals(False)
        self._update_downgrader_controls()

    def _restore_skyrim_backup(self) -> None:
        selected = self._downgrader_backup_combo.currentData()
        if not selected or not self.game_state.get("found"):
            return
        quiescence = inspect_downgrade_quiescence()
        if not quiescence.get("ok"):
            QMessageBox.warning(
                self, "Close Steam, MO2 and Skyrim",
                quiescence.get("message", "Steam, MO2 and Skyrim must be closed before Restore."),
            )
            return
        backup = Path(selected)
        answer = QMessageBox.warning(
            self, "Restore Skyrim backup",
            f"Restore the complete game backup?\n\n{backup}\n\n"
            "The currently installed Skyrim folder will be retained as a separate sibling directory. "
            "The Proton prefix, saves, MO2 instances and Steam settings will not be touched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = restore_game_backup(
                Path(self.game_state["game_dir"]),
                backup,
                confirmed=True,
            )
            self._downgrader_status_label.setText(result["message"])
            self._log("Skyrim backup restored; the previously installed game folder was retained.")
            QMessageBox.information(self, "Skyrim backup restored", result["message"])
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.critical(self, "Restore failed safely", str(error))
        self._refresh_downgrader_backups()

    def _downgrader_thread_finished(self) -> None:
        sender = self.sender()
        if sender is self._downgrader_worker:
            self._downgrader_worker = None
        elif sender is self._downgrader_stage_worker:
            self._downgrader_stage_worker = None
        self._update_downgrader_controls()
