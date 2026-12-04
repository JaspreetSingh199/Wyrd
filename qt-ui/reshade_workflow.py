"""ReShade install, removal and inspection workflow for the Modding Tools page."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication, QMessageBox

from reshade_detection import inspect_reshade_environment
from reshade_installer import (
    inspect_reshade_installation,
    install_official_reshade,
    remove_official_reshade,
)


class ReShadeWorkflowMixin:
    def refresh_reshade_detection(self) -> None:
        """Inspect the selected Skyrim/Proton environment and Wyrd ReShade state."""
        if not self.game_state.get("found"):
            self.reshade_status_label.setText("Waiting for Skyrim detection")
            self.reshade_details_label.setText(
                "Open Launch and refresh the environment scan. No files were inspected or changed."
            )
            self.reshade_install_button.setEnabled(False)
            self.reshade_remove_button.setEnabled(False)
            return
        game_path = self.game_state.get("game_dir")
        proton_path = self.proton_combo.currentData()
        if not game_path or not proton_path:
            self.reshade_status_label.setText("Environment incomplete")
            self.reshade_details_label.setText(
                "A detected Skyrim installation and selected Proton runtime are required."
            )
            self.reshade_install_button.setEnabled(False)
            self.reshade_remove_button.setEnabled(False)
            return
        self.reshade_status_label.setText("Inspecting…")
        self.reshade_details_label.setText("Checking Skyrim files and selected Proton runtime.")
        try:
            result = inspect_reshade_environment(Path(game_path), Path(proton_path))
            install_state = inspect_reshade_installation(Path(game_path))
        except Exception as error:
            result = {"ok": False, "message": f"Inspection failed safely: {error}"}
            install_state = {"state": "error", "message": str(error)}
        if not result.get("ok"):
            self.reshade_status_label.setText("Needs attention")
            self.reshade_details_label.setText(result.get("message", "ReShade inspection failed."))
            self.reshade_install_button.setEnabled(False)
            self.reshade_remove_button.setEnabled(False)
            self._log(f"ReShade inspection failed: {result.get('message', 'unknown error')}")
            return

        present = [
            Path(item["path"]).name for item in result["hook_files"]
            if item.get("state") == "present"
        ]
        unsafe = [
            Path(item["path"]).name for item in result["hook_files"]
            if item.get("state") in {"symlink", "not_regular_file", "inspection_error"}
        ]
        markers = [
            Path(item["path"]).name for item in result["reshade_markers"]
            if item.get("state") == "present"
        ]
        state = install_state.get("state")
        self.reshade_install_button.setEnabled(state == "not_installed")
        self.reshade_remove_button.setEnabled(state == "installed")
        if state == "installed":
            self.reshade_status_label.setText(
                f"ReShade {install_state.get('version', 'unknown')} installed · DXGI override enabled"
            )
        elif state == "not_installed":
            self.reshade_status_label.setText(
                "Ready to install official ReShade" if not present else "Existing hook files need review"
            )
        else:
            self.reshade_status_label.setText("Installation blocked · existing file not owned by Wyrd")

        lines = [
            f"Skyrim: {result['game_path']}",
            f"Proton: {result['proton'].get('name', Path(proton_path).name)}",
            f"AppID 489830 prefix: {result['prefix'].get('state', 'unknown')}",
            f"ReShade: {install_state.get('message', state)}",
            "Hook files: " + (", ".join(present) if present else "none detected"),
            "ReShade markers: " + (", ".join(markers) if markers else "none detected"),
            "Shader directory: " + result["shader_directory"]["state"],
            "The installer uses the official standard x64 ReShade 6.8.0 package and refuses to overwrite an existing dxgi.dll.",
            "The DXGI Proton override is applied only when Wyrd verifies its installed DLL hash.",
        ]
        if unsafe:
            lines.append("Unsafe/unreadable hook paths: " + ", ".join(unsafe))
        self.reshade_details_label.setText("\n".join(lines))
        self._log(
            f"ReShade environment inspected: install_state={state}, "
            f"{len(present)} hook file(s), {len(markers)} marker(s)."
        )

    def install_official_reshade(self) -> None:
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before installing ReShade.")
            return
        answer = QMessageBox.question(
            self, "Install official ReShade",
            "Download and install the official standard ReShade 6.8.0 x64 runtime for Skyrim SE?\n\n"
            "Wyrd will add dxgi.dll only if that file does not already exist. "
            "The existing AppID 489830 Proton prefix will not be modified. "
            "The DXGI Proton override will be enabled for Wyrd-managed Skyrim launches.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.reshade_status_label.setText("Downloading and verifying official ReShade…")
        self.reshade_details_label.setText("No existing game files will be overwritten. Please wait.")
        self.reshade_install_button.setEnabled(False)
        QApplication.processEvents()
        result = install_official_reshade(Path(game_path))
        self._log(result.get("message", "ReShade installation finished."))
        if result.get("ok"):
            QMessageBox.information(self, "ReShade installation", result["message"])
        else:
            QMessageBox.warning(self, "ReShade installation blocked", result.get("message", "Installation failed safely."))
        self.refresh_reshade_detection()

    def uninstall_official_reshade(self) -> None:
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            return
        answer = QMessageBox.question(
            self, "Uninstall official ReShade",
            "Remove the Wyrd-managed ReShade dxgi.dll? The file is removed only if its SHA-256 "
            "still matches Wyrd's install record. Presets and shader folders are not touched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        result = remove_official_reshade(Path(game_path))
        self._log(result.get("message", "ReShade removal finished."))
        if result.get("ok"):
            QMessageBox.information(self, "ReShade removal", result["message"])
        else:
            QMessageBox.warning(self, "ReShade removal blocked", result.get("message", "Removal failed safely."))
        self.refresh_reshade_detection()
