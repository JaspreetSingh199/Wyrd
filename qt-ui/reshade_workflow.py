"""ReShade install, removal and inspection workflow for the Modding Tools page."""
from __future__ import annotations

from pathlib import Path
from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog, QMessageBox, QDialog, QDialogButtonBox, QProgressDialog,
    QFormLayout, QLineEdit, QCheckBox, QPlainTextEdit, QLabel,
)

from reshade_detection import inspect_reshade_environment
from reshade_installer import (
    inspect_reshade_installation,
    install_official_reshade,
    remove_official_reshade,
)
from reshade_shaders import (
    add_default_uimask_texture, inspect_shader_pack, install_default_shader_pack,
    preset_library_path, remove_default_shader_pack, remove_uimask_texture,
    upload_custom_uimask_texture,
)
from reshade_presets import (
    activate_preset_package, analyze_preset_package, import_preset_package,
    inspect_preset_packages, is_preset_package_active, remove_preset_package,
)
from reshade_config import configure_reshade_search_paths, inspect_reshade_search_paths
from reshade_workers import ReShadeOperationWorker


class ReShadeWorkflowMixin:
    def refresh_reshade_detection(self) -> None:
        """Inspect the selected Skyrim/Proton environment and Wyrd ReShade state."""
        self.refresh_reshade_maintenance_panel()
        if not self.game_state.get("found"):
            self.reshade_status_label.setText("Waiting for Skyrim detection")
            self.reshade_details_label.setText(
                "Open Launch and refresh the environment scan. No files were inspected or changed."
            )
            self.reshade_install_button.setEnabled(False)
            self.reshade_remove_button.setEnabled(False)
            self.reshade_addon_button.setEnabled(False)
            self.refresh_reshade_preset_state()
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
            self.reshade_addon_button.setEnabled(False)
            self.refresh_reshade_preset_state()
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
            self.reshade_addon_button.setEnabled(False)
            self._log(f"ReShade inspection failed: {result.get('message', 'unknown error')}")
            return

        unsafe = [
            Path(item["path"]).name for item in result["hook_files"]
            if item.get("state") in {"symlink", "not_regular_file", "inspection_error"}
        ]
        state = install_state.get("state")
        self.reshade_install_button.setEnabled(state == "not_installed")
        self.reshade_remove_button.setEnabled(state == "installed")
        self.reshade_addon_button.setEnabled(
            state in {"not_installed", "installed"} and not install_state.get("addon_support", False)
        )
        if state == "installed":
            self.reshade_status_label.setText(
                f"ReShade {install_state.get('version', 'unknown')} · "
                f"{'full add-on support' if install_state.get('addon_support') else 'standard build'} · "
                "DXGI override enabled"
            )
        elif state == "not_installed":
            self.reshade_status_label.setText(
                "Ready to install official ReShade"
            )
        else:
            self.reshade_status_label.setText("Installation blocked · existing file not owned by Wyrd")

        lines = [
            f"Game: {Path(result['game_path']).name}",
            f"Proton runtime: {result['proton'].get('name', Path(proton_path).name)}",
            "Wyrd's ReShade DLL is hash-verified. Targeted compiler repair is available separately in Troubleshooting; no prefix reset is performed.",
        ]
        if unsafe:
            lines.append("Unsafe/unreadable hook paths: " + ", ".join(unsafe))
        self.reshade_details_label.setText("\n".join(lines))
        self._log(
            f"ReShade environment inspected: install_state={state}, "
            f"{len(result['hook_files'])} hook path(s) inspected."
        )
        self.refresh_reshade_shader_state()

    def _start_reshade_background_operation(
        self,
        title: str,
        initial_message: str,
        success_title: str,
        operation,
        *,
        status_target: str = "runtime",
        on_success=None,
    ) -> None:
        """Run network/archive work off the GUI thread with a visible loader."""
        active = getattr(self, "_reshade_operation_worker", None)
        if active is not None and active.isRunning():
            return

        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before managing ReShade.")
            return

        self._reshade_operation_title = title
        self._reshade_operation_success_title = success_title
        self._reshade_operation_status_target = status_target
        self._reshade_operation_on_success = on_success

        buttons = (
            "reshade_install_button",
            "reshade_remove_button",
            "reshade_addon_button",
            "reshade_shader_install_button",
            "reshade_shader_remove_button",
            "reshade_shader_config_button",
            "reshade_uimask_button",
            "reshade_uimask_upload_button",
            "reshade_uimask_remove_button",
            "reshade_preset_check_button",
            "reshade_preset_apply_button",
            "reshade_preset_open_button",
            "reshade_preset_remove_button",
        )
        for name in buttons:
            button = getattr(self, name, None)
            if button is not None:
                button.setEnabled(False)

        if status_target == "shaders":
            self.reshade_shader_status.setText(initial_message)
        elif status_target == "presets":
            self.reshade_preset_status.setText(initial_message)
        else:
            self.reshade_status_label.setText(title)
            self.reshade_details_label.setText(initial_message)

        progress = QProgressDialog(initial_message, "", 0, 0, self)
        progress.setWindowTitle(title)
        progress.setCancelButton(None)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self._reshade_operation_progress_dialog = progress
        progress.show()

        worker = ReShadeOperationWorker(operation, self)
        self._reshade_operation_worker = worker
        worker.progress.connect(self._update_reshade_operation_progress)
        worker.completed.connect(self._complete_reshade_background_operation)
        worker.finished.connect(self._release_reshade_operation_worker)
        worker.start()

    def _update_reshade_operation_progress(self, message: str) -> None:
        progress = getattr(self, "_reshade_operation_progress_dialog", None)
        if progress is not None:
            progress.setLabelText(message)
        target = getattr(self, "_reshade_operation_status_target", "runtime")
        if target == "shaders":
            self.reshade_shader_status.setText(message)
        elif target == "presets":
            self.reshade_preset_status.setText(message)
        else:
            self.reshade_status_label.setText(getattr(self, "_reshade_operation_title", "ReShade operation"))
            self.reshade_details_label.setText(message)

    def _complete_reshade_background_operation(self, result: dict) -> None:
        progress = getattr(self, "_reshade_operation_progress_dialog", None)
        self._reshade_operation_progress_dialog = None
        if progress is not None:
            progress.close()
            progress.deleteLater()

        self._log(result.get("message", "ReShade operation finished."))
        try:
            self.refresh_reshade_detection()
        except Exception as refresh_error:
            self._log(f"ReShade operation finished, but status refresh failed: {refresh_error}")

        callback = getattr(self, "_reshade_operation_on_success", None)
        self._reshade_operation_on_success = None
        if result.get("ok") and callable(callback):
            callback(result)
        elif result.get("ok"):
            QMessageBox.information(
                self,
                getattr(self, "_reshade_operation_success_title", "ReShade"),
                result.get("message", "ReShade operation completed."),
            )
        else:
            QMessageBox.warning(
                self,
                f"{getattr(self, '_reshade_operation_title', 'ReShade')} blocked",
                result.get("message", "ReShade operation failed safely."),
            )

    def _release_reshade_operation_worker(self) -> None:
        worker = getattr(self, "_reshade_operation_worker", None)
        self._reshade_operation_worker = None
        if worker is not None:
            worker.deleteLater()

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
        self._start_reshade_background_operation(
            "Installing official ReShade",
            "Downloading and verifying the official ReShade runtime…",
            "ReShade installation",
            lambda progress: install_official_reshade(
                Path(game_path), progress_callback=progress,
            ),
            status_target="runtime",
        )

    def install_reshade_addon_support(self) -> None:
        """Install the official full add-on-support build for CS compatibility."""
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before installing ReShade.")
            return
        answer = QMessageBox.question(
            self, "Install ReShade with full add-on support",
            "Install the official ReShade 6.8.0 build with full add-on support? "
            "Community Shaders requires this build for ReShade compatibility.\n\n"
            "This build is unsigned. It is intended for single-player use; some anti-cheat "
            "protected games may reject it. Wyrd will replace dxgi.dll only when its current "
            "file hash is verified against Wyrd's own install record. When switching from another "
            "Wyrd-managed ReShade build, it keeps a verified temporary rollback copy until the new "
            "install record is saved; that temporary copy is removed after a successful switch. "
            "No Proton prefix, "
            "Steam, XAudio2 or other game files will be changed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._start_reshade_background_operation(
            "Installing ReShade add-on build",
            "Downloading and verifying the official add-on build…",
            "ReShade add-on build",
            lambda progress: install_official_reshade(
                Path(game_path), variant="addon", progress_callback=progress,
            ),
            status_target="runtime",
        )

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


    def refresh_reshade_maintenance_panel(self) -> None:
        """Keep the embedded ReShade maintenance panel aligned with game detection."""
        panel = getattr(self, "reshade_maintenance_panel", None)
        if panel is None:
            return
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        panel.set_game_path(Path(game_path) if game_path else None)

    def refresh_reshade_shader_state(self) -> None:
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            self.reshade_shader_status.setText("Waiting for Skyrim detection")
            self.reshade_shader_install_button.setEnabled(False)
            self.reshade_shader_remove_button.setEnabled(False)
            self.reshade_uimask_button.setEnabled(False)
            self.reshade_uimask_upload_button.setEnabled(False)
            self.reshade_uimask_remove_button.setEnabled(False)
            self.reshade_shader_config_button.setText("Configure Search Paths")
            self.reshade_shader_config_button.setEnabled(False)
            self.refresh_reshade_preset_state()
            return
        runtime_result = inspect_reshade_installation(Path(game_path))
        runtime_installed = runtime_result.get("state") == "installed"
        shader_result = inspect_shader_pack(Path(game_path))
        config_result = inspect_reshade_search_paths(Path(game_path))
        state = shader_result.get("state")
        effect_count = shader_result.get("effect_count", 0)
        texture_count = shader_result.get("texture_count", 0)
        self.reshade_shader_install_button.setEnabled(
            runtime_installed and state in {"not_installed", "missing"}
        )
        self.reshade_shader_remove_button.setEnabled(state == "installed")
        if not runtime_installed:
            self.reshade_shader_install_button.setToolTip(
                "Install the ReShade runtime first. Shader effects are useful only after ReShade is installed."
            )
        elif state == "missing":
            self.reshade_shader_install_button.setToolTip(
                "Restore Wyrd's missing shader collection. The old ownership record is verified and no shader folder exists to overwrite."
            )
        else:
            self.reshade_shader_install_button.setToolTip(
                "Install Wyrd's small starter collection of ReShade .fx effects."
            )
        uimask_present = bool(shader_result.get("uimask_present", False))
        uimask_managed = bool(shader_result.get("uimask_managed", False))
        self.reshade_uimask_button.setEnabled(state == "installed" and not uimask_present)
        self.reshade_uimask_upload_button.setEnabled(
            state == "installed" and (not uimask_present or uimask_managed)
        )
        self.reshade_uimask_remove_button.setEnabled(
            state == "installed" and uimask_present and uimask_managed
        )
        if effect_count:
            ownership = "Wyrd-managed starter shaders" if state == "installed" else "Shader files detected"
            details = [f"{ownership}: {effect_count} effects and {texture_count} textures found."]
            if uimask_present and uimask_managed:
                kind = shader_result.get("uimask_kind", "managed")
                details.append("UI mask: blank placeholder." if kind == "placeholder" else "UI mask: custom PNG installed.")
            elif uimask_present:
                details.append("A UI mask PNG exists but is unmanaged; Wyrd will not replace or remove it.")
            elif state == "installed":
                details.append("UIMask.png is missing. Add a blank placeholder or upload your own custom PNG.")
            configured = config_result.get("state") == "configured"
            if configured:
                details.append("Search paths ready.")
            else:
                details.append("Search paths need setup; choose Configure Search Paths, then press Reload in ReShade.")
        elif state == "missing":
            details = [
                "Wyrd's previous shader folder is missing, but its ownership record is intact. "
                + (
                    "Install Default Shaders is enabled to restore the pack safely."
                    if runtime_installed else
                    "Install the ReShade runtime first; shader restoration will become available afterward."
                )
            ]
        elif state in {"installed", "existing", "modified"}:
            details = ["Shader folder found, but no .fx effects are inside it. Existing or modified files are left untouched."]
        elif config_result.get("state") == "blocked":
            details = [config_result.get("message", "ReShade.ini cannot be edited safely.")]
        else:
            details = [shader_result.get("message", "Shader collection not installed.")]
            if not runtime_installed:
                details.append("Install the ReShade runtime first; shader installation is disabled until then.")
            elif state == "not_installed":
                details.append("Install Default Shaders adds Wyrd's small starter effect collection.")
        configured = config_result.get("state") == "configured"
        self.reshade_shader_config_button.setText(
            "Search Paths Ready" if configured else "Configure Search Paths"
        )
        self.reshade_shader_config_button.setEnabled(
            runtime_installed and effect_count > 0 and not configured
            and config_result.get("state") != "blocked"
        )
        self.reshade_shader_status.setText(" ".join(details))
        self.refresh_reshade_preset_state()

    def add_reshade_uimask_texture(self) -> None:
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before repairing the UI mask.")
            return
        answer = QMessageBox.question(
            self, "Add default UI mask texture",
            "Add a 1×1 black UIMask.png to Wyrd's verified shader collection? "
            "This lets UIMask.fx load as a neutral no-op. It does not mask any UI by itself; "
            "you can create a custom mask later. Existing files are never overwritten.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        result = add_default_uimask_texture(Path(game_path))
        if result.get("ok"):
            QMessageBox.information(self, "UI mask texture", result.get("message", "UI mask texture ready."))
        else:
            QMessageBox.warning(self, "UI mask repair blocked", result.get("message", "The UI mask texture was not changed."))
        self._log(result.get("message", "UI mask repair finished."))
        self.refresh_reshade_shader_state()

    def upload_reshade_uimask_texture(self) -> None:
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before uploading a UI mask.")
            return
        source, _ = QFileDialog.getOpenFileName(
            self, "Choose custom UI mask PNG", str(Path.home()),
            "PNG images (*.png)",
        )
        if not source:
            return
        state = inspect_shader_pack(Path(game_path))
        if state.get("state") != "installed":
            QMessageBox.warning(
                self, "Shader collection unavailable",
                "Upload is available only for an intact Wyrd-managed shader collection. "
                "Install Default Shaders or repair the collection first.",
            )
            return
        if state.get("uimask_present") and not state.get("uimask_managed"):
            QMessageBox.warning(
                self, "Existing UI mask left untouched",
                "A UIMask.png already exists but is not recorded as Wyrd-managed. "
                "Wyrd will not overwrite it. Back it up and manage it manually first.",
            )
            return
        replacing = bool(state.get("uimask_present"))
        prompt = (
            "Replace the current Wyrd-managed UI mask with this PNG? Wyrd keeps the existing file "
            "until the new PNG is validated and its ownership record is updated."
            if replacing else
            "Copy this PNG into reshade-shaders/Textures/UIMask.png? Wyrd validates the PNG and records its hash."
        )
        answer = QMessageBox.question(
            self, "Upload custom UI mask", prompt,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        result = upload_custom_uimask_texture(Path(game_path), Path(source))
        if result.get("ok"):
            QMessageBox.information(
                self, "Custom UI mask installed",
                result.get("message", "Custom UI mask installed.") + "\n\n"
                "Return to ReShade → Home and click Reload.",
            )
        else:
            QMessageBox.warning(
                self, "Custom UI mask not changed",
                result.get("message", "Wyrd could not install the PNG."),
            )
        self._log(result.get("message", "Custom UI mask upload finished."))
        self.refresh_reshade_shader_state()

    def remove_reshade_uimask_texture(self) -> None:
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            return
        answer = QMessageBox.warning(
            self, "Remove UI mask PNG",
            "Remove the Wyrd-managed UIMask.png? This removes the custom or blank mask texture only. "
            "Shader effects, presets and all other textures are left untouched. "
            "The UIMask effect may show a missing-texture error until another mask is added.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        result = remove_uimask_texture(Path(game_path))
        if result.get("ok"):
            QMessageBox.information(self, "UI mask removed", result.get("message", "UIMask.png removed."))
        else:
            QMessageBox.warning(self, "UI mask not removed", result.get("message", "Wyrd could not remove the PNG."))
        self._log(result.get("message", "UI mask removal finished."))
        self.refresh_reshade_shader_state()

    def configure_reshade_shader_paths(self) -> None:
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before configuring ReShade.")
            return
        result = configure_reshade_search_paths(Path(game_path))
        if result.get("ok"):
            QMessageBox.information(
                self, "ReShade search paths",
                result.get("message", "Search paths configured.") + "\n\n"
                "Return to the ReShade overlay, open Home, and click Reload.",
            )
            self._log(result.get("message", "ReShade search paths configured."))
        else:
            QMessageBox.warning(
                self, "ReShade search paths not changed",
                result.get("message", "Wyrd could not configure ReShade search paths."),
            )
            self._log(result.get("message", "ReShade path configuration failed."))
        self.refresh_reshade_shader_state()

    def install_reshade_shaders(self) -> None:
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before installing shaders.")
            return
        runtime_state = inspect_reshade_installation(Path(game_path))
        if runtime_state.get("state") != "installed":
            QMessageBox.information(
                self,
                "ReShade runtime required",
                "Install the official ReShade runtime before installing the default shader collection. "
                "Shader effects alone cannot be loaded by Skyrim.",
            )
            self.refresh_reshade_shader_state()
            return
        answer = QMessageBox.question(
            self, "Install ReShade shaders",
            "Download the upstream crosire/reshade-shaders collection (slim branch) "
            "and install it into Skyrim's reshade-shaders folder?\n\n"
            "An existing folder is never overwritten. A missing folder can be restored when its "
            "previous Wyrd ownership record is intact. Wyrd tracks installed file hashes and removes only unchanged files it installed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        def operation(progress):
            result = install_default_shader_pack(
                Path(game_path), progress_callback=progress,
            )
            if result.get("ok"):
                progress("Configuring ReShade effect and texture search paths…")
                path_result = configure_reshade_search_paths(Path(game_path))
                if path_result.get("ok"):
                    result["message"] += "\n\n" + path_result.get("message", "")
                else:
                    result["message"] += (
                        "\n\nShaders were installed, but search-path setup needs attention: "
                        + path_result.get("message", "")
                    )
            return result

        self._start_reshade_background_operation(
            "Installing default ReShade shaders",
            "Connecting to the official shader repository…",
            "ReShade shaders",
            operation,
            status_target="shaders",
        )

    def remove_reshade_shaders(self) -> None:
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            return
        answer = QMessageBox.question(
            self, "Remove ReShade shaders",
            "Remove unchanged shader files installed by Wyrd? Modified and user-added files are retained.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._start_reshade_background_operation(
            "Removing default ReShade shaders",
            "Verifying Wyrd-managed shader files…",
            "ReShade shaders",
            lambda progress: remove_default_shader_pack(
                Path(game_path), progress_callback=progress,
            ),
            status_target="shaders",
        )

    def import_reshade_preset(self) -> None:
        source, _ = QFileDialog.getOpenFileName(
            self, "Import ReShade preset package", str(Path.home()),
            "ReShade preset or bundle (*.ini *.zip);;All files (*)",
        )
        if not source:
            return
        source_path = Path(source)
        dialog = QDialog(self)
        dialog.setWindowTitle("Preset package requirements")
        dialog.setMinimumWidth(520)
        layout = QFormLayout(dialog)
        help_text = QLabel(
            "Wyrd will keep the preset and bundled shader assets in its managed library. "
            "It will inspect active effects, shader includes and texture references. "
            "Record any external Community Shaders or weather requirements below."
        )
        help_text.setWordWrap(True)
        layout.addRow(help_text)
        name_edit = QLineEdit(source_path.stem)
        source_edit = QLineEdit()
        source_edit.setPlaceholderText("HTTPS page where this preset was published")
        requires_cs = QCheckBox("Requires Community Shaders")
        weather_edit = QLineEdit()
        weather_edit.setPlaceholderText("Comma-separated, e.g. NAT III")
        feature_edit = QLineEdit()
        feature_edit.setPlaceholderText("Comma-separated Community Shaders feature modules")
        notes_edit = QPlainTextEdit()
        notes_edit.setMaximumHeight(76)
        notes_edit.setPlaceholderText("Install notes or compatibility caveats")
        layout.addRow("Preset name", name_edit)
        layout.addRow("Source page", source_edit)
        layout.addRow("", requires_cs)
        layout.addRow("Weather mods", weather_edit)
        layout.addRow("CS feature modules", feature_edit)
        layout.addRow("Notes", notes_edit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        metadata = {
            "name": name_edit.text().strip(),
            "source_url": source_edit.text().strip(),
            "requires_community_shaders": requires_cs.isChecked(),
            "weather_mods": weather_edit.text(),
            "community_shaders_features": feature_edit.text(),
            "notes": notes_edit.toPlainText(),
        }
        self._start_reshade_background_operation(
            "Importing ReShade preset",
            "Inspecting the selected preset and its bundled assets…",
            "Preset package imported",
            lambda progress: import_preset_package(
                source_path, metadata, progress_callback=progress,
            ),
            status_target="presets",
            on_success=self._complete_reshade_preset_import,
        )

    def _complete_reshade_preset_import(self, result: dict) -> None:
        index = self.reshade_preset_combo.findData(result.get("package_id", ""))
        if index >= 0:
            self.reshade_preset_combo.setCurrentIndex(index)
        title = (
            "Preset package repaired"
            if result.get("repaired_existing") else
            "Preset already imported"
            if result.get("already_imported") else
            "Preset package imported"
        )
        QMessageBox.information(
            self, title,
            result.get("message", "Preset package ready.")
            + "\n\nThe preset is now in Wyrd's managed library, but it is not active yet. "
            "Select it and click Apply to ReShade. Wyrd will set ReShade's PresetPath and add the bundled "
            "shader/texture search folders. Restart Skyrim to load the selected preset.",
        )

    def refresh_reshade_preset_state(self) -> None:
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            self.reshade_preset_status.setText("Waiting for Skyrim detection")
            self.reshade_preset_combo.clear()
            self.reshade_preset_combo.addItem("No Skyrim detected", "")
            self.reshade_preset_combo.setEnabled(False)
            self.reshade_preset_check_button.setEnabled(False)
            self.reshade_preset_apply_button.setEnabled(False)
            self.reshade_preset_open_button.setEnabled(False)
            self.reshade_preset_remove_button.setEnabled(False)
            return
        try:
            packages = inspect_preset_packages(Path(game_path))
        except Exception as error:
            self.reshade_preset_status.setText(f"Preset inspection failed safely: {error}")
            self.reshade_preset_check_button.setEnabled(False)
            self.reshade_preset_apply_button.setEnabled(False)
            self.reshade_preset_open_button.setEnabled(False)
            self.reshade_preset_remove_button.setEnabled(False)
            return
        selected = self.reshade_preset_combo.currentData()
        self.reshade_preset_combo.blockSignals(True)
        self.reshade_preset_combo.clear()
        for item in packages:
            suffix = " · modified" if item.get("state") != "verified" else ""
            if item.get("active"):
                suffix += " · active in ReShade"
            self.reshade_preset_combo.addItem(f"{item['name']}{suffix}", item["package_id"])
        if selected:
            index = self.reshade_preset_combo.findData(selected)
            if index >= 0:
                self.reshade_preset_combo.setCurrentIndex(index)
        if not packages:
            self.reshade_preset_combo.addItem("No managed preset packages", "")
        self.reshade_preset_combo.setEnabled(bool(packages))
        self.reshade_preset_combo.blockSignals(False)
        self.reshade_preset_check_button.setEnabled(bool(packages))
        self.reshade_preset_apply_button.setEnabled(False)
        self.reshade_preset_open_button.setEnabled(bool(packages))
        current = next((item for item in packages if item["package_id"] == self.reshade_preset_combo.currentData()), None)
        self.reshade_preset_remove_button.setEnabled(
            bool(current and current["state"] == "verified" and not current.get("active"))
        )
        if not packages:
            self.reshade_preset_status.setText(
                "No managed preset packages yet. Import an .ini or a ZIP containing one .ini and its shader assets."
            )
            self.reshade_preset_apply_button.setEnabled(False)
            return
        self._update_reshade_preset_summary()

    def _update_reshade_preset_summary(self) -> None:
        package_id = self.reshade_preset_combo.currentData()
        if not package_id:
            return
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            return
        report = analyze_preset_package(Path(game_path), package_id)
        if not report.get("ok"):
            self.reshade_preset_status.setText(report.get("message", "Preset report unavailable."))
            self.reshade_preset_remove_button.setEnabled(False)
            self.reshade_preset_apply_button.setEnabled(False)
            return
        self.reshade_preset_remove_button.setEnabled(bool(report.get("manifest_verified")))
        self.reshade_preset_apply_button.setEnabled(bool(report.get("manifest_verified")))
        self.reshade_preset_open_button.setEnabled(True)
        self.reshade_preset_check_button.setEnabled(True)
        missing = sum(len(report.get(key, [])) for key in (
            "missing_effects", "missing_techniques", "missing_includes", "missing_textures"
        ))
        parts = [
            "Effect files and assets resolved"
            if not missing else f"{missing} unresolved effect/resource reference(s)"
        ]
        if report.get("manifest_verified"):
            parts.append("Wyrd package integrity verified")
        else:
            parts.append(
                "Wyrd package integrity is not verified; Apply is disabled. "
                + str(report.get("verification_message") or "One or more package files changed or are missing.")
                + " Re-import the original .ini or .zip with Import Preset to repair this package; "
                  "Wyrd will retain the damaged copy for recovery."
            )
        if report.get("ambiguous_techniques"):
            parts.append(
                "Ambiguous technique mapping: " + ", ".join(report["ambiguous_techniques"])
            )
        if report.get("requires_community_shaders"):
            parts.append("Community Shaders required · full add-on ReShade build required")
        if report.get("weather_mods"):
            parts.append("Weather: " + ", ".join(report["weather_mods"]))
        try:
            if is_preset_package_active(Path(game_path), package_id):
                parts.append("Currently active in ReShade")
        except (OSError, ValueError):
            pass
        self.reshade_preset_status.setText(" · ".join(parts))

    def apply_reshade_preset_package(self) -> None:
        package_id = self.reshade_preset_combo.currentData()
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not package_id or not game_path:
            return
        answer = QMessageBox.warning(
            self, "Apply preset to ReShade",
            "Close Skyrim before continuing. Wyrd will update ReShade.ini so this managed .ini becomes "
            "the active preset and add the package's shader/texture folders to ReShade's search paths. "
            "It will not copy over or replace existing shader files. Restart Skyrim after applying.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        report = analyze_preset_package(Path(game_path), package_id)
        if not report.get("ok"):
            QMessageBox.warning(
                self, "Preset cannot be applied",
                report.get("message", "Wyrd could not inspect this preset package."),
            )
            return
        if not report.get("manifest_verified"):
            QMessageBox.warning(
                self, "Preset package changed",
                "One or more files in this package changed after import. Wyrd will not activate an unverified package.",
            )
            return

        unresolved = []
        if report.get("ambiguous_techniques"):
            unresolved.append(
                "Techniques mapped to multiple .fx files: "
                + ", ".join(report["ambiguous_techniques"])
            )
        for title, key in (
            ("Missing effect files", "missing_effects"),
            ("Missing techniques", "missing_techniques"),
            ("Missing shader includes", "missing_includes"),
            ("Missing textures", "missing_textures"),
        ):
            values = report.get(key, [])
            if values:
                unresolved.append(title + ": " + ", ".join(values))
        if unresolved:
            answer = QMessageBox.warning(
                self, "Preset has unresolved dependencies",
                "Wyrd found some dependencies that it could not resolve:\n\n"
                + "\n".join(unresolved)
                + "\n\nYou can still set the preset as ReShade's active preset, but some effects may not load. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        result = activate_preset_package(Path(game_path), package_id)
        self._log(result.get("message", "ReShade preset activation finished."))
        if result.get("ok"):
            QMessageBox.information(
                self, "Preset selected in ReShade",
                result.get("message", "Preset selected.")
                + "\n\nClose and relaunch Skyrim. ReShade reads PresetPath during initialization.",
            )
        else:
            QMessageBox.warning(
                self, "Preset not activated",
                result.get("message", "Wyrd could not select this preset."),
            )
        self.refresh_reshade_preset_state()

    def check_reshade_preset_dependencies(self) -> None:
        package_id = self.reshade_preset_combo.currentData()
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not package_id or not game_path:
            return
        report = analyze_preset_package(Path(game_path), package_id)
        if not report.get("ok"):
            QMessageBox.warning(self, "Preset dependency check", report.get("message", "Unable to inspect preset."))
            return
        lines = [
            f"Preset: {report.get('name')}",
            f"Wyrd package integrity: {'verified' if report.get('manifest_verified') else 'modified / not verified'}",
            "Active effect files: " + (
                ", ".join(report.get("active_effects", []))
                if report.get("active_effects")
                else "none resolved from the enabled Techniques list"
                if report.get("has_active_techniques_list")
                else "not determined — preset has no Techniques list"
            ),
            f"Active technique count: {len(report.get('active_techniques', []))}",
        ]
        for title, key in (
            ("Missing effect files", "missing_effects"),
            ("Missing techniques", "missing_techniques"),
            ("Missing shader includes", "missing_includes"),
            ("Missing textures", "missing_textures"),
        ):
            values = report.get(key, [])
            lines.append(f"{title}: " + (", ".join(values) if values else "none detected"))
        lines.append(
            "Community Shaders: required" if report.get("requires_community_shaders")
            else "Community Shaders: not declared as a requirement"
        )
        if report.get("weather_mods"):
            lines.append("Required weather mods: " + ", ".join(report["weather_mods"]))
        if report.get("community_shaders_features"):
            lines.append("Required CS features: " + ", ".join(report["community_shaders_features"]))
        if report.get("requires_full_addon_support"):
            runtime = inspect_reshade_installation(Path(game_path))
            if runtime.get("state") == "installed" and runtime.get("addon_support"):
                lines.append("ReShade runtime: full add-on support verified by Wyrd")
            else:
                lines.append("ReShade runtime: full add-on support is required but is not currently verified")
        if not report.get("has_active_techniques_list"):
            lines.append("Note: the preset has no active Techniques list, so effect validation is incomplete.")
        lines.append(report.get("manual_requirements_note", ""))
        if report.get("shader_search_paths"):
            lines.append("Add these to ReShade Effect Search Paths: " + "; ".join(report["shader_search_paths"]))
        if report.get("texture_search_paths"):
            lines.append("Add these to ReShade Texture Search Paths: " + "; ".join(report["texture_search_paths"]))
        if report.get("requires_community_shaders"):
            lines.append(
                "Community Shaders note: depth-buffer ReShade effects are incompatible with frame generation; "
                "disable one if the preset uses depth."
            )
            lines.append(
                "Community Shaders v1.4+ does not support rendering ReShade effects below the UI. "
                "ReShade Helper is not compatible with current Community Shaders."
            )
        if report.get("notes"):
            lines.append("Package notes: " + report["notes"])
        if report.get("source_url"):
            lines.append("Source: " + report["source_url"])
        text = "\n".join(lines)
        self.reshade_preset_status.setText(text)
        QMessageBox.information(self, "Preset dependency report", text)

    def open_reshade_preset_package(self) -> None:
        package_id = self.reshade_preset_combo.currentData()
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not package_id or not game_path:
            return
        report = analyze_preset_package(Path(game_path), package_id)
        if not report.get("ok"):
            QMessageBox.warning(self, "Preset package unavailable", report.get("message", "Package could not be opened."))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(report["package_path"]))

    def remove_reshade_preset_package(self) -> None:
        package_id = self.reshade_preset_combo.currentData()
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not package_id:
            return
        if game_path:
            try:
                if is_preset_package_active(Path(game_path), package_id):
                    QMessageBox.warning(
                        self, "Preset is active",
                        "This preset is currently selected in ReShade. Apply a different preset first, "
                        "then remove this package so ReShade does not point to a missing file.",
                    )
                    return
            except (OSError, ValueError) as error:
                QMessageBox.warning(self, "Preset state unavailable", str(error))
                return
        answer = QMessageBox.question(
            self, "Remove preset package",
            "Remove this Wyrd-managed preset package? Removal is allowed only while every tracked "
            "file still matches its original hash. Modified files will be retained.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        result = remove_preset_package(package_id)
        self._log(result.get("message", "Preset package removal finished."))
        if result.get("ok"):
            QMessageBox.information(self, "Preset package removed", result["message"])
        else:
            QMessageBox.warning(self, "Preset package retained", result.get("message", "Removal failed safely."))
        self.refresh_reshade_preset_state()

    def open_reshade_preset_library(self) -> None:
        try:
            directory = preset_library_path()
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))
        except OSError as error:
            QMessageBox.warning(self, "Preset library unavailable", str(error))
