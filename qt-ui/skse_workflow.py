"""UI workflow for the focused Wyrd SKSE installer and verifier."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QMessageBox, QProgressDialog

from skse_manager import (
    inspect_skse_installation,
    rollback_skse,
    remove_skse,
)
from skse_workers import SkseInstallWorker


def _skse_user_guidance(result: dict) -> tuple[str, str]:
    """Translate SKSE inspection states into a plain-language status and next step."""
    state = result.get("state", "error")
    guidance = {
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
            self.skse_install_button.setEnabled(False)
            self.skse_download_button.setEnabled(False)
            self.skse_verify_button.setEnabled(False)
            self.skse_rollback_button.setEnabled(False)
            self.skse_remove_button.setEnabled(False)
            return

        result = inspect_skse_installation(Path(game_path))
        state = result.get("state", "error")
        headline, next_step = _skse_user_guidance(result)
        self.skse_status_label.setText(headline)
        runtime = result.get("runtime") or "Unknown"
        version = result.get("available_skse_version") or result.get("skse_version") or "No compatible build"
        distribution = result.get("distribution") or "Unidentified store"
        details = [
            next_step,
            "",
            f"Store: {distribution.upper() if distribution != 'Unidentified store' else distribution}",
            f"Skyrim runtime: {runtime}",
            f"Matching SKSE build: {version}",
        ]
        technical_message = result.get("message")
        if technical_message and technical_message != headline:
            details.extend(["", "Technical detail: " + technical_message])
        installed_version = result.get("skse_version")
        if installed_version:
            details.append(f"Installed SKSE version: {installed_version}")
        if result.get("installed_runtime") and result.get("installed_runtime") != runtime:
            details.append(f"Installed for runtime: {result['installed_runtime']}")
        if result.get("file_count"):
            details.append(f"Wyrd-managed files: {result['file_count']}")
        if result.get("unmanaged_files"):
            details.append("Unmanaged files: " + ", ".join(result["unmanaged_files"]))
        details.append("Root loader and base scripts are installed together and rolled back as one set.")
        self.skse_details_label.setText("\n".join(details))

        self.skse_install_button.setEnabled(
            state in {"not_installed", "installed", "runtime_mismatch"}
            and bool(version != "No compatible build")
            and bool(result.get("installable", True))
        )
        if state == "installed":
            self.skse_install_button.setText("Install && Update SKSE")
        elif state == "not_installed":
            self.skse_install_button.setText("Install SKSE")
        else:
            self.skse_install_button.setText("Repair && Update SKSE")
        download_url = result.get("download_url")
        self.skse_download_button.setEnabled(bool(download_url))
        if download_url:
            self.skse_download_button.setToolTip(
                "Open the official SKSE download page for this exact game runtime. "
                "Download the archive manually; Wyrd will not fetch it from Nexus."
            )
        self.skse_verify_button.setEnabled(True)
        self.skse_rollback_button.setEnabled(bool(result.get("rollback_available")))
        self.skse_remove_button.setEnabled(
            bool(result.get("file_count")) and state not in {"modified", "error"}
        )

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
        active_worker = getattr(self, "_skse_install_worker", None)
        if active_worker is not None and active_worker.isRunning():
            return

        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            QMessageBox.warning(self, "SKSE", "Skyrim was not detected. Refresh the environment first.")
            return
        confirmed = QMessageBox.question(
            self, "Install SKSE",
            "SKSE (Skyrim Script Extender) is needed only by mods that depend on it; many mods work without it.\n\n"
            "Wyrd will install the build matching your Skyrim version: the loader and runtime DLL beside "
            "SkyrimSE.exe, plus the base scripts in Data/Scripts. Existing files Wyrd does not own are "
            "never overwritten, and a verified backup is kept for rollback.\n\n"
            "Close MO2 and Skyrim before continuing. Your Steam compatibility prefix and saves will not be changed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if confirmed != QMessageBox.StandardButton.Yes:
            return

        archive_path = None
        try:
            detected = inspect_skse_installation(Path(game_path))
            if detected.get("runtime") == "1.7.104.0":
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
                f"Wyrd could not prepare the SKSE installation safely: {error}",
            )
            self.refresh_skse_detection()
            return

        self.skse_status_label.setText("Installing SKSE…")
        self.skse_details_label.setText("Preparing the installer. The Skyrim folder will remain protected by Wyrd's ownership checks.")
        self.skse_install_button.setText("Installing SKSE…")
        for button in (
            self.skse_install_button,
            self.skse_download_button,
            self.skse_verify_button,
            self.skse_rollback_button,
            self.skse_remove_button,
        ):
            button.setEnabled(False)

        progress = QProgressDialog("Checking Skyrim and the selected SKSE build…", "", 0, 0, self)
        progress.setWindowTitle("Installing SKSE")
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
        self.skse_status_label.setText("Installing SKSE…")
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
                self, "SKSE",
                result.get("message", "SKSE installation completed."),
            )
        else:
            QMessageBox.warning(
                self, "SKSE installation blocked",
                result.get("message", "SKSE was not installed."),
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
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            QMessageBox.warning(self, "Remove SKSE", "Skyrim was not detected. Refresh the environment first.")
            return
        confirmed = QMessageBox.question(
            self, "Remove Wyrd-managed SKSE",
            "Remove the current Wyrd-managed SKSE loader, runtime DLLs and base scripts? "
            "A verified recovery snapshot will be retained. Third-party SKSE plugins and MO2 mods "
            "will not be touched. Unmanaged or modified files will never be deleted.\n\n"
            "Close MO2 and Skyrim before continuing. The Proton prefix and saves are not modified.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if confirmed != QMessageBox.StandardButton.Yes:
            return
        self.skse_status_label.setText("Removing verified Wyrd-managed SKSE files…")
        self.skse_details_label.setText("Creating and verifying a recovery snapshot before removal.")
        self.skse_remove_button.setEnabled(False)
        try:
            result = remove_skse(Path(game_path))
        except Exception as error:
            result = {"ok": False, "message": f"SKSE removal stopped safely: {error}"}
        if result.get("ok"):
            QMessageBox.information(self, "SKSE removed", result.get("message", "SKSE was removed."))
        else:
            QMessageBox.warning(self, "SKSE removal blocked", result.get("message", "SKSE was not removed."))
        self.refresh_skse_detection()

    def rollback_skse_from_page(self) -> None:
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            QMessageBox.warning(self, "SKSE rollback", "Skyrim was not detected.")
            return
        confirmed = QMessageBox.question(
            self, "Restore previous SKSE files",
            "Restore the previous Wyrd-managed SKSE files (or remove Wyrd's newly installed files "
            "when there was no previous Wyrd-managed version)? Modified or unowned files will be left untouched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if confirmed != QMessageBox.StandardButton.Yes:
            return
        result = rollback_skse(Path(game_path))
        if result.get("ok"):
            QMessageBox.information(self, "SKSE rollback", result.get("message", "Rollback completed."))
        else:
            QMessageBox.warning(self, "SKSE rollback stopped", result.get("message", "Rollback was not completed."))
        self.refresh_skse_detection()
