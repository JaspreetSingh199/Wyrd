"""Qt workflow for verifying and running registered MO2 executables."""
from __future__ import annotations

import time
from pathlib import Path
import re

from PySide6.QtCore import QThread, Signal, Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QMessageBox, QPushButton, QProgressDialog, QTableWidgetItem, QWidget, QFrame, QToolButton, QLabel

from mo2_tool_integration import (
    detect_mo2_tool_processes, inspect_mo2_tool_entries, launch_mo2_tool,
    _extract_option_path,
)
from process_monitor import detect_mo2_processes, launch_process_status
from proton_runtime import _steam_root_for_game
from mo2_instances import _resolve_windows_path
from dotnet_runtime import ensure_dotnet_desktop_runtime
from mo2_executable_registration import register_mo2_executable, remove_mo2_executable
from mo2_profile_output import configure_executable_output_mod, rollback_executable_output_mod
from proton_window_manager import start_proton_tool_window_decoration_watch
from pandora_health import inspect_pandora_instance
from pandora_manager import (
    PANDORA_MOD_DIR, PANDORA_MARKER, PandoraInstallError, verify_pandora_package,
    install_pandora, remove_pandora, enable_pandora_in_selected_profile,
    rollback_pandora_profile_activation,
)




class _PandoraInstallWorker(QThread):
    """Prepare the Windows .NET prerequisite and Pandora package off the UI thread."""

    progress = Signal(str, int)
    completed = Signal(dict)

    def __init__(self, instance: dict, prefix: Path, proton: Path, game: Path, parent=None) -> None:
        super().__init__(parent)
        self.instance = dict(instance)
        self.prefix = Path(prefix)
        self.proton = Path(proton)
        self.game = Path(game)

    def run(self) -> None:
        try:
            steam_root = _steam_root_for_game(self.game, Path.home())
            runtime = ensure_dotnet_desktop_runtime(
                self.prefix, self.proton, steam_root,
                progress=lambda message, value: self.progress.emit(
                    message, max(0, min(18, int(value * 0.18)))
                ),
            )
            self.progress.emit(
                f".NET Desktop Runtime {runtime['version']} ready. Preparing Pandora…", 20
            )
            result = install_pandora(
                self.instance,
                progress_callback=lambda message, value: self.progress.emit(
                    message, 20 + max(0, min(75, int(value * 0.75)))
                ),
            )
            self.completed.emit({"ok": True, "installed": result, "dotnet": runtime})
        except Exception as error:
            self.completed.emit({"ok": False, "message": str(error)})


