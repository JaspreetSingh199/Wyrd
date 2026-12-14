"""UI workflow for preparing and verifying Wyrd-managed virtual SKSE layers."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QMessageBox, QProgressDialog

from skse_virtual_layer import (
    inspect_skse_virtual_layer,
    remove_skse_virtual_layer,
)
from skse_workers import SksePrepareWorker
from mo2_skse_executable_cleanup import cleanup_mo2_skse_executables


def _skse_user_guidance(result: dict) -> tuple[str, str]:
    """Translate virtual-layer inspection states into a clear next step."""
    state = result.get("state", "error")
    if state == "not_prepared" and result.get("requires_archive"):
        return (
            "SKSE has not been prepared for this Skyrim version.",
            "Open the matching Nexus file page, download the archive, then click Select && Prepare SKSE and choose that archive.",
        )
    guidance = {
        "disabled": (
            "SKSE has been removed from Wyrd's virtual deployment.",
            "Wyrd will not add SKSE back automatically. Use Download && Extract SKSE to explicitly prepare and enable it again.",
        ),
        "prepared": (
            "SKSE is prepared for virtual launch.",
            "Wyrd stores the verified loader, runtime DLL and base scripts outside Skyrim and exposes them through OverlayFS only for the launch.",
        ),
        "not_prepared": (
            "SKSE has not been prepared for this Skyrim version.",
            "Use Download && Extract SKSE. Wyrd stores the package outside Skyrim and mounts it only for the launch.",
        ),
        "unsupported_distribution": (
            "Wyrd could not identify which store edition this Skyrim installation uses.",
            "No package was selected. Check that Wyrd detected the correct Skyrim installation.",
        ),
        "unsupported_runtime": (
            "There is no supported SKSE package for this Skyrim version yet.",
            "No virtual layer was prepared or game files changed. You can still use Skyrim and mods that do not require SKSE.",
        ),
        "runtime_unknown": (
            "Wyrd could not read Skyrim's version.",
            "Check that SkyrimSE.exe exists and is accessible, then refresh the environment.",
        ),
        "modified": (
            "The prepared SKSE virtual layer has changed unexpectedly.",
            "Wyrd will not use or overwrite the layer automatically. Review the technical details before preparing another copy.",
        ),
        "error": (
            "Wyrd could not safely inspect SKSE.",
            "No game-folder change was made. Review the technical detail below and try refreshing the environment.",
        ),
    }
    return guidance.get(state, guidance["error"])


class SkseWorkflowMixin:
    def refresh_skse_detection(self) -> None:
        """Inspect the detected runtime and update every SKSE action consistently."""
        game_path = (
            self.game_state.get("game_dir")
            if self.game_state.get("found") else None
        )
        if not game_path:
            self.skse_status_label.setText("Skyrim installation not detected")
            self.skse_details_label.setText(
                "Refresh the Skyrim environment before checking or preparing SKSE."
            )
            self.skse_prepare_button.setEnabled(False)
            self.skse_prepare_button.setText("Download && Extract SKSE")
            self.skse_download_button.setEnabled(False)
            self.skse_verify_button.setEnabled(False)
            self.skse_remove_layer_button.setEnabled(False)
            return

        try:
            result = inspect_skse_virtual_layer(Path(game_path))
        except Exception as error:
            result = {
                "ok": False,
                "state": "error",
                "runtime": self.game_state.get("runtime_version"),
                "distribution": None,
                "available_skse_version": None,
                "download_url": None,
                "file_count": 0,
                "message": f"SKSE inspection failed safely: {error}",
            }

        state = result.get("state", "error")
        headline, next_step = _skse_user_guidance(result)
        runtime = result.get("runtime") or "Unknown"
        version = (
            result.get("available_skse_version")
            or result.get("skse_version")
            or "No compatible build"
        )
        distribution = result.get("distribution") or "Unidentified store"
        details = [
            next_step,
            "",
            f"Store: {distribution.upper() if distribution != 'Unidentified store' else distribution}",
            f"Skyrim runtime: {runtime}",
            f"Matching SKSE build: {version}",
        ]
        technical_message = result.get("message")
        if technical_message:
            details.extend(["", "Technical detail: " + technical_message])
        if result.get("layer_id"):
            details.append(f"Virtual layer ID: {result['layer_id']}")
        if result.get("file_count"):
            details.append(f"Verified payload files: {result['file_count']}")
        deployment_detail = (
            "Deployment: SKSE is explicitly disabled; Wyrd will not mount or recreate its layer."
            if state == "disabled" else
            "Deployment: private OverlayFS mount for this launch only."
        )
        details.extend([
            "",
            deployment_detail,
            "Physical Skyrim files, Steam prefix and saves are not modified.",
        ])
        self.skse_status_label.setText(headline)
        self.skse_details_label.setText("\n".join(details))

        has_matching_build = version != "No compatible build"
        can_prepare = state in {"not_prepared", "disabled"} and has_matching_build
        self.skse_prepare_button.setEnabled(bool(can_prepare))
        if state == "prepared":
            self.skse_prepare_button.setText("SKSE Prepared")
        elif result.get("requires_archive"):
            self.skse_prepare_button.setText("Select && Prepare SKSE")
        else:
            self.skse_prepare_button.setText("Download && Extract SKSE")

        download_url = result.get("download_url")
        self.skse_download_button.setEnabled(bool(download_url))
        if download_url:
            self.skse_download_button.setToolTip(
                "Open the matching SKSE download page. Download the archive there, "
                "then use Select && Prepare SKSE to verify and extract it into Wyrd storage."
            )
        self.skse_verify_button.setEnabled(True)
        if state == "disabled":
            self.skse_remove_layer_button.setText("Clean MO2 SKSE Entry")
            self.skse_remove_layer_button.setToolTip(
                "Remove only MO2 custom executable entries whose resolved binary is an SKSE loader in this exact Skyrim installation. "
                "Wyrd creates a byte-for-byte ModOrganizer.ini backup first. MO2 and Skyrim must be closed."
            )
            self.skse_remove_layer_button.setEnabled(True)
        else:
            self.skse_remove_layer_button.setText("Remove SKSE")
            self.skse_remove_layer_button.setToolTip(
                "Remove Wyrd's verified SKSE virtual layer and matching stale MO2 executable entries. "
                "The affected MO2 configuration is backed up; unrelated entries and physical Skyrim files are preserved."
            )
            self.skse_remove_layer_button.setEnabled(
                state == "prepared" and bool(result.get("file_count"))
            )

    def open_skse_download_page(self) -> None:
        """Open the official download page for the detected SKSE build."""
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            QMessageBox.warning(self, "SKSE download", "Skyrim was not detected. Refresh the environment first.")
            return
        result = inspect_skse_virtual_layer(Path(game_path))
        url = result.get("download_url")
        if not url:
            QMessageBox.information(
                self, "SKSE download",
                "There is no external download page required for the currently detected SKSE build.",
            )
            return
        if not QDesktopServices.openUrl(QUrl(url)):
            QMessageBox.warning(
                self, "Could not open SKSE download page",
                "Wyrd could not open your browser. Open this URL manually:\n" + url,
            )

    def _refresh_modding_tools_tab(self, _index: int | None = None) -> None:
        if self.tabs.currentIndex() != 4:
            return
        current = self.modding_tools_tabs.currentIndex()
        if current == 0:
            self.refresh_skse_detection()
        elif current == 1:
            self.refresh_reshade_detection()
        elif current == 2:
            self.refresh_enb_manager_state()
        elif current == 3:
            self._refresh_mo2_tool_instance_picker()

    def prepare_skse_from_page(self) -> None:
        """Download and extract SKSE into Wyrd storage; never install into Skyrim."""
        active_worker = getattr(self, "_skse_prepare_worker", None)
        if active_worker is not None and active_worker.isRunning():
            return

        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            QMessageBox.warning(self, "SKSE", "Skyrim was not detected. Refresh the environment first.")
            return
        confirmed = QMessageBox.question(
            self, "Download and prepare SKSE",
            "SKSE (Skyrim Script Extender) is needed only by mods that depend on it; many mods work without it.\n\n"
            "Wyrd will download the build matching this exact Skyrim runtime, test the archive, and extract "
            "the loader, runtime DLL and base scripts into Wyrd-managed storage. Nothing is installed into "
            "or removed from the physical Skyrim directory.\n\n"
            "When you launch the SKSE executable through MO2, Wyrd exposes that payload through a private "
            "OverlayFS mount for the session only. Close MO2 and Skyrim before preparing the layer. "
            "The Steam compatibility prefix and saves are not modified.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if confirmed != QMessageBox.StandardButton.Yes:
            return

        archive_path = None
        try:
            detected = inspect_skse_virtual_layer(Path(game_path))
            if detected.get("requires_archive"):
                archive_path, _ = QFileDialog.getOpenFileName(
                    self, "Select matching SKSE archive", str(Path.home()),
                    "SKSE archives (*.7z *.zip);;All files (*)",
                )
                if not archive_path:
                    self.refresh_skse_detection()
                    return
        except Exception as error:
            QMessageBox.warning(
                self, "SKSE inspection failed",
                f"Wyrd could not prepare the SKSE payload safely: {error}",
            )
            self.refresh_skse_detection()
            return

        self.skse_status_label.setText("Downloading and extracting SKSE…")
        self.skse_details_label.setText(
            "Preparing a verified Wyrd-owned payload outside the physical Skyrim directory."
        )
        self.skse_prepare_button.setText("Preparing SKSE…")
        for button in (
            self.skse_prepare_button,
            self.skse_download_button,
            self.skse_verify_button,
            self.skse_remove_layer_button,
        ):
            button.setEnabled(False)

        progress = QProgressDialog("Checking Skyrim and the selected SKSE build…", "", 0, 0, self)
        progress.setWindowTitle("Preparing SKSE")
        progress.setCancelButton(None)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self._skse_prepare_progress_dialog = progress
        progress.show()

        worker = SksePrepareWorker(
            Path(game_path),
            Path(archive_path) if archive_path else None,
            self,
        )
        self._skse_prepare_worker = worker
        worker.progress.connect(self._update_skse_prepare_progress)
        worker.completed.connect(self._complete_skse_preparation)
        worker.finished.connect(self._skse_prepare_worker_finished)
        worker.start()

    def _update_skse_prepare_progress(self, message: str) -> None:
        """Update the visible progress dialog from the background preparation worker."""
        progress = getattr(self, "_skse_prepare_progress_dialog", None)
        if progress is not None:
            progress.setLabelText(message)
        self.skse_status_label.setText("Preparing SKSE…")
        self.skse_details_label.setText(message)

    def _complete_skse_preparation(self, result: dict) -> None:
        """Close the progress dialog, refresh detection, then show the final result."""
        progress = getattr(self, "_skse_prepare_progress_dialog", None)
        self._skse_prepare_progress_dialog = None
        if progress is not None:
            progress.close()
            progress.deleteLater()

        self._refresh_skse_environment()
        if result.get("ok"):
            QMessageBox.information(
                self, "SKSE prepared",
                result.get("message", "SKSE was prepared for virtual launch."),
            )
        else:
            QMessageBox.warning(
                self, "SKSE preparation blocked",
                result.get("message", "SKSE was not prepared."),
            )

    def _skse_prepare_worker_finished(self) -> None:
        """Release the completed QThread only after Qt reports that it has stopped."""
        worker = getattr(self, "_skse_prepare_worker", None)
        self._skse_prepare_worker = None
        if worker is not None:
            worker.deleteLater()

    def _refresh_skse_environment(self) -> None:
        """Refresh live Skyrim, MO2 launch targets and the SKSE status card."""
        try:
            self.refresh_all()
        except Exception as refresh_error:
            self._log(f"SKSE operation finished, but the environment refresh failed: {refresh_error}")
        self.refresh_skse_detection()

    def verify_skse_from_page(self) -> None:
        self._refresh_skse_environment()
        QMessageBox.information(
            self, "SKSE verification",
            self.skse_status_label.text() + "\n\n" + self.skse_details_label.text(),
        )

    def remove_skse_layer_from_page(self) -> None:
        """Remove the Wyrd SKSE layer and its stale MO2 executable registration."""
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            QMessageBox.warning(self, "Remove SKSE", "Skyrim was not detected. Refresh the environment first.")
            return

        try:
            status = inspect_skse_virtual_layer(Path(game_path))
        except Exception as error:
            QMessageBox.warning(
                self, "SKSE inspection failed",
                f"Wyrd could not verify the current SKSE state safely: {error}",
            )
            return
        already_disabled = bool(status.get("disabled_by_user")) or status.get("state") == "disabled"

        if already_disabled:
            title = "Clean MO2 SKSE Entry"
            prompt = (
                "SKSE is already removed from Wyrd's virtual deployment. Remove any remaining MO2 custom executable "
                "entries whose resolved binary points to skse64_loader.exe or skse_loader.exe in this exact Skyrim "
                "installation? Wyrd will back up each affected ModOrganizer.ini before editing it. "
                "Unrelated executables, profiles, mods, downloads, the physical Skyrim directory, Steam prefix and saves "
                "will be preserved.\n\nClose MO2 and Skyrim before continuing."
            )
        else:
            title = "Remove SKSE"
            prompt = (
                "Remove every verified Wyrd SKSE virtual layer and clear its Wyrd-owned overlay copies. "
                "Also remove matching SKSE custom executable entries from MO2, but only when their resolved binary "
                "points into this exact Skyrim installation. Wyrd will create byte-for-byte backups of affected "
                "ModOrganizer.ini files first. Unrelated executables, profiles, mods, downloads, the physical Skyrim "
                "directory, Steam prefix and saves will be preserved.\n\nClose MO2 and Skyrim before continuing."
            )
        confirmed = QMessageBox.question(
            self, title, prompt,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if confirmed != QMessageBox.StandardButton.Yes:
            return

        self.skse_status_label.setText("Cleaning SKSE…")
        self.skse_details_label.setText(
            "Checking that MO2 and Skyrim are closed, then removing only verified Wyrd SKSE data and matching MO2 entries."
        )
        self.skse_remove_layer_button.setEnabled(False)

        if already_disabled:
            layer_result = {
                "ok": True,
                "state": "disabled",
                "message": "SKSE was already disabled in Wyrd's virtual deployment.",
            }
        else:
            try:
                layer_result = remove_skse_virtual_layer(Path(game_path))
            except Exception as error:
                layer_result = {
                    "ok": False, "game_files_changed": False,
                    "message": f"SKSE virtual-layer removal stopped safely: {error}",
                }
            if not layer_result.get("ok"):
                QMessageBox.warning(
                    self, "SKSE removal blocked",
                    layer_result.get("message", "The virtual layer was not removed."),
                )
                self.refresh_skse_detection()
                return

        try:
            mo2_result = cleanup_mo2_skse_executables(Path(game_path))
        except Exception as error:
            mo2_result = {
                "ok": False, "removed_count": 0, "updated_config_count": 0,
                "backup_paths": [],
                "message": f"MO2 SKSE executable cleanup stopped safely: {error}",
            }

        if mo2_result.get("ok"):
            layer_message = layer_result.get("message", "Wyrd SKSE is disabled.")
            mo2_message = mo2_result.get(
                "message", "MO2 executable cleanup completed."
            )
            QMessageBox.information(
                self, "SKSE cleanup complete",
                layer_message + "\n\n" + mo2_message,
            )
        else:
            QMessageBox.warning(
                self, "SKSE partially removed",
                layer_result.get("message", "Wyrd SKSE is disabled.")
                + "\n\nThe Wyrd virtual layer is disabled, but MO2's stale executable entry could not be cleaned:\n"
                + mo2_result.get("message", "Unknown MO2 cleanup error.")
                + "\n\nNo MO2 configuration was overwritten unless a verified backup was created.",
            )
        self._refresh_skse_environment()

