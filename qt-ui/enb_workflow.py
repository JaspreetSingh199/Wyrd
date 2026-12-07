"""Archive-based ENB binary and complete-setup management workflow."""
from __future__ import annotations

from pathlib import Path, PurePosixPath

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox, QProgressDialog

from enb_archive_browser import EnbArchiveBrowserDialog
from enb_apply_preview import EnbApplyPreviewDialog
from enb_profile_dialogs import EnbProfileBuilderDialog, EnbProfilePreviewDialog

from enb_manager import (
    apply_enb_package, clear_stale_enb_active_state, create_enb_profile,
    deactivate_enb_package, delete_enb_package, import_enb_archive,
    inspect_enb_archive_for_manager, preview_enb_profile, inspect_enb_manager,
    preview_enb_apply_plan,
)
from enb_workers import EnbOperationWorker, run_with_progress


class EnbWorkflowMixin:
    def refresh_enb_manager_state(self) -> None:
        """Inspect package and active-file hashes away from the GUI thread."""
        self._enb_inventory_generation = getattr(self, "_enb_inventory_generation", 0) + 1
        generation = self._enb_inventory_generation
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            self._enb_inventory_refresh_pending = False
            self._enb_active_package_ids = {"binaries": None, "setups": None}
            self._enb_active_states = {
                "binaries": {"status": "inactive"}, "setups": {"status": "inactive"},
            }
            self._enb_manager_available = {"binaries": False, "setups": False}
            self._enb_packages = {"binaries": [], "setups": []}
            for kind, prefix in (("binaries", "enb_binaries"), ("setups", "enb_setups")):
                combo = getattr(self, f"{prefix}_combo", None)
                status = getattr(self, f"{prefix}_status", None)
                if combo is not None:
                    combo.blockSignals(True)
                    combo.clear()
                    combo.blockSignals(False)
                if status is not None:
                    status.setText("Waiting for Skyrim detection. No files were inspected or changed.")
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
        self._enb_active_states = {
            "binaries": {"status": "checking"}, "setups": {"status": "checking"},
        }
        for prefix in ("enb_binaries", "enb_setups"):
            getattr(self, f"{prefix}_status").setText("Checking Wyrd-managed ENB files…")
            self._set_enb_controls_enabled(prefix, False)

        detected_game = Path(game_path)

        def inspect_inventory(progress):
            progress("Verifying saved ENB packages and active file hashes…")
            return {
                "ok": True,
                "game_path": str(detected_game.resolve()),
                "binaries": inspect_enb_manager(detected_game, "binaries"),
                "setups": inspect_enb_manager(detected_game, "setups"),
                "message": "ENB inventory refreshed.",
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
        for kind, prefix in (("binaries", "enb_binaries"), ("setups", "enb_setups")):
            status = getattr(self, f"{prefix}_status")
            combo = getattr(self, f"{prefix}_combo")
            combo.blockSignals(True)
            combo.clear()
            inventory = result.get(kind, {})
            if not inventory.get("ok"):
                self._enb_active_package_ids[kind] = None
                self._enb_active_states[kind] = inventory.get("active_state") or {
                    "status": "attention",
                    "message": inventory.get("message", "ENB inventory could not be verified."),
                }
                self._enb_manager_available[kind] = False
                self._enb_packages[kind] = []
                status.setText(inventory.get("message", "ENB inventory failed safely."))
                combo.blockSignals(False)
                self._set_enb_controls_enabled(prefix, False)
                continue
            active_state = inventory.get("active_state") or {
                "status": "active" if inventory.get("active_package_id") else "inactive",
            }
            self._enb_active_states[kind] = active_state
            active_id = (
                inventory.get("active_package_id")
                if active_state.get("status") == "active" else None
            )
            self._enb_active_package_ids[kind] = active_id
            valid = [item for item in inventory.get("packages", []) if item.get("state") == "verified"]
            self._enb_packages[kind] = valid
            self._enb_manager_available[kind] = bool(valid)
            invalid_count = len(inventory.get("packages", [])) - len(valid)
            for item in valid:
                suffix = "  ·  Active" if item["package_id"] == active_id else ""
                package_label = "Profile" if item.get("package_type") == "profile" else "Component"
                combo.addItem(
                    f'{package_label} · {item["name"]}  ({item["file_count"]} files){suffix}',
                    item["package_id"],
                )
            if active_id:
                match = combo.findData(active_id)
                if match >= 0:
                    combo.setCurrentIndex(match)
            combo.blockSignals(False)
            details = (
                f'{len(valid)} verified package(s); '
                f'{inventory.get("active_file_count", 0)} active file(s).'
            )
            if invalid_count:
                details += f" {invalid_count} package(s) need attention and are unavailable for actions."
            if active_state.get("status") not in {"inactive", "active"}:
                details += " " + active_state.get("message", "ENB active ownership needs attention.")
            if not valid:
                details += " Import a user-supplied ZIP, 7z or RAR archive to begin."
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

    def _set_enb_controls_enabled(self, prefix: str, available: bool) -> None:
        kind = prefix.removeprefix("enb_")
        game_found = bool(self.game_state.get("found") and self.game_state.get("game_dir"))
        selected_id = getattr(self, f"{prefix}_combo").currentData()
        selected = bool(selected_id)
        active_id = getattr(self, "_enb_active_package_ids", {}).get(kind)
        operation_worker = getattr(self, "_enb_operation_worker", None)
        busy = bool(operation_worker is not None and operation_worker.isRunning())
        available = bool(available and getattr(self, "_enb_manager_available", {}).get(kind, False))
        active_state = getattr(self, "_enb_active_states", {}).get(kind, {"status": "inactive"})
        ownership_ready = active_state.get("status") in {"inactive", "active"}
        getattr(self, f"{prefix}_import_button").setEnabled(game_found and not busy)
        apply_button = getattr(self, f"{prefix}_apply_button")
        already_active = selected and selected_id == active_id
        apply_button.setEnabled(available and ownership_ready and selected and not already_active and not busy)
        apply_button.setToolTip(
            "This package is already applied."
            if already_active else "Apply the selected ENB package."
        )
        getattr(self, f"{prefix}_delete_button").setEnabled(available and ownership_ready and selected and not busy)
        recover_button = getattr(self, f"{prefix}_recover_button", None)
        if recover_button is not None:
            recoverable = bool(active_state.get("recoverable"))
            recover_button.setVisible(recoverable)
            recover_button.setEnabled(recoverable and not busy)
            recover_button.setToolTip(
                "Archive and clear the stale active pointer. No Skyrim files or ENB backups will be deleted."
            )
        profile_button = getattr(self, "enb_setups_profile_button", None) if kind == "setups" else None
        if profile_button is not None:
            components = [
                item for item in getattr(self, "_enb_packages", {}).get("setups", [])
                if item.get("package_type", "component") != "profile"
            ]
            profile_button.setEnabled(game_found and bool(components) and not busy)

    def _on_enb_package_selection_changed(self, kind: str) -> None:
        if kind not in {"binaries", "setups"}:
            return
        prefix = f"enb_{kind}"
        available = getattr(self, "_enb_manager_available", {}).get(kind, False)
        self._set_enb_controls_enabled(prefix, available)

    def _enb_operation_buttons(self) -> tuple[str, ...]:
        return (
            "enb_binaries_import_button", "enb_binaries_apply_button",
            "enb_binaries_delete_button",
            "enb_setups_import_button", "enb_setups_profile_button",
            "enb_setups_apply_button", "enb_setups_delete_button",
            "enb_binaries_recover_button", "enb_setups_recover_button",
        )

    def _start_enb_background_operation(
        self, title: str, operation, *, on_success=None, refresh_state: bool = True,
        lock_buttons: bool = True,
    ) -> None:
        worker = getattr(self, "_enb_operation_worker", None)
        if worker is not None and worker.isRunning():
            return
        if not self.game_state.get("found") or not self.game_state.get("game_dir"):
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before managing ENB files.")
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
            # Wait until the filesystem transaction's worker has returned.
            # Scanning while it is still completing can leave stale UI state.
            QTimer.singleShot(0, self._refresh_enb_manager_state_after_operation)
        callback = getattr(self, "_enb_operation_on_success", None)
        self._enb_operation_on_success = None
        if result.get("ok"):
            if callable(callback):
                # A completion signal can be delivered just before QThread has
                # fully returned from run(). Defer chained operations until
                # the previous thread has stopped.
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
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before importing ENB archives.")
            return
        title = "Manage ENB File" if kind == "binaries" else "Manage ENBs"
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
            return {
                "ok": True, "message": "Archive inspection completed.",
                "preview": preview,
            }

        self._start_enb_background_operation(
            "Inspecting ENB archive",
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
        title = "Manage ENB File" if kind == "binaries" else "Manage ENBs"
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
                lines.append("DLL files are kept separate and must be imported through Manage ENB File.")
        compression_warnings = preview.get("compression_warnings", [])
        if compression_warnings:
            lines.extend([
                "",
                f"Compression warning: {len(compression_warnings)} selected file(s) have a high ratio. "
                "This is not an automatic rejection; hard expanded-size limits and streamed extraction "
                "checks remain enabled.",
            ])
            for warning in compression_warnings[:8]:
                ratio = warning.get("ratio")
                ratio_text = f"{ratio:.0f}:1" if ratio is not None else "unknown ratio"
                lines.append(
                    f"  • {warning['path']} ({ratio_text}; "
                    f"{warning['expanded_size'] / (1024 * 1024):.1f} MiB expanded)"
                )
        lines.extend([
            "",
            "Wyrd will copy the selected opaque files into its ENB library only. "
            "Nothing will be written to Skyrim until you separately choose Apply.",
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
        self._start_enb_background_operation(
            f"Importing {title} archive", operation,
        )

    def _apply_enb_package(self, kind: str, *, package_id: str | None = None) -> None:
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        package_id = package_id or getattr(self, f"enb_{kind}_combo").currentData()
        if not game_path or not package_id:
            return

        def inspect_plan(progress):
            progress("Verifying package integrity and destination ownership…")
            plan = preview_enb_apply_plan(Path(game_path), kind, package_id)
            return {"ok": True, "message": "ENB Apply plan checked.", "plan": plan}

        self._start_enb_background_operation(
            "Checking ENB Apply plan",
            inspect_plan,
            on_success=lambda result: self._confirm_enb_apply_plan(
                Path(game_path), kind, package_id, result["plan"],
            ),
            refresh_state=False,
            lock_buttons=False,
        )

    def _confirm_enb_apply_plan(
        self, game_path: Path, kind: str, package_id: str, plan: dict,
    ) -> None:
        if not plan.get("ok"):
            QMessageBox.warning(
                self, "ENB Apply blocked",
                plan.get("message", "The destination plan is unsafe.")
                + "\n\n" + "\n".join(plan.get("conflicts", [])[:12]),
            )
            return
        preview = EnbApplyPreviewDialog(game_path, plan, self)
        if preview.exec() != QDialog.DialogCode.Accepted:
            return
        self._start_enb_background_operation(
            "Applying ENB package",
            lambda progress: run_with_progress(
                progress,
                "Applying verified ENB files…",
                lambda: apply_enb_package(
                    game_path, kind, package_id,
                    adopt_generated_files=bool(plan.get("adoption_candidates")),
                ),
            ),
        )

    def create_enb_profile_from_page(self) -> None:
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        components = [
            item for item in getattr(self, "_enb_packages", {}).get("setups", [])
            if item.get("package_type", "component") != "profile"
        ]
        if not game_path or not components:
            QMessageBox.information(
                self, "No ENB components",
                "Import at least one ENB setup component before creating a profile.",
            )
            return
        builder = EnbProfileBuilderDialog(components, self)
        if builder.exec() != QDialog.DialogCode.Accepted:
            return
        request = builder.request()

        def inspect_profile(progress):
            progress("Resolving component files and checking collisions…")
            return {
                "ok": True, "message": "ENB profile composition preview is ready.",
                "plan": preview_enb_profile(
                    Path(game_path), request["name"], request["base_package_id"],
                    request["overlay_package_ids"],
                ),
            }

        self._start_enb_background_operation(
            "Previewing ENB profile composition",
            inspect_profile,
            on_success=lambda result: self._confirm_enb_profile_creation(
                Path(game_path), request, result["plan"],
            ),
            refresh_state=False,
        )

    def _confirm_enb_profile_creation(
        self, game_path: Path, request: dict, plan: dict,
    ) -> None:
        preview = EnbProfilePreviewDialog(plan, self)
        if preview.exec() != QDialog.DialogCode.Accepted:
            return
        self._start_enb_background_operation(
            "Creating saved ENB profile",
            lambda progress: run_with_progress(
                progress,
                "Copying verified component files into the composed profile…",
                lambda: create_enb_profile(
                    game_path, request["name"], request["base_package_id"],
                    request["overlay_package_ids"],
                ),
            ),
        )

    def clear_stale_enb_state_from_page(self, kind: str) -> None:
        if kind not in {"binaries", "setups"}:
            return
        state = getattr(self, "_enb_active_states", {}).get(kind, {})
        if state.get("status") != "stale_missing" or not state.get("recoverable"):
            QMessageBox.warning(
                self, "ENB recovery unavailable",
                state.get("message", "The active ENB state is not safe to clear."),
            )
            return
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_path:
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before recovering ENB state.")
            return
        answer = QMessageBox.question(
            self, "Clear stale ENB state",
            "Every file recorded by this Wyrd active-state entry is missing from the Skyrim folder.\n\n"
            "Wyrd will archive the old ownership record and clear only its active pointer. "
            "Imported packages, recovery snapshots, and original-config backups will be kept. "
            "No Skyrim files will be deleted or overwritten.\n\n"
            "The package will become inactive and can be applied again after recovery.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._start_enb_background_operation(
            "Recovering stale ENB state",
            lambda progress: run_with_progress(
                progress,
                "Rechecking missing ENB files and archiving the stale ownership record…",
                lambda: clear_stale_enb_active_state(Path(game_path), kind),
            ),
        )

    def apply_enb_binaries(self) -> None:
        self._apply_enb_package("binaries")

    def apply_enb_setup(self) -> None:
        self._apply_enb_package("setups")

    def delete_enb_package_from_page(self, kind: str) -> None:
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        package_id = getattr(self, f"enb_{kind}_combo").currentData()
        if not game_path or not package_id:
            return
        active = getattr(self, "_enb_active_package_ids", {}).get(kind) == package_id
        title = "Manage ENB File" if kind == "binaries" else "Manage ENBs"
        detail = (
            "This package is active. Wyrd will first deactivate its hash-verified files, "
            "then delete only this verified saved package."
            if active else
            "Wyrd will delete only this verified, inactive package from its local library."
        )
        answer = QMessageBox.question(
            self, f"Delete {title} package",
            f"{detail}\n\nAny files changed outside Wyrd will block the operation.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        def operation(progress):
            if active:
                progress("Deactivating the hash-verified active ENB set…")
                deactivate_enb_package(Path(game_path), kind)
            progress("Deleting the verified ENB package…")
            return delete_enb_package(Path(game_path), kind, package_id)

        self._start_enb_background_operation(f"Deleting {title} package", operation)

    def delete_enb_binaries(self) -> None:
        self.delete_enb_package_from_page("binaries")

    def delete_enb_setup(self) -> None:
        self.delete_enb_package_from_page("setups")
