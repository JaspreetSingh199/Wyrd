"""Single-library ENB workflow for immutable wrapper/preset packages."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog, QInputDialog, QMessageBox, QProgressDialog, QTableWidgetItem,
)

from enb_manager import (
    EnbManagerError,
    import_enb_package,
    inspect_enb_import_archive,
    inspect_enb_manager,
    package_library_path,
    remove_enb_package,
    reset_enb_activation_selection,
    set_active_enb_package,
    update_enb_package,
)
from enb_workers import EnbOperationWorker


class EnbWorkflowMixin:
    def refresh_enb_manager_state(self) -> None:
        """Refresh the Wyrd package library and per-game activation summary."""
        if not hasattr(self, "enb_library_table"):
            return
        if not self.game_state.get("found") or not self.game_state.get("game_dir"):
            self._enb_inventory = None
            self._enb_active_ids = {"wrapper": None, "preset": None}
            self.enb_stack_status.setText("Waiting for Skyrim detection")
            self.enb_wrapper_active_label.setText("Wrapper: Not selected")
            self.enb_preset_active_label.setText("Preset: Not selected")
            self.enb_library_status.setText(
                "Refresh the environment scan before importing or selecting ENB packages."
            )
            self.enb_library_table.setRowCount(0)
            self.enb_reset_selection_button.setVisible(False)
            self._set_enb_controls_enabled()
            return

        selected_id = self._selected_enb_package_id()
        try:
            inventory = inspect_enb_manager(Path(self.game_state["game_dir"]))
        except Exception as error:
            inventory = {
                "ok": False, "packages": [],
                "activation": {"wrapper_package_id": None, "preset_package_id": None},
                "activation_error": str(error),
                "message": f"ENB library inspection stopped safely: {error}",
            }
        self._enb_inventory = inventory
        activation = inventory.get("activation") or {}
        self._enb_active_ids = {
            "wrapper": activation.get("wrapper_package_id"),
            "preset": activation.get("preset_package_id"),
        }
        packages = inventory.get("packages", [])
        self._enb_packages_by_id = {item["package_id"]: item for item in packages}
        self._render_enb_package_table(packages, selected_id)
        self._render_enb_active_stack(inventory)
        self._set_enb_controls_enabled()

    def _render_enb_package_table(self, packages: list[dict], selected_id: str | None) -> None:
        table = self.enb_library_table
        table.blockSignals(True)
        table.setRowCount(0)
        for package in packages:
            row = table.rowCount()
            table.insertRow(row)
            package_type = package.get("package_type", "unknown")
            type_label = {
                "wrapper": "Wrapper",
                "preset": "Preset",
            }.get(package_type, "Unknown")
            package_state = "Needs attention" if package.get("state") != "verified" else (
                "Selected for next MO2 launch" if package.get("active") else "Imported"
            )
            values = [
                type_label,
                package.get("name", package.get("package_id", "Unknown package")),
                str(package.get("file_count", 0)),
                package_state,
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, package.get("package_id"))
                    item.setData(Qt.ItemDataRole.UserRole + 1, package_type)
                table.setItem(row, column, item)
        if selected_id:
            for row in range(table.rowCount()):
                item = table.item(row, 0)
                if item is not None and item.data(Qt.ItemDataRole.UserRole) == selected_id:
                    table.selectRow(row)
                    break
        table.blockSignals(False)
        if table.currentRow() < 0 and table.rowCount():
            table.selectRow(0)
        if not packages:
            self.enb_library_status.setText(
                "No ENB packages imported. Import a user-supplied wrapper archive and/or preset archive."
            )
        else:
            verified = sum(item.get("state") == "verified" for item in packages)
            attention = len(packages) - verified
            detail = f"{verified} verified package(s) in the Wyrd library."
            if attention:
                detail += f" {attention} package(s) need attention and cannot be selected."
            self.enb_library_status.setText(detail)

    def _render_enb_active_stack(self, inventory: dict) -> None:
        wrapper_id = self._enb_active_ids.get("wrapper")
        preset_id = self._enb_active_ids.get("preset")
        wrapper = self._enb_packages_by_id.get(wrapper_id) if wrapper_id else None
        preset = self._enb_packages_by_id.get(preset_id) if preset_id else None
        self.enb_wrapper_active_label.setText(
            "Wrapper: " + (wrapper.get("name", "Needs attention") if wrapper else "Not selected")
        )
        self.enb_preset_active_label.setText(
            "Preset: " + (preset.get("name", "Needs attention") if preset else "Not selected")
        )
        error = inventory.get("activation_error")
        if error:
            self.enb_stack_status.setText(
                "ENB selection needs attention. Disable a damaged selected package or reset the Wyrd selection."
            )
            self.enb_stack_details.setText(error)
            self.enb_reset_selection_button.setVisible(True)
            return
        self.enb_reset_selection_button.setVisible(False)
        if wrapper and wrapper.get("state") != "verified":
            self.enb_stack_status.setText("Selected ENB wrapper needs attention")
            self.enb_stack_details.setText(
                "The selected wrapper no longer passes package verification. Disable it before starting Skyrim."
            )
        elif preset and preset.get("state") != "verified":
            self.enb_stack_status.setText("Selected ENB preset needs attention")
            self.enb_stack_details.setText(
                "The selected preset no longer passes package verification. Disable it before starting Skyrim."
            )
        elif wrapper and preset:
            self.enb_stack_status.setText("Configured for the next Wyrd-managed MO2 launch")
            self.enb_stack_details.setText(
                "Wrapper and preset packages are selected. ENB loading and DXVK compatibility are not yet confirmed."
            )
        elif wrapper:
            self.enb_stack_status.setText("Wrapper selected; no preset selected")
            self.enb_stack_details.setText(
                "The wrapper will be visible in the next Wyrd-managed MO2 session. Import and select a preset to complete the stack."
            )
        elif preset:
            self.enb_stack_status.setText("Preset selection is incomplete")
            self.enb_stack_details.setText(
                "A preset is selected without a verified wrapper. Launch preparation will fail closed."
            )
        else:
            self.enb_stack_status.setText("No ENB packages selected")
            self.enb_stack_details.setText(
                "The next MO2 launch will use the existing SKSE/base-game OverlayFS path without ENB."
            )

    def _selected_enb_package(self) -> dict | None:
        table = getattr(self, "enb_library_table", None)
        if table is None or table.currentRow() < 0:
            return None
        item = table.item(table.currentRow(), 0)
        if item is None:
            return None
        package_id = item.data(Qt.ItemDataRole.UserRole)
        return getattr(self, "_enb_packages_by_id", {}).get(package_id)

    def _selected_enb_package_id(self) -> str | None:
        item = self._selected_enb_package()
        return item.get("package_id") if item else None

    def _set_enb_controls_enabled(self) -> None:
        game_found = bool(self.game_state.get("found") and self.game_state.get("game_dir"))
        worker = getattr(self, "_enb_operation_worker", None)
        busy = bool(worker is not None and worker.isRunning())
        selected = self._selected_enb_package()
        active_ids = getattr(self, "_enb_active_ids", {"wrapper": None, "preset": None})
        selected_id = selected.get("package_id") if selected else None
        selected_type = selected.get("package_type") if selected else None
        selected_active = bool(selected_id and selected_id == active_ids.get(selected_type))
        verified = bool(selected and selected.get("state") == "verified")
        activation_error = bool((getattr(self, "_enb_inventory", None) or {}).get("activation_error"))
        can_use = verified and not selected_active and not activation_error
        wrapper_active = self._enb_packages_by_id.get(active_ids.get("wrapper"))
        if selected_type == "preset" and (
            not wrapper_active or wrapper_active.get("state") != "verified"
        ):
            can_use = False
            self.enb_use_button.setToolTip("Select and verify a wrapper before enabling an ENB preset.")
        else:
            self.enb_use_button.setToolTip("Use the selected package in the next Wyrd-managed MO2 launch.")
        can_disable = selected_active
        if selected_type == "wrapper" and selected_active and active_ids.get("preset"):
            can_disable = False
            self.enb_disable_button.setToolTip("Disable the active preset first.")
        else:
            self.enb_disable_button.setToolTip("Disable this package for future Wyrd-managed MO2 launches.")
        self.enb_import_wrapper_button.setEnabled(game_found and not busy)
        self.enb_import_preset_button.setEnabled(game_found and not busy)
        self.enb_refresh_button.setEnabled(game_found and not busy)
        self.enb_open_library_button.setEnabled(game_found and not busy)
        self.enb_reset_selection_button.setEnabled(
            bool(game_found and (getattr(self, "_enb_inventory", None) or {}).get("activation_error") and not busy)
        )
        self.enb_use_button.setEnabled(bool(can_use and not busy))
        self.enb_disable_button.setEnabled(bool(can_disable and not busy))
        self.enb_update_button.setEnabled(bool(verified and not activation_error and not busy))
        self.enb_remove_button.setEnabled(
            bool(verified and not selected_active and not activation_error and not busy)
        )

    def _on_enb_package_selection_changed(self) -> None:
        self._set_enb_controls_enabled()

    def _start_enb_operation(self, title: str, operation, *, on_success=None) -> None:
        active = getattr(self, "_enb_operation_worker", None)
        if active is not None and active.isRunning():
            return
        if not self.game_state.get("found") or not self.game_state.get("game_dir"):
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before managing ENB packages.")
            return
        self._enb_operation_title = title
        self._enb_operation_on_success = on_success
        self._enb_operation_result = None
        self.enb_library_status.setText(title)
        for name in (
            "enb_import_wrapper_button", "enb_import_preset_button",
            "enb_use_button", "enb_disable_button", "enb_update_button",
            "enb_remove_button", "enb_open_library_button", "enb_refresh_button",
            "enb_reset_selection_button",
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
            QMessageBox.warning(
                self, f"{getattr(self, '_enb_operation_title', 'ENB')} blocked",
                result.get("message", "The ENB operation failed safely."),
            )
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
        QMessageBox.information(
            self, getattr(self, "_enb_operation_title", "ENB"),
            result.get("message", "ENB operation completed."),
        )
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
        self._select_enb_archive("wrapper")

    def import_enb_preset_from_page(self) -> None:
        self._select_enb_archive("preset")

    def _select_enb_archive(self, package_type: str, *, update_package_id: str | None = None) -> None:
        title = "Import ENB wrapper" if package_type == "wrapper" else "Import ENB preset"
        if update_package_id:
            title = "Update selected ENB package"
        archive_name, _ = QFileDialog.getOpenFileName(
            self, title, str(Path.home()),
            "ENB archives (*.zip *.7z *.rar);;All files (*)",
        )
        if not archive_name:
            return
        archive = Path(archive_name)
        self._start_enb_operation(
            "Inspecting archive",
            lambda progress: self._inspect_archive_with_progress(progress, archive, package_type),
            on_success=lambda result: self._confirm_enb_archive_import(
                archive, package_type, result, update_package_id=update_package_id,
            ),
        )

    @staticmethod
    def _inspect_archive_with_progress(progress, archive: Path, package_type: str) -> dict:
        progress("Inspecting archive structure and locating the supported package root…")
        result = inspect_enb_import_archive(archive, package_type)
        result["ok"] = True
        return result

    def _confirm_enb_archive_import(
        self, archive: Path, package_type: str, preview: dict,
        *, update_package_id: str | None = None,
    ) -> None:
        candidates = preview.get("candidates", [])
        if not candidates:
            QMessageBox.warning(self, "ENB archive blocked", "No supported package root was found.")
            return
        labels = [
            (
                f"{item['root'] or '(archive root)'} — {item['file_count']} files "
                f"({item['total_size'] / (1024 * 1024):.1f} MiB)"
            )
            for item in candidates
        ]
        if len(candidates) == 1:
            selected_label = labels[0]
        else:
            selected_label, accepted = QInputDialog.getItem(
                self, "Choose ENB package root",
                "This archive contains multiple valid package roots. Select the one to import:",
                labels, 0, False,
            )
            if not accepted or not selected_label:
                return
        candidate = candidates[labels.index(selected_label)]
        detail_lines = [
            f"Archive: {preview['archive_name']}",
            f"Format: {preview['archive_format']}",
            f"Type: {package_type.title()}",
            f"Selected root: {candidate['root'] or '(archive root)'}",
            f"Files to import: {candidate['file_count']}",
            f"Expanded size: {candidate['total_size'] / (1024 * 1024):.1f} MiB",
            "",
            "Preview:",
        ]
        for item in candidate["files"][:30]:
            detail_lines.append(f"  {item['source']}  →  {item['target']}")
        if len(candidate["files"]) > 30:
            detail_lines.append(f"  … and {len(candidate['files']) - 30} more file(s)")
        if candidate.get("ignored_files"):
            detail_lines.extend([
                "",
                "Machine-specific or unsupported files excluded:",
                *[f"  {name}" for name in candidate["ignored_files"][:8]],
            ])
        if package_type == "preset":
            detail_lines.extend([
                "",
                "enblocal.ini is never imported. It remains user-managed in Skyrim.",
            ])
        detail_lines.extend([
            "",
            "Files will be copied into Wyrd's package library only. Nothing will be written to the Skyrim folder.",
        ])
        dialog_title = "Update ENB package" if update_package_id else "Import ENB package"
        answer = QMessageBox.question(
            self, dialog_title,
            "\n".join(detail_lines),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        game_path = Path(self.game_state["game_dir"])
        if update_package_id:
            operation = lambda progress: update_enb_package(
                game_path,
                update_package_id,
                archive,
                selected_root=candidate["root"],
                expected_archive_sha256=preview["archive_sha256"],
                progress_callback=progress,
            )
            operation_title = "Updating ENB package"
        else:
            operation = lambda progress: import_enb_package(
                game_path,
                archive,
                package_type,
                selected_root=candidate["root"],
                expected_archive_sha256=preview["archive_sha256"],
                progress_callback=progress,
            )
            operation_title = "Importing ENB package"
        self._start_enb_operation(operation_title, operation)

    def use_selected_enb_package(self) -> None:
        package = self._selected_enb_package()
        if not package:
            return
        self._change_selected_enb_activation(package, package["package_id"])

    def disable_selected_enb_package(self) -> None:
        package = self._selected_enb_package()
        if not package:
            return
        self._change_selected_enb_activation(package, None)

    def _change_selected_enb_activation(self, package: dict, package_id: str | None) -> None:
        package_type = package.get("package_type")
        if package_type not in {"wrapper", "preset"}:
            return
        if package_id:
            title = "Use ENB package in MO2"
            detail = (
                f"Select '{package['name']}' as the active ENB {package_type} for the next "
                "Wyrd-managed MO2 launch? This changes only Wyrd's activation manifest."
            )
        else:
            title = "Disable ENB package"
            detail = (
                f"Disable '{package['name']}' for future Wyrd-managed MO2 launches? "
                "The imported package remains in the Wyrd library."
            )
        answer = QMessageBox.question(
            self, title, detail,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        def operation(progress):
            progress("Updating Wyrd's per-game ENB activation manifest…")
            return set_active_enb_package(
                Path(self.game_state["game_dir"]), package_type, package_id,
            )

        self._start_enb_operation("Updating ENB selection", operation)

    def update_selected_enb_package(self) -> None:
        package = self._selected_enb_package()
        if not package or package.get("state") != "verified":
            return
        self._select_enb_archive(package["package_type"], update_package_id=package["package_id"])

    def remove_selected_enb_package(self) -> None:
        package = self._selected_enb_package()
        if not package or package.get("state") != "verified" or package.get("active"):
            return
        answer = QMessageBox.question(
            self, "Remove ENB package",
            f"Remove '{package['name']}' from Wyrd's library?\n\n"
            "Only this inactive Wyrd package will be deleted. Skyrim files are never changed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        def operation(progress):
            progress("Verifying the selected inactive package…")
            return remove_enb_package(Path(self.game_state["game_dir"]), package["package_id"])

        self._start_enb_operation("Removing ENB package", operation)

    def reset_enb_selection_from_page(self) -> None:
        inventory = getattr(self, "_enb_inventory", None) or {}
        error = inventory.get("activation_error")
        if not error:
            return
        answer = QMessageBox.question(
            self, "Reset ENB selection",
            "Reset Wyrd's per-game wrapper and preset selections?\n\n"
            "Any existing activation manifest will be archived inside Wyrd's data directory. "
            "Imported packages will be kept. No Skyrim files, MO2 files, Steam prefix data or saves will be changed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        def operation(progress):
            progress("Archiving and resetting Wyrd's ENB selection manifest…")
            return reset_enb_activation_selection(Path(self.game_state["game_dir"]))

        self._start_enb_operation("Resetting ENB selection", operation)

    def open_enb_library(self) -> None:
        if not self.game_state.get("found"):
            return
        try:
            path = package_library_path(Path(self.game_state["game_dir"]))
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                QMessageBox.warning(self, "Open ENB library", f"Could not open the ENB library folder:\n{path}")
        except Exception as error:
            QMessageBox.warning(self, "Open ENB library", str(error))
