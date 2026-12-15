"""ENB wrapper library and user-managed profile workflow."""
from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QProcess, QTimer, Qt
from PySide6.QtWidgets import (
    QFileDialog, QInputDialog, QMessageBox, QProgressDialog, QTableWidgetItem,
)

from enb_manager import (
    EnbManagerError, create_enb_profile, delete_enb_profile,
    import_enb_package, inspect_enb_import_archive, inspect_enb_manager,
    inspect_enb_profiles, package_library_path, remove_enb_package,
    rename_enb_profile, reset_enb_activation_selection,
    set_active_enb_package, set_active_enb_profile, update_enb_package,
)
from enb_workers import EnbOperationWorker


class EnbWorkflowMixin:
    def refresh_enb_manager_state(self) -> None:
        if not hasattr(self, "enb_library_table"):
            return
        if not self.game_state.get("found") or not self.game_state.get("game_dir"):
            self._enb_inventory = None
            self._enb_active_ids = {"wrapper": None, "preset": None, "profile": None}
            self._enb_profiles_by_id = {}
            self.enb_stack_status.setText("Waiting for Skyrim detection")
            self.enb_wrapper_active_label.setText("Wrapper: Not selected")
            self.enb_preset_active_label.setText("Profile: Not selected")
            self.enb_library_status.setText("Refresh the environment scan before managing ENB.")
            self.enb_library_table.setRowCount(0)
            self.enb_profiles_table.setRowCount(0)
            self.enb_profiles_stack.setCurrentIndex(0)
            self.enb_reset_selection_button.setVisible(False)
            self._set_enb_controls_enabled()
            return

        selected_id = self._enb_active_ids.get("wrapper") if getattr(self, "_enb_active_ids", None) else None
        game = Path(self.game_state["game_dir"])
        try:
            inventory = inspect_enb_manager(game)
            profile_inventory = inspect_enb_profiles(game)
            inventory["profiles"] = profile_inventory["profiles"]
            inventory["active_profile_id"] = profile_inventory["active_profile_id"]
        except Exception as error:
            inventory = {
                "ok": False, "packages": [],
                "activation": {"wrapper_package_id": None, "preset_package_id": None, "profile_id": None},
                "profiles": [], "active_profile_id": None,
                "activation_error": str(error), "message": f"ENB inspection stopped safely: {error}",
            }
        self._enb_inventory = inventory
        activation = inventory.get("activation") or {}
        self._enb_active_ids = {
            "wrapper": activation.get("wrapper_package_id"),
            "preset": activation.get("preset_package_id"),
            "profile": activation.get("profile_id"),
        }
        packages = [item for item in inventory.get("packages", []) if item.get("package_type") == "wrapper"]
        self._enb_packages_by_id = {item["package_id"]: item for item in inventory.get("packages", [])}
        self._enb_profiles_by_id = {item["profile_id"]: item for item in inventory.get("profiles", [])}
        self._render_enb_package_table(packages, selected_id)
        self._render_enb_profiles(inventory.get("profiles", []))
        self._render_enb_active_stack(inventory)
        self._set_enb_controls_enabled()

    def _render_enb_package_table(self, packages: list[dict], selected_id: str | None) -> None:
        table = self.enb_library_table
        table.blockSignals(True)
        table.setRowCount(0)
        for package in packages:
            row = table.rowCount()
            table.insertRow(row)
            state = "Needs attention" if package.get("state") != "verified" else (
                "Selected for next MO2 launch" if package.get("active") else "Imported"
            )
            for column, value in enumerate([
                "Wrapper", package.get("name", package.get("package_id", "Unknown wrapper")),
                str(package.get("file_count", 0)), state,
            ]):
                item = QTableWidgetItem(value)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, package.get("package_id"))
                    item.setData(Qt.ItemDataRole.UserRole + 1, "wrapper")
                table.setItem(row, column, item)
        verified_packages = [item for item in packages if item.get("state") == "verified"]
        chosen_id = selected_id if any(item.get("package_id") == selected_id for item in packages) else (
            max(verified_packages, key=lambda item: item.get("created_at", "")).get("package_id")
            if verified_packages else (packages[0].get("package_id") if packages else None)
        )
        if chosen_id:
            for row in range(table.rowCount()):
                item = table.item(row, 0)
                if item is not None and item.data(Qt.ItemDataRole.UserRole) == chosen_id:
                    table.selectRow(row)
                    break
        table.blockSignals(False)

        chosen_package = next(
            (item for item in packages if item.get("package_id") == chosen_id), None
        )
        if not packages:
            detail = "No ENB wrapper imported. Import a wrapper archive to get started."
        elif not chosen_package or chosen_package.get("state") != "verified":
            detail = "The current wrapper needs attention and cannot be enabled."
        else:
            detail = "The current wrapper is verified and ready for the next launch."
        self.enb_library_status.setText(detail)

    def _render_enb_profiles(self, profiles: list[dict]) -> None:
        table = self.enb_profiles_table
        previous = self._selected_enb_profile()
        previous_id = previous.get("profile_id") if previous else None
        active_id = self._enb_active_ids.get("profile")
        table.blockSignals(True)
        table.setRowCount(0)
        for profile in profiles:
            row = table.rowCount()
            table.insertRow(row)
            state = "Active for next launch" if profile["profile_id"] == active_id else "Available"
            values = [profile["name"], state]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, profile["profile_id"])
                table.setItem(row, column, item)
            if profile["profile_id"] == previous_id or (previous_id is None and profile["profile_id"] == active_id):
                table.selectRow(row)
        table.blockSignals(False)
        if table.currentRow() < 0 and table.rowCount():
            table.selectRow(0)
        self.enb_profiles_stack.setCurrentIndex(1 if profiles else 0)

    def _render_enb_active_stack(self, inventory: dict) -> None:
        wrapper_id = self._enb_active_ids.get("wrapper")
        profile_id = self._enb_active_ids.get("profile")
        wrapper = self._enb_packages_by_id.get(wrapper_id) if wrapper_id else None
        profile = self._enb_profiles_by_id.get(profile_id) if profile_id else None
        available_wrapper = self._selected_enb_package()
        if wrapper:
            wrapper_label = "Wrapper: " + wrapper.get("name", "Needs attention")
        elif available_wrapper and available_wrapper.get("state") == "verified":
            wrapper_label = "Wrapper available: " + available_wrapper.get("name", "Unknown wrapper")
        elif available_wrapper:
            wrapper_label = "Wrapper needs attention"
        else:
            wrapper_label = "Wrapper: Not installed"
        self.enb_wrapper_active_label.setText(wrapper_label)
        self.enb_preset_active_label.setText(
            "Profile: " + (profile.get("name", "Needs attention") if profile else "Not selected")
        )

        error = inventory.get("activation_error")
        if error:
            self.enb_stack_status.setText("ENB: Needs Attention")
            self.enb_stack_details.setText(error)
            self.enb_reset_selection_button.setVisible(True)
            return
        legacy_preset_id = (inventory.get("activation") or {}).get("preset_package_id")
        legacy_preset = self._enb_packages_by_id.get(legacy_preset_id) if legacy_preset_id else None
        if legacy_preset:
            self.enb_preset_active_label.setText("Legacy preset: " + legacy_preset.get("name", "Needs attention"))
            self.enb_stack_status.setText("ENB: Legacy Preset Selected")
            self.enb_stack_details.setText(
                "This preset uses the previous archive-based workflow. Reset ENB Selection to clear the legacy "
                "selection; imported packages and profile folders will be kept."
            )
            self.enb_reset_selection_button.setVisible(True)
            return
        self.enb_reset_selection_button.setVisible(False)
        if wrapper and wrapper.get("state") != "verified":
            self.enb_stack_status.setText("ENB: Wrapper Needs Attention")
            self.enb_stack_details.setText("The selected wrapper failed verification. Disable it before launching Skyrim.")
        elif profile and not wrapper:
            self.enb_stack_status.setText("ENB: Incomplete Setup")
            self.enb_stack_details.setText("A verified wrapper is required before an ENB profile can be used.")
        elif wrapper and profile:
            self.enb_stack_status.setText("ENB: Configured for Next Launch")
            self.enb_stack_details.setText(
                "The wrapper and selected profile will be exposed through the disposable OverlayFS session. "
                "Runtime ENB behavior still needs in-game validation."
            )
        elif wrapper:
            self.enb_stack_status.setText("ENB: Wrapper Enabled")
            self.enb_stack_details.setText(
                "The wrapper will be exposed in the next managed MO2 session. Choose a profile to add its files."
            )
        else:
            self.enb_stack_status.setText("ENB: Not Active")
            self.enb_stack_details.setText(
                "Skyrim will launch through the existing SKSE/base-game OverlayFS path without ENB."
            )

    def _selected_enb_package(self) -> dict | None:
        table = getattr(self, "enb_library_table", None)
        if table is None or table.currentRow() < 0:
            return None
        item = table.item(table.currentRow(), 0)
        return getattr(self, "_enb_packages_by_id", {}).get(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _selected_enb_package_id(self) -> str | None:
        item = self._selected_enb_package()
        return item.get("package_id") if item else None

    def _selected_enb_profile(self) -> dict | None:
        table = getattr(self, "enb_profiles_table", None)
        if table is None or table.currentRow() < 0:
            return None
        item = table.item(table.currentRow(), 0)
        profile_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        return getattr(self, "_enb_profiles_by_id", {}).get(profile_id) if profile_id else None

    def _set_enb_controls_enabled(self) -> None:
        found = bool(self.game_state.get("found") and self.game_state.get("game_dir"))
        worker = getattr(self, "_enb_operation_worker", None)
        busy = bool(worker is not None and worker.isRunning())
        package = self._selected_enb_package()
        profile = self._selected_enb_profile()
        active_ids = getattr(self, "_enb_active_ids", {})
        package_active = bool(package and package.get("package_id") == active_ids.get("wrapper"))
        profile_active = bool(profile and profile.get("profile_id") == active_ids.get("profile"))
        broken = bool((getattr(self, "_enb_inventory", None) or {}).get("activation_error"))
        wrapper_ready = bool(package and package.get("state") == "verified")
        legacy_selected = bool((getattr(self, "_enb_inventory", None) or {}).get("activation", {}).get("preset_package_id"))
        self.enb_import_wrapper_button.setEnabled(found and not busy and not broken)
        self.enb_wrapper_toggle_button.setEnabled(found and wrapper_ready and not busy and not broken
                                                   and not active_ids.get("profile"))
        self.enb_wrapper_toggle_button.setText("Disable Wrapper" if package_active else "Enable Wrapper")
        self.enb_profile_create_button.setEnabled(found and not busy)
        self.enb_profile_empty_create_button.setEnabled(found and not busy)
        self.enb_profile_rename_button.setEnabled(bool(found and profile and not busy))
        self.enb_profile_delete_button.setEnabled(bool(found and profile and not profile_active and not busy))
        can_enable_profile = bool(found and profile and wrapper_ready and package_active
                                  and not profile_active and not legacy_selected and not broken and not busy)
        can_disable_profile = bool(found and profile_active and not busy)
        self.enb_profile_toggle_button.setEnabled(can_enable_profile or can_disable_profile)
        self.enb_profile_toggle_button.setText("Disable Profile" if profile_active else "Use in MO2")
        self.enb_profile_open_button.setEnabled(bool(found and profile and not busy))
        self.enb_reset_selection_button.setEnabled(bool(found and (broken or legacy_selected) and not busy))

    def _on_enb_package_selection_changed(self) -> None:
        self._set_enb_controls_enabled()

    def _on_enb_profile_selection_changed(self) -> None:
        self._set_enb_controls_enabled()

    def _start_enb_operation(self, title: str, operation, *, on_success=None) -> None:
        active = getattr(self, "_enb_operation_worker", None)
        if active is not None and active.isRunning():
            return
        if not self.game_state.get("found") or not self.game_state.get("game_dir"):
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before managing ENB.")
            return
        self._enb_operation_title = title
        self._enb_operation_on_success = on_success
        self._enb_operation_result = None
        self.enb_library_status.setText(title)
        for name in (
            "enb_import_wrapper_button", "enb_use_button", "enb_disable_button",
            "enb_update_button", "enb_remove_button", "enb_open_library_button",
            "enb_refresh_button", "enb_reset_selection_button", "enb_profile_create_button",
            "enb_profile_empty_create_button", "enb_profile_rename_button", "enb_profile_delete_button", "enb_profile_select_button",
            "enb_profile_disable_button", "enb_profile_open_button", "enb_wrapper_toggle_button", "enb_profile_toggle_button",
        ):
            button = getattr(self, name, None)
            if button is not None:
                button.setEnabled(False)
        progress = QProgressDialog(title, "", 0, 0, self)
        progress.setWindowTitle(title)
        progress.setCancelButton(None)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self._enb_operation_progress_dialog = progress
        progress.show()
        worker = EnbOperationWorker(operation, self)
        self._enb_operation_worker = worker
        worker.progress.connect(self._update_enb_operation_progress)
        worker.completed.connect(self._complete_enb_operation)
        worker.finished.connect(self._release_enb_operation_worker)
        worker.start()

    def _update_enb_operation_progress(self, message: str) -> None:
        progress = getattr(self, "_enb_operation_progress_dialog", None)
        if progress is not None:
            progress.setLabelText(message)
        self.enb_library_status.setText(message)

    def _complete_enb_operation(self, result: dict) -> None:
        progress = getattr(self, "_enb_operation_progress_dialog", None)
        self._enb_operation_progress_dialog = None
        if progress is not None:
            progress.close()
            progress.deleteLater()
        self._enb_operation_result = result
        callback = getattr(self, "_enb_operation_on_success", None)
        self._enb_operation_on_success = None
        if not result.get("ok"):
            QMessageBox.warning(self, f"{getattr(self, '_enb_operation_title', 'ENB')} blocked",
                                result.get("message", "The ENB operation failed safely."))
            return
        if callable(callback):
            self._invoke_enb_callback_after_worker_stops(callback, result)
        else:
            self._show_enb_success_after_worker_stops(result)

    def _invoke_enb_callback_after_worker_stops(self, callback, result: dict) -> None:
        worker = getattr(self, "_enb_operation_worker", None)
        if worker is not None and worker.isRunning():
            QTimer.singleShot(25, lambda: self._invoke_enb_callback_after_worker_stops(callback, result))
            return
        callback(result)

    def _show_enb_success_after_worker_stops(self, result: dict) -> None:
        worker = getattr(self, "_enb_operation_worker", None)
        if worker is not None and worker.isRunning():
            QTimer.singleShot(25, lambda: self._show_enb_success_after_worker_stops(result))
            return
        QMessageBox.information(self, getattr(self, "_enb_operation_title", "ENB"),
                                result.get("message", "ENB operation completed."))
        self.refresh_enb_manager_state()

    def _release_enb_operation_worker(self) -> None:
        worker = self.sender()
        if worker is None:
            worker = getattr(self, "_enb_operation_worker", None)
        if worker is not None:
            if getattr(self, "_enb_operation_worker", None) is worker:
                self._enb_operation_worker = None
            worker.deleteLater()
        if self._enb_operation_result is not None:
            QTimer.singleShot(0, self.refresh_enb_manager_state)
        else:
            self._set_enb_controls_enabled()

    def import_enb_wrapper_from_page(self) -> None:
        archive_name, _ = QFileDialog.getOpenFileName(
            self, "Import ENB wrapper", str(Path.home()),
            "ENB archives (*.zip *.7z *.rar);;All files (*)",
        )
        if not archive_name:
            return
        archive = Path(archive_name)
        self._start_enb_operation(
            "Inspecting wrapper archive",
            lambda progress: self._inspect_wrapper(progress, archive),
            on_success=lambda preview: self._confirm_wrapper_import(archive, preview),
        )

    @staticmethod
    def _inspect_wrapper(progress, archive: Path) -> dict:
        progress("Locating WrapperVersion/d3d11.dll and d3dcompiler_46e.dll…")
        result = inspect_enb_import_archive(archive, "wrapper")
        result["ok"] = True
        return result

    def _confirm_wrapper_import(self, archive: Path, preview: dict) -> None:
        candidates = preview.get("candidates", [])
        if not candidates:
            QMessageBox.warning(self, "ENB wrapper blocked", "No supported WrapperVersion root was found.")
            return
        labels = [f"{item['root'] or '(archive root)'} — {item['file_count']} files" for item in candidates]
        selected, accepted = (labels[0], True) if len(labels) == 1 else QInputDialog.getItem(
            self, "Choose wrapper root", "Select the wrapper root to import:", labels, 0, False)
        if not accepted or not selected:
            return
        candidate = candidates[labels.index(selected)]
        details = [
            f"Archive: {preview['archive_name']}", f"Selected root: {candidate['root'] or '(archive root)'}",
            "Files:", *[f"  {item['source']} → {item['target']}" for item in candidate["files"]],
            "", "Only the two wrapper DLLs will be copied into Wyrd's immutable library. Skyrim is untouched.",
        ]
        if QMessageBox.question(self, "Import ENB wrapper", "\\n".join(details),
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        game = Path(self.game_state["game_dir"])
        existing = self._selected_enb_package()
        if existing and existing.get("state") == "verified":
            self._start_enb_operation("Updating ENB wrapper", lambda progress: update_enb_package(
                game, existing["package_id"], archive, selected_root=candidate["root"],
                expected_archive_sha256=preview["archive_sha256"], progress_callback=progress))
        else:
            self._start_enb_operation("Importing ENB wrapper", lambda progress: import_enb_package(
                game, archive, "wrapper", selected_root=candidate["root"],
                expected_archive_sha256=preview["archive_sha256"], progress_callback=progress))

    def toggle_enb_wrapper_from_page(self) -> None:
        package = self._selected_enb_package()
        if not package:
            return
        if package.get("package_id") == self._enb_active_ids.get("wrapper"):
            self.disable_selected_enb_package()
        else:
            self.use_selected_enb_package()

    def use_selected_enb_package(self) -> None:
        package = self._selected_enb_package()
        if package:
            self._change_wrapper_activation(package, package["package_id"])

    def disable_selected_enb_package(self) -> None:
        package = self._selected_enb_package()
        if package:
            self._change_wrapper_activation(package, None)

    def _change_wrapper_activation(self, package: dict, package_id: str | None) -> None:
        if package_id:
            title = "Use ENB wrapper"
            detail = f"Select '{package['name']}' for the next Wyrd-managed MO2 launch?"
        else:
            title = "Disable ENB wrapper"
            detail = f"Disable '{package['name']}'? Any active profile must be disabled first."
        if QMessageBox.question(self, title, detail,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        game = Path(self.game_state["game_dir"])
        self._start_enb_operation("Updating ENB wrapper selection",
            lambda progress: (progress("Updating Wyrd's activation manifest…"),
                              set_active_enb_package(game, "wrapper", package_id))[1])

    def update_selected_enb_package(self) -> None:
        package = self._selected_enb_package()
        if not package or package.get("state") != "verified":
            return
        archive_name, _ = QFileDialog.getOpenFileName(
            self, "Update ENB wrapper", str(Path.home()),
            "ENB archives (*.zip *.7z *.rar);;All files (*)")
        if not archive_name:
            return
        archive = Path(archive_name)
        self._start_enb_operation(
            "Inspecting replacement wrapper",
            lambda progress: self._inspect_wrapper(progress, archive),
            on_success=lambda preview: self._confirm_wrapper_update(archive, preview, package),
        )

    def _confirm_wrapper_update(self, archive: Path, preview: dict, package: dict) -> None:
        candidates = preview.get("candidates", [])
        if not candidates:
            QMessageBox.warning(self, "Wrapper update blocked", "No valid wrapper root was found.")
            return
        candidate = candidates[0]
        if len(candidates) > 1:
            labels = [item["root"] or "(archive root)" for item in candidates]
            selected, ok = QInputDialog.getItem(self, "Choose wrapper root", "Select wrapper root:", labels, 0, False)
            if not ok:
                return
            candidate = candidates[labels.index(selected)]
        if QMessageBox.question(self, "Update ENB wrapper",
            f"Import a new revision of '{package['name']}'? Wyrd will retain the current verified package as an inactive rollback revision.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        game = Path(self.game_state["game_dir"])
        self._start_enb_operation("Updating ENB wrapper", lambda progress: update_enb_package(
            game, package["package_id"], archive, selected_root=candidate["root"],
            expected_archive_sha256=preview["archive_sha256"], progress_callback=progress))

    def remove_selected_enb_package(self) -> None:
        package = self._selected_enb_package()
        if not package or package.get("active") or package.get("state") != "verified":
            return
        if QMessageBox.question(self, "Remove ENB wrapper",
            f"Remove '{package['name']}' from Wyrd's library? Only this inactive wrapper package is deleted.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        game = Path(self.game_state["game_dir"])
        self._start_enb_operation("Removing ENB wrapper",
            lambda progress: (progress("Verifying inactive wrapper…"), remove_enb_package(game, package["package_id"]))[1])

    def create_enb_profile_from_page(self) -> None:
        name, accepted = QInputDialog.getText(self, "Create ENB profile", "Profile name:")
        if not accepted:
            return
        try:
            result = create_enb_profile(Path(self.game_state["game_dir"]), name)
        except Exception as error:
            QMessageBox.warning(self, "Create ENB profile", str(error))
            return
        self.refresh_enb_manager_state()
        for row in range(self.enb_profiles_table.rowCount()):
            item = self.enb_profiles_table.item(row, 0)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == result["profile_id"]:
                self.enb_profiles_table.selectRow(row)
                break
        self.open_selected_enb_profile_folder(cleanup_profile_id=result["profile_id"])

    def rename_enb_profile_from_page(self) -> None:
        profile = self._selected_enb_profile()
        if not profile:
            return
        name, accepted = QInputDialog.getText(self, "Rename ENB profile", "Profile name:", text=profile["name"])
        if not accepted:
            return
        try:
            rename_enb_profile(Path(self.game_state["game_dir"]), profile["profile_id"], name)
            self.refresh_enb_manager_state()
        except Exception as error:
            QMessageBox.warning(self, "Rename ENB profile", str(error))

    def toggle_selected_enb_profile(self) -> None:
        profile = self._selected_enb_profile()
        if not profile:
            return
        active = profile["profile_id"] == self._enb_active_ids.get("profile")
        action = "Disable" if active else "Use"
        if not active and QMessageBox.question(
            self, "Select ENB profile",
            f"Use '{profile['name']}' in the next Wyrd-managed MO2 launch?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            set_active_enb_profile(Path(self.game_state["game_dir"]), None if active else profile["profile_id"])
            self.refresh_enb_manager_state()
        except Exception as error:
            QMessageBox.warning(self, f"{action} ENB profile", str(error))

    def select_enb_profile_from_page(self) -> None:
        self.toggle_selected_enb_profile()

    def disable_enb_profile_from_page(self) -> None:
        profile = self._selected_enb_profile()
        if profile and profile["profile_id"] == self._enb_active_ids.get("profile"):
            self.toggle_selected_enb_profile()

    def delete_enb_profile_from_page(self) -> None:
        profile = self._selected_enb_profile()
        if not profile:
            return
        answer = QMessageBox.question(
            self, "Delete ENB profile",
            f"Delete '{profile['name']}' and its profile folder?\n\n"
            "This permanently deletes every file and subfolder inside this profile. "
            "This cannot be undone. Wyrd will not delete anything outside this profile folder.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            delete_enb_profile(Path(self.game_state["game_dir"]), profile["profile_id"])
            self.refresh_enb_manager_state()
        except Exception as error:
            QMessageBox.warning(self, "Delete ENB profile", str(error))

    def open_selected_enb_profile_folder(self, cleanup_profile_id: str | None = None) -> None:
        """Open a profile folder; independent file-manager windows may coexist."""
        profile = self._selected_enb_profile()
        if not profile:
            return
        path = Path(profile["path"])
        candidates = [
            ("dolphin", ["--new-window", str(path)]),
            ("nautilus", ["--new-window", str(path)]),
            ("thunar", [str(path)]),
            ("nemo", ["--no-desktop", str(path)]),
            ("pcmanfm", [str(path)]),
            ("xdg-open", [str(path)]),
        ]
        command = next(((shutil.which(program), args) for program, args in candidates if shutil.which(program)), None)
        if not command:
            QMessageBox.warning(self, "Open ENB profile", "No supported file-manager launcher was found.")
            return
        result = QMessageBox.information(
            self,
            "Add files to ENB profile",
            f"The '{profile['name']}' profile folder is ready.\n\n"
            "1. Extract the ENB preset archive first.\n"
            "2. Copy the extracted files and subfolders into the folder that opens. Keep the author's folder structure.\n"
            "3. Do not add the ENB wrapper DLLs here; import those separately with Import / Update Wrapper.\n\n"
            "Wyrd will use the profile contents as supplied and will not edit them. "
            "When you return to Wyrd, select Use in MO2 to include this profile in the next managed launch.\n\n"
            "Click OK to open the profile folder.",
            QMessageBox.StandardButton.Ok,
        )
        if result != QMessageBox.StandardButton.Ok:
            return

        process = QProcess(self)
        tracks_window = Path(command[0]).name == "dolphin"
        process.setProperty("wyrd_tracks_enb_window", tracks_window)
        process.setProperty("wyrd_enb_cleanup_profile_id", cleanup_profile_id or "")
        processes = getattr(self, "_enb_folder_processes", None)
        if processes is None:
            processes = []
            self._enb_folder_processes = processes
        processes.append(process)
        self._enb_folder_process = process
        process.finished.connect(self._on_enb_folder_process_finished)
        process.errorOccurred.connect(self._on_enb_folder_process_error)
        process.start(command[0], command[1])
        self.enb_library_status.setText(
            "Opened ENB profile folder. Close its file-manager window when finished."
            if tracks_window else
            "Opened the folder through the system launcher; Wyrd cannot observe when that file-manager window closes."
        )

    def _forget_enb_folder_process(self, process) -> None:
        processes = getattr(self, "_enb_folder_processes", [])
        if process in processes:
            processes.remove(process)
        if getattr(self, "_enb_folder_process", None) is process:
            self._enb_folder_process = processes[-1] if processes else None
        if process is not None:
            process.deleteLater()

    def _on_enb_folder_process_error(self, _error) -> None:
        process = self.sender()
        self._forget_enb_folder_process(process)
        self.enb_library_status.setText("Could not start the file manager; the profile folder was kept.")

    def _on_enb_folder_process_finished(self, _exit_code: int, _exit_status) -> None:
        process = self.sender()
        pending_id = str(process.property("wyrd_enb_cleanup_profile_id") or "") if process else ""
        tracks_window = bool(process.property("wyrd_tracks_enb_window")) if process else False
        self._forget_enb_folder_process(process)
        if pending_id and tracks_window and _exit_code == 0:
            profile = getattr(self, "_enb_profiles_by_id", {}).get(pending_id)
            if profile:
                folder = Path(profile["path"])
                try:
                    if folder.is_dir() and not any(folder.iterdir()):
                        delete_enb_profile(Path(self.game_state["game_dir"]), pending_id)
                        self.enb_library_status.setText("Removed the empty ENB profile folder; no files were added.")
                except Exception as error:
                    self.enb_library_status.setText(f"Could not clean up the empty profile folder: {error}")
        if pending_id and tracks_window and _exit_code != 0:
            self.enb_library_status.setText("File manager exited with an error; the empty profile folder was kept.")
        self.refresh_enb_manager_state()

    def cleanup_pending_enb_profile_folders(self) -> None:
        """Clean only newly-created setup folders that are still empty at shutdown.

        Populated folders are retained. Existing profiles opened manually are not
        marked for cleanup and are never considered here.
        """
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            return

        pending_ids = set()
        open_ids = set()
        for process in list(getattr(self, "_enb_folder_processes", [])):
            try:
                if not process.property("wyrd_tracks_enb_window"):
                    continue
                profile_id = str(process.property("wyrd_enb_cleanup_profile_id") or "")
                if not profile_id:
                    continue
                if process.state() != QProcess.ProcessState.NotRunning:
                    open_ids.add(profile_id)
                else:
                    pending_ids.add(profile_id)
            except RuntimeError:
                continue

        for profile_id in sorted(open_ids):
            self._log(
                f"ENB profile {profile_id} was left in place because its file-manager window is still open."
            )

        if not pending_ids:
            return

        game = Path(game_path)
        try:
            profiles = {
                item["profile_id"]: item
                for item in inspect_enb_profiles(game).get("profiles", [])
            }
        except Exception as error:
            self._log(f"ENB shutdown cleanup skipped; profile inventory could not be verified: {error}")
            return

        for profile_id in sorted(pending_ids):
            profile = profiles.get(profile_id)
            if not profile:
                continue
            folder = Path(profile["path"])
            try:
                # inspect_enb_profiles resolves and validates the managed path;
                # retain an additional no-symlink/directory check before scanning.
                if folder.is_symlink() or not folder.is_dir():
                    self._log(f"ENB profile '{profile['name']}' was kept; its folder is not a safe directory.")
                    continue
                if next(folder.iterdir(), None) is not None:
                    self._log(f"ENB profile '{profile['name']}' contains files; keeping it during shutdown.")
                    continue
                result = delete_enb_profile(game, profile_id)
                self._log(result.get("message", f"Removed empty ENB profile '{profile['name']}'."))
            except Exception as error:
                # Shutdown must not be blocked by optional cleanup. The profile
                # remains available for inspection on the next Wyrd launch.
                self._log(f"Could not clean up empty ENB profile '{profile['name']}': {error}")

    def open_enb_library(self) -> None:
        if not self.game_state.get("found"):
            return
        path = package_library_path(Path(self.game_state["game_dir"]))
        program = shutil.which("xdg-open")
        if not program:
            QMessageBox.warning(self, "Open ENB library", f"Could not find xdg-open. Folder: {path}")
            return
        process = QProcess(self)
        process.setProperty("wyrd_tracks_enb_window", False)
        process.setProperty("wyrd_enb_cleanup_profile_id", "")
        processes = getattr(self, "_enb_folder_processes", None)
        if processes is None:
            processes = []
            self._enb_folder_processes = processes
        processes.append(process)
        self._enb_folder_process = process
        process.finished.connect(self._on_enb_folder_process_finished)
        process.errorOccurred.connect(self._on_enb_folder_process_error)
        process.start(program, [str(path)])
    def reset_enb_selection_from_page(self) -> None:
        inventory = getattr(self, "_enb_inventory", None) or {}
        if not inventory.get("activation_error") and not (inventory.get("activation") or {}).get("preset_package_id"):
            return
        if QMessageBox.question(self, "Reset ENB selection",
            "Reset Wyrd's wrapper, legacy preset and profile selections? Imported wrapper packages and profile folders will be kept.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        self._start_enb_operation("Resetting ENB selection",
            lambda progress: (progress("Archiving and resetting Wyrd's ENB selection…"),
                              reset_enb_activation_selection(Path(self.game_state["game_dir"])))[1])