class Mo2ToolWorkflowMixin:
    """Keep generator execution separate from Skyrim's game-launch session."""

    def _selected_mo2_tools_instance(self) -> dict | None:
        combo = getattr(self, "mo2_tools_instance_combo", None)
        if combo is None or combo.currentData() is None:
            return None
        selected_path = str(combo.currentData())
        return next(
            (
                dict(item) for item in self.instance_state.get("skyrim_instances", [])
                if str(item.get("path") or "") == selected_path
            ),
            None,
        )

    def _mo2_tool_paths(self) -> tuple[Path | None, Path | None, Path | None, Path | None]:
        game_text = str(self.game_state.get("game_dir") or "")
        prefix_text = str(getattr(self.mo2_library_widget, "prefix_path", "") or "")
        install_text = str(getattr(self.mo2_library_widget, "install_path", "") or "")
        proton_text = str(self.proton_combo.currentData() or "")
        return tuple(
            Path(value).expanduser() if value else None
            for value in (prefix_text, install_text, game_text, proton_text)
        )

    def _refresh_mo2_tool_instance_picker(self) -> None:
        combo = getattr(self, "mo2_tools_instance_combo", None)
        if combo is None:
            return
        previous = combo.currentData()
        instances = list(self.instance_state.get("skyrim_instances", []))
        combo.blockSignals(True)
        combo.clear()
        for item in instances:
            name = str(item.get("name") or "Unnamed instance")
            profile = str(item.get("selected_profile") or "No verified profile")
            combo.addItem(f"{name}  ·  {profile}", str(item.get("path") or ""))
        if previous:
            index = combo.findData(previous)
            if index >= 0:
                combo.setCurrentIndex(index)
        combo.setEnabled(bool(instances))
        combo.blockSignals(False)
        self._update_mo2_tool_profile_label()
        self.refresh_mo2_tool_inventory()

    def _update_mo2_tool_profile_label(self) -> None:
        label = getattr(self, "mo2_tools_profile_label", None)
        if label is None:
            return
        instance = self._selected_mo2_tools_instance()
        if not instance:
            label.setText("No Skyrim MO2 instance selected.")
            return
        profile = instance.get("selected_profile") or "Not verified"
        label.setText(
            f"Selected profile: {profile}  ·  "
            f"{'verified' if instance.get('selected_profile_status') == 'verified' else 'not verified'}"
        )

    def refresh_mo2_tool_inventory(self) -> None:
        table = getattr(self, "mo2_tool_entries_table", None)
        if table is None:
            return
        table.setRowCount(0)
        self._update_mo2_tool_profile_label()
        instance = self._selected_mo2_tools_instance()
        if not instance:
            self.mo2_tools_context_status.setText(
                "Detect Skyrim and MO2, then select a discovered Skyrim instance."
            )
            self._set_mo2_tool_card_status([])
            return
        prefix, install, game, proton = self._mo2_tool_paths()
        missing = [
            name for name, value in (
                ("Skyrim prefix", prefix), ("MO2 installation", install),
                ("Skyrim directory", game), ("Proton runtime", proton),
            ) if value is None
        ]
        if missing:
            self.mo2_tools_context_status.setText(
                "Cannot verify tools: " + ", ".join(missing) + " is unavailable."
            )
            self._set_mo2_tool_card_status([])
            return
        result = inspect_mo2_tool_entries(instance, prefix, install, game)
        self._mo2_tool_inventory = result if result.get("ok") else None
        if not result.get("ok"):
            self.mo2_tools_context_status.setText(result.get("message", "MO2 tool verification failed."))
            self._set_mo2_tool_card_status([])
            return
        entries = result.get("entries", [])
        self.mo2_tools_context_status.setText(
            f"{result.get('message', '')}  MO2 settings were read only; nothing was changed."
        )
        self._set_mo2_tool_card_status(entries)
        active_session = bool(
            getattr(self, "_mo2_tool_session", None)
            and self._mo2_tool_session.get("state") in {"launching", "running"}
        )
        for entry in entries:
            row = table.rowCount()
            table.insertRow(row)
            tool_item = QTableWidgetItem(entry.get("tool_name", "Custom executable"))
            title_item = QTableWidgetItem(entry.get("title", ""))
            binary_item = QTableWidgetItem(Path(entry.get("binary", "")).name)
            binary_item.setToolTip(str(entry.get("binary", "")))
            warnings = "; ".join(entry.get("warnings") or [])
            state_text = entry.get("verification", "Unverified")
            if entry.get("reason"):
                state_text += " · " + entry["reason"]
            elif warnings:
                state_text += " · " + warnings
            state_item = QTableWidgetItem(state_text)
            state_item.setToolTip(
                (entry.get("reason") or "") +
                ("\n\n" + warnings if warnings else "") +
                ("\n\nRegistered binary: " + str(entry.get("binary", "")))
            )
            for column, item in enumerate((tool_item, title_item, binary_item, state_item)):
                table.setItem(row, column, item)
            action_widget = QWidget()
            action_layout = QHBoxLayout(action_widget)
            action_layout.setContentsMargins(4, 2, 4, 2)
            action_layout.setSpacing(6)
            run_button = self._make_mo2_tool_run_button(entry, disabled=active_session)
            action_layout.addWidget(run_button)
            if self._pandora_output_repairable(entry):
                repair_button = QPushButton("Repair output")
                repair_button.setToolTip(
                    "Create the missing dedicated Pandora Output folder inside this MO2 instance's Mods directory."
                )
                repair_button.setEnabled(not active_session)
                repair_button.clicked.connect(
                    lambda _checked=False, selected=dict(entry): self.repair_pandora_output_folder(selected)
                )
                action_layout.addWidget(repair_button)
            table.setCellWidget(row, 4, action_widget)
            table.setRowHeight(row, 42)
        if not entries:
            self.mo2_tools_context_status.setText(
                "No named Windows executables found. Register an .exe in this instance's MO2 Executables "
                "editor, then return here and select Refresh & Verify."
            )
        self._set_mo2_tool_controls_enabled(not active_session)

    def _pandora_output_repair_target(self, entry: dict):
        """Return only a missing, safe, top-level Pandora Output folder target."""
        if entry.get("tool_id") != "pandora":
            return None
        prefix, _install, game, _proton = self._mo2_tool_paths()
        instance = self._selected_mo2_tools_instance()
        if not prefix or not game or not instance:
            return None
        raw_output = _extract_option_path(str(entry.get("arguments") or ""), "-o")
        if not raw_output:
            return None
        mods_record = (instance.get("storage") or {}).get("mods") or {}
        if mods_record.get("status") != "available":
            return None
        mods_root = Path(str(mods_record.get("path") or "")).expanduser()
        try:
            if mods_root.is_symlink() or not mods_root.is_dir():
                return None
            mods_root = mods_root.resolve(strict=True)
            instance_root = Path(str(instance.get("path") or "")).expanduser()
            if instance_root.is_symlink() or not instance_root.is_dir():
                return None
            mods_root.relative_to(instance_root.resolve(strict=True))
            target = _resolve_windows_path(
                raw_output, prefix, game, allow_missing_leaf=True
            )
            if target is None or target.is_symlink():
                return None
            target = target.absolute()
            if target.parent.resolve(strict=True) != mods_root:
                return None
            if "output" not in target.name.casefold():
                return None
            if target.name.casefold() in {"overwrite", "pandora behaviour engine"}:
                return None
            if target.exists():
                return None
            return target
        except (OSError, ValueError, RuntimeError):
            return None

    def _pandora_output_repairable(self, entry: dict) -> bool:
        reason = str(entry.get("reason") or "").casefold()
        return (
            entry.get("tool_id") == "pandora"
            and "output folder" in reason
            and self._pandora_output_repair_target(entry) is not None
        )

    def repair_pandora_output_folder(self, entry: dict) -> None:
        """Explicitly recreate only the missing verified Pandora output folder."""
        target = self._pandora_output_repair_target(entry)
        if target is None:
            QMessageBox.warning(
                self, "Pandora Output",
                "Wyrd could not prove that the registered -o path is a missing, dedicated top-level folder inside this MO2 instance's Mods directory. Nothing was created.",
            )
            return
        if QMessageBox.question(
            self, "Repair Pandora Output",
            f"Create this missing folder?\n\n{target}\n\nNo existing files or folders will be changed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            target.mkdir()
        except FileExistsError:
            QMessageBox.information(self, "Pandora Output", "The output folder already exists. Refresh verification.")
        except OSError as error:
            QMessageBox.warning(self, "Pandora Output", f"Could not create the output folder: {error}")
            return
        else:
            self._log(f"Created missing Pandora output folder after explicit confirmation: {target}")
            QMessageBox.information(self, "Pandora Output", "Pandora Output folder created. Refreshing MO2 tool verification.")
        self.refresh_mo2_tool_inventory()

    def _set_mo2_tool_card_status(self, entries: list[dict]) -> None:
        cards = {
            "pandora": self.mo2_tool_pandora_state,
            "bodyslide": self.mo2_tool_bodyslide_state,
            "outfit_studio": self.mo2_tool_bodyslide_state,
            "texgen": self.mo2_tool_dyndolod_state,
            "dyndolod": self.mo2_tool_dyndolod_state,
        }
        counts: dict[str, list[dict]] = {key: [] for key in cards}
        for entry in entries:
            key = entry.get("tool_id")
            if key in counts:
                counts[key].append(entry)
        self.mo2_tool_pandora_state.setText(self._tool_count_text(counts["pandora"]))
        self.mo2_tool_bodyslide_state.setText(
            self._tool_count_text(counts["bodyslide"] + counts["outfit_studio"])
        )
        self.mo2_tool_dyndolod_state.setText(
            self._tool_count_text(counts["texgen"] + counts["dyndolod"])
        )


    def refresh_main_tool_health(self) -> None:
        """Render read-only tool health and expose repair only for failed checks."""
        layout = getattr(self, "main_tool_health_rows", None)
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        instances = list(self.instance_state.get("skyrim_instances", []))
        instance = instances[0] if instances else None
        prefix, install, game, _proton = self._mo2_tool_paths()
        if not instance or not prefix or not install or not game:
            self.main_tool_health_status.setText(
                "Select a detected Skyrim MO2 instance and complete the environment checks to inspect tools."
            )
            return
        result = inspect_mo2_tool_entries(instance, prefix, install, game)
        if not result.get("ok"):
            self.main_tool_health_status.setText(
                result.get("message", "MO2 tool health could not be verified.")
            )
            self._add_main_tool_health_row(
                "MO2 tool registrations", False, "Verification unavailable", "refresh"
            )
            return

        entries = result.get("entries", [])
        known = {}
        for entry in entries:
            tool_id = str(entry.get("tool_id") or "custom")
            known.setdefault(tool_id, []).append(entry)
        labels = {
            "pandora": "Pandora Behaviour Engine",
            "bodyslide": "BodySlide",
            "outfit_studio": "Outfit Studio",
            "texgen": "TexGen",
            "dyndolod": "DynDOLOD",
        }
        for tool_id, tool_entries in known.items():
            label = labels.get(tool_id, tool_entries[0].get("tool_name") or "Custom executable")
            passed = all(bool(item.get("run_allowed")) for item in tool_entries)
            detail = (
                f"{sum(bool(item.get('run_allowed')) for item in tool_entries)}/{len(tool_entries)} entries verified"
                if passed else next(
                    (str(item.get("reason") or "Executable verification failed")
                     for item in tool_entries if not item.get("run_allowed")),
                    "Executable verification failed",
                )
            )
            if tool_id == "pandora" and len(tool_entries) == 1:
                health = inspect_pandora_instance(instance, prefix, install, game)
                failed = [check for check in health.get("checks", []) if not check.get("ok")]
                passed = not failed
                detail = "Package, profile, registration and output routing verified" if passed else failed[0].get("detail", "Pandora needs attention")
            self._add_main_tool_health_row(label, passed, detail, tool_id)

        if not known:
            self._add_main_tool_health_row(
                "MO2 executable tools", True, "No registered generator tools", "refresh",
                show_repair=False,
            )
        self.main_tool_health_status.setText(
            "Read-only checks for the first discovered Skyrim MO2 instance. Repairs require confirmation."
        )

    def _add_main_tool_health_row(
        self, label: str, healthy: bool, detail: str, tool_id: str,
        *, show_repair: bool = True,
    ) -> None:
        row = QWidget(self.main_tool_health_panel)
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(2, 1, 2, 1)
        row_layout.setSpacing(8)
        dot = QLabel("●")
        dot.setStyleSheet("color: #54c58a;" if healthy else "color: #e16b6b;")
        dot.setToolTip("Verified healthy" if healthy else "Needs attention / could not verify")
        row_layout.addWidget(dot)
        name = QLabel(label)
        name.setObjectName("environmentHeading")
        row_layout.addWidget(name)
        status = QLabel(detail)
        status.setObjectName("muted")
        status.setWordWrap(True)
        row_layout.addWidget(status, 1)
        repair = QToolButton()
        repair.setText("🔧")
        repair.setCursor(Qt.CursorShape.PointingHandCursor)
        repair.setToolTip("Open the guarded repair workflow for " + label)
        repair.setAccessibleName("Repair " + label)
        repair.setVisible(bool(show_repair and not healthy))
        repair.clicked.connect(
            lambda _checked=False, selected=tool_id: self.open_main_tool_repair(selected)
        )
        row_layout.addWidget(repair)
        self.main_tool_health_rows.addWidget(row)

    def open_main_tool_repair(self, tool_id: str) -> None:
        """Route a failed tool to its existing, tool-specific recovery surface."""
        if tool_id == "pandora":
            self._select_page(5)
            self._refresh_mo2_tool_instance_picker()
            instances = list(self.instance_state.get("skyrim_instances", []))
            if instances:
                index = self.mo2_tools_instance_combo.findData(str(instances[0].get("path") or ""))
                if index >= 0:
                    self.mo2_tools_instance_combo.setCurrentIndex(index)
            self.troubleshoot_pandora_from_page()
            return
        if tool_id == "refresh":
            self.refresh_all()
            return
        self._select_page(5)
        self.mo2_tools_context_status.setText(
            "Review the failed tool in MO2 Tools. Wyrd will not rewrite its files automatically; "
            "use the tool's available manager or repair action after reviewing the verification details."
        )
        self.refresh_mo2_tool_inventory()

    @staticmethod
    def _tool_count_text(entries: list[dict]) -> str:
        if not entries:
            return "No matching MO2 executable registered"
        ready = sum(bool(item.get("run_allowed")) for item in entries)
        return f"{ready}/{len(entries)} executable(s) verified and ready"

    def _make_mo2_tool_run_button(self, entry: dict, disabled: bool = False):
        from PySide6.QtWidgets import QPushButton
        button = QPushButton("Run")
        button.setObjectName("secondaryAction" if not entry.get("run_allowed") else "primaryAction")
        button.setMinimumWidth(76)
        button.setEnabled(bool(entry.get("run_allowed")) and not disabled)
        tooltip = (
            "Run this registered executable through MO2's Run command and USVFS."
            if entry.get("run_allowed") else entry.get("reason") or "This entry is not verified."
        )
        warnings = "; ".join(entry.get("warnings") or [])
        if entry.get("run_allowed") and warnings:
            tooltip += "\n\nReview: " + warnings
        button.setToolTip(tooltip)
        button.setProperty("mo2ToolRunnable", bool(entry.get("run_allowed")))
        button.clicked.connect(
            lambda _checked=False, selected=dict(entry): self.run_mo2_tool_entry(selected)
        )
        return button

    def _mo2_host_path_to_windows(self, host_path: Path, prefix: Path) -> str | None:
        drives = prefix / "pfx/dosdevices"
        if not drives.is_dir() or drives.is_symlink():
            return None
        try:
            for mapping in sorted(drives.iterdir(), key=lambda item: item.name.casefold()):
                if not re.fullmatch(r"[a-zA-Z]:", mapping.name) or not mapping.is_symlink():
                    continue
                try:
                    root = mapping.resolve(strict=True)
                    relative = host_path.resolve(strict=True).relative_to(root)
                    return mapping.name[0].upper() + ":\\" + str(relative).replace("/", "\\")
                except (OSError, ValueError, RuntimeError):
                    continue
        except OSError:
            return None
        return None

    def add_mo2_tool_executable(self) -> None:
        instance = self._selected_mo2_tools_instance()
        if not instance:
            QMessageBox.warning(self, "MO2 Tools", "Select a discovered Skyrim MO2 instance first.")
            return
        prefix, _install, _game, _proton = self._mo2_tool_paths()
        if prefix is None:
            QMessageBox.warning(self, "MO2 Tools", "The selected Proton prefix is unavailable.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Add executable to selected MO2 instance")
        dialog.setMinimumWidth(520)
        form = QFormLayout(dialog)
        title_edit = QLineEdit()
        title_edit.setPlaceholderText("e.g. WyrdHi")
        binary_edit = QLineEdit()
        binary_edit.setPlaceholderText("Select a Windows .exe")
        browse = QPushButton("Browse…")
        def choose_binary():
            selected, _ = QFileDialog.getOpenFileName(dialog, "Select executable", "", "Windows executables (*.exe)")
            if selected:
                binary_edit.setText(selected)
                if not title_edit.text().strip():
                    title_edit.setText(Path(selected).stem)
                # Pandora's common MO2 setup uses Skyrim's Data directory as
                # its working directory. Keep this as an editable suggestion;
                # its dedicated -o output argument remains a separate setting.
                if not working_edit.text().strip() and Path(selected).stem.casefold().startswith("pandora"):
                    _prefix, _install, game, _proton = self._mo2_tool_paths()
                    data_directory = game / "Data" if game else None
                    if data_directory is not None and data_directory.is_dir() and not data_directory.is_symlink():
                        working_edit.setText(str(data_directory))
        browse.clicked.connect(choose_binary)
        binary_row = QHBoxLayout()
        binary_row.addWidget(binary_edit, 1)
        binary_row.addWidget(browse)
        arguments_edit = QLineEdit()
        arguments_edit.setPlaceholderText("Optional arguments")
        working_edit = QLineEdit()
        working_edit.setPlaceholderText("Optional working directory")
        working_browse = QPushButton("Browse…")
        def choose_working():
            selected = QFileDialog.getExistingDirectory(dialog, "Select working directory")
            if selected:
                working_edit.setText(selected)
        working_browse.clicked.connect(choose_working)
        working_row = QHBoxLayout()
        working_row.addWidget(working_edit, 1)
        working_row.addWidget(working_browse)
        form.addRow("MO2 title", title_edit)
        form.addRow("Executable", binary_row)
        form.addRow("Arguments", arguments_edit)
        form.addRow("Start in", working_row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        selected_binary = Path(binary_edit.text().strip()).expanduser()
        if selected_binary.is_symlink() or not selected_binary.is_file() or selected_binary.suffix.casefold() != ".exe":
            QMessageBox.warning(self, "MO2 Tools", "Select an existing regular .exe file. Symlinks are not accepted.")
            return
        binary_win = self._mo2_host_path_to_windows(selected_binary, prefix)
        if not binary_win:
            QMessageBox.warning(self, "MO2 Tools", "The executable is not inside a drive mapped by this Proton prefix.")
            return
        working_win = ""
        if working_edit.text().strip():
            working_path = Path(working_edit.text().strip()).expanduser()
            if working_path.is_symlink() or not working_path.is_dir():
                QMessageBox.warning(self, "MO2 Tools", "Start in must be an existing regular directory.")
                return
            working_win = self._mo2_host_path_to_windows(working_path, prefix) or ""
            if not working_win:
                QMessageBox.warning(self, "MO2 Tools", "Start in is not inside a drive mapped by this Proton prefix.")
                return
        result = register_mo2_executable(
            instance, prefix, title=title_edit.text(), binary=binary_win,
            arguments=arguments_edit.text(), working_directory=working_win,
        )
        if not result.get("ok"):
            QMessageBox.warning(self, "MO2 executable not added", result.get("message", "Registration failed."))
            self._log("MO2 executable registration refused: " + result.get("message", "Unknown error."))
            return
        self._log(result["message"] + f" Backup: {result.get('backup')}")
        QMessageBox.information(self, "MO2 executable added",
            result["message"] + "\nBackup: " + str(result.get("backup", "")) +
            "\n\nOpen MO2 for this instance to confirm the entry appears, then refresh Wyrd.")
        self.refresh_mo2_tool_inventory()


    def _pandora_instance_paths(self, instance: dict):
        instance_path = Path(str(instance.get("path") or "")).expanduser()
        storage = instance.get("storage") or {}
        mods_record = storage.get("mods") or {}
        mods_value = mods_record.get("path") if isinstance(mods_record, dict) else None
        mods_path = Path(str(mods_value)).expanduser() if mods_value else instance_path / "mods"
        if instance_path.is_symlink() or not instance_path.is_dir():
            raise PandoraInstallError("The selected MO2 instance directory is missing or unsafe.")
        if mods_path.is_symlink() or not mods_path.is_dir():
            raise PandoraInstallError("The selected MO2 Mods directory is missing or unsafe.")
        try:
            mods_path.resolve(strict=True).relative_to(instance_path.resolve(strict=True))
        except (OSError, ValueError, RuntimeError) as error:
            raise PandoraInstallError("The selected MO2 Mods directory is not safely inside this instance.") from error
        return instance_path, mods_path

    def _require_mo2_closed_for_pandora(self, prefix: Path) -> None:
        scan = detect_mo2_processes(prefix)
        if not scan.get("ok"):
            raise PandoraInstallError(scan.get("message", "Could not verify that MO2 is closed."))
        if scan.get("processes"):
            raise PandoraInstallError("Close MO2 before installing or removing Pandora. No files were changed.")

    def install_pandora_from_page(self) -> None:
        active = getattr(self, "_pandora_install_worker", None)
        if active is not None and active.isRunning():
            return
        instance = self._selected_mo2_tools_instance()
        if not instance:
            QMessageBox.warning(self, "Pandora", "Select a discovered Skyrim MO2 instance first.")
            return
        prefix, install, game, proton = self._mo2_tool_paths()
        if prefix is None or install is None or game is None or proton is None:
            QMessageBox.warning(self, "Pandora", "The selected Skyrim Proton environment is incomplete.")
            return
        if QMessageBox.question(
            self, "Install Pandora",
            "Check/install the required Microsoft .NET Desktop Runtime in this Skyrim Proton prefix, then download the pinned Pandora release and install it as a Wyrd-managed MO2 mod?\n\n"
            "MO2 must be closed. An existing Pandora Output mod will be preserved. No Linux-wide runtime or Skyrim game files will be changed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Yes,
        ) != QMessageBox.StandardButton.Yes:
            return

        output_path = None
        output_created = False
        try:
            self._require_mo2_closed_for_pandora(prefix)
            _instance_path, mods_path = self._pandora_instance_paths(instance)
            existing = inspect_mo2_tool_entries(instance, prefix, install, game)
            if not existing.get("ok"):
                raise PandoraInstallError(existing.get("message", "Could not verify the selected MO2 executable list."))
            if any(entry.get("tool_id") == "pandora" for entry in existing.get("entries", [])):
                raise PandoraInstallError("A Pandora executable is already registered in this MO2 instance.")
            output_path = mods_path / "Pandora Output"
            if output_path.is_symlink():
                raise PandoraInstallError("Pandora Output is a symlink; refusing to use it.")
            if output_path.exists() and not output_path.is_dir():
                raise PandoraInstallError("Pandora Output exists but is not a directory.")
            output_created = not output_path.exists()
            if output_created:
                output_path.mkdir()
        except Exception as error:
            self._log(f"Pandora installation refused: {error}")
            QMessageBox.warning(self, "Pandora installation failed", str(error))
            return

        progress = QProgressDialog("Preparing Pandora installation…", "", 0, 100, self)
        progress.setWindowTitle("Installing Pandora")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setCancelButton(None)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setValue(0)
        progress.show()

        worker = _PandoraInstallWorker({**instance, "mods": str(mods_path)}, prefix, proton, game, self)
        self._pandora_install_worker = worker
        self._pandora_install_progress = progress
        self._pandora_install_context = {
            "instance": instance, "prefix": prefix, "install": install,
            "game": game, "mods_path": mods_path, "output_path": output_path,
            "output_created": output_created,
        }
        worker.progress.connect(self._on_pandora_install_progress)
        worker.completed.connect(self._on_pandora_package_installed)
        worker.finished.connect(lambda current=worker: self._on_pandora_install_worker_finished(current))
        worker.start()

    def _on_pandora_install_progress(self, message: str, value: int) -> None:
        progress = getattr(self, "_pandora_install_progress", None)
        if progress is not None:
            progress.setLabelText(message)
            progress.setValue(max(0, min(100, int(value))))

    def _on_pandora_package_installed(self, result: dict) -> None:
        context = getattr(self, "_pandora_install_context", None)
        progress = getattr(self, "_pandora_install_progress", None)
        installed = result.get("installed") if result.get("ok") else None
        transaction = {
            "registered_binary": None,
            "output_setting": None,
            "profile_activation": None,
        }
        try:
            if not result.get("ok"):
                raise PandoraInstallError(result.get("message", "Pandora package installation failed."))
            if context is None or installed is None:
                raise PandoraInstallError("Pandora installation context was lost; refusing MO2 registration.")
            if progress is not None:
                progress.setLabelText("Mapping Pandora paths and registering the executable in MO2…")
                progress.setValue(96)
            prefix = context["prefix"]
            game = context["game"]
            output_path = context["output_path"]
            binary_win = self._mo2_host_path_to_windows(Path(installed["executable"]), prefix)
            output_win = self._mo2_host_path_to_windows(output_path, prefix)
            if not binary_win or not output_win:
                raise PandoraInstallError("Pandora executable or output folder is not reachable through a verified Proton drive mapping.")
            data_path = game / "Data"
            working_win = ""
            if data_path.is_dir() and not data_path.is_symlink():
                working_win = self._mo2_host_path_to_windows(data_path, prefix) or ""
            registered = register_mo2_executable(
                context["instance"], prefix, title="Pandora Behaviour Engine",
                binary=binary_win, arguments=f'-o "{output_win}"',
                working_directory=working_win,
            )
            if not registered.get("ok"):
                raise PandoraInstallError(registered.get("message", "Could not register Pandora in MO2."))
            transaction["registered_binary"] = binary_win

            output_setting = configure_executable_output_mod(
                context["instance"], prefix, title="Pandora Behaviour Engine",
                output_mod="Pandora Output", mods_root=context["mods_path"],
            )
            if not output_setting.get("ok"):
                raise PandoraInstallError(output_setting.get("message", "MO2 output setting failed."))
            if output_setting.get("changed"):
                transaction["output_setting"] = output_setting

            profile_activation = enable_pandora_in_selected_profile(context["instance"], prefix)
            if profile_activation.get("changed"):
                transaction["profile_activation"] = profile_activation
            self._log(
                "Enabled Wyrd - Pandora Behaviour Engine in selected MO2 profile "
                f"{context['instance'].get('selected_profile', 'selected')}. "
                f"Profile backup: {profile_activation.get('backup') or 'not needed'}"
            )
            archive_status = (
                "reused Wyrd's verified local download cache"
                if installed.get("archive_reused")
                else "downloaded and saved a verified archive in Wyrd's local cache"
            )
            self._log(
                f"Installed Pandora {installed['version']} as an MO2 mod and registered it; {archive_status}. "
                f"Archive: {installed.get('archive')}. MO2 INI backup: {registered.get('backup')}"
            )
            if progress is not None:
                progress.setLabelText("Pandora installed and registered successfully.")
                progress.setValue(100)
            QMessageBox.information(
                self, "Pandora installed",
                "Pandora is installed and registered in the selected MO2 instance.\n"
                f"Windows .NET Desktop Runtime: {result.get('dotnet', {}).get('version', 'verified')}.\n\n"
                "Wyrd - Pandora Behaviour Engine is enabled in the selected MO2 profile. "
                "MO2 routes generated files directly into Pandora Output for this profile. Enable Pandora Output separately when you want to use generated behaviours. "
                "Wyrd launches Pandora through MO2 so USVFS supplies the active mod view."
            )
            self.refresh_mo2_tool_inventory()
        except Exception as error:
            rollback_issues = []
            # Compensate in reverse order. Each step is independent so one
            # failed recovery never prevents later safe cleanup attempts.
            activation = transaction.get("profile_activation")
            if activation and activation.get("backup") and activation.get("written_sha256"):
                try:
                    restored = rollback_pandora_profile_activation(
                        context["instance"], context["prefix"],
                        backup_path=activation["backup"],
                        expected_sha256=activation["written_sha256"],
                    )
                    if not restored.get("ok"):
                        rollback_issues.append("Profile modlist: " + restored.get("message", "rollback failed"))
                    else:
                        self._log("Pandora transaction rollback: " + restored.get("message", "profile restored"))
                except Exception as rollback_error:
                    rollback_issues.append("Profile modlist: " + str(rollback_error))
            output_state = transaction.get("output_setting")
            if output_state:
                try:
                    restored = rollback_executable_output_mod(
                        context["instance"], context["prefix"],
                        expected_bytes=output_state["expected_bytes"],
                        original_bytes=output_state.get("original_bytes"),
                    )
                    if not restored.get("ok"):
                        rollback_issues.append("Profile output setting: " + restored.get("message", "rollback failed"))
                    else:
                        self._log("Pandora transaction rollback: " + restored.get("message", "output setting restored"))
                except Exception as rollback_error:
                    rollback_issues.append("Profile output setting: " + str(rollback_error))
            registered_binary = transaction.get("registered_binary")
            if registered_binary and context is not None:
                try:
                    removed = remove_mo2_executable(
                        context["instance"], context["prefix"],
                        title="Pandora Behaviour Engine", binary=registered_binary,
                    )
                    if not removed.get("ok"):
                        rollback_issues.append("MO2 executable registration: " + removed.get("message", "rollback failed"))
                    else:
                        self._log(
                            "Pandora transaction rollback: removed the exact executable registration. "
                            f"Recovery backup: {removed.get('backup') or 'not reported'}"
                        )
                except Exception as rollback_error:
                    rollback_issues.append("MO2 executable registration: " + str(rollback_error))
            if installed and not rollback_issues:
                try:
                    remove_pandora(Path(installed["mod_path"]).parent)
                    self._log(
                        "Pandora transaction rollback: removed the verified Wyrd-owned package; "
                        "Pandora Output was not touched."
                    )
                except Exception as cleanup_error:
                    rollback_issues.append("Managed Pandora package: " + str(cleanup_error))
            elif installed:
                # Keep the package if any MO2 compensation failed; this avoids
                # leaving a known-broken registration/profile pointing at a
                # package that Wyrd has just deleted.
                self._log("Pandora transaction rollback: retained the managed package because another rollback step needs attention.")
            if context and context.get("output_created") and not rollback_issues:
                try:
                    output_path = Path(context["output_path"])
                    if output_path.is_dir() and not output_path.is_symlink():
                        output_path.rmdir()  # succeeds only if still empty
                        self._log("Pandora transaction rollback: removed the empty output folder created by this install.")
                except OSError:
                    # Preserve it if another process/user has populated it.
                    self._log("Pandora transaction rollback: retained the newly created Pandora Output folder because it is no longer empty or could not be safely removed.")
            elif context and context.get("output_created") and rollback_issues:
                self._log("Pandora transaction rollback: retained Pandora Output because another rollback step needs attention.")
            detail = str(error)
            if rollback_issues:
                detail += "\n\nRollback needs attention:\n- " + "\n- ".join(rollback_issues)
            self._log(f"Pandora installation failed: {detail}")
            QMessageBox.warning(self, "Pandora installation failed", detail)
            self.refresh_mo2_tool_inventory()
        finally:
            if progress is not None:
                progress.close()
            self._pandora_install_context = None

    def _on_pandora_install_worker_finished(self, worker) -> None:
        if getattr(self, "_pandora_install_worker", None) is worker:
            self._pandora_install_worker = None
        progress = getattr(self, "_pandora_install_progress", None)
        if progress is not None and not progress.isVisible():
            self._pandora_install_progress = None



    def troubleshoot_pandora_from_page(self) -> None:
        """Diagnose Pandora and offer only bounded, explicitly confirmed repairs."""
        instance = self._selected_mo2_tools_instance()
        if not instance:
            QMessageBox.warning(self, "Pandora Repair Troubleshooter", "Select a discovered Skyrim MO2 instance first.")
            return
        prefix, install, game, _proton = self._mo2_tool_paths()
        if prefix is None or install is None or game is None:
            QMessageBox.warning(self, "Pandora Repair Troubleshooter", "The selected Skyrim MO2/Proton environment is incomplete.")
            return
        try:
            self._require_mo2_closed_for_pandora(prefix)
            _instance_path, mods_path = self._pandora_instance_paths(instance)
            mod_path = mods_path / PANDORA_MOD_DIR
            package = verify_pandora_package(mod_path)
            output_path = mods_path / "Pandora Output"
            if output_path.is_symlink() or (output_path.exists() and not output_path.is_dir()):
                raise PandoraInstallError("Pandora Output exists but is not a safe directory. Nothing was changed.")
            if not output_path.exists():
                if QMessageBox.question(
                    self, "Create Pandora Output",
                    f"The dedicated output folder is missing. Create only this empty folder?\n\n{output_path}\n\nNo existing data will be modified.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                ) != QMessageBox.StandardButton.Yes:
                    return
                output_path.mkdir()
            result = inspect_pandora_instance(instance, prefix, install, game)
            failed = [item for item in result["checks"] if not item["ok"]]
            if not failed:
                QMessageBox.information(
                    self, "Pandora Repair Troubleshooter",
                    "Pandora is healthy. Package integrity, selected-profile activation, MO2 executable registration and output routing all passed.",
                )
                self.refresh_mo2_tool_inventory()
                return
            profile_failure = next((item for item in failed if item["name"] == "Selected profile activation"), None)
            if profile_failure:
                if instance.get("selected_profile_status") != "verified":
                    raise PandoraInstallError("The selected MO2 profile is not verified. Select a verified profile in MO2/Wyrd and run the troubleshooter again.")
                if QMessageBox.question(
                    self, "Enable Pandora in profile",
                    "Pandora's package is intact, but it is not enabled in the selected profile. Enable only the Wyrd-managed Pandora mod? A byte-for-byte profile backup will be created.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                ) != QMessageBox.StandardButton.Yes:
                    return
                enable_pandora_in_selected_profile(instance, prefix)
                result = inspect_pandora_instance(instance, prefix, install, game)
            package_check = next((item for item in result["checks"] if item["name"] == "Package files and ownership"), None)
            if package_check and not package_check["ok"]:
                raise PandoraInstallError("Pandora package integrity failed. Wyrd will not rewrite MO2 registration for a damaged package. Preserve this folder and reinstall only after deciding how to recover it.\n\n" + package_check["detail"])
            registration = next((item for item in result["checks"] if item["name"] == "MO2 executable and output routing"), None)
            if registration and not registration["ok"]:
                if QMessageBox.question(
                    self, "Repair Pandora registration",
                    "The package and profile are verified, but MO2's Pandora registration or output routing needs repair. Rebuild only the reserved Pandora executable entry? Wyrd will back up ModOrganizer.ini first.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                ) == QMessageBox.StandardButton.Yes:
                    self.repair_pandora_registration_from_page()
            final = inspect_pandora_instance(instance, prefix, install, game)
            details = "\n".join(("✓ " if item["ok"] else "✗ ") + item["name"] + ": " + item["detail"] for item in final["checks"])
            QMessageBox.information(self, "Pandora troubleshooting result", details)
            self.refresh_mo2_tool_inventory()
        except Exception as error:
            self._log(f"Pandora troubleshooter: {error}")
            QMessageBox.warning(self, "Pandora Repair Troubleshooter", str(error))

    def repair_pandora_registration_from_page(self) -> None:
        """Repair Pandora's reserved MO2 executable entry without relying on parsing its broken path."""
        instance = self._selected_mo2_tools_instance()
        if not instance:
            QMessageBox.warning(self, "Pandora registration", "Select a discovered Skyrim MO2 instance first.")
            return
        prefix, install, game, _proton = self._mo2_tool_paths()
        if prefix is None or install is None or game is None:
            QMessageBox.warning(self, "Pandora registration", "The selected Skyrim MO2/Proton environment is incomplete.")
            return
        try:
            self._require_mo2_closed_for_pandora(prefix)
            _instance_path, mods_path = self._pandora_instance_paths(instance)
            mod_path = mods_path / PANDORA_MOD_DIR
            verified_package = verify_pandora_package(mod_path)
            executable = Path(verified_package["executable"])
            output_path = mods_path / "Pandora Output"
            if output_path.is_symlink() or not output_path.is_dir():
                raise PandoraInstallError("Pandora Output is missing or unsafe; nothing was changed.")
            binary_win = self._mo2_host_path_to_windows(executable, prefix)
            output_win = self._mo2_host_path_to_windows(output_path, prefix)
            data_path = game / "Data"
            working_win = self._mo2_host_path_to_windows(data_path, prefix) if data_path.is_dir() and not data_path.is_symlink() else ""
            if not binary_win or not output_win:
                raise PandoraInstallError("Pandora paths are not reachable through verified Proton drive mappings.")
            if QMessageBox.question(
                self, "Repair Pandora registration",
                "Rewrite only the reserved 'Pandora Behaviour Engine' executable entry using paths from Wyrd's verified installation?\n\n"
                f"Binary: {binary_win}\nStart in: {working_win or '(empty)'}\nOutput: {output_win}\n\n"
                "MO2 must be closed. A backup of ModOrganizer.ini will be created. Other executables, mods and generated files will be preserved.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            ) != QMessageBox.StandardButton.Yes:
                return
            removed = remove_mo2_executable(instance, prefix, title="Pandora Behaviour Engine", binary="")
            if not removed.get("ok") and "not found uniquely" not in removed.get("message", "").casefold():
                raise PandoraInstallError(removed.get("message", "Could not uniquely remove the reserved Pandora entry."))
            if not removed.get("ok"):
                self._log("No existing Pandora executable entry remained; creating the verified registration.")
            registered = register_mo2_executable(
                instance, prefix, title="Pandora Behaviour Engine",
                binary=binary_win, arguments=f'-o "{output_win}"',
                working_directory=working_win,
            )
            if not registered.get("ok"):
                raise PandoraInstallError(
                    "The old entry was removed but replacement failed: "
                    + registered.get("message", "unknown error")
                    + f". Original INI backup: {removed.get('backup')}"
                )
            output_result = configure_executable_output_mod(
                instance, prefix, title="Pandora Behaviour Engine",
                output_mod="Pandora Output", mods_root=mods_path,
            )
            if not output_result.get("ok"):
                raise PandoraInstallError(
                    "The executable paths were repaired, but MO2 output routing could not be verified: "
                    + output_result.get("message", "unknown error")
                    + f". INI backup: {registered.get('backup')}"
                )
            self._log(f"Repaired Pandora executable registration. INI backup: {registered.get('backup')}")
            QMessageBox.information(
                self, "Pandora registration repaired",
                "Pandora's Binary, Start in and -o paths were rebuilt from Wyrd's managed installation and saved using forward slashes. Refresh & Verify, then launch through MO2."
            )
            self.refresh_mo2_tool_inventory()
        except Exception as error:
            self._log(f"Pandora registration repair failed: {error}")
            QMessageBox.warning(self, "Pandora registration repair failed", str(error))

    def remove_pandora_from_page(self) -> None:
        instance = self._selected_mo2_tools_instance()
        if not instance:
            QMessageBox.warning(self, "Pandora", "Select a discovered Skyrim MO2 instance first.")
            return
        prefix, install, game, _proton = self._mo2_tool_paths()
        if prefix is None or install is None or game is None:
            QMessageBox.warning(self, "Pandora", "The selected Skyrim Proton environment is incomplete.")
            return
        if QMessageBox.question(
            self, "Remove Pandora",
            "Remove only Wyrd's managed Pandora mod and its exact MO2 executable registration?\n\n"
            "Pandora Output, generated files, other mods, Skyrim files and saves will be preserved.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            self._require_mo2_closed_for_pandora(prefix)
            _instance_path, mods_path = self._pandora_instance_paths(instance)
            mod_path = mods_path / PANDORA_MOD_DIR
            marker_path = mod_path / PANDORA_MARKER
            if mod_path.is_symlink() or marker_path.is_symlink() or not marker_path.is_file():
                raise PandoraInstallError("Wyrd's Pandora ownership marker was not found; refusing removal.")
            import json
            marker = json.loads(marker_path.read_text(encoding="utf-8"))
            relative_exe = Path(str(marker.get("executable") or ""))
            if relative_exe.is_absolute() or ".." in relative_exe.parts:
                raise PandoraInstallError("Pandora ownership marker contains an unsafe executable path.")
            executable = mod_path / relative_exe
            if executable.is_symlink() or not executable.is_file():
                raise PandoraInstallError("The managed Pandora executable is missing or unsafe.")
            binary_win = self._mo2_host_path_to_windows(executable, prefix)
            if not binary_win:
                raise PandoraInstallError("Pandora executable is not reachable through a verified Proton drive mapping.")
            inventory = inspect_mo2_tool_entries(instance, prefix, install, game)
            if not inventory.get("ok"):
                raise PandoraInstallError(inventory.get("message", "Could not verify the selected MO2 executable list."))
            # The earlier Wyrd release wrote Windows paths with unescaped
            # backslashes. Qt's QSettings parser consumed sequences such as
            # \\s and \\u, leaving a mangled path in MO2. The unique,
            # Wyrd-reserved title plus our intact ownership marker is the safe
            # recovery key for removing that legacy registration.
            matches = [
                entry for entry in inventory.get("entries", [])
                if entry.get("title", "").casefold() == "pandora behaviour engine"
            ]
            if len(matches) != 1:
                raise PandoraInstallError("The unique Wyrd Pandora executable registration was not found; nothing was removed.")
            entry = matches[0]
            removed = remove_mo2_executable(
                instance, prefix, title="Pandora Behaviour Engine", binary="",
            )
            if not removed.get("ok"):
                raise PandoraInstallError(removed.get("message", "Could not remove Pandora's MO2 registration."))
            try:
                result = remove_pandora(mods_path)
            except Exception:
                restore = register_mo2_executable(
                    instance, prefix, title="Pandora Behaviour Engine",
                    binary=binary_win,
                    arguments=str(entry.get("arguments") or ""),
                    working_directory=str(entry.get("working_directory") or ""),
                )
                if not restore.get("ok"):
                    self._log("CRITICAL: Pandora package removal failed and MO2 registration rollback also failed: " + restore.get("message", "unknown error"))
                raise
            self._log(f"Removed managed Pandora package and exact MO2 registration. MO2 INI backup: {removed.get('backup')}")
            QMessageBox.information(
                self, "Pandora removed",
                "Wyrd's Pandora mod and its exact MO2 executable registration were removed. "
                "Pandora Output and all generated files were left untouched."
            )
            self.refresh_mo2_tool_inventory()
        except Exception as error:
            self._log(f"Pandora removal refused/failed: {error}")
            QMessageBox.warning(self, "Pandora removal failed", str(error))
            self.refresh_mo2_tool_inventory()

    def open_selected_mo2_tools_instance(self) -> None:
        instance = self._selected_mo2_tools_instance()
        if not instance:
            QMessageBox.information(self, "MO2 Tools", "Select a discovered Skyrim MO2 instance first.")
            return
        self.launch_mo2_gui(
            instance_name=str(instance.get("name") or ""),
            profile_name=instance.get("selected_profile") or None,
        )

    def run_mo2_tool_entry(self, entry: dict) -> None:
        current = getattr(self, "_mo2_tool_session", None)
        if current and current.get("state") in {"launching", "running"}:
            QMessageBox.information(
                self, "MO2 executable already running",
                "Wait for the current executable process to exit before starting another one.",
            )
            return
        instance = self._selected_mo2_tools_instance()
        if not instance:
            QMessageBox.warning(self, "MO2 Tools", "The selected MO2 instance is no longer available.")
            return
        prefix, install, game, proton = self._mo2_tool_paths()
        if None in (prefix, install, game, proton):
            QMessageBox.warning(
                self, "MO2 Tools", "The selected MO2, Skyrim or Proton environment is incomplete. Refresh detection."
            )
            return
        result = launch_mo2_tool(instance, entry, prefix, install, game, proton)
        if not result.get("ok"):
            self.mo2_tool_run_status.setText(result.get("message", "MO2 tool launch was refused."))
            self._log("MO2 tool launch refused: " + result.get("message", "Unknown verification failure."))
            QMessageBox.warning(self, "MO2 executable launch blocked", result.get("message", "The executable could not be launched safely."))
            return
        self._mo2_tool_session = result
        if entry.get("tool_id") == "pandora":
            # MO2 may have been opened outside Wyrd; start/reuse the same
            # prefix-scoped watcher when Pandora is handed off through MO2.
            start_proton_tool_window_decoration_watch(self, prefix)
        self._mo2_tool_monitor.start()
        self.mo2_tool_run_status.setText(result["message"])
        self._log(result["message"] + f" Log: {result.get('log_path')}")
        self._set_mo2_tool_controls_enabled(False)

    def _set_mo2_tool_controls_enabled(self, enabled: bool) -> None:
        if hasattr(self, "mo2_tools_refresh_button"):
            self.mo2_tools_refresh_button.setEnabled(bool(enabled))
        combo = getattr(self, "mo2_tools_instance_combo", None)
        if combo is not None:
            combo.setEnabled(bool(enabled) and combo.count() > 0)
        if hasattr(self, "mo2_tools_open_button"):
            self.mo2_tools_open_button.setEnabled(
                bool(enabled) and self._selected_mo2_tools_instance() is not None
            )
        table = getattr(self, "mo2_tool_entries_table", None)
        if table is not None:
            for row in range(table.rowCount()):
                action_widget = table.cellWidget(row, 4)
                if action_widget is None:
                    continue
                for button in action_widget.findChildren(QPushButton):
                    if button.property("mo2ToolRunnable") is not None:
                        button.setEnabled(bool(enabled) and bool(button.property("mo2ToolRunnable")))
                    elif button.text() == "Repair output":
                        button.setEnabled(bool(enabled))

    def _poll_mo2_tool_status(self) -> None:
        session = getattr(self, "_mo2_tool_session", None)
        if not session or session.get("state") not in {"launching", "running"}:
            self._mo2_tool_monitor.stop()
            return
        prefix = Path(session["prefix_root"])
        mo2_pid = session.get("mo2_pid")
        mo2_start = session.get("mo2_start_time")
        if mo2_pid is None:
            mo2_scan = detect_mo2_processes(prefix)
            processes = mo2_scan.get("processes", []) if mo2_scan.get("ok") else []
            if len(processes) == 1:
                command = processes[0].get("command") or []
                if "--instance" in command:
                    index = command.index("--instance")
                    active_instance = command[index + 1] if index + 1 < len(command) else None
                else:
                    active_instance = next(
                        (value.split("=", 1)[1] for value in command if value.startswith("--instance=")),
                        None,
                    )
                if active_instance == session.get("instance_name"):
                    mo2_pid = int(processes[0]["pid"])
                    mo2_start = processes[0].get("start_time")
                    session["mo2_pid"] = mo2_pid
                    session["mo2_start_time"] = mo2_start
                else:
                    session["state"] = "failed"
                    session["message"] = (
                        "The MO2 process that appeared is not the selected instance; "
                        "tool process attribution was stopped."
                    )
                    self.mo2_tool_run_status.setText(session["message"])
                    self._mo2_tool_monitor.stop()
                    self._set_mo2_tool_controls_enabled(True)
                    self._log(session["message"])
                    return
            elif len(processes) > 1:
                session["state"] = "failed"
                session["message"] = "Multiple MO2 processes appeared; generator process attribution is ambiguous."
                self.mo2_tool_run_status.setText(session["message"])
                self._mo2_tool_monitor.stop()
                self._set_mo2_tool_controls_enabled(True)
                self._log(session["message"])
                return

        found = detect_mo2_tool_processes(
            session["binary"], prefix,
            launch_token=session.get("launch_token"),
            ancestor_pid=mo2_pid,
            ancestor_start_time=mo2_start,
            min_start_time=session.get("started_after_ticks"),
        )
        if not found.get("ok"):
            self.mo2_tool_run_status.setText(
                "Wyrd cannot currently inspect /proc to verify the generator process. "
                "It will not assume that the tool has exited."
            )
            return
        processes = found.get("processes", [])
        if processes:
            session["process_seen"] = True
            session["last_seen_at"] = time.monotonic()
            session["processes"] = processes
            session["state"] = "running"
            pids = ", ".join(str(item["pid"]) for item in processes)
            message = (
                f"{session['title']} is running through MO2 "
                f"(PID {pids}). MO2/USVFS owns the virtual Data view."
            )
            self.mo2_tool_run_status.setText(message)
            self._set_mo2_tool_controls_enabled(False)
            return
        if session.get("process_seen"):
            self.mo2_tool_run_status.setText(
                f"Checking whether {session['title']} has exited…"
            )
            return

        wrapper = launch_process_status(
            int(session["wrapper_pid"]), session.get("wrapper_start_time")
        )
        elapsed = time.monotonic() - float(session.get("started_at") or time.monotonic())
        if session.get("process_seen") and time.monotonic() - float(session.get("last_seen_at") or 0) >= 5:
            session["state"] = "exited"
            message = (
                f"{session['title']} process exited. Wyrd cannot infer application success from process exit; "
                "review the output in MO2 before enabling or using it."
            )
            self.mo2_tool_run_status.setText(message)
            self._mo2_tool_monitor.stop()
            self._set_mo2_tool_controls_enabled(True)
            self._log(message)
            self.refresh_mo2_tool_inventory()
        elif wrapper.get("state") in {"exited", "invalid"} and elapsed >= 45:
            session["state"] = "failed"
            message = (
                f"MO2 handoff exited without a verifiable {session['tool_name']} process. "
                "Check the MO2 tool entry and launch log; no completion was assumed."
            )
            self.mo2_tool_run_status.setText(message)
            self._mo2_tool_monitor.stop()
            self._set_mo2_tool_controls_enabled(True)
            self._log(message + f" Log: {session.get('log_path')}")
        elif elapsed >= 120 and wrapper.get("state") in {"exited", "invalid"}:
            session["state"] = "failed"
            message = "The MO2 tool process could not be attributed before the verification deadline."
            self.mo2_tool_run_status.setText(message)
            self._mo2_tool_monitor.stop()
            self._set_mo2_tool_controls_enabled(True)
            self._log(message)
