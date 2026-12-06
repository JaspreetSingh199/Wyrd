"""UI workflow for the focused Wyrd SKSE installer and verifier."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QMessageBox, QProgressDialog

from skse_virtual_layer import (
    inspect_skse_virtual_layer,
    remove_skse_virtual_layer,
)
from skse_workers import SkseInstallWorker


def _skse_user_guidance(result: dict) -> tuple[str, str]:
    """Translate SKSE inspection states into a plain-language status and next step."""
    state = result.get("state", "error")
    guidance = {
        "prepared": (
            "SKSE is prepared for virtual launch.",
            "Wyrd stores the verified loader, runtime DLL and base scripts outside Skyrim and exposes them through OverlayFS only for the launch.",
        ),
        "not_prepared": (
            "SKSE has not been prepared for this Skyrim version.",
            "Use Download && Extract SKSE. Wyrd stores the package outside Skyrim and mounts it only for the launch.",
        ),
        "installed": (
            "SKSE is installed for this Skyrim version.",
            "You can use SKSE-dependent mods. If MO2 does not list the SKSE loader yet, add skse64_loader.exe as an MO2 executable.",
        ),
        "not_installed": (
            "SKSE is not installed. This is optional.",
            "Install it only if you use mods that require the Skyrim Script Extender. Ordinary mods do not necessarily need it.",
        ),
        "runtime_mismatch": (
            "The installed SKSE version does not match this Skyrim version.",
            "Do not launch through this SKSE installation until it is updated or restored to a matching version.",
        ),
        "distribution_mismatch": (
            "The installed SKSE package is for a different store edition of Skyrim.",
            "Wyrd will not replace it automatically. Check the Steam/GOG edition before choosing a package.",
        ),
        "unsupported_distribution": (
            "Wyrd could not identify which store edition this Skyrim installation uses.",
            "No package was selected. Check that Wyrd detected the correct Skyrim installation.",
        ),
        "unsupported_runtime": (
            "There is no supported SKSE package for this Skyrim version yet.",
            "Nothing was installed or changed. You can still use Skyrim and mods that do not require SKSE.",
        ),
        "runtime_unknown": (
            "Wyrd could not read Skyrim's version.",
            "Check that SkyrimSE.exe exists and is accessible, then refresh the environment.",
        ),
        "unmanaged": (
            "SKSE files already exist, but Wyrd does not manage them.",
            "Wyrd has left those files untouched. Do not use Install && Update until you have checked who installed them.",
        ),
        "modified": (
            "Some Wyrd-managed SKSE files have changed unexpectedly.",
            "Wyrd will not overwrite or remove them automatically. Review the details and recovery options first.",
        ),
        "error": (
            "Wyrd could not safely inspect SKSE.",
            "No installation change was made. Review the technical detail below and try refreshing the environment.",
        ),
    }
    return guidance.get(state, guidance["error"])


class SkseWorkflowMixin:
    def refresh_skse_detection(self) -> None:
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            self.skse_status_label.setText("Skyrim installation not detected")
            self.skse_details_label.setText("Refresh the Skyrim environment before checking SKSE.")
            self.skse_install_button.setEnabled(
            state == "not_prepared" and bool(version != "No compatible build")
        )
        if state == "prepared":
            self.skse_install_button.setText("SKSE Prepared")
        elif result.get("requires_archive"):
            self.skse_install_button.setText("Select && Prepare SKSE")
        elif state == "not_prepared":
            self.skse_install_button.setText("Download && Extract SKSE")
        else:
            self.skse_install_button.setText("SKSE Unavailable")
        download_url = result.get("download_url")
        self.skse_download_button.setEnabled(bool(download_url))
        if download_url:
            self.skse_download_button.setToolTip(
                "Open the official SKSE archive or official provider page for this exact runtime."
            )
        self.skse_verify_button.setEnabled(True)
        self.skse_rollback_button.setEnabled(False)
        self.skse_remove_button.setEnabled(state == "prepared" and bool(result.get("file_count")))

    def open_skse_download_page(self) -> None:
        """Open the official download page for the detected SKSE build."""
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            QMessageBox.warning(self, "SKSE download", "Skyrim was not detected. Refresh the environment first.")
            return
        result = inspect_skse_installation(Path(game_path))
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
                "Wyrd could not open your browser. Open this URL manually:\\n" + url,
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

    def install_skse_from_page(self) -> None:
        """Download and extract SKSE into Wyrd storage; never install into Skyrim."""
        active_worker = getattr(self, "_skse_install_worker", None)
        if active_worker is not None and active_worker.isRunning():
            return

        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            QMessageBox.warning(self, "SKSE", "Skyrim was not detected. Refresh the environment first.")
            return
        confirmed = QMessageBox.question(
            self, "Download and prepare SKSE",
            "SKSE (Skyrim Script Extender) is needed only by mods that depend on it; many mods work without it.\\n\\n"
            "Wyrd will download the build matching this exact Skyrim runtime, test the archive, and extract "
            "the loader, runtime DLL and base scripts into Wyrd-managed storage. Nothing is installed into "
            "or removed from the physical Skyrim directory.\\n\\n"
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
        self.skse_install_button.setText("Preparing SKSE…")
        for button in (
            self.skse_install_button,
            self.skse_download_button,
            self.skse_verify_button,
            self.skse_rollback_button,
            self.skse_remove_button,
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
        self._skse_install_progress_dialog = progress
        progress.show()

        worker = SkseInstallWorker(
            Path(game_path),
            Path(archive_path) if archive_path else None,
            self,
        )
        self._skse_install_worker = worker
        worker.progress.connect(self._update_skse_install_progress)
        worker.completed.connect(self._complete_skse_install)
        worker.finished.connect(self._skse_install_worker_finished)
        worker.start()

    def _update_skse_install_progress(self, message: str) -> None:
        """Update the visible progress dialog from the background installer."""
        progress = getattr(self, "_skse_install_progress_dialog", None)
        if progress is not None:
            progress.setLabelText(message)
        self.skse_status_label.setText("Preparing SKSE…")
        self.skse_details_label.setText(message)

    def _complete_skse_install(self, result: dict) -> None:
        """Close the loader, refresh detection, then show the final result."""
        progress = getattr(self, "_skse_install_progress_dialog", None)
        self._skse_install_progress_dialog = None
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

    def _skse_install_worker_finished(self) -> None:
        """Release the completed QThread only after Qt reports that it has stopped."""
        worker = getattr(self, "_skse_install_worker", None)
        self._skse_install_worker = None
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

    def remove_skse_from_page(self) -> None:
        """Clear only the verified Wyrd virtual payload; never edit Skyrim."""
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            QMessageBox.warning(self, "Remove SKSE layer", "Skyrim was not detected. Refresh the environment first.")
            return
        confirmed = QMessageBox.question(
            self, "Remove prepared SKSE layer",
            "Remove only the verified SKSE payload stored by Wyrd? Nothing in the physical Skyrim directory "
            "will be removed or changed. The downloaded archive cache, MO2 files, Steam compatibility prefix "
            "and saves are retained.\\n\\nClose MO2 and Skyrim before continuing.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if confirmed != QMessageBox.StandardButton.Yes:
            return
        self.skse_status_label.setText("Removing the verified Wyrd SKSE virtual layer…")
        self.skse_details_label.setText("The physical Skyrim directory will not be touched.")
        self.skse_remove_button.setEnabled(False)
        try:
            result = remove_skse_virtual_layer(Path(game_path))
        except Exception as error:
            result = {
                "ok": False, "game_files_changed": False,
                "message": f"SKSE virtual-layer removal stopped safely: {error}",
            }
        if result.get("ok"):
            QMessageBox.information(self, "SKSE layer removed", result.get("message", "The virtual layer was removed."))
        else:
            QMessageBox.warning(self, "SKSE removal blocked", result.get("message", "The virtual layer was not removed."))
        self.refresh_skse_detection()

    def rollback_skse_from_page(self) -> None:
        """Legacy physical-install rollback is not used by the virtual workflow."""
        QMessageBox.information(
            self,
            "SKSE rollback unavailable",
            "The current SKSE workflow does not install files into Skyrim, so no game-folder rollback is needed.",
        )
