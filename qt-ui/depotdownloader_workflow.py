"""DepotDownloader-backed Skyrim downgrader UI workflow."""
from __future__ import annotations

import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QThread, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QFileDialog, QMessageBox, QProgressDialog

from depotdownloader import (
    discover_game_backups,
    discover_latest_completed_job,
    discover_reusable_download,
    inspect_saved_download,
    list_managed_jobs,
    cleanup_managed_job,
    read_job_record,
    write_job_record,
)
from depotdownloader_workers import (
    DepotDownloadWorker, DowngradeApplyWorker, DowngradeBackupWorker,
    DowngradeStageWorker, SkyrimBackupRestoreWorker,
)
from downgrade_preflight import inspect_downgrade_quiescence
from skse_manager import install_skse, inspect_skse_installation, remove_skse, restore_removed_skse
from content_catalog_recovery import deactivate_catalog, latest_recovery_transaction, restore_catalog
from skyrim_depot_catalog import supported_downgrade_targets
from skyrim_downgrade_transaction import (
    find_verified_game_backup,
    find_verified_game_backup_for_version,
    inspect_skyrim_content_catalog,
    preview_backup_directory,
    restore_game_backup,
)
from steam_manifest_patcher import (
    protect_skyrim_manifest,
    restore_original_skyrim_manifest,
    verify_skyrim_manifest_protection,
)
from wyrd_settings import update_settings_fields


