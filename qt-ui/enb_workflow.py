"""ENB package-library and virtual launch-selection workflow."""
from __future__ import annotations

from pathlib import Path, PurePosixPath

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox, QProgressDialog

from enb_archive_browser import EnbArchiveBrowserDialog
from enb_manager import import_enb_archive, inspect_enb_archive_for_manager, inspect_enb_library
from enb_selection import (
    disable_enb_for_launch,
    inspect_enb_launch_selection,
    remove_enb_launch_package,
    set_enb_launch_package,
)
from enb_workers import EnbOperationWorker, run_with_progress


class EnbWorkflowMixin:
    def refresh_enb_manager_state(self) -> None:
        """Refresh verified package libraries and the separate virtual launch selection."""
        self._enb_inventory_generation = getattr(self, "_enb_inventory_generation", 0) + 1
        generation = self._enb_inventory_generation
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            self._enb_inventory_refresh_pending = False
            self._enb_active_package_ids = {"binaries": None, "setups": None}
            self._enb_launch_selection = {
                "ok": True, "enabled": False,
                "binary_package_id": None, "setup_package_id": None,
                "message": "Waiting for Skyrim detection.",
            }
            self._enb_manager_available = {"binaries": False, "setups": False}
            self._enb_packages = {"binaries": [], "setups": []}
            self.enb_launch_status.setText("Detect Skyrim to manage ENB archives.")
            for kind, prefix in (("binaries", "enb_binaries"), ("setups", "enb_setups")):
                combo = getattr(self, f"{prefix}_combo", None)
                status = getattr(self, f"{prefix}_status", None)
                if combo is not None:
                    combo.blockSignals(True)
                    combo.clear()
                    combo.blockSignals(False)
                if status is not None:
                    status.setText("Waiting for Skyrim detection.")
                if combo is not None:
                    self._set_enb_controls_enabled(prefix, False)
            return

        operation_worker = getattr(self, "_enb_operation_worker", None)
        if operation_worker is not None and operation_worker.isRunning():
            self._enb_inventory_refresh_pending = True
            return
        inventory_worker = getattr(self, "_enb_inventory_worker", None)
        if inventory_worker is not None and inventory_worker.isRunning():
            self._enb_inventory_refresh_pending = True
            return

        self._enb_manager_available = {"binaries": False, "setups": False}
        for prefix in ("enb_binaries", "enb_setups"):
            getattr(self, f"{prefix}_status").setText("Checking Wyrd's ENB library…")
            self._set_enb_controls_enabled(prefix, False)
        self.enb_launch_status.setText("Verifying ENB launch selection…")

        detected_game = Path(game_path)

        def inspect_inventory(progress):
            progress("Verifying imported ENB packages and virtual launch selection…")
            return {
                "ok": True,
                "game_path": str(detected_game.resolve()),
                "binaries": inspect_enb_library(detected_game, "binaries"),
                "setups": inspect_enb_library(detected_game, "setups"),
                "selection": inspect_enb_launch_selection(detected_game),
                "message": "ENB library refreshed.",
            }

        worker = EnbOperationWorker(inspect_inventory, self)
        worker._enb_inventory_generation = generation
        worker._enb_inventory_game_path = str(detected_game.resolve())
        self._enb_inventory_worker = worker
        worker.completed.connect(self._complete_enb_inventory_worker)
        worker.finished.connect(self._release_enb_inventory_worker)
        worker.start()

    def _complete_enb_inventory_worker(self, result: dict) -> None:
        worker = self.sender()
        generation = getattr(worker, "_enb_inventory_generation", -1)
        game_path = getattr(worker, "_enb_inventory_game_path", "")
        self._complete_enb_manager_inventory_refresh(result, generation, game_path)

    def _complete_enb_manager_inventory_refresh(
        self, result: dict, generation: int, game_path: str,
    ) -> None:
        current_game = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if (
            generation != getattr(self, "_enb_inventory_generation", 0)
            or not current_game
            or str(Path(current_game).expanduser().resolve()) != game_path
        ):
            return

        selection = result.get("selection") or {
            "ok": False, "enabled": False,
            "binary_package_id": None, "setup_package_id": None,
            "message": "The ENB launch selection could not be inspected.",
        }
        self._enb_launch_selection = selection
        self._enb_active_package_ids = {
            "binaries": selection.get("binary_package_id") if selection.get("enabled") else None,
            "setups": selection.get("setup_package_id") if selection.get("enabled") else None,
        }

        launch_text = selection.get("message", "ENB launch selection unavailable.")
        legacy = selection.get("legacy", {})
        stale_legacy = [
            state for state in legacy.values()
            if state.get("status") == "stale_missing"
        ]
        if selection.get("ok") and stale_legacy:
            missing_count = sum(len(state.get("missing_files", [])) for state in stale_legacy)
            launch_text += (
                f" Older Wyrd deployment metadata is preserved; its {missing_count} recorded "
                "game file(s) are already absent and are ignored by the new launch selection."
            )
        self.enb_launch_status.setText(launch_text)
        self._set_enb_disable_enabled(bool(selection.get("can_disable")))

        for kind, prefix in (("binaries", "enb_binaries"), ("setups", "enb_setups")):
            status = getattr(self, f"{prefix}_status")
            combo = getattr(self, f"{prefix}_combo")
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("Not selected", None)
            inventory = result.get(kind, {})
            if not inventory.get("ok"):
                self._enb_manager_available[kind] = False
                self._enb_packages[kind] = []
                status.setText(inventory.get("message", "ENB library inspection failed safely."))
                combo.blockSignals(False)
                self._set_enb_controls_enabled(prefix, False)
                continue

            valid = [
                item for item in inventory.get("packages", [])
                if item.get("state") == "verified"
            ]
            selected_id = self._enb_active_package_ids[kind]
            self._enb_packages[kind] = valid
            self._enb_manager_available[kind] = bool(valid)
            invalid_count = len(inventory.get("packages", [])) - len(valid)
            for item in valid:
                suffix = "  ·  Used for launch" if item["package_id"] == selected_id else ""
                package_label = "Wrapper" if kind == "binaries" else (
                    "Saved profile" if item.get("package_type") == "profile" else "Preset"
                )
                combo.addItem(
                    f'{package_label} · {item["name"]}  ({item["file_count"]} files){suffix}',
                    item["package_id"],
                )
            if selected_id:
                match = combo.findData(selected_id)
                if match >= 0:
                    combo.setCurrentIndex(match)
            combo.blockSignals(False)

            details = f"{len(valid)} verified package(s)."
            if selected_id:
                selected = next((item for item in valid if item["package_id"] == selected_id), None)
                details += (
                    f" Used for Wyrd MO2 launches: {selected['name']}."
                    if selected else " The selected package is no longer present in the verified library."
                )
            else:
                details += " No package selected for launch."
            if invalid_count:
                details += f" {invalid_count} package(s) need attention and are unavailable."
            if not valid:
                details += " Import a user-supplied archive to begin."
            status.setText(details)
            self._set_enb_controls_enabled(prefix, bool(valid))

    def _release_enb_inventory_worker(self) -> None:
        worker = self.sender()
        if worker is None:
            worker = getattr(self, "_enb_inventory_worker", None)
        if worker is not None:
            if getattr(self, "_enb_inventory_worker", None) is worker:
                self._enb_inventory_worker = None
            worker.deleteLater()
        if getattr(self, "_enb_inventory_refresh_pending", False):
            self._enb_inventory_refresh_pending = False
            QTimer.singleShot(0, self.refresh_enb_manager_state)

    def _set_enb_disable_enabled(self, enabled: bool) -> None:
        worker = getattr(self, "_enb_operation_worker", None)
        busy = bool(worker is not None and worker.isRunning())
        button = getattr(self, "enb_disable_button", None)
        if button is not None:
            button.setEnabled(bool(enabled and not busy))

    def _set_enb_controls_enabled(self, prefix: str, available: bool) -> None:
        kind = prefix.removeprefix("enb_")
        game_found = bool(self.game_state.get("found") and self.game_state.get("game_dir"))
        selected_id = getattr(self, f"{prefix}_combo").currentData()
        selected = bool(selected_id)
        active_id = getattr(self, "_enb_active_package_ids", {}).get(kind)
        operation_worker = getattr(self, "_enb_operation_worker", None)
        busy = bool(operation_worker is not None and operation_worker.isRunning())
        available = bool(available and getattr(self, "_enb_manager_available", {}).get(kind, False))
        selection = getattr(self, "_enb_launch_selection", {"ok": False})
        selection_safe = bool(selection.get("ok"))
        use_button = getattr(self, f"{prefix}_apply_button")
        can_clear = active_id is not None and selected_id is None
        can_select = selected_id is not None and available
        use_button.setEnabled(
            game_found and selection_safe and selected_id != active_id
            and (can_select or can_clear) and not busy
        )
        use_button.setToolTip(
            "This package is already selected for Wyrd launches."
            if selected and selected_id == active_id else
            "Use this package in future Wyrd-managed MO2 launches. Skyrim's physical files are not changed."
        )
        getattr(self, f"{prefix}_delete_button").setEnabled(
            available and selected and selection_safe and selected_id != active_id and not busy
        )
        getattr(self, f"{prefix}_import_button").setEnabled(game_found and not busy)
        self._set_enb_disable_enabled(bool(selection.get("can_disable")))

    def _on_enb_package_selection_changed(self, kind: str) -> None:
        if kind not in {"binaries", "setups"}:
            return
        self._set_enb_controls_enabled(f"enb_{kind}", True)

    def _enb_operation_buttons(self) -> tuple[str, ...]:
        return (
            "enb_binaries_import_button", "enb_binaries_apply_button",
            "enb_binaries_delete_button", "enb_setups_import_button",
            "enb_setups_apply_button", "enb_setups_delete_button",
            "enb_disable_button",
        )

    def _start_enb_background_operation(
        self, title: str, operation, *, on_success=None, refresh_state: bool = True,
        lock_buttons: bool = True,
    ) -> None:
        worker = getattr(self, "_enb_operation_worker", None)
        if worker is not None and worker.isRunning():
            return
        if not self.game_state.get("found") or not self.game_state.get("game_dir"):
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before managing ENB archives.")
            return
        self._enb_operation_title = title
        self._enb_operation_on_success = on_success
        self._enb_operation_refresh_state = bool(refresh_state)
        if refresh_state:
            self._enb_inventory_generation = getattr(self, "_enb_inventory_generation", 0) + 1
            inventory_worker = getattr(self, "_enb_inventory_worker", None)
            if inventory_worker is not None and inventory_worker.isRunning():
                self._enb_inventory_refresh_pending = True
        if lock_buttons:
            for name in self._enb_operation_buttons():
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
        worker.completed.connect(self._complete_enb_background_operation)
        worker.finished.connect(self._release_enb_operation_worker)
        worker.start()

    def _update_enb_operation_progress(self, message: str) -> None:
        progress = getattr(self, "_enb_operation_progress_dialog", None)
        if progress is not None:
            progress.setLabelText(message)
        self.enb_binaries_status.setText(message)
        self.enb_setups_status.setText(message)

    def _complete_enb_background_operation(self, result: dict) -> None:
        progress = getattr(self, "_enb_operation_progress_dialog", None)
        self._enb_operation_progress_dialog = None
        if progress is not None:
            progress.close()
            progress.deleteLater()
        self._log(result.get("message", "ENB operation finished."))
        if getattr(self, "_enb_operation_refresh_state", True):
            QTimer.singleShot(0, self._refresh_enb_manager_state_after_operation)
        callback = getattr(self, "_enb_operation_on_success", None)
        self._enb_operation_on_success = None
        if result.get("ok"):
            if callable(callback):
                def invoke_callback_when_stopped() -> None:
                    active = getattr(self, "_enb_operation_worker", None)
                    if active is not None and active.isRunning():
                        QTimer.singleShot(0, invoke_callback_when_stopped)
                        return
                    callback(result)

                QTimer.singleShot(0, invoke_callback_when_stopped)
            else:
                QMessageBox.information(
                    self, getattr(self, "_enb_operation_title", "ENB"),
                    result.get("message", "ENB operation completed."),
                )
        else:
            QMessageBox.warning(
                self, f"{getattr(self, '_enb_operation_title', 'ENB')} blocked",
                result.get("message", "The ENB operation failed safely."),
            )

    def _refresh_enb_manager_state_after_operation(self) -> None:
        worker = getattr(self, "_enb_operation_worker", None)
        if worker is not None and worker.isRunning():
            QTimer.singleShot(25, self._refresh_enb_manager_state_after_operation)
            return
        try:
            self.refresh_enb_manager_state()
        except Exception as error:
            self._log(f"ENB status refresh failed: {error}")

    def _release_enb_operation_worker(self) -> None:
        worker = self.sender()
        if worker is None:
            worker = getattr(self, "_enb_operation_worker", None)
        if worker is not None:
            if getattr(self, "_enb_operation_worker", None) is worker:
                self._enb_operation_worker = None
            worker.deleteLater()
        if getattr(self, "_enb_inventory_refresh_pending", False):
            self._enb_inventory_refresh_pending = False
            QTimer.singleShot(0, self.refresh_enb_manager_state)

    def import_enb_archive_from_page(self, kind: str) -> None:
        if kind not in {"binaries", "setups"}:
            return
        if not self.game_state.get("found") or not self.game_state.get("game_dir"):
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before importing ENB archives.")
            return
        title = "ENB wrapper" if kind == "binaries" else "ENB preset"
        archive, _ = QFileDialog.getOpenFileName(
            self, f"Select user-supplied {title} archive", str(Path.home()),
            "ENB archives (*.zip *.7z *.rar);;All files (*)",
        )
        if not archive:
            return
        archive_path = Path(archive)

        def inspect_archive(progress):
            progress("Inspecting archive structure and file safety…")
            preview = inspect_enb_archive_for_manager(archive_path, kind)
            return {"ok": True, "message": "Archive inspection completed.", "preview": preview}

        self._start_enb_background_operation(
            f"Inspecting {title} archive",
            inspect_archive,
            on_success=lambda result: self._continue_enb_import_preview(
                kind, archive_path, result["preview"],
            ),
            refresh_state=False,
            lock_buttons=False,
        )

    def _continue_enb_import_preview(
        self, kind: str, archive: Path, preview: dict,
    ) -> None:
        browser = EnbArchiveBrowserDialog(preview, kind, self)
        if browser.exec() != QDialog.DialogCode.Accepted:
            return
        selection = browser.selection()
        selected_paths = selection["selected_paths"]
        destination_root = selection["destination_root"]
        if not selected_paths:
            return
        self._start_enb_background_operation(
            "Preparing selected ENB archive contents",
            lambda progress: run_with_progress(
                progress,
                "Rechecking selected archive entries and destination paths…",
                lambda: inspect_enb_archive_for_manager(
                    archive, kind,
                    selected_paths=selected_paths,
                    destination_root=destination_root,
                ),
            ),
            on_success=lambda result: self._show_enb_archive_import_confirmation(
                kind, archive, result,
            ),
            refresh_state=False,
            lock_buttons=False,
        )

    def _show_enb_archive_import_confirmation(
        self, kind: str, archive: Path, preview: dict,
    ) -> None:
        title = "ENB wrapper" if kind == "binaries" else "ENB preset"
        lines = [
            f"Archive: {preview['archive_name']}",
            f"Format: {preview['archive_format']}",
            f"Selected files: {preview['selected_count']}",
            f"Expanded size: {preview['selected_size'] / (1024 * 1024):.1f} MiB",
            "",
            "Files:",
        ]
        for path in preview["destinations"][:35]:
            lines.append(f"  • {path}")
        if len(preview["destinations"]) > 35:
            lines.append(f"  … and {len(preview['destinations']) - 35} more")
        if preview["ignored_files"]:
            lines.extend([
                "",
                f"{len(preview['ignored_files'])} other archive file(s) will not be imported.",
            ])
            if kind == "setups":
                lines.append("Wrapper DLLs are separate and must be imported through ENB Binaries.")
        if kind == "setups":
            lines.extend([
                "",
                "Note: enblocal.ini can contain machine-specific settings. Wyrd stores the archive unchanged; "
                "you can edit the INI in the virtual session and Wyrd will retain supported runtime changes.",
            ])
        lines.extend([
            "",
            "Wyrd will copy the selected files into its local library only. "
            "Nothing will be copied into Skyrim. Use for Launch is a separate selection for future Wyrd-managed MO2 launches.",
        ])
        answer = QMessageBox.question(
            self, f"Import {title} archive", "\n".join(lines),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            return
        component_name = (
            PurePosixPath(preview["destination_root"]).name
            if kind == "setups" and preview.get("destination_root")
            else archive.stem
        )
        operation = lambda progress: import_enb_archive(
            Path(game_path), archive, kind,
            display_name=component_name,
            selected_paths=preview["selected_files"],
            destination_root=preview.get("destination_root"),
            expected_archive_sha256=preview["archive_sha256"],
            progress_callback=progress,
        )
        self._start_enb_background_operation(f"Importing {title} archive", operation)

    def use_enb_package_for_launch(self, kind: str) -> None:
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        package_id = getattr(self, f"enb_{kind}_combo").currentData()
        if not game_path:
            return
        self._start_enb_background_operation(
            "Saving ENB launch selection",
            lambda progress: run_with_progress(
                progress,
                "Verifying the selected package and saving Wyrd's launch selection…",
                lambda: set_enb_launch_package(Path(game_path), kind, package_id),
            ),
        )

    def disable_enb_for_launch_from_page(self) -> None:
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        selection = getattr(self, "_enb_launch_selection", {})
        if not game_path or not selection.get("enabled"):
            return
        answer = QMessageBox.question(
            self, "Disable ENB for Wyrd launches",
            "Remove both ENB package selections from future Wyrd-managed MO2 launches?\n\n"
            "Imported archives and saved runtime configuration will remain in Wyrd's library. "
            "No Skyrim files, MO2 settings, or Steam prefix files will be changed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._start_enb_background_operation(
            "Disabling ENB for Wyrd launches",
            lambda progress: run_with_progress(
                progress,
                "Saving an ENB-disabled launch selection…",
                lambda: disable_enb_for_launch(Path(game_path)),
            ),
        )

    def delete_enb_package_from_page(self, kind: str) -> None:
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        package_id = getattr(self, f"enb_{kind}_combo").currentData()
        if not game_path or not package_id:
            return
        title = "ENB wrapper" if kind == "binaries" else "ENB preset"
        answer = QMessageBox.question(
            self, f"Remove {title}",
            "Remove this verified package from Wyrd's local library?\n\n"
            "This is allowed only when it is not selected for launch or protected by a legacy deployment record. "
            "No Skyrim files will be removed or changed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._start_enb_background_operation(
            f"Removing {title} from library",
            lambda progress: run_with_progress(
                progress,
                "Rechecking package integrity and launch ownership…",
                lambda: remove_enb_launch_package(Path(game_path), kind, package_id),
            ),
        )

    def delete_enb_binaries(self) -> None:
        self.delete_enb_package_from_page("binaries")

    def delete_enb_setup(self) -> None:
        self.delete_enb_package_from_page("setups")
