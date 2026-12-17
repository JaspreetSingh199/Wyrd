"""Central backup inventory and guarded restore/delete UI actions."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QThread, QTimer, Signal, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox, QTableWidgetItem

from backup_manager import (
    delete_enb_revision,
    delete_enb_state_archive,
    delete_displaced_catalog_backup,
    delete_manifest_backup,
    delete_mo2_ini_backup,
    delete_mo2_profile_modlist_backup,
    delete_mo2_profile_settings_backup,
    delete_orphaned_compiler_backup,
    delete_restored_catalog_backup,
    delete_wine_theme_registry_backup,
    discover_wyrd_backups,
    restore_mo2_profile_modlist_backup,
    restore_mo2_profile_settings_backup,
    game_backup_deletion_block_reason,
)
from content_catalog_recovery import restore_catalog
from depotdownloader import list_managed_jobs, write_job_record
from steam_manifest_patcher import restore_original_skyrim_manifest
from reshade_compiler import restore_previous_compiler
from registry_backup import create_registry_backup, delete_registry_backup, restore_registry_backup




class _BackupInventoryWorker(QThread):
    completed = Signal(dict)

    def __init__(self, game_path: Path | None, parent=None) -> None:
        super().__init__(parent)
        self.game_path = Path(game_path) if game_path else None

    def run(self) -> None:
        try:
            inventory = discover_wyrd_backups(self.game_path)
            result = {"ok": True, "inventory": inventory}
        except Exception as error:
            result = {"ok": False, "message": str(error)}
        self.completed.emit(result)


class BackupManagerWorkflowMixin:
    _BACKUP_TAB_KINDS = {
        "game": {"game"},
        "mo2": {"mo2_ini"},
        "mo2_profile": {"mo2_profile", "mo2_profile_settings"},
        "manifest": {"manifest"},
        "catalog": {"catalog", "catalog_displaced"},
        "reshade": {"compiler", "compiler_orphan"},
        "enb": {"enb_revision", "enb_state"},
        "registry": {"registry", "wine_theme_registry", "wine_decoration_registry", "wine_mo2_registry"},
    }

    def _select_backup_inventory_tab(self, index: int) -> None:
        tabs = getattr(self, "backup_inventory_tabs", None)
        if tabs is not None and tabs.widget(index) is not None:
            self._backup_active_table = tabs.widget(index)
            self._update_backup_manager_controls()

    def _selected_backup_item(self) -> dict | None:
        table = getattr(self, "_backup_active_table", None) or getattr(self, "backup_inventory_table", None)
        if table is None or table.currentRow() < 0:
            return None
        cell = table.item(table.currentRow(), 0)
        key = cell.data(Qt.ItemDataRole.UserRole) if cell is not None else None
        return getattr(self, "_backup_inventory_by_key", {}).get(key) if key else None

    @staticmethod
    def _format_backup_size(size: int) -> str:
        value = float(max(0, size))
        for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
            if value < 1024 or unit == "TiB":
                return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
            value /= 1024
        return f"{value:.1f} TiB"

    def refresh_backup_inventory(self) -> None:
        source = self.sender()
        if source is getattr(self, "version_backup_refresh_button", None):
            self._backup_active_table = getattr(self, "version_backup_inventory_table", None)
        elif source is getattr(self, "backup_refresh_button", None):
            tabs = getattr(self, "backup_inventory_tabs", None)
            if tabs is not None:
                self._backup_active_table = tabs.currentWidget()
        table = getattr(self, "backup_inventory_table", None)
        if table is None:
            return
        active_worker = getattr(self, "_backup_inventory_worker", None)
        if active_worker is not None and active_worker.isRunning():
            self._backup_inventory_refresh_pending = True
            self.backup_inventory_status.setText(
                "A backup scan is already running. Another refresh is queued."
            )
            return

        selected = self._selected_backup_item()
        self._backup_inventory_selected_key = (
            f"{selected['kind']}:{selected['path']}" if selected else None
        )
        game_path = self.game_state.get("game_dir") if self.game_state.get("found") else None
        worker = _BackupInventoryWorker(Path(game_path) if game_path else None, self)
        self._backup_inventory_worker = worker
        self._backup_inventory_refresh_pending = False
        for candidate in (
            *getattr(self, "backup_inventory_tables", {}).values(),
            getattr(self, "version_backup_inventory_table", None),
        ):
            if candidate is not None:
                candidate.setEnabled(False)
        self.backup_refresh_button.setEnabled(False)
        self.backup_open_button.setEnabled(False)
        self.backup_restore_button.setEnabled(False)
        self.backup_delete_button.setEnabled(False)
        for name in ("version_backup_refresh_button", "version_backup_open_button",
                     "version_backup_restore_button", "version_backup_delete_button"):
            button = getattr(self, name, None)
            if button is not None:
                button.setEnabled(False)
        self.backup_inventory_status.setText(
            "Scanning Wyrd recovery folders and calculating backup sizes…"
        )
        worker.completed.connect(self._on_backup_inventory_scan_completed)
        worker.finished.connect(lambda current=worker: self._on_backup_inventory_scan_finished(current))
        worker.start()

    def _on_backup_inventory_scan_completed(self, result: dict) -> None:
        tables = dict(getattr(self, "backup_inventory_tables", {}))
        version_table = getattr(self, "version_backup_inventory_table", None)
        if not result.get("ok"):
            self._backup_inventory_by_key = {}
            for table in tables.values():
                table.setRowCount(0)
            message = f"Could not inspect Wyrd backup storage: {result.get('message', 'Unknown error')}"
            self.backup_inventory_status.setText(message)
            if hasattr(self, "version_backup_inventory_status"):
                self.version_backup_inventory_status.setText(message)
            return
        inventory = result.get("inventory", [])
        selected_key = getattr(self, "_backup_inventory_selected_key", None)
        self._backup_inventory_by_key = {}
        for category, table in tables.items():
            table.blockSignals(True)
            table.setRowCount(0)
        for record in inventory:
            key = f"{record['kind']}:{record['path']}"
            self._backup_inventory_by_key[key] = record
            categories = [
                name for name, kinds in self._BACKUP_TAB_KINDS.items()
                if record.get("kind") in kinds
            ]
            if not categories:
                continue
            modified = record.get("modified_at")
            try:
                modified_text = datetime.fromtimestamp(float(modified)).astimezone().strftime("%Y-%m-%d %H:%M")
            except (TypeError, ValueError, OSError, OverflowError):
                modified_text = "Unknown"
            values = [
                str(record.get("label", "Wyrd backup")),
                str(record.get("name", Path(record["path"]).name)),
                modified_text,
                self._format_backup_size(int(record.get("size_bytes", 0))),
                str(record.get("state", "Unknown")),
            ]
            for category in categories:
                table = tables.get(category)
                if table is None:
                    continue
                row = table.rowCount()
                table.insertRow(row)
                for column, value in enumerate(values):
                    cell = QTableWidgetItem(value)
                    cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    cell.setToolTip(str(record["path"]))
                    if column == 0:
                        cell.setData(Qt.ItemDataRole.UserRole, key)
                    table.setItem(row, column, cell)
                if key == selected_key:
                    table.selectRow(row)
            if record.get("kind") == "game" and version_table is not None:
                version_row = version_table.rowCount()
                version_table.insertRow(version_row)
                for column, value in enumerate(values):
                    cell = QTableWidgetItem(value)
                    cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    cell.setToolTip(str(record["path"]))
                    if column == 0:
                        cell.setData(Qt.ItemDataRole.UserRole, key)
                    version_table.setItem(version_row, column, cell)
                if key == selected_key:
                    version_table.selectRow(version_row)
        for table in tables.values():
            table.blockSignals(False)
        if version_table is not None:
            version_table.blockSignals(False)
        total = sum(int(item.get("size_bytes", 0)) for item in inventory)
        protected = sum(1 for item in inventory if not item.get("can_delete"))
        summary = (
            f"{len(inventory)} persistent recovery item(s) · "
            f"{self._format_backup_size(total)} total · "
            f"{protected} protected or requiring attention. "
            "Temporary rollback files are intentionally excluded while an operation is in progress."
            if inventory else "No Wyrd-managed persistent backups were found."
        )
        self.backup_inventory_status.setText(summary)
        if hasattr(self, "version_backup_inventory_status"):
            game_count = sum(1 for item in inventory if item.get("kind") == "game")
            game_total = sum(int(item.get("size_bytes", 0)) for item in inventory if item.get("kind") == "game")
            self.version_backup_inventory_status.setText(
                f"{game_count} Skyrim installation backup(s) · {self._format_backup_size(game_total)} total. "
                "Other recovery data is available in Maintenance."
                if game_count else
                "No Skyrim installation backups were found. Other recovery data is available in Maintenance."
            )

    def _on_backup_inventory_scan_finished(self, worker) -> None:
        if worker is not getattr(self, "_backup_inventory_worker", None):
            worker.deleteLater()
            return
        self._backup_inventory_worker = None
        worker.deleteLater()
        for table in (
            *getattr(self, "backup_inventory_tables", {}).values(),
            getattr(self, "version_backup_inventory_table", None),
        ):
            if table is not None:
                table.setEnabled(True)
        self.backup_refresh_button.setEnabled(True)
        if hasattr(self, "version_backup_refresh_button"):
            self.version_backup_refresh_button.setEnabled(True)
        self._update_backup_manager_controls()
        if getattr(self, "_backup_inventory_refresh_pending", False):
            self._backup_inventory_refresh_pending = False
            QTimer.singleShot(0, self.refresh_backup_inventory)

    def _update_backup_manager_controls(self) -> None:
        source = self.sender()
        if source is not None and hasattr(source, "currentRow"):
            self._backup_active_table = source
        item = self._selected_backup_item()
        state = (
            bool(item),
            bool(item and item.get("can_restore")),
            bool(item and item.get("can_delete")),
        )
        for prefix in ("backup", "version_backup"):
            for suffix, enabled in zip(("open", "restore", "delete"), state):
                button = getattr(self, f"{prefix}_{suffix}_button", None)
                if button is not None:
                    button.setEnabled(enabled)

    def open_selected_backup_folder(self) -> None:
        item = self._selected_backup_item()
        if not item:
            return
        path = Path(item.get("folder_path") or item["path"])
        if path.is_dir() and not path.is_symlink():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        else:
            QMessageBox.warning(self, "Backup folder unavailable", "The selected backup folder is missing or unsafe.")
            self.refresh_backup_inventory()

    def restore_selected_backup(self) -> None:
        item = self._selected_backup_item()
        if not item or not item.get("can_restore"):
            return
        kind = item["kind"]
        if kind == "game":
            block_reason = game_backup_deletion_block_reason(Path(item["path"]))
            if block_reason:
                QMessageBox.warning(self, "Skyrim backup is protected", block_reason)
                self.refresh_backup_inventory()
                return
            combo = getattr(self, "_downgrader_backup_combo", None)
            if combo is None:
                QMessageBox.warning(self, "Restore unavailable", "The Skyrim backup restore workflow is not available.")
                return
            index = combo.findData(item["path"])
            if index < 0:
                self._refresh_downgrader_backups()
                index = combo.findData(item["path"])
            if index < 0:
                QMessageBox.warning(self, "Backup unavailable", "This Skyrim backup is no longer in the verified restore inventory.")
                self.refresh_backup_inventory()
                return
            combo.setCurrentIndex(index)
            self._restore_skyrim_backup()
            return
        if kind == "mo2_profile":
            self._restore_mo2_profile_backup_item(item)
            return
        if kind == "mo2_profile_settings":
            self._restore_mo2_profile_settings_backup_item(item)
            return
        if kind == "manifest":
            self._restore_manifest_backup_item(item)
            return
        if kind == "catalog":
            self._restore_catalog_backup_item(item)
            return
        if kind == "compiler":
            self._restore_compiler_backup_item(item)
            return
        if kind == "registry":
            self._restore_registry_backup_item(item)
            return
        if kind in {"wine_theme_registry", "wine_decoration_registry", "wine_mo2_registry"}:
            self._restore_wine_theme_registry_item(item)
            return

    def _restore_wine_theme_registry_item(self, item: dict) -> None:
        if not self.game_state.get("found"):
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before restoring its Proton registry.")
            return
        if not self._require_backup_quiescence(
            "Close Steam, MO2 and Skyrim",
            "Steam, MO2 and Skyrim must be closed before restoring registry hives.",
        ):
            return
        operation = item.get("kind")
        descriptions = {
            "wine_theme_registry": "Restore the saved Wine title-bar colour registry snapshot?",
            "wine_decoration_registry": "Restore the saved Wine decoration registry snapshot?",
            "wine_mo2_registry": "Restore the saved MO2 Wine appearance registry snapshot?",
        }
        if operation not in descriptions:
            QMessageBox.warning(self, "Restore unavailable", "This Wine registry backup type is not recognized.")
            return
        answer = QMessageBox.warning(
            self, "Restore Wine registry snapshot",
            descriptions[operation] + "\\n\\nWyrd will create a separate safety copy of the current user.reg first. Only the selected registry snapshot is restored; game files and saves are not changed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            from proton_runtime import _steam_root_for_game
            from steam_prefix import steam_compat_prefix
            from wine_theme import revert_mo2_wine_appearance, revert_wyrd_theme
            game = Path(self.game_state["game_dir"])
            steam_root = _steam_root_for_game(game, Path.home())
            prefix_root = steam_compat_prefix(steam_root)
            if operation == "wine_mo2_registry":
                result = revert_mo2_wine_appearance(prefix_root, steam_root, backup_path=Path(item["path"]))
            else:
                result = revert_wyrd_theme(
                    prefix_root, steam_root,
                    decoration_only=(operation == "wine_decoration_registry"),
                    backup_path=Path(item["path"]),
                )
            if not result.get("ok"):
                raise RuntimeError(result.get("message", "Wine registry restore failed."))
        except Exception as error:
            QMessageBox.warning(self, "Wine registry restore failed", str(error))
            self.refresh_backup_inventory()
            return
        self._log(result.get("message", "Restored Wine registry snapshot."))
        QMessageBox.information(self, "Wine registry restored", result.get("message", "Wine registry restored."))
        self.refresh_backup_inventory()

    def create_registry_backup_from_manager(self) -> None:
        if not self.game_state.get("found"):
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before backing up its Proton registry.")
            return
        if not self._require_backup_quiescence(
            "Close Steam, MO2 and Skyrim",
            "Steam, MO2 and Skyrim must be closed before snapshotting registry hives.",
        ):
            return
        answer = QMessageBox.question(
            self, "Back up Skyrim Proton registry",
            "Create a verified backup of the existing Skyrim AppID 489830 Proton registry hives (user.reg, system.reg and userdef.reg when present)?\n\n"
            "The live prefix will only be read. No registry values, game files or saves will be changed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = create_registry_backup(Path(self.game_state["game_dir"]))
        except Exception as error:
            QMessageBox.warning(self, "Registry backup failed", str(error))
            self.refresh_backup_inventory()
            return
        self._log(f"Created Skyrim Proton registry backup: {result['path']}")
        QMessageBox.information(self, "Registry backup created", result.get("message", "Registry backup created.") + "\\n" + result["path"])
        self.refresh_backup_inventory()

    def _restore_registry_backup_item(self, item: dict) -> None:
        if not self.game_state.get("found"):
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before restoring its Proton registry.")
            return
        if not self._require_backup_quiescence(
            "Close Steam, MO2 and Skyrim",
            "Steam, MO2 and Skyrim must be closed before restoring registry hives.",
        ):
            return
        answer = QMessageBox.warning(
            self, "Restore Skyrim Proton registry?",
            "Restore the selected verified registry snapshot into the existing AppID 489830 prefix?\n\n"
            "Wyrd will first create a separate safety snapshot of the current registry. This replaces only the registry hive files included in the selected backup; it does not reset the prefix or touch saves/game files.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = restore_registry_backup(Path(self.game_state["game_dir"]), Path(item["path"]))
        except Exception as error:
            QMessageBox.warning(self, "Registry restore failed", str(error))
            self.refresh_backup_inventory()
            return
        self._log(result.get("message", "Restored Skyrim Proton registry snapshot."))
        QMessageBox.information(self, "Registry restored", result.get("message", "Registry restored."))
        self.refresh_backup_inventory()

    def _restore_compiler_backup_item(self, item: dict) -> None:
        if not self.game_state.get("found"):
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before restoring its previous compiler.")
            return
        if not self._require_backup_quiescence(
            "Close Steam, MO2 and Skyrim",
            "Steam, MO2 and Skyrim must be closed before restoring the previous compiler.",
        ):
            return
        answer = QMessageBox.warning(
            self, "Restore previous D3DCompiler",
            "Restore the exact previous d3dcompiler_47.dll file or symlink into Skyrim's existing AppID 489830 Proton prefix? "
            "Wyrd verifies that the currently installed compiler is still the one it owns. No other prefix files are changed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        result = restore_previous_compiler(Path(self.game_state["game_dir"]))
        if not result.get("ok"):
            QMessageBox.warning(self, "Compiler restore failed", result.get("message", "The previous compiler could not be restored."))
        else:
            self._log("Restored the previous D3DCompiler from Wyrd's ReShade maintenance backup.")
            QMessageBox.information(self, "Previous compiler restored", result.get("message", "Previous compiler restored."))
            self.refresh_reshade_maintenance_panel()
        self.refresh_backup_inventory()

    def _require_backup_quiescence(self, title: str, detail: str) -> bool:
        from downgrade_preflight import inspect_downgrade_quiescence
        state = inspect_downgrade_quiescence()
        if state.get("ok"):
            return True
        QMessageBox.warning(
            self, title,
            state.get("message", detail),
        )
        return False

    def _restore_manifest_backup_item(self, item: dict) -> None:
        if not self.game_state.get("found"):
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before restoring its Steam manifest.")
            return
        if not self._require_backup_quiescence(
            "Close Steam, MO2 and Skyrim",
            "Steam, MO2 and Skyrim must be closed before restoring the Steam manifest.",
        ):
            return
        backup = Path(item["path"])
        answer = QMessageBox.warning(
            self, "Restore original Steam manifest",
            "Restore the exact original appmanifest_489830.acf bytes and original file permissions?\n\n"
            "Steam may then detect that the installed game differs from the original manifest and offer or schedule an update. "
            "The backup will be retained.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = restore_original_skyrim_manifest(Path(self.game_state["game_dir"]), backup)
        except Exception as error:
            QMessageBox.warning(self, "Manifest restore failed", str(error))
            self.refresh_backup_inventory()
            return

        errors = []
        restored_manifest = (
            Path(self.game_state["game_dir"]).expanduser().resolve(strict=True)
            .parent.parent / "appmanifest_489830.acf"
        )
        try:
            jobs = list_managed_jobs()
        except Exception as error:
            jobs = []
            errors.append(str(error))
        for job in jobs:
            record = job.get("record") if isinstance(job, dict) else None
            protection = record.get("steam_manifest_protection") if isinstance(record, dict) else None
            if not isinstance(protection, dict) or not protection.get("active"):
                continue
            try:
                recorded_manifest = Path(str(protection.get("manifest_path", ""))).expanduser()
                same_manifest = bool(
                    protection.get("manifest_path")
                    and recorded_manifest.resolve(strict=False) == restored_manifest.resolve(strict=False)
                )
            except (OSError, RuntimeError, ValueError):
                same_manifest = False
            if not same_manifest:
                continue
            # Restoring any original ACF for this live path ends update protection
            # for that path, even if another saved job references a different copy.
            protection["active"] = False
            protection["restored_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
            protection["restored_from_backup"] = str(backup)
            try:
                write_job_record(Path(job["job_directory"]), record)
                current_job = getattr(self, "_downgrade_job_directory", None)
                if current_job and Path(current_job).resolve(strict=False) == Path(job["job_directory"]).resolve(strict=False):
                    self._downgrade_job_record = record
            except (OSError, RuntimeError, ValueError) as error:
                errors.append(str(error))

        self._log("Restored the original Skyrim Steam appmanifest from the central backup manager.")
        QMessageBox.information(
            self, "Original manifest restored",
            result.get("message", "Original Steam manifest restored.")
            + ("\n\nThe file was restored, but one or more Wyrd job records could not be updated:\n" + "\n".join(errors) if errors else ""),
        )
        self.refresh_backup_inventory()

    def _restore_catalog_backup_item(self, item: dict) -> None:
        if not self._require_backup_quiescence(
            "Close Steam, MO2 and Skyrim",
            "Steam, MO2 and Skyrim must be closed before restoring ContentCatalog.",
        ):
            return
        answer = QMessageBox.warning(
            self, "Restore original ContentCatalog",
            "Restore the exact original ContentCatalog.txt and verify its SHA-256?\n"
            "Any regenerated ContentCatalog.txt will be preserved separately in Wyrd recovery storage.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = restore_catalog(Path(item["path"]))
        except Exception as error:
            QMessageBox.warning(self, "ContentCatalog restore failed", str(error))
            self.refresh_backup_inventory()
            return
        self._log("Restored ContentCatalog from the central backup manager.")
        QMessageBox.information(self, "ContentCatalog restored", result.get("message", "Original ContentCatalog restored."))
        self.refresh_backup_inventory()

    def delete_selected_backup(self) -> None:
        item = self._selected_backup_item()
        if not item or not item.get("can_delete"):
            return
        kind = item["kind"]
        if kind == "game":
            combo = getattr(self, "_downgrader_backup_combo", None)
            if combo is None:
                QMessageBox.warning(self, "Delete unavailable", "The Skyrim backup cleanup workflow is not available.")
                return
            index = combo.findData(item["path"])
            if index < 0:
                self._refresh_downgrader_backups()
                index = combo.findData(item["path"])
            if index < 0:
                QMessageBox.warning(self, "Backup unavailable", "This Skyrim backup is no longer in the verified inventory.")
                self.refresh_backup_inventory()
                return
            combo.setCurrentIndex(index)
            self._delete_selected_skyrim_backup()
            self.refresh_backup_inventory()
            return
        if kind == "manifest":
            self._delete_manifest_backup_item(item)
            return
        if kind == "catalog":
            self._delete_catalog_backup_item(item)
            return
        if kind == "catalog_displaced":
            self._delete_displaced_catalog_backup(item)
            return
        if kind == "compiler_orphan":
            self._delete_orphaned_compiler_backup(item)
            return
        if kind == "enb_revision":
            self._delete_enb_revision_backup(item)
            return
        if kind == "enb_state":
            self._delete_enb_state_archive(item)
            return
        if kind == "mo2_profile":
            self._delete_mo2_profile_backup_item(item)
            return
        if kind == "mo2_profile_settings":
            self._delete_mo2_profile_settings_backup_item(item)
            return
        if kind == "mo2_ini":
            self._delete_mo2_ini_backup_item(item)
            return
        if kind == "registry":
            self._delete_registry_backup_item(item)
            return
        if kind in {"wine_theme_registry", "wine_decoration_registry", "wine_mo2_registry"}:
            self._delete_wine_theme_registry_backup_item(item)
            return




    def _restore_mo2_profile_settings_backup_item(self, item: dict) -> None:
        if not self.game_state.get("found"):
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before restoring MO2 profile settings.")
            return
        if not self._require_backup_quiescence(
            "Close Steam, MO2 and Skyrim",
            "Steam, MO2 and Skyrim must be closed before restoring MO2 profile settings.",
        ):
            return
        answer = QMessageBox.warning(
            self, "Restore MO2 profile settings?",
            f"Restore this verified profile settings.ini backup?\n\n{item['name']}\n\n"
            "If settings.ini currently exists, Wyrd will preserve its exact bytes as another verified recovery copy first. "
            "Only this profile's settings.ini is replaced; modlist.txt, other profiles, game files and saves are untouched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = restore_mo2_profile_settings_backup(
                Path(self.game_state["game_dir"]), Path(item["path"])
            )
        except Exception as error:
            QMessageBox.warning(self, "MO2 profile settings restore refused", str(error))
            self.refresh_backup_inventory()
            return
        self._log(
            f"Restored MO2 profile settings.ini. Safety backup: "
            f"{result.get('safety_backup') or 'no prior settings.ini existed'}"
        )
        QMessageBox.information(
            self, "MO2 profile settings restored",
            f"Restored {result['restored_path']}\n"
            f"Safety backup: {result.get('safety_backup') or 'No prior settings.ini existed'}",
        )
        self.refresh_backup_inventory()

    def _delete_mo2_profile_settings_backup_item(self, item: dict) -> None:
        if not self.game_state.get("found"):
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before deleting MO2 profile settings backups.")
            return
        if not self._require_backup_quiescence(
            "Close Steam, MO2 and Skyrim",
            "Steam, MO2 and Skyrim must be closed before deleting MO2 profile settings backups.",
        ):
            return
        answer = QMessageBox.warning(
            self, "Delete MO2 profile settings backup?",
            f"Permanently delete this verified profile settings.ini backup?\n\n{item['name']}\n\n"
            "Only the selected recovery copy is removed. The live settings.ini and other profile files are untouched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = delete_mo2_profile_settings_backup(
                Path(self.game_state["game_dir"]), Path(item["path"])
            )
        except Exception as error:
            QMessageBox.warning(self, "MO2 profile settings backup deletion refused", str(error))
            self.refresh_backup_inventory()
            return
        self._log(f"Deleted MO2 profile settings backup: {Path(result['removed_path']).name}")
        self.refresh_backup_inventory()

    def _restore_mo2_profile_backup_item(self, item: dict) -> None:
        if not self.game_state.get("found"):
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before restoring an MO2 profile backup.")
            return
        if not self._require_backup_quiescence(
            "Close Steam, MO2 and Skyrim",
            "Steam, MO2 and Skyrim must be closed before restoring an MO2 profile modlist.",
        ):
            return
        answer = QMessageBox.warning(
            self, "Restore MO2 profile modlist?",
            f"Restore this saved profile modlist?\\n\\n{item['name']}\\n\\n"
            "Wyrd will first preserve the current modlist as another Backup Manager entry. "
            "Only this profile's modlist.txt is replaced; other profiles and game files are untouched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = restore_mo2_profile_modlist_backup(
                Path(self.game_state["game_dir"]), Path(item["path"])
            )
        except Exception as error:
            QMessageBox.warning(self, "MO2 profile restore refused", str(error))
            self.refresh_backup_inventory()
            return
        self._log(f"Restored MO2 profile modlist; current state preserved at {result['safety_backup']}")
        QMessageBox.information(
            self, "MO2 profile restored",
            f"Restored {result['restored_path']}\\nSafety backup: {result['safety_backup']}",
        )
        self.refresh_backup_inventory()

    def _delete_mo2_profile_backup_item(self, item: dict) -> None:
        if not self.game_state.get("found"):
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before deleting an MO2 profile backup.")
            return
        if not self._require_backup_quiescence(
            "Close Steam, MO2 and Skyrim",
            "Steam, MO2 and Skyrim must be closed before deleting an MO2 profile backup.",
        ):
            return
        answer = QMessageBox.warning(
            self, "Delete MO2 profile backup?",
            f"Permanently delete this verified profile modlist backup?\\n\\n{item['name']}\\n\\n"
            "Only the selected Wyrd backup is removed. The live modlist and other profiles are untouched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = delete_mo2_profile_modlist_backup(
                Path(self.game_state["game_dir"]), Path(item["path"])
            )
        except Exception as error:
            QMessageBox.warning(self, "MO2 profile backup deletion refused", str(error))
            self.refresh_backup_inventory()
            return
        self._log(f"Deleted MO2 profile backup: {Path(result['removed_path']).name}")
        self.refresh_backup_inventory()

    def _delete_mo2_ini_backup_item(self, item: dict) -> None:
        if not self.game_state.get("found"):
            return
        answer = QMessageBox.warning(
            self, "Delete MO2 configuration backup?",
            f"Delete this verified MO2 INI recovery copy?\\n\\n{item['path']}\\n\\nOnly the selected backup is removed; live ModOrganizer.ini and profiles are untouched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = delete_mo2_ini_backup(Path(self.game_state["game_dir"]), Path(item["path"]))
        except Exception as error:
            QMessageBox.warning(self, "MO2 backup deletion refused", str(error))
            self.refresh_backup_inventory()
            return
        self._log(f"Deleted MO2 configuration backup: {Path(result['removed_path']).name}")
        self.refresh_backup_inventory()

    def _delete_registry_backup_item(self, item: dict) -> None:
        if not self.game_state.get("found"):
            return
        if not self._require_backup_quiescence(
            "Close Steam, MO2 and Skyrim",
            "Steam, MO2 and Skyrim must be closed before deleting registry recovery copies.",
        ):
            return
        answer = QMessageBox.warning(
            self, "Delete Proton registry backup?",
            f"Permanently delete this verified registry snapshot?\\n\\n{item['name']}\\n\\nOnly the selected Wyrd backup is removed; the live Proton registry and saves are untouched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = delete_registry_backup(Path(self.game_state["game_dir"]), Path(item["path"]))
        except Exception as error:
            QMessageBox.warning(self, "Registry backup deletion refused", str(error))
            self.refresh_backup_inventory()
            return
        self._log(f"Deleted Proton registry backup: {Path(result['removed_path']).name}")
        self.refresh_backup_inventory()

    def _delete_wine_theme_registry_backup_item(self, item: dict) -> None:
        if not self.game_state.get("found"):
            QMessageBox.warning(self, "Skyrim unavailable", "Detect Skyrim before deleting a Wine registry backup.")
            return
        answer = QMessageBox.warning(
            self, "Delete Wine registry backup?",
            f"Permanently delete this verified Wyrd recovery copy?\\n\\n{item['name']}\\n{item['path']}\\n\\n"
            "This removes only the selected backup file. The live user.reg, Proton prefix configuration, game files and saves are not changed. This backup will no longer be available for rollback.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = delete_wine_theme_registry_backup(
                Path(self.game_state["game_dir"]), Path(item["path"])
            )
        except Exception as error:
            QMessageBox.warning(self, "Wine registry backup deletion refused", str(error))
            self.refresh_backup_inventory()
            return
        self._log(f"Deleted Wine registry backup: {Path(result['removed_path']).name}")
        QMessageBox.information(
            self, "Backup deleted",
            f"Reclaimed {self._format_backup_size(result['reclaimed_bytes'])}.",
        )
        self.refresh_backup_inventory()

    def _delete_orphaned_compiler_backup(self, item: dict) -> None:
        answer = QMessageBox.warning(
            self, "Delete unreferenced compiler backup?",
            f"Delete this unreferenced ReShade compiler backup?\n\n{item['path']}\n\n"
            "Wyrd has confirmed that no current compiler rollback record points to this file.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = delete_orphaned_compiler_backup(Path(item["path"]))
        except Exception as error:
            QMessageBox.warning(self, "Compiler backup deletion refused", str(error))
            self.refresh_backup_inventory()
            return
        self._log(f"Deleted unreferenced ReShade compiler backup: {Path(result['removed_path']).name}")
        QMessageBox.information(self, "Backup deleted", f"Reclaimed {self._format_backup_size(result['reclaimed_bytes'])}.")
        self.refresh_backup_inventory()

    def _delete_enb_revision_backup(self, item: dict) -> None:
        if not self.game_state.get("found"):
            return
        answer = QMessageBox.warning(
            self, "Delete inactive ENB revision?",
            f"Delete this inactive ENB library revision?\n\n{item['name']}\n{item['path']}\n\n"
            "Only this verified inactive package is removed. The active wrapper, ENB profiles and Skyrim files are untouched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = delete_enb_revision(Path(self.game_state["game_dir"]), str(item["package_id"]))
        except Exception as error:
            QMessageBox.warning(self, "ENB revision deletion refused", str(error))
            self.refresh_backup_inventory()
            return
        self._log(result.get("message", "Removed inactive ENB revision."))
        self.refresh_enb_manager_state()
        self.refresh_backup_inventory()

    def _delete_enb_state_archive(self, item: dict) -> None:
        if not self.game_state.get("found"):
            return
        answer = QMessageBox.warning(
            self, "Delete archived ENB state?",
            f"Delete this archived corrupt ENB activation manifest?\n\n{item['path']}\n\n"
            "This archive is retained for inspection only; Wyrd cannot automatically restore it as valid state.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = delete_enb_state_archive(Path(self.game_state["game_dir"]), Path(item["path"]))
        except Exception as error:
            QMessageBox.warning(self, "ENB state archive deletion refused", str(error))
            self.refresh_backup_inventory()
            return
        self._log(f"Deleted ENB activation archive: {Path(result['removed_path']).name}")
        QMessageBox.information(self, "Backup deleted", f"Reclaimed {self._format_backup_size(result['reclaimed_bytes'])}.")
        self.refresh_backup_inventory()

    def _delete_manifest_backup_item(self, item: dict) -> None:
        answer = QMessageBox.warning(
            self, "Delete original manifest backup permanently?",
            f"Delete this verified original manifest backup?\n\n{item['path']}\n\n"
            "Active protection backups cannot be deleted. Steam's live appmanifest, installed Skyrim, "
            "other backups, prefix, saves and MO2 data will not be changed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = delete_manifest_backup(Path(self.game_state["game_dir"]), Path(item["path"]))
        except Exception as error:
            QMessageBox.warning(self, "Manifest backup deletion refused", str(error))
            self.refresh_backup_inventory()
            return
        self._log(f"Deleted Steam manifest backup: {Path(result['removed_path']).name}")
        QMessageBox.information(
            self, "Backup deleted",
            f"Deleted the manifest recovery copy. Reclaimed {self._format_backup_size(result['reclaimed_bytes'])}.",
        )
        self.refresh_backup_inventory()

    def _delete_displaced_catalog_backup(self, item: dict) -> None:
        answer = QMessageBox.warning(
            self, "Delete displaced ContentCatalog copy?",
            f"Delete this displaced regenerated ContentCatalog copy?\n\n{item['path']}\n\n"
            "This is not the original catalog backup; it is a regenerated catalog retained when the original was restored. "
            "Inspect it before deleting. The live ContentCatalog and original recovery backups are untouched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = delete_displaced_catalog_backup(Path(item["path"]))
        except Exception as error:
            QMessageBox.warning(self, "ContentCatalog copy deletion refused", str(error))
            self.refresh_backup_inventory()
            return
        self._log(f"Deleted displaced ContentCatalog copy: {Path(result['removed_path']).name}")
        QMessageBox.information(
            self, "Backup deleted",
            f"Deleted the displaced catalog copy. Reclaimed {self._format_backup_size(result['reclaimed_bytes'])}.",
        )
        self.refresh_backup_inventory()

    def _delete_catalog_backup_item(self, item: dict) -> None:
        answer = QMessageBox.warning(
            self, "Delete restored ContentCatalog backup?",
            f"Delete this ContentCatalog recovery transaction?\n\n{item['path']}\n\n"
            "Only transactions already marked restored and SHA-256 verified can be deleted. "
            "The live ContentCatalog.txt and any displaced regenerated catalog remain untouched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = delete_restored_catalog_backup(Path(item["path"]))
        except Exception as error:
            QMessageBox.warning(self, "ContentCatalog backup deletion refused", str(error))
            self.refresh_backup_inventory()
            return
        self._log(f"Deleted restored ContentCatalog recovery transaction: {Path(result['removed_path']).name}")
        QMessageBox.information(
            self, "Backup deleted",
            f"Deleted the restored ContentCatalog recovery copy. Reclaimed {self._format_backup_size(result['reclaimed_bytes'])}.",
        )
        self.refresh_backup_inventory()