class DepotDownloaderWorkflowMixin:
    def _refresh_downgrader_targets(self) -> None:
        combo = getattr(self, "_downgrader_target_combo", None)
        if combo is None:
            return
        from skyrim_version import read_skyrim_runtime_version
        game_value = self.game_state.get("game_dir") if self.game_state.get("found") else None
        current_version = None
        if game_value:
            try:
                current_version = read_skyrim_runtime_version(Path(game_value))
            except (OSError, RuntimeError, ValueError):
                current_version = None
        previous = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        available = [
            target for target in supported_downgrade_targets()
            if target.executable_version != current_version
        ]
        for target in available:
            combo.addItem(f"{target.key} · Skyrim SE", target.key)
        if not available:
            combo.addItem("No other supported runtime available", None)
        preferred = previous if any(t.key == previous for t in available) else (
            available[0].key if available else None
        )
        if preferred is not None:
            combo.setCurrentIndex(combo.findData(preferred))
        combo.blockSignals(False)

    def _load_downgrader_state(self) -> None:
        self._refresh_downgrader_targets()
        self._downgrader_worker: DepotDownloadWorker | None = None
        self._downgrader_stage_worker: DowngradeStageWorker | None = None
        self._downgrader_backup_worker: DowngradeBackupWorker | None = None
        self._downgrader_apply_worker: DowngradeApplyWorker | None = None
        self._downgrader_restore_worker: SkyrimBackupRestoreWorker | None = None
        self._downgrader_restore_loader: QProgressDialog | None = None
        self._pending_skse_removal_snapshot: str | None = None
        self._downgrader_auto_prepare = False
        self._downgrade_job_directory: Path | None = None
        self._downgrade_job_record: dict | None = None
        self._downgrader_remember_checkbox.setChecked(
            bool(self._saved_settings.get("depotdownloader_remember_login", False))
        )
        latest = self._saved_settings.get("depotdownloader_latest_job", "")
        if latest:
            try:
                self._downgrade_job_directory = Path(latest)
                self._downgrade_job_record = read_job_record(self._downgrade_job_directory)
            except (OSError, RuntimeError, ValueError):
                self._downgrade_job_directory = None
                self._downgrade_job_record = None
        if self._downgrade_job_record is None:
            # Recover a completed download if the saved settings pointer was
            # lost/stale while Wyrd was closed for an update.
            recovered = discover_latest_completed_job()
            if recovered is not None:
                self._downgrade_job_directory = recovered
                self._downgrade_job_record = read_job_record(recovered)
                try:
                    update_settings_fields({"depotdownloader_latest_job": str(recovered)})
                    self._saved_settings["depotdownloader_latest_job"] = str(recovered)
                except OSError:
                    pass
        if self._downgrade_job_record:
            record = self._downgrade_job_record
            try:
                if record.get("status") in {"downloaded", "staged", "applied"}:
                    ready = inspect_saved_download(self._downgrade_job_directory)
                    self._downgrader_readiness_label.setText(ready["message"])
                    self._downgrader_status_label.setText(
                        f"Saved download recovered · Skyrim {ready['target_key']}"
                    )
                    for index in range(self._downgrader_target_combo.count()):
                        if self._downgrader_target_combo.itemData(index) == ready["target_key"]:
                            self._downgrader_target_combo.setCurrentIndex(index)
                            break
                else:
                    self._downgrader_readiness_label.setText(
                        f"Latest job · Skyrim {record.get('target_key')} · {str(record.get('status', 'unknown')).replace('_', ' ').title()}"
                    )
            except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
                self._downgrader_readiness_label.setText(
                    f"Saved download needs attention: {error}"
                )
        else:
            self._downgrader_readiness_label.setText(
                "No reusable completed Skyrim download was found. Cleaned jobs retain history only; "
                "their depot files must be downloaded again. Existing incomplete jobs are retained."
            )
        self._refresh_downgrader_jobs()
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
            "Steam has started or refreshed a sign-in challenge. Preparing the QR image…"
        )
        self._downgrader_login_host.show_qr_overlay(True)

    def _render_downgrader_qr(self, rows: object) -> None:
        try:
            if not isinstance(rows, list) or not 21 <= len(rows) <= 200:
                raise ValueError("The QR matrix was empty or incomplete.")
            module_count = len(rows)
            module_rows: list[str] = []
            for row in rows:
                if not isinstance(row, str) or len(row) != module_count * 2:
                    raise ValueError("The QR matrix dimensions were inconsistent.")
                modules: list[str] = []
                for index in range(0, len(row), 2):
                    cell = row[index:index + 2]
                    if cell == "██":
                        modules.append("█")
                    elif cell == "  ":
                        modules.append(" ")
                    else:
                        raise ValueError("The QR matrix contained an unexpected module token.")
                module_rows.append("".join(modules))

            # The pinned QRCoder renderer includes its four-module quiet zone
            # in this matrix. Do not add a second border.
            pixels_per_module = max(1, min(6, 224 // module_count))
            image_size = module_count * pixels_per_module
            image = QImage(image_size, image_size, QImage.Format.Format_RGB32)
            image.fill(QColor("#ffffff"))

            painter = QPainter(image)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#111111"))
            for y, row in enumerate(module_rows):
                for x, module in enumerate(row):
                    if module == "█":
                        painter.drawRect(
                            x * pixels_per_module,
                            y * pixels_per_module,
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
            self._downgrader_login_host.show_qr_overlay(True)
        except (TypeError, ValueError, RuntimeError) as error:
            self._show_downgrader_qr_error(
                f"Wyrd couldn't render DepotDownloader's QR matrix: {error}"
            )

    def _show_downgrader_qr_error(self, message: str) -> None:
        self._downgrader_qr_image.setPixmap(QPixmap())
        self._downgrader_qr_image.setText("QR unavailable")
        self._downgrader_qr_status.setText(message)
        self._downgrader_login_host.show_qr_overlay(True)

    def _hide_downgrader_qr(self) -> None:
        self._downgrader_login_host.show_qr_overlay(False)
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
        backup_worker = self._downgrader_backup_worker
        apply_worker = self._downgrader_apply_worker
        running = bool(
            (download_worker is not None and download_worker.isRunning())
            or (stage_worker is not None and stage_worker.isRunning())
            or (backup_worker is not None and backup_worker.isRunning())
            or (apply_worker is not None and apply_worker.isRunning())
            or (self._downgrader_restore_worker is not None and self._downgrader_restore_worker.isRunning())
        )
        record = self._downgrade_job_record or {}
        stage_value = record.get("stage_directory")
        stage_path = Path(str(stage_value)) if stage_value else None
        staged = bool(
            record.get("status") == "staged"
            and stage_path is not None
            and not stage_path.is_symlink()
            and stage_path.is_dir()
            and (stage_path / "SkyrimSE.exe").is_file()
        )
        applied = record.get("status") == "applied"
        downloaded = record.get("status") in {"downloaded", "staged", "applied"}
        game_available = bool(self.game_state.get("found"))
        self._downgrader_download_button.setEnabled(
            not running and bool(self.game_state.get("found"))
        )
        self._downgrader_cancel_button.setEnabled(
            download_worker is not None and download_worker.isRunning()
        )
        # Keep prerequisite-driven actions clickable while idle. Their handlers
        # explain the exact missing step instead of presenting a dead-looking button.
        self._downgrader_stage_button.setEnabled(not running)

        if applied:
            self._downgrader_stage_button.setToolTip(
                "Rebuild the install-ready folder for the current Skyrim installation using the saved depot files. "
                "This does not download again."
            )
        elif not staged and downloaded:
            self._downgrader_stage_button.setToolTip(
                "Recheck all three saved depot outputs, then build the install-ready folder. "
                "This reuses the existing download and does not download anything again."
            )
        elif staged:
            self._downgrader_stage_button.setToolTip(
                "A stage exists. Click to rebuild it from the saved depots against the current Skyrim installation."
            )
        else:
            self._downgrader_stage_button.setToolTip("Complete a depot download before preparing the install folder.")
        pre_backup = record.get("pre_apply_backup") if isinstance(record.get("pre_apply_backup"), dict) else {}
        pre_backup_path = Path(str(pre_backup.get("directory", ""))) if pre_backup.get("directory") else None
        backup_ready = bool(
            pre_backup_path is not None
            and not pre_backup_path.is_symlink()
            and pre_backup_path.is_dir()
            and pre_backup.get("sha256")
            and (pre_backup_path / "SkyrimSE.exe").is_file()
        )
        backup_matches_stage = bool(
            backup_ready
            and pre_backup.get("version") == record.get("stage_source_game_version")
            and pre_backup.get("sha256") == record.get("stage_source_game_sha256")
            and pre_backup.get("creation_club_manifest_sha256")
            == record.get("stage_creation_club_manifest_sha256")
        )
        manifest_protection = record.get("steam_manifest_protection") if isinstance(record.get("steam_manifest_protection"), dict) else {}
        manifest_backup = Path(str(manifest_protection.get("backup_directory", ""))) if manifest_protection.get("backup_directory") else None
        manifest_backup_file = (
            manifest_backup / "appmanifest_489830.acf"
            if manifest_backup is not None else None
        )
        manifest_backup_metadata = (
            manifest_backup / "backup.json"
            if manifest_backup is not None else None
        )
        manifest_backup_exists = bool(
            manifest_backup is not None
            and not manifest_backup.is_symlink()
            and manifest_backup.is_dir()
            and manifest_backup_file is not None
            and not manifest_backup_file.is_symlink()
            and manifest_backup_file.is_file()
            and manifest_backup_metadata is not None
            and not manifest_backup_metadata.is_symlink()
            and manifest_backup_metadata.is_file()
        )
        manifest_ready = bool(manifest_protection.get("active") and manifest_backup_exists)
        manifest_path_value = manifest_protection.get("manifest_path")
        manifest_path = Path(str(manifest_path_value)) if manifest_path_value else None
        manifest_file_read_only = bool(
            manifest_path is not None
            and not manifest_path.is_symlink()
            and manifest_path.is_file()
            and not (manifest_path.stat().st_mode & 0o222)
        )
        if (
            manifest_protection.get("active")
            and manifest_ready
            and manifest_file_read_only
            and manifest_protection.get("protected_sha256")
        ):
            manifest_status = (
                "Steam update protection: Verified. Original manifest backup is retained; "
                "Wyrd will recheck the live manifest before applying."
            )
        elif manifest_protection.get("active"):
            manifest_status = (
                "Steam update protection: Needs attention. Wyrd could not verify the manifest backup "
                "or read-only state, so automatic updates may still occur. Reapply protection "
                "or restore the original manifest before continuing."
            )
        elif manifest_protection.get("restored_at"):
            manifest_status = "Steam update protection: Off. The original Steam manifest has been restored."
        elif manifest_protection:
            manifest_status = "Steam update protection: Off. No active protection is recorded for this job."
        else:
            manifest_status = "Steam update protection: Not enabled for this job."
        if hasattr(self, "_downgrader_manifest_status_label"):
            self._downgrader_manifest_status_label.setText(manifest_status)
        self._downgrader_backup_button.setEnabled(not running)

        # A retained backup is not active protection. After the user restores
        # the original ACF, allow another cycle; the patcher creates a fresh,
        # uniquely named backup and never overwrites the earlier one.
        # Keep this action clickable while idle so its handler can explain
        # precisely which prerequisite is missing (stage, backup, game detection,
        # or an already-active protection cycle).
        self._downgrader_manifest_button.setEnabled(not running)
        apply_ready = staged and backup_matches_stage and manifest_ready and not applied and game_available
        # Keep Apply clickable whenever no operation is running. Clicking it
        # performs a fresh preflight and explains every blocker in a dialog.
        self._downgrader_apply_button.setEnabled(not running)
        if applied:
            apply_reason = "This job has already been applied. Select another target to prepare a different runtime."
        elif not game_available:
            apply_reason = "Refresh Wyrd and detect the installed Skyrim folder before continuing."
        elif not staged:
            apply_reason = "Prepare the install folder to continue."
        elif not backup_ready:
            apply_reason = "Create and verify a Skyrim backup to continue."
        elif not backup_matches_stage:
            apply_reason = "The existing backup is the same runtime version but not the exact staged snapshot. Create a fresh matching backup before Apply."
        elif not manifest_ready:
            apply_reason = "Protect Steam updates to continue."
        else:
            apply_reason = "Ready to apply. Steam, MO2 and Skyrim must be closed."
        self._downgrader_apply_button.setToolTip(
            "Click to check Apply requirements and show any blockers.\n" + apply_reason
        )
        if not running and not applied:
            self._downgrader_readiness_label.setToolTip(apply_reason)
        if hasattr(self, "_downgrader_next_step_label"):
            self._downgrader_next_step_label.setText(
                ("Ready to apply this runtime." if apply_ready else apply_reason)
            )
        self._downgrader_remember_checkbox.setEnabled(not running)
        self._downgrader_target_combo.setEnabled(not running)
        self._downgrader_restore_button.setEnabled(
            not running
            and self._downgrader_backup_combo.currentIndex() > 0
            and bool(self._downgrader_backup_combo.currentData())
        )
        backup_selected = (
            self._downgrader_backup_combo.currentIndex() > 0
            and bool(self._downgrader_backup_combo.currentData())
        )
        self._downgrader_delete_backup_button.setEnabled(not running and backup_selected)
        self._downgrader_restore_manifest_button.setEnabled(not running and manifest_ready)

    def _update_downgrader_download_progress(self, percent: int, message: str) -> None:
        """Display the active depot's completed-payload percentage in the UI."""
        percent = max(0, min(100, int(percent)))
        self._downgrader_progress.setRange(0, 100)
        self._downgrader_progress.setValue(percent)
        self._downgrader_progress.setFormat("Active depot · %p%")
        self._downgrader_status_label.setText(message)

    def _append_downgrader_output(self, value: str) -> None:
        if not value:
            return
        edit = self._downgrader_output
        from PySide6.QtGui import QTextCursor
        edit.moveCursor(QTextCursor.MoveOperation.End)
        edit.insertPlainText(value)
        edit.ensureCursorVisible()

    def _start_download_and_prepare(self) -> None:
        """Reuse an exact, validated depot cache or download, then prepare."""
        target_value = self._downgrader_target_combo.currentData()
        if not target_value:
            QMessageBox.information(
                self, "No downgrade target",
                "The installed Skyrim runtime is already the only supported target available.",
            )
            return
        target_key = str(target_value)
        if self._downgrader_worker and self._downgrader_worker.isRunning():
            return
        if self._downgrader_stage_worker and self._downgrader_stage_worker.isRunning():
            return

        # A verified full-game backup for this exact runtime is a faster
        # recovery path than downloading and staging all three depots again.
        # Offer it first; declining keeps the existing depot workflow intact.
        game_value = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if game_value:
            try:
                game = Path(game_value).expanduser()
                from skyrim_version import read_skyrim_runtime_version
                current_version = (
                    read_skyrim_runtime_version(game)
                    if game.is_dir() and not game.is_symlink() else None
                )
                target_version = next(
                    (item.executable_version for item in supported_downgrade_targets()
                     if item.key == target_key),
                    None,
                )
                matching_backups = [
                    item for item in discover_game_backups(game)
                    if target_version and item.get("version") == target_version
                    and item.get("version") != current_version
                ]
            except (OSError, RuntimeError, ValueError):
                matching_backups = []

            if matching_backups:
                # Backup discovery is newest-first. Use the newest exact-runtime
                # snapshot, while keeping the user's existing Download path available.
                backup = Path(matching_backups[0]["path"])
                prompt = QMessageBox(self)
                prompt.setWindowTitle("Matching Skyrim backup found")
                prompt.setIcon(QMessageBox.Icon.Information)
                prompt.setText(
                    f"A complete Skyrim {matching_backups[0]['version']} backup is already available."
                )
                prompt.setInformativeText(
                    f"{backup}\n\n"
                    "Restore this backup directly instead of downloading and staging the same runtime? "
                    "The currently installed game will be retained as another backup. "
                    "Steam, the AppID 489830 Proton prefix, saves and MO2 data will not be touched."
                )
                use_backup = prompt.addButton("Use Backup", QMessageBox.ButtonRole.AcceptRole)
                download_instead = prompt.addButton("Download Instead", QMessageBox.ButtonRole.DestructiveRole)
                prompt.addButton(QMessageBox.StandardButton.Cancel)
                prompt.setDefaultButton(download_instead)
                prompt.exec()
                clicked = prompt.clickedButton()
                if clicked is use_backup:
                    self._refresh_downgrader_backups()
                    index = self._downgrader_backup_combo.findData(str(backup))
                    if index < 0:
                        QMessageBox.warning(
                            self, "Backup unavailable",
                            "The matching backup is no longer in Wyrd's verified backup inventory. "
                            "No files were changed.",
                        )
                        return
                    self._downgrader_backup_combo.setCurrentIndex(index)
                    self._restore_skyrim_backup()
                    return
                if clicked is not download_instead:
                    return
                # Download Instead falls through to the exact-manifest cache check.

        try:
            reusable = discover_reusable_download(target_key)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
            reusable = None
            self._downgrader_status_label.setText(
                f"Could not inspect saved depot downloads: {error}"
            )

        if reusable is not None:
            job_directory, ready = reusable
            try:
                record = read_job_record(job_directory)
                self._downgrade_job_directory = job_directory
                self._downgrade_job_record = record
                self._saved_settings["depotdownloader_latest_job"] = str(job_directory)
                try:
                    update_settings_fields({"depotdownloader_latest_job": str(job_directory)})
                except OSError as error:
                    self._downgrader_status_label.setText(
                        f"Using the verified saved download; could not save its selection: {error}"
                    )
                self._refresh_downgrader_jobs()
                self._downgrader_readiness_label.setText(
                    ready["message"] + " Reusing the existing depot files; no download is needed."
                )
                self._downgrader_auto_prepare = True
                self._start_downgrade_staging()
                return
            except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
                self._downgrader_status_label.setText(
                    f"Saved depot files need attention; checking for another copy: {error}"
                )

        self._downgrader_auto_prepare = True
        self._start_depot_download()
        if self._downgrader_worker is None or not self._downgrader_worker.isRunning():
            self._downgrader_auto_prepare = False

    def _start_depot_download(self) -> None:
        active_protection = (
            (self._downgrade_job_record or {}).get("steam_manifest_protection", {})
        )
        if isinstance(active_protection, dict) and active_protection.get("active"):
            QMessageBox.warning(
                self, "Restore the Steam manifest first",
                "Wyrd has an active Skyrim manifest update-protection patch. Restore the original manifest "
                "before starting another download job so the recovery reference is not lost.",
            )
            return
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
        if (
            self._downgrade_job_directory
            and self._downgrade_job_record
            and self._downgrade_job_record.get("target_key") == target.key
            and self._downgrade_job_record.get("status") in {"downloaded", "staged", "applied"}
        ):
            try:
                ready = inspect_saved_download(self._downgrade_job_directory)
                self._downgrader_readiness_label.setText(
                    ready["message"] + " No second download was started."
                )
                QMessageBox.information(
                    self, "Download already ready",
                    ready["message"] + "\n\nUse Prepare Install Folder to continue. "
                    "Wyrd will reuse these files; it will not download them again.",
                )
                return
            except (OSError, RuntimeError, ValueError, KeyError, TypeError):
                pass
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
            "Wyrd will attempt to render DepotDownloader's QR challenge for Steam mobile approval and request a persistent session."
            if remember else
            "Wyrd will attempt to render DepotDownloader's QR challenge for Steam mobile approval. Remembered-session reuse is off."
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
        self._downgrader_progress.setFormat("Preparing DepotDownloader…")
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
        worker.progress.connect(self._update_downgrader_download_progress)
        worker.qr_pending.connect(self._show_downgrader_qr_pending)
        worker.qr_ready.connect(self._render_downgrader_qr)
        worker.qr_error.connect(self._show_downgrader_qr_error)
        worker.authenticated.connect(self._downgrader_authenticated)
        worker.completed.connect(self._depot_download_completed)
        worker.started.connect(self._update_downgrader_controls)
        worker.finished.connect(self._downgrader_thread_finished)
        self._downgrader_worker = worker
        worker.start()
        self._update_downgrader_controls()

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
            self._downgrader_cancel_button.setEnabled(False)
            self._downgrader_status_label.setText("Stopping DepotDownloader and cancelling Steam sign-in…")
            self._hide_downgrader_qr()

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
        if result.get("ok"):
            self._downgrader_progress.setFormat("Download validated")
        elif result.get("cancelled"):
            self._downgrader_progress.setFormat("Cancelled")
        else:
            self._downgrader_progress.setFormat("Download incomplete")
        self._downgrader_status_label.setText(result.get("message", "DepotDownloader finished."))
        if result.get("ok") and self._downgrade_job_directory:
            try:
                ready = inspect_saved_download(self._downgrade_job_directory)
                self._downgrader_readiness_label.setText(ready["message"])
            except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
                self._downgrader_readiness_label.setText(
                    f"Download completed, but the saved files need attention: {error}"
                )
        self._update_downgrader_controls()
        if result.get("ok"):
            self._append_downgrader_output(
                "\n\nWyrd validation passed. The installed Skyrim game has not been changed.\n"
            )
            self._refresh_downgrader_backups()
            if self._downgrader_auto_prepare:
                self._downgrader_status_label.setText(
                    "Depot download validated. Preparing the install folder…"
                )
                self._start_downgrade_staging()
            else:
                QMessageBox.information(self, "Depot download complete", result.get("message", "All depots were downloaded and validated."))
        elif not result.get("cancelled"):
            QMessageBox.warning(self, "Depot download incomplete", result.get("message", "The download did not complete."))
        else:
            self._append_downgrader_output("\nDownload cancelled. Incomplete files were retained in the job folder.\n")

    def _start_downgrade_staging(self) -> None:
        if not self._downgrade_job_directory or not self._downgrade_job_record:
            QMessageBox.information(
                self, "Download required",
                "Prepare Install Folder needs all three Skyrim depot downloads first.\n\n"
                "Next action: select Download 3 depots and let the download finish. "
                "If the files were downloaded in an earlier Wyrd session, refresh or restart Wyrd "
                "so it can recover the completed download.",
            )
            return
        record = self._downgrade_job_record
        status = record.get("status")
        if status in {"staged", "applied"}:
            existing_stage_value = record.get("stage_directory")
            existing_stage = Path(str(existing_stage_value)) if existing_stage_value else None
            has_source_snapshot = bool(
                record.get("stage_source_game_sha256")
                and record.get("stage_creation_club_manifest_sha256")
                and existing_stage is not None
                and not existing_stage.is_symlink()
                and existing_stage.is_dir()
                and (existing_stage / "SkyrimSE.exe").is_file()
            )
            title = "Rebuild install folder"
            if status == "applied":
                description = (
                    "This download was previously applied. Rebuild a fresh install stage from its saved "
                    "depot files against the currently detected Skyrim installation. This refreshes the "
                    "Creation Club inventory and full source snapshot; it does not download anything again."
                )
            elif has_source_snapshot:
                description = (
                    "The current job already has a verified stage. Rebuild it from the same saved depot "
                    "downloads against the currently detected Skyrim installation? This refreshes the "
                    "Creation Club inventory and source snapshot; it does not download any files again. "
                    "The old stage is left untouched on disk; the job record switches to the new stage only after it is successfully recorded."
                )
            else:
                description = (
                    "The saved stage is missing the new source-snapshot verification or is no longer present. "
                    "Rebuild it from the same saved depot downloads against the currently detected Skyrim "
                    "installation. This adds Creation Club preservation and does not start a new download."
                )
            answer = QMessageBox.question(
                self, title, description,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        if status not in {"downloaded", "staged", "applied"}:
            QMessageBox.information(
                self, "Completed download required",
                "Wyrd needs a completed, validated depot download before it can prepare the install folder.\n\n"
                "Next action: finish Download 3 depots, then try again.",
            )
            return
        if self._downgrader_worker and self._downgrader_worker.isRunning():
            return
        if self._downgrader_stage_worker and self._downgrader_stage_worker.isRunning():
            return
        if not self.game_state.get("found"):
            QMessageBox.warning(self, "Skyrim unavailable", "Refresh Wyrd and detect Skyrim before staging.")
            return
        # Staging only reads the installed game/depot sources and writes a
        # separate Wyrd-owned sibling directory. Steam is not modified, so it
        # may remain open. MO2 and Skyrim must stay closed during file staging.
        quiescence = inspect_downgrade_quiescence(allow_steam=True)
        if not quiescence.get("ok"):
            QMessageBox.warning(
                self, "Close MO2 and Skyrim",
                quiescence.get("message", "Close MO2 and Skyrim before staging."),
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
        worker.started.connect(self._update_downgrader_controls)
        worker.finished.connect(self._downgrader_thread_finished)
        self._downgrader_stage_worker = worker
        self._downgrader_progress.setRange(0, 0)
        self._downgrader_progress.setFormat("Verifying and staging…")
        self._downgrader_status_label.setText("Starting staging verification…")
        worker.start()
        self._update_downgrader_controls()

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
        self._downgrader_progress.setFormat("Stage ready" if result.get("ok") else "Stage refused")
        self._downgrader_status_label.setText(result.get("message", "Staging finished."))
        if result.get("ok"):
            self._downgrader_readiness_label.setText(
                f"Skyrim {self._downgrade_job_record.get('target_key')} is downloaded, validated, "
                "and its install-ready folder is built."
            )
        self._update_downgrader_controls()
        if result.get("ok"):
            self._downgrader_auto_prepare = False
            answer = QMessageBox.question(
                self, "Create a Skyrim backup?",
                "The install folder is ready. Create a separate verified backup of the currently installed Skyrim folder before proceeding?\n\n"
                "The existing game remains untouched. Any existing backup is retained; Wyrd will ask before creating a duplicate.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if answer == QMessageBox.StandardButton.Yes:
                self._start_pre_apply_backup()
            else:
                self._ask_protect_manifest_after_prepare()
        else:
            self._downgrader_auto_prepare = False
            QMessageBox.warning(self, "Staging refused", result.get("message", "Staging was refused."))

    def _start_pre_apply_backup(self) -> None:
        record = self._downgrade_job_record or {}
        if not self._downgrade_job_directory or not record.get("stage_directory"):
            QMessageBox.information(
                self, "Prepare the install folder first",
                "Backup Current Skyrim is available after Wyrd has validated the depot downloads "
                "and built the separate install-ready folder.\n\n"
                "Next action: select Prepare Install Folder.",
            )
            return
        existing_backup = record.get("pre_apply_backup") if isinstance(record.get("pre_apply_backup"), dict) else {}
        existing_path = Path(str(existing_backup.get("directory", ""))) if existing_backup.get("directory") else None
        stage_game_sha256 = str(record.get("stage_source_game_sha256", "")).strip()
        stage_cc_sha256 = str(record.get("stage_creation_club_manifest_sha256", "")).strip()
        if not stage_game_sha256 or not stage_cc_sha256:
            QMessageBox.warning(
                self, "Rebuild the install folder",
                "This stage predates source-snapshot verification. Select Prepare Install Folder again "
                "before creating a backup or applying.",
            )
            return
        if (
            existing_path is not None
            and not existing_path.is_symlink()
            and existing_path.is_dir()
            and existing_backup.get("sha256") == stage_game_sha256
            and existing_backup.get("creation_club_manifest_sha256") == stage_cc_sha256
            and (existing_path / "SkyrimSE.exe").is_file()
        ):
            answer = QMessageBox.question(
                self, "Reuse the existing Skyrim backup?",
                "A verified pre-Apply backup of the exact game and Creation Club snapshot used by this stage already exists.\n\n"
                "Yes: create a separate fresh backup. The existing backup will not be overwritten.\n"
                "No: reuse this recovery point unchanged.\n\n"
                "Create another backup?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self._downgrader_status_label.setText(
                    "Using the existing verified Skyrim backup. No new backup was created."
                )
                self._ask_protect_manifest_after_prepare()
                return
        if self._downgrader_backup_worker and self._downgrader_backup_worker.isRunning():
            return
        if not self.game_state.get("found"):
            QMessageBox.warning(
                self, "Skyrim unavailable",
                "Refresh Wyrd and detect Skyrim before creating a backup.",
            )
            return
        # Backup only reads the installed game folder. Steam may remain open;
        # MO2 and Skyrim must be closed. The worker hashes the source before and
        # after copying and verifies the copied tree, refusing a moving source.
        quiescence = inspect_downgrade_quiescence(allow_steam=True)
        if not quiescence.get("ok"):
            QMessageBox.warning(
                self, "Close MO2 and Skyrim",
                quiescence.get("message", "Close MO2 and Skyrim before creating a backup."),
            )
            return
        game = Path(self.game_state["game_dir"])
        answer = QMessageBox.question(
            self, "Back up current Skyrim",
            "Create a separate, verified copy of the entire currently installed Skyrim folder beside the game?\n\n"
            "This leaves the installed game unchanged. Apply will ALSO retain its own immediate rollback "
            "folder, so this is an additional independent backup and requires roughly one more game-folder "
            "worth of free space. MO2 and Skyrim must be closed; Steam may remain open. "
            "If the installed game changes while copying, Wyrd will reject the backup.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        worker = DowngradeBackupWorker(game, stage_game_sha256, stage_cc_sha256)
        worker.status.connect(self._downgrader_status_label.setText)
        worker.completed.connect(self._pre_apply_backup_completed)
        worker.started.connect(self._update_downgrader_controls)
        worker.finished.connect(self._downgrader_thread_finished)
        self._downgrader_backup_worker = worker
        self._downgrader_progress.setRange(0, 0)
        self._downgrader_progress.setFormat("Creating verified backup…")
        self._downgrader_status_label.setText(
            "Starting a complete copy of the installed Skyrim folder…"
        )
        worker.start()
        self._update_downgrader_controls()

    def _pre_apply_backup_completed(self, result: dict) -> None:
        self._downgrader_progress.setRange(0, 1)
        self._downgrader_progress.setValue(1 if result.get("ok") else 0)
        self._downgrader_progress.setFormat(
            "Backup verified" if result.get("ok") else "Backup failed"
        )
        if result.get("ok") and self._downgrade_job_directory:
            record = self._downgrade_job_record or {}
            record["pre_apply_backup"] = {
                "directory": result["backup_directory"],
                "version": result["backup_version"],
                "file_count": result["file_count"],
                "symlink_count": result.get("symlink_count", 0),
                "size_bytes": result["size_bytes"],
                "sha256": result["sha256"],
                "creation_club_manifest_sha256": result["creation_club_manifest_sha256"],
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            try:
                write_job_record(self._downgrade_job_directory, record)
                self._downgrade_job_record = record
                self._refresh_downgrader_backups()
            except (OSError, RuntimeError, ValueError) as error:
                result = {
                    "ok": False,
                    "message": (
                        "The backup copy was created, but Wyrd could not record its location. "
                        f"Keep this backup folder safe: {result['backup_directory']}. Error: {error}"
                    ),
                }
        self._downgrader_status_label.setText(
            result.get("message", "Backup finished.")
        )
        self._update_downgrader_controls()
        if result.get("ok"):
            QMessageBox.information(self, "Skyrim backup verified", result["message"])
            self._ask_protect_manifest_after_prepare()
        else:
            QMessageBox.warning(
                self, "Skyrim backup failed",
                result.get("message", "The backup was not verified."),
            )



    def _ask_protect_manifest_after_prepare(self) -> None:
        record = self._downgrade_job_record or {}
        backup = record.get("pre_apply_backup") if isinstance(record.get("pre_apply_backup"), dict) else {}
        backup_path = Path(str(backup.get("directory", ""))) if backup.get("directory") else None
        backup_ready = bool(
            backup_path is not None
            and not backup_path.is_symlink()
            and backup_path.is_dir()
            and backup.get("sha256")
            and (backup_path / "SkyrimSE.exe").is_file()
        )
        if not backup_ready:
            self._downgrader_status_label.setText(
                "Install folder is ready. Steam manifest protection was skipped because no verified pre-Apply backup exists."
            )
            return
        answer = QMessageBox.question(
            self, "Protect the Steam manifest?",
            "The verified game backup is ready. Protect Skyrim's Steam manifest from automatic updates? "
            "This is best-effort protection, not a guaranteed update lock, and requires Steam, MO2 and Skyrim to be closed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._protect_skyrim_manifest()

    def _refresh_downgrader_jobs(self) -> None:
        combo = self._downgrader_jobs_combo
        selected = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        try:
            jobs = [
                job for job in list_managed_jobs()
                # Keep the on-disk job record for audit/history, but hide it
                # from the saved-download picker once both payload folders
                # have been explicitly deleted.
                if not (
                    job.get("status") == "cleaned"
                    and not job.get("has_depots")
                    and not job.get("has_stage")
                )
            ]
            total = 0
            for job in jobs:
                depot_bytes = int(job.get("depot_bytes", 0))
                stage_bytes = int(job.get("stage_bytes", 0))
                total += depot_bytes + stage_bytes
                stage_state = "Stage ready" if job.get("has_stage") else "No stage"
                depot_state = "Depots available" if job.get("has_depots") else "No depot files"
                status_labels = {
                    "cleaned": "history only · payloads deleted",
                    "applied": "applied · stage consumed",
                }
                status_label = status_labels.get(job["status"], job["status"])
                label = (
                    f"Skyrim {job['target_key']} · {status_label} · "
                    f"{depot_state} · {stage_state} · "
                    f"{depot_bytes / (1024 ** 3):.1f} GiB depots · "
                    f"{stage_bytes / (1024 ** 3):.1f} GiB stage"
                )
                if job.get("error"):
                    label += " · needs attention"
                combo.addItem(label, job["job_directory"])
            if selected:
                index = combo.findData(selected)
                if index >= 0:
                    combo.setCurrentIndex(index)
            self._downgrader_jobs_summary.setText(
                f"{len(jobs)} saved job(s) · {total / (1024 ** 3):.2f} GiB in depot and staging folders"
            )
        except (OSError, RuntimeError, ValueError) as error:
            self._downgrader_jobs_summary.setText(f"Could not inspect saved jobs: {error}")
        finally:
            combo.blockSignals(False)

    def _cleanup_selected_downgrader_job(self, *, depots: bool, stage: bool) -> None:
        selected = self._downgrader_jobs_combo.currentData()
        if not selected:
            QMessageBox.information(self, "No job selected", "There are no saved jobs to clean up.")
            return
        if (
            (self._downgrader_worker and self._downgrader_worker.isRunning())
            or (self._downgrader_stage_worker and self._downgrader_stage_worker.isRunning())
            or (self._downgrader_backup_worker and self._downgrader_backup_worker.isRunning())
            or (self._downgrader_apply_worker and self._downgrader_apply_worker.isRunning())
        ):
            QMessageBox.warning(self, "Wyrd is busy", "Wait for the current downgrade operation to finish.")
            return
        try:
            job = next(
                item for item in list_managed_jobs()
                if item["job_directory"] == str(Path(selected).resolve(strict=True))
            )
        except (StopIteration, OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(self, "Job unavailable", f"Wyrd could not safely inspect this job: {error}")
            self._refresh_downgrader_jobs()
            return
        if job.get("error"):
            QMessageBox.warning(
                self, "Job needs attention",
                f"Wyrd cannot safely calculate or validate this job's storage:\n\n{job['error']}\n\nNothing was deleted.",
            )
            return
        parts = []
        if depots:
            parts.append(f"Depot folder: {job['depot_bytes'] / (1024 ** 3):.2f} GiB")
        if stage:
            parts.append(f"Staging folder: {job['stage_bytes'] / (1024 ** 3):.2f} GiB")
        answer = QMessageBox.warning(
            self, "Delete selected job data?",
            f"Job: Skyrim {job['target_key']} · {job['job_id']}\n\n"
            + "\n".join(parts)
            + "\n\nOnly the selected payload folders will be deleted. "
              "The job history, game backups, rollback folders, Steam manifest backups, "
              "ContentCatalog recovery and installed Skyrim files will be retained. "
              "This cannot be undone. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = cleanup_managed_job(Path(selected), delete_depots=depots, delete_stage=stage)
            if self._downgrade_job_directory and Path(selected).resolve() == self._downgrade_job_directory.resolve():
                self._downgrade_job_record = read_job_record(self._downgrade_job_directory)
                if self._downgrade_job_record.get("status") == "cleaned":
                    self._downgrade_job_directory = None
                    self._downgrade_job_record = None
                    self._saved_settings["depotdownloader_latest_job"] = ""
                    try:
                        update_settings_fields({"depotdownloader_latest_job": ""})
                    except OSError:
                        pass
            QMessageBox.information(self, "Job data cleaned", result["message"])
            self._refresh_downgrader_jobs()
            self._update_downgrader_controls()
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.critical(self, "Cleanup stopped safely", f"{error}\n\nWyrd retained the job history and recovery backups.")
            self._refresh_downgrader_jobs()

    def _choose_content_catalog_action(self) -> None:
        """Offer the reversible catalog operation through one compact control."""
        answer = QMessageBox.question(
            self, "ContentCatalog recovery",
            "Yes: back up and reversibly deactivate the active ContentCatalog.\n"
            "No: restore the most recent verified ContentCatalog backup.\n\n"
            "Steam, MO2 and Skyrim must be closed before either operation.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._deactivate_content_catalog()
        elif answer == QMessageBox.StandardButton.No:
            self._restore_content_catalog()

    def _deactivate_content_catalog(self) -> None:
        if not self.game_state.get("found") or not self.game_state.get("game_dir"):
            QMessageBox.warning(self, "Skyrim unavailable", "Refresh Wyrd and detect Skyrim first.")
            return
        quiescence = inspect_downgrade_quiescence()
        if not quiescence.get("ok"):
            QMessageBox.warning(self, "Close Steam, MO2 and Skyrim",
                                quiescence.get("message", "Close Steam, MO2 and Skyrim before changing ContentCatalog."))
            return
        try:
            catalog = inspect_skyrim_content_catalog(Path(self.game_state["game_dir"]))
        except Exception as error:
            QMessageBox.critical(self, "ContentCatalog inspection failed", str(error))
            return
        if not catalog.get("found"):
            QMessageBox.information(self, "No ContentCatalog", "No ContentCatalog.txt was found in the Skyrim AppID 489830 prefix.")
            return
        answer = QMessageBox.warning(
            self, "Try the pre-menu crash workaround?",
            f"{catalog.get('message', '')}\n\n"
            "A ContentCatalog.txt created by a newer Skyrim runtime can be incompatible with an older downgraded runtime. "
            "This is one possible cause of a crash before the main menu, not a guaranteed diagnosis.\n\n"
            "Wyrd will first copy this exact file into recovery storage and verify its SHA-256, then reversibly deactivate "
            "the active file. The original remains recoverable, and any newly generated catalog will be preserved separately "
            "during restore. No other Proton-prefix files are changed.\n\n"
            "Steam, MO2 and Skyrim must be closed. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = deactivate_catalog(Path(catalog["path"]))
            QMessageBox.information(self, "ContentCatalog deactivated", result["message"] + "\n\n"
                                    + (f"Recovery copy: {result['backup_path']}" if result.get("backup_path") else ""))
            self._downgrader_status_label.setText(result["message"])
        except Exception as error:
            QMessageBox.critical(self, "ContentCatalog recovery failed", str(error))

    def _restore_content_catalog(self) -> None:
        quiescence = inspect_downgrade_quiescence()
        if not quiescence.get("ok"):
            QMessageBox.warning(self, "Close Steam, MO2 and Skyrim",
                                quiescence.get("message", "Close Steam, MO2 and Skyrim before restoring ContentCatalog."))
            return
        try:
            transaction = latest_recovery_transaction()
            if transaction is None:
                QMessageBox.information(self, "No recovery available", "Wyrd has no deactivated ContentCatalog transaction to restore.")
                return
            answer = QMessageBox.warning(
                self, "Restore original ContentCatalog?",
                "Wyrd will restore the exact original file and verify its SHA-256. "
                "If Steam generated a new ContentCatalog.txt meanwhile, it will be moved into Wyrd recovery storage, not overwritten. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            result = restore_catalog(transaction)
            QMessageBox.information(self, "ContentCatalog restored", result["message"])
            self._downgrader_status_label.setText(result["message"])
        except Exception as error:
            QMessageBox.critical(self, "ContentCatalog restore failed", str(error))

    def _protect_skyrim_manifest(self) -> None:
        record = self._downgrade_job_record or {}
        pre_backup = (
            record.get("pre_apply_backup")
            if isinstance(record.get("pre_apply_backup"), dict) else {}
        )
        backup_path = (
            Path(str(pre_backup.get("directory", "")))
            if pre_backup.get("directory") else None
        )
        if not self._downgrade_job_directory or not record.get("stage_directory"):
            QMessageBox.warning(
                self, "No verified stage",
                "Verify the downloaded depots before preparing update protection.",
            )
            return
        if record.get("status") == "applied":
            QMessageBox.warning(
                self, "Downgrade already applied",
                "This job has already been applied. Use the existing manifest restore action or create a new downgrade job.",
            )
            return
        stage_source_sha256 = str(record.get("stage_source_game_sha256", "")).strip()
        stage_source_version = str(record.get("stage_source_game_version", "")).strip()
        stage_creation_club_sha256 = str(
            record.get("stage_creation_club_manifest_sha256", "")
        ).strip()
        backup_verified = False
        if (
            backup_path is not None
            and not backup_path.is_symlink()
            and backup_path.is_dir()
            and (backup_path / "SkyrimSE.exe").is_file()
            and pre_backup.get("sha256")
            and stage_source_sha256
            and stage_source_version
            and stage_creation_club_sha256
        ):
            try:
                from skyrim_downgrade_transaction import verify_game_backup_snapshot
                verified = verify_game_backup_snapshot(
                    backup_path,
                    stage_source_sha256,
                    expected_version=stage_source_version,
                    expected_creation_club_manifest_sha256=stage_creation_club_sha256,
                )
                backup_verified = (
                    verified["sha256"] == pre_backup.get("sha256")
                    and verified["version"] == pre_backup.get("version")
                    and verified["creation_club_manifest_sha256"]
                    == pre_backup.get("creation_club_manifest_sha256")
                )
            except (OSError, RuntimeError, ValueError):
                backup_verified = False

        if not backup_verified and stage_source_sha256 and stage_source_version and stage_creation_club_sha256:
            try:
                existing = find_verified_game_backup(
                    Path(self.game_state["game_dir"]),
                    expected_sha256=stage_source_sha256,
                    expected_version=stage_source_version,
                    expected_creation_club_manifest_sha256=stage_creation_club_sha256,
                )
            except (OSError, RuntimeError, ValueError):
                existing = None
            if existing is not None:
                record["pre_apply_backup"] = {
                    "directory": existing["backup_directory"],
                    "version": existing["backup_version"],
                    "file_count": existing["file_count"],
                    "symlink_count": existing["symlink_count"],
                    "size_bytes": existing["size_bytes"],
                    "sha256": existing["sha256"],
                    "creation_club_manifest_sha256": existing["creation_club_manifest_sha256"],
                    "reused_existing": True,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }
                try:
                    write_job_record(self._downgrade_job_directory, record)
                    self._downgrade_job_record = record
                    pre_backup = record["pre_apply_backup"]
                    backup_path = Path(existing["backup_directory"])
                    backup_verified = True
                    self._downgrader_status_label.setText(
                        f"Reusing verified Skyrim {existing['backup_version']} backup: {backup_path}"
                    )
                except (OSError, RuntimeError, ValueError) as error:
                    QMessageBox.warning(
                        self, "Could not record existing backup",
                        "Wyrd found a matching verified backup but could not record it for this job. "
                        f"No manifest changes were made. Error: {error}",
                    )
                    return

        if not backup_verified and stage_source_version:
            try:
                same_version_backup = find_verified_game_backup_for_version(
                    Path(self.game_state["game_dir"]),
                    expected_version=stage_source_version,
                )
            except (OSError, RuntimeError, ValueError):
                same_version_backup = None
            if same_version_backup is not None:
                record["pre_apply_backup"] = {
                    "directory": same_version_backup["backup_directory"],
                    "version": same_version_backup["backup_version"],
                    "file_count": same_version_backup["file_count"],
                    "symlink_count": same_version_backup["symlink_count"],
                    "size_bytes": same_version_backup["size_bytes"],
                    "sha256": same_version_backup["sha256"],
                    "creation_club_manifest_sha256": same_version_backup["creation_club_manifest_sha256"],
                    "reused_existing": True,
                    "matches_stage_snapshot": False,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }
                try:
                    write_job_record(self._downgrade_job_directory, record)
                    self._downgrade_job_record = record
                    backup_verified = True
                    self._downgrader_status_label.setText(
                        f"Reusing verified Skyrim {same_version_backup['backup_version']} backup "
                        "for manifest protection. Apply will still verify an exact stage-matching backup."
                    )
                except (OSError, RuntimeError, ValueError) as error:
                    QMessageBox.warning(
                        self, "Could not record existing backup",
                        "Wyrd found an intact backup for the current Skyrim version but could not "
                        f"record it for this job. No manifest changes were made. Error: {error}",
                    )
                    return

        if not backup_verified:
            QMessageBox.warning(
                self, "Matching backup required",
                "No verified backup matching this stage's exact Skyrim version, game-file snapshot "
                "and Creation Club inventory was found. Create and verify a backup before protecting "
                "the Steam manifest.",
            )
            return
        previous_protection = (
            record.get("steam_manifest_protection")
            if isinstance(record.get("steam_manifest_protection"), dict) else {}
        )
        if previous_protection.get("active"):
            QMessageBox.information(
                self, "Manifest already protected",
                "Steam's manifest is already protected for this job. Restore the original manifest before starting another protection cycle.",
            )
            return
        if not self.game_state.get("found"):
            QMessageBox.warning(
                self, "Skyrim unavailable",
                "Refresh Wyrd and detect Skyrim before patching its manifest.",
            )
            return
        quiescence = inspect_downgrade_quiescence()
        if not quiescence.get("ok"):
            QMessageBox.warning(
                self, "Close Steam, MO2 and Skyrim",
                quiescence.get("message", "Close Steam, MO2 and Skyrim before patching Steam's manifest."),
            )
            return
        answer = QMessageBox.warning(
            self, "Protect Skyrim from automatic updates",
            "Wyrd will back up the original appmanifest_489830.acf, then make Steam's manifest report "
            "the current public Skyrim build (24914197) and its three current English depot manifests. "
            "The ACF will be made read-only. The installed Skyrim files are NOT changed by this step.\n\n"
            "This is an unofficial, best-effort update-resistance workaround, not a guaranteed update lock. "
            "Steam may still override it, and launching through Steam or using Verify Integrity can trigger "
            "an update. If the ACF shows a pending update or extra language depots, Wyrd will refuse to patch.\n\n"
            "Steam, MO2 and Skyrim must be closed. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        patch_result = None
        try:
            patch_result = protect_skyrim_manifest(Path(self.game_state["game_dir"]))
            record["steam_manifest_protection"] = {
                "active": True,
                "backup_directory": patch_result["backup_directory"],
                "manifest_path": patch_result["manifest_path"],
                "build_id": patch_result["build_id"],
                "build_checked": patch_result["build_checked"],
                "read_only": patch_result["read_only"],
                "protected_sha256": patch_result["protected_sha256"],
                "protected_at": datetime.now(timezone.utc).isoformat(),
            }
            try:
                write_job_record(self._downgrade_job_directory, record)
            except (OSError, RuntimeError, ValueError) as metadata_error:
                # Do not leave Steam's live manifest patched without Wyrd
                # recording the original backup location for recovery.
                try:
                    restored = restore_original_skyrim_manifest(
                        Path(self.game_state["game_dir"]),
                        Path(patch_result["backup_directory"]),
                    )
                    raise RuntimeError(
                        "Wyrd could not record the manifest backup location, so it restored the original "
                        f"Steam manifest automatically. The backup remains at {patch_result['backup_directory']}. "
                        f"Metadata error: {metadata_error}; {restored['message']}"
                    ) from metadata_error
                except (OSError, RuntimeError, ValueError) as restore_error:
                    if "restored the original Steam manifest automatically" in str(restore_error):
                        raise
                    raise RuntimeError(
                        "Wyrd could not record the manifest backup and automatic restoration failed. "
                        f"Do not start Steam. Original manifest backup: {patch_result['backup_directory']}. "
                        f"Metadata error: {metadata_error}; restore error: {restore_error}"
                    ) from restore_error
            self._downgrade_job_record = record
            self._downgrader_progress.setRange(0, 1)
            self._downgrader_progress.setValue(1)
            self._downgrader_progress.setFormat("Manifest protected")
            self._downgrader_status_label.setText(patch_result["message"])
            self._log("Skyrim Steam appmanifest backed up and protected on a best-effort basis.")
            QMessageBox.information(self, "Steam manifest protected", patch_result["message"])
        except (OSError, RuntimeError, ValueError) as error:
            self._downgrader_status_label.setText(
                f"Manifest protection refused: {error}"
            )
            QMessageBox.warning(self, "Manifest protection refused", str(error))
        self._update_downgrader_controls()

    def _restore_skyrim_manifest(self) -> None:
        record = self._downgrade_job_record or {}
        protection = (
            record.get("steam_manifest_protection")
            if isinstance(record.get("steam_manifest_protection"), dict) else {}
        )
        backup_value = protection.get("backup_directory")
        if not protection.get("active") or not backup_value or not self.game_state.get("found"):
            return
        quiescence = inspect_downgrade_quiescence()
        if not quiescence.get("ok"):
            QMessageBox.warning(
                self, "Close Steam, MO2 and Skyrim",
                quiescence.get("message", "Close Steam, MO2 and Skyrim before restoring the manifest."),
            )
            return
        answer = QMessageBox.warning(
            self, "Restore original Steam manifest",
            "Restore the exact original appmanifest_489830.acf bytes and its original file permissions?\n\n"
            "This removes Wyrd's update-protection patch. Steam may then detect that the installed game "
            "does not match the original manifest and offer or schedule an update. The original backup "
            "will be retained.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = restore_original_skyrim_manifest(
                Path(self.game_state["game_dir"]),
                Path(str(backup_value)),
            )
            protection["active"] = False
            protection["restored_at"] = datetime.now(timezone.utc).isoformat()
            record["steam_manifest_protection"] = protection
            self._downgrade_job_record = record
            try:
                write_job_record(self._downgrade_job_directory, record)
            except (OSError, RuntimeError, ValueError) as metadata_error:
                self._downgrader_status_label.setText(
                    "The original Steam manifest was restored, but Wyrd could not update the job record. "
                    "The original backup is retained; after restarting Wyrd the Restore original manifest "
                    f"button may reappear and can safely be used again. Metadata error: {metadata_error}"
                )
                QMessageBox.warning(
                    self, "Manifest restored; job record not updated",
                    self._downgrader_status_label.text(),
                )
                self._update_downgrader_controls()
                return
            self._downgrader_progress.setRange(0, 1)
            self._downgrader_progress.setValue(0)
            self._downgrader_progress.setFormat("Manifest restored")
            self._downgrader_status_label.setText(result["message"])
            self._downgrader_readiness_label.setText(
                "Original Steam manifest restored. Update protection is inactive."
            )
            self._log("Original Skyrim Steam appmanifest restored; update protection is inactive.")
            QMessageBox.information(
                self, "Original Steam manifest restored", result["message"]
            )
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.critical(self, "Manifest restore failed", str(error))
        self._update_downgrader_controls()

    def _remove_managed_skse_for_transition(self, game: Path) -> tuple[bool, str | None]:
        """Remove a verified Wyrd SKSE install before replacing the game folder."""
        state = inspect_skse_installation(game)
        status = state.get("state")
        if status in {"modified", "error"}:
            QMessageBox.warning(
                self, "SKSE needs attention",
                "Wyrd cannot safely remove the current SKSE installation because its ownership "
                "or file integrity check needs attention. No game transition was started.\n\n"
                + state.get("message", "SKSE state is not safe to modify."),
            )
            return False, None
        if status == "unmanaged":
            # User-owned files travel with the outgoing game folder; never remove them.
            return True, None
        if not state.get("file_count"):
            return True, None
        result = remove_skse(game)
        if not result.get("ok"):
            QMessageBox.warning(
                self, "Could not remove current SKSE",
                "Wyrd stopped before changing the Skyrim installation.\n\n"
                + result.get("message", "SKSE removal did not complete."),
            )
            return False, None
        return True, result.get("snapshot")

    def _restore_skse_after_failed_transition(self, game: Path) -> None:
        snapshot = self._pending_skse_removal_snapshot
        self._pending_skse_removal_snapshot = None
        if not snapshot:
            return
        result = restore_removed_skse(game, snapshot)
        if not result.get("ok"):
            QMessageBox.critical(
                self, "SKSE recovery needs attention",
                "The Skyrim transition failed and Wyrd could not restore the SKSE installation automatically. "
                "Keep the SKSE recovery snapshot and review the error below.\n\n"
                + result.get("message", "SKSE recovery failed."),
            )
        else:
            self._log("Restored the Wyrd-managed SKSE installation after the failed Skyrim transition.")

    def _apply_skyrim_downgrade(self) -> None:
        record = self._downgrade_job_record or {}
        if record.get("status") == "applied":
            QMessageBox.information(
                self, "Downgrade already applied",
                f"Skyrim {record.get('target_key', '')} has already been applied for this download job. "
                "Use Restore to return to a saved game backup.",
            )
            return
        if not self._downgrade_job_directory or not record.get("stage_directory"):
            QMessageBox.warning(
                self, "Apply unavailable",
                "A verified install-ready Skyrim folder is missing.\n\n"
                "Next action: complete the download, then select Prepare Install Folder.",
            )
            return
        stage_path = Path(str(record["stage_directory"]))
        if (
            record.get("status") != "staged"
            or stage_path.is_symlink()
            or not stage_path.is_dir()
            or not (stage_path / "SkyrimSE.exe").is_file()
        ):
            QMessageBox.warning(
                self, "Install stage is not ready",
                "Wyrd cannot verify the saved install-ready folder. The installed Skyrim folder has not been changed.\n\n"
                "Next action: select Prepare Install Folder to revalidate the saved depot files.",
            )
            return
        if not self.game_state.get("found") or not self.game_state.get("game_dir"):
            QMessageBox.warning(
                self, "Skyrim installation not detected",
                "Wyrd cannot find the installed Skyrim folder. Refresh detection before applying.",
            )
            return
        pre_backup = (
            record.get("pre_apply_backup")
            if isinstance(record.get("pre_apply_backup"), dict) else {}
        )
        pre_backup_path = (
            Path(str(pre_backup.get("directory", "")))
            if pre_backup.get("directory") else None
        )
        if (
            pre_backup_path is None
            or pre_backup_path.is_symlink()
            or not pre_backup_path.is_dir()
            or not (pre_backup_path / "SkyrimSE.exe").is_file()
            or not pre_backup.get("sha256")
        ):
            QMessageBox.warning(
                self, "Backup required",
                "Apply is blocked because the separate pre-Apply backup is missing or incomplete.\n\n"
                "Next action: select Backup Current Skyrim. This creates and verifies a separate copy; "
                "the live game remains untouched.",
            )
            return
        stage_game_sha256 = str(record.get("stage_source_game_sha256", "")).strip()
        stage_cc_sha256 = str(record.get("stage_creation_club_manifest_sha256", "")).strip()
        if (
            not stage_game_sha256 or not stage_cc_sha256
            or pre_backup.get("sha256") != stage_game_sha256
            or pre_backup.get("creation_club_manifest_sha256") != stage_cc_sha256
        ):
            QMessageBox.warning(
                self, "Backup does not match this stage",
                "Apply is blocked because the stage and full-game backup are not from the exact same "
                "Skyrim/Creation Club snapshot. Rebuild the install folder and create a fresh backup.",
            )
            return
        protection = (
            record.get("steam_manifest_protection")
            if isinstance(record.get("steam_manifest_protection"), dict) else {}
        )
        manifest_backup = (
            Path(str(protection.get("backup_directory", "")))
            if protection.get("backup_directory") else None
        )
        manifest_path = (
            Path(str(protection.get("manifest_path", "")))
            if protection.get("manifest_path") else None
        )
        manifest_backup_file = (
            manifest_backup / "appmanifest_489830.acf"
            if manifest_backup is not None else None
        )
        manifest_backup_metadata = (
            manifest_backup / "backup.json"
            if manifest_backup is not None else None
        )
        manifest_is_read_only = bool(
            manifest_path is not None
            and not manifest_path.is_symlink()
            and manifest_path.is_file()
            and not (manifest_path.stat().st_mode & 0o222)
        )
        if (
            not protection.get("active")
            or manifest_backup is None
            or manifest_backup.is_symlink()
            or not manifest_backup.is_dir()
            or manifest_backup_file is None
            or manifest_backup_file.is_symlink()
            or not manifest_backup_file.is_file()
            or manifest_backup_metadata is None
            or manifest_backup_metadata.is_symlink()
            or not manifest_backup_metadata.is_file()
            or not manifest_is_read_only
        ):
            QMessageBox.warning(
                self, "Manifest protection required",
                "Apply is blocked because Steam's appmanifest is not fully protected.\n\n"
                "Next action: select Protect Steam Manifest after the verified game backup is complete. "
                "Wyrd must retain the original manifest backup.",
            )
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
            verify_skyrim_manifest_protection(game, protection)
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(
                self, "Steam protection needs attention",
                f"Apply is blocked because the live Steam manifest no longer passes verification.\n\n{error}\n\n"
                "Restore or repair Steam's update state, then protect the manifest again.",
            )
            return
        allow_new_content_catalog = False
        try:
            catalog = inspect_skyrim_content_catalog(game)
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(self, "ContentCatalog inspection failed", str(error))
            return
        allow_creation_club_conflicts = False
        if catalog.get("new_format"):
            answer = QMessageBox.warning(
                self,
                "New ContentCatalog format detected",
                f"{catalog.get('message', '')}\n\n"
                f"Found: {catalog.get('path')}\n\n"
                "This can cause older 1.6.x Skyrim runtimes to crash. Wyrd will NOT rename, delete, "
                "or otherwise modify anything in the AppID 489830 Proton prefix. Continue only if "
                "you have independently handled this file or accept the crash risk.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            allow_new_content_catalog = True
        cc_conflicts = record.get("staged_creation_club_conflicts", [])
        if not isinstance(cc_conflicts, list):
            cc_conflicts = []
        if cc_conflicts:
            preview = "\n".join(str(item) for item in cc_conflicts[:12])
            more = (
                f"\n…and {len(cc_conflicts) - 12} more"
                if len(cc_conflicts) > 12 else ""
            )
            answer = QMessageBox.warning(
                self,
                "Creation Club files differ from downgrade depots",
                f"{len(cc_conflicts)} Creation Club file(s) exist in both your current installation "
                "and the selected historical Steam depots, but their hashes differ.\n\n"
                "To preserve your installed Creation Club content, Wyrd will use the current "
                "installation's versions for these paths:\n\n"
                f"{preview}{more}\n\n"
                "This is a preservation choice, not a compatibility test. Wyrd cannot guarantee "
                "that these newer file versions are compatible with the selected Skyrim runtime. "
                "Continue only if you accept that risk.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            allow_creation_club_conflicts = True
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
            f"The complete current game folder will be moved to an immediate rollback folder:\n{backup}\n\n"
            f"A separate verified pre-Apply copy already exists at:\n{pre_backup_path}\n\n"
            "Steam's appmanifest was rechecked immediately before Apply; protection remains best-effort, "
            "not a guaranteed update lock. Wyrd will preserve Creation Club files and Skyrim.ccc, with "
            "existing CC files taking precedence on same-path conflicts. This is a game-folder replacement, "
            "not a Proton-prefix reset. Wyrd will not modify AppID 489830 compatdata, saves or MO2 instances.\n\n"
            "Steam, MO2 and Skyrim must be closed. Continue only if you want to replace "
            "the live Skyrim installation.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        skse_ok, skse_snapshot = self._remove_managed_skse_for_transition(game)
        if not skse_ok:
            return
        self._pending_skse_removal_snapshot = skse_snapshot
        worker = DowngradeApplyWorker(
            self._downgrade_job_directory,
            game,
            backup,
            allow_new_content_catalog=allow_new_content_catalog,
            allow_creation_club_conflicts=allow_creation_club_conflicts,
        )
        worker.status.connect(self._downgrader_status_label.setText)
        worker.completed.connect(self._apply_skyrim_downgrade_completed)
        worker.started.connect(self._update_downgrader_controls)
        worker.finished.connect(self._downgrader_thread_finished)
        self._downgrader_apply_worker = worker
        self._downgrader_progress.setRange(0, 0)
        self._downgrader_progress.setFormat("Applying verified game folder…")
        self._downgrader_status_label.setText(
            "Applying the verified Skyrim folder. Wyrd is retaining the original game for rollback…"
        )
        worker.start()
        self._update_downgrader_controls()

    def _apply_skyrim_downgrade_completed(self, result: dict) -> None:
        self._downgrader_progress.setRange(0, 1)
        self._downgrader_progress.setValue(1 if result.get("ok") else 0)
        self._downgrader_progress.setFormat(
            "Downgrade applied" if result.get("ok") else "Apply failed"
        )
        self._downgrader_status_label.setText(result.get("message", "Apply finished."))
        if result.get("ok"):
            self._refresh_downgrader_targets()
            if isinstance(result.get("job_record"), dict):
                self._downgrade_job_record = result["job_record"]
            else:
                try:
                    self._downgrade_job_record = read_job_record(self._downgrade_job_directory)
                except (OSError, RuntimeError, ValueError):
                    record = self._downgrade_job_record or {}
                    record["status"] = "applied"
                    self._downgrade_job_record = record
            self._downgrader_readiness_label.setText(
                f"Installed Skyrim {result.get('installed_version', 'target version')}. "
                "The previous game is retained in the restore list."
            )
            self._log("Skyrim downgrade applied and installed executable version verified.")
            QMessageBox.information(self, "Skyrim downgrade complete", result["message"])
            self.offer_skse_for_current_runtime()
        else:
            self._restore_skse_after_failed_transition(Path(self.game_state.get("game_dir", "")))
            QMessageBox.critical(self, "Skyrim downgrade failed safely", result.get("message", "Apply failed."))
        if result.get("ok"):
            self._pending_skse_removal_snapshot = None
        self._refresh_downgrader_backups()
        self._update_downgrader_controls()

    def offer_skse_for_current_runtime(self) -> None:
        """Offer the matching SKSE build after a successful Skyrim version transition."""
        game_value = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_value:
            return
        game = Path(game_value)
        state = inspect_skse_installation(game)
        if state.get("state") == "installed":
            return
        build = state.get("available_skse_version")
        if not build:
            return
        runtime = state.get("runtime") or "unknown"
        unmanaged = state.get("state") == "unmanaged"
        prompt_text = (
            f"Skyrim {runtime} is now installed. Matching SKSE: {build}.\n\n"
            + (
                "This restored backup already contains SKSE-like files that Wyrd does not own. "
                "Wyrd will not overwrite or remove them. If you continue, installation will stop "
                "safely if those files conflict.\n\n"
                if unmanaged else ""
            )
            + "Do you want Wyrd to check and install the matching SKSE build?"
        )
        answer = QMessageBox.question(
            self, "Install matching SKSE?", prompt_text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            self._log(f"Skipped SKSE installation for Skyrim {runtime} at user request.")
            return
        archive_path = None
        if runtime == "1.7.104.0":
            archive_path, _ = QFileDialog.getOpenFileName(
                self, "Select matching SKSE archive", str(Path.home()),
                "SKSE archives (*.7z *.zip);;All files (*)",
            )
            if not archive_path:
                QMessageBox.information(
                    self, "SKSE not installed",
                    "No archive was selected. Skyrim remains installed; SKSE was not changed.",
                )
                return
        result = install_skse(game, Path(archive_path) if archive_path else None)
        if result.get("ok"):
            QMessageBox.information(self, "SKSE", result.get("message", "SKSE installation completed."))
        else:
            QMessageBox.warning(
                self, "SKSE was not installed",
                result.get("message", "The matching SKSE build could not be installed. Skyrim remains unchanged."),
            )
        self.refresh_skse_detection()

    def _refresh_downgrader_backups(self) -> None:
        combo = self._downgrader_backup_combo
        selected = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("Select a Skyrim backup to restore…", None)
        game_value = self.game_state.get("game_dir")
        backups = discover_game_backups(Path(game_value)) if game_value else []
        for item in backups:
            combo.addItem(
                f"Skyrim {item['version']} · {Path(item['path']).name}",
                item["path"],
            )
        if selected:
            index = combo.findData(selected)
            combo.setCurrentIndex(index if index >= 0 else 0)
        else:
            combo.setCurrentIndex(0)
        combo.blockSignals(False)
        self._update_downgrader_controls()

    def _delete_selected_skyrim_backup(self) -> None:
        selected = self._downgrader_backup_combo.currentData()
        game_value = self.game_state.get("game_dir")
        if not selected or not game_value:
            QMessageBox.information(
                self, "No backup selected",
                "Choose a discovered Wyrd Skyrim backup before deleting it.",
            )
            return
        quiescence = inspect_downgrade_quiescence()
        if not quiescence.get("ok"):
            QMessageBox.warning(
                self, "Close Steam, MO2 and Skyrim",
                quiescence.get("message", "Steam, MO2 and Skyrim must be closed before deleting a backup."),
            )
            return
        try:
            game = Path(game_value).expanduser().resolve(strict=True)
            backup = Path(selected).expanduser().resolve(strict=True)
            allowed_prefixes = (
                f"{game.name} (Wyrd backup ",
                f"{game.name} (Wyrd pre-Apply backup ",
                f"{game.name} (Wyrd before-restore-",
            )
            if backup.parent != game.parent or not backup.name.startswith(allowed_prefixes):
                raise RuntimeError("Selected folder is not a recognized Wyrd backup beside the active Skyrim installation.")
            if not backup.is_dir() or not (backup / "SkyrimSE.exe").is_file():
                raise RuntimeError("Selected backup is incomplete or is not a regular directory.")
            known = {Path(item["path"]).resolve(strict=True) for item in discover_game_backups(game)}
            if backup not in known:
                raise RuntimeError("Selected folder is no longer present in Wyrd's verified backup inventory.")
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(self, "Backup unavailable", f"Wyrd could not safely validate this backup:\n\n{error}")
            self._refresh_downgrader_backups()
            return

        answer = QMessageBox.warning(
            self, "Delete Skyrim backup permanently?",
            f"Delete this Wyrd backup?\n\n{backup}\n\n"
            "This permanently removes that recovery copy. The currently installed Skyrim folder, "
            "other backups, Steam manifest backups, ContentCatalog recovery, Proton prefix, saves "
            "and MO2 data will not be touched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            shutil.rmtree(backup)
            self._log(f"Deleted Wyrd Skyrim backup: {backup.name}")
            self._downgrader_status_label.setText(f"Deleted backup: {backup.name}")
            QMessageBox.information(self, "Backup deleted", f"Deleted {backup.name}.")
        except OSError as error:
            QMessageBox.critical(self, "Backup deletion failed", f"Wyrd could not completely delete the backup:\n\n{error}")
        self._refresh_downgrader_backups()

    def _restore_skyrim_backup(self) -> None:
        selected = self._downgrader_backup_combo.currentData()
        if not selected or not self.game_state.get("found"):
            QMessageBox.information(
                self, "No backup selected",
                "Choose a discovered Wyrd Skyrim backup before restoring.",
            )
            return
        if self._downgrader_restore_worker and self._downgrader_restore_worker.isRunning():
            return
        quiescence = inspect_downgrade_quiescence()
        if not quiescence.get("ok"):
            QMessageBox.warning(
                self, "Close Steam, MO2 and Skyrim",
                quiescence.get("message", "Steam, MO2 and Skyrim must be closed before Restore."),
            )
            return
        game = Path(self.game_state["game_dir"])
        try:
            backup = Path(selected).expanduser().resolve(strict=True)
            known = {
                Path(item["path"]).resolve(strict=True)
                for item in discover_game_backups(game)
            }
            if backup not in known or backup.parent != game.parent:
                raise RuntimeError("The selected backup is no longer in Wyrd's verified backup inventory.")
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(self, "Backup unavailable", f"Wyrd could not validate this backup:\n\n{error}")
            self._refresh_downgrader_backups()
            return
        answer = QMessageBox.warning(
            self, "Restore Skyrim backup",
            f"Restore the complete game backup?\n\n{backup}\n\n"
            "The selected backup will remain intact. The currently installed Skyrim folder "
            "will be retained as another backup. The Proton prefix, saves, MO2 instances "
            "and Steam settings will not be touched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        skse_ok, skse_snapshot = self._remove_managed_skse_for_transition(game)
        if not skse_ok:
            return
        self._pending_skse_removal_snapshot = skse_snapshot
        loader = QProgressDialog(
            "Preparing to restore the selected Skyrim backup…",
            "", 0, 0, self,
        )
        loader.setWindowTitle("Restoring Skyrim backup")
        loader.setWindowModality(Qt.WindowModality.WindowModal)
        loader.setCancelButton(None)
        loader.setMinimumDuration(0)
        loader.setAutoClose(False)
        loader.setAutoReset(False)
        loader.show()
        worker = SkyrimBackupRestoreWorker(game, backup)
        worker.status.connect(loader.setLabelText)
        worker.status.connect(self._downgrader_status_label.setText)
        worker.completed.connect(self._restore_skyrim_backup_completed)
        worker.finished.connect(self._downgrader_thread_finished)
        self._downgrader_restore_loader = loader
        self._downgrader_restore_worker = worker
        worker.started.connect(self._update_downgrader_controls)
        worker.start()
        self._update_downgrader_controls()

    def _restore_skyrim_backup_completed(self, result: dict) -> None:
        game_value = self.game_state.get("game_dir")
        game = Path(game_value) if game_value else None
        if result.get("ok"):
            self._pending_skse_removal_snapshot = None
            self._downgrader_status_label.setText(result.get("message", "Skyrim backup restored."))
            self._log("Skyrim backup restored and verified; previous installation retained.")
            self._refresh_downgrader_backups()
            self._refresh_downgrader_targets()
            QMessageBox.information(
                self, "Skyrim backup restored",
                result.get("message", "The Skyrim backup was restored and verified."),
            )
            self.offer_skse_for_current_runtime()
        else:
            if game is not None:
                self._restore_skse_after_failed_transition(game)
            QMessageBox.critical(
                self, "Restore failed safely",
                result.get("message", "The Skyrim backup could not be restored."),
            )
        self._refresh_downgrader_backups()
        self._refresh_downgrader_targets()
        self._update_downgrader_controls()

    def _downgrader_thread_finished(self) -> None:
        sender = self.sender()
        if sender is self._downgrader_worker:
            self._downgrader_worker = None
        elif sender is self._downgrader_stage_worker:
            self._downgrader_stage_worker = None
        elif sender is self._downgrader_backup_worker:
            self._downgrader_backup_worker = None
        elif sender is self._downgrader_apply_worker:
            self._downgrader_apply_worker = None
        elif sender is self._downgrader_restore_worker:
            self._downgrader_restore_worker = None
            if self._downgrader_restore_loader is not None:
                self._downgrader_restore_loader.close()
                self._downgrader_restore_loader = None
        self._update_downgrader_controls()
        self._refresh_downgrader_jobs()
