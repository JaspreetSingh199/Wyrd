"""Inline ReShade maintenance panel.

Selected checks and repairs run in a worker thread. The native compiler
installation is an explicit, separately confirmed change to one DLL in the
existing Skyrim AppID 489830 prefix, with a verified backup and rollback.
"""
from __future__ import annotations

from pathlib import Path
from threading import Event
from typing import Callable

from PySide6.QtCore import QThread, Signal, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QWidget,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from reshade_config import configure_reshade_search_paths, inspect_reshade_search_paths
from reshade_installer import inspect_reshade_installation
from reshade_presets import inspect_preset_packages
from reshade_shaders import add_default_uimask_texture, inspect_shader_pack
from reshade_compiler import (
    inspect_native_compiler, install_native_compiler, restore_previous_compiler,
)


class _MaintenanceWorker(QThread):
    progress = Signal(int, str)
    log_line = Signal(str)
    completed = Signal(dict)

    def __init__(
        self,
        game_path: Path,
        jobs: list[tuple[str, str, Callable[[Callable[[int, str], None]], dict]]],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.game_path = game_path
        self.jobs = jobs
        self._cancel_requested = Event()

    def request_cancel(self) -> None:
        self._cancel_requested.set()

    def run(self) -> None:
        results: dict[str, dict] = {}
        total = max(1, len(self.jobs))
        completed = 0
        cancelled = False
        for index, (key, label, operation) in enumerate(self.jobs):
            if self._cancel_requested.is_set():
                cancelled = True
                self.log_line.emit("Cancellation requested. No further operations will start.")
                break
            self.progress.emit(int(index * 100 / total), label)
            self.log_line.emit(f"Starting: {label}")
            def report_progress(local_percent: int, message: str) -> None:
                local = max(0, min(100, int(local_percent)))
                overall = int((index + local / 100) * 100 / total)
                self.progress.emit(overall, message)

            try:
                result = operation(report_progress)
            except Exception as error:  # Keep one failed repair from hiding other results.
                result = {"ok": False, "message": f"Unexpected maintenance error: {error}"}
            results[key] = result
            status = "Completed" if result.get("ok", False) else "Needs attention"
            self.log_line.emit(f"{status}: {result.get('message', label)}")
            completed += 1
        percent = int(completed * 100 / total)
        self.progress.emit(percent, "Cancelled" if cancelled else "Maintenance complete")
        self.completed.emit({
            "ok": all(item.get("ok", False) for item in results.values()),
            "cancelled": cancelled,
            "results": results,
            "completed": completed,
            "total": len(self.jobs),
        })


class ReShadeMaintenancePanel(QWidget):
    """Embedded ReShade checks and repairs for the Troubleshooting page."""

    def __init__(self, game_path: Path | None = None, parent=None) -> None:
        super().__init__(parent)
        self.game_path = Path(game_path) if game_path else None
        self.worker: _MaintenanceWorker | None = None
        self._jobs: list[tuple[str, str, Callable[[Callable[[int, str], None]], dict]]] = []
        self._checkboxes: dict[str, QCheckBox] = {}
        self._task_statuses: dict[str, QLabel] = {}
        self.setObjectName("reshadeMaintenancePanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(10)

        self.status_label = QLabel("Scanning the current ReShade setup…")
        self.status_label.setObjectName("section")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        self.scan_summary = QLabel("")
        self.scan_summary.setObjectName("muted")
        self.scan_summary.setWordWrap(True)
        layout.addWidget(self.scan_summary)

        status_legend = QLabel(
            "Status labels show what is already applied, what needs repair, and which checks are available."
        )
        status_legend.setObjectName("muted")
        status_legend.setWordWrap(True)
        layout.addWidget(status_legend)

        tasks_frame = QFrame()
        tasks_frame.setObjectName("maintenanceTasks")
        tasks_layout = QVBoxLayout(tasks_frame)
        tasks_layout.setContentsMargins(12, 10, 12, 10)
        tasks_layout.setSpacing(9)

        tasks_title = QLabel("AVAILABLE CHECKS AND REPAIRS")
        tasks_title.setObjectName("section")
        tasks_layout.addWidget(tasks_title)

        self._add_task(
            tasks_layout,
            "repair_paths",
            "Repair ReShade search paths",
            "Adds Wyrd's Shaders and Textures folders to ReShade.ini while preserving existing paths.",
        )
        self._add_task(
            tasks_layout,
            "add_blank_mask",
            "Add missing blank UI mask",
            "Adds a neutral UIMask.png only when the shader collection is intact and Wyrd-managed.",
        )
        self._add_task(
            tasks_layout,
            "check_presets",
            "Check imported preset requirements",
            "Checks active effects, techniques, shader includes and texture references. Read-only.",
        )

        self._add_task(
            tasks_layout,
            "install_compiler",
            "Install Microsoft D3DCompiler 47 (fix fastopt shader errors)",
            "Downloads the x64 compiler from Mozilla's fxc2 mirror with a pinned SHA-256, verifies its PE architecture, "
            "backs up the current system32 entry, then installs it into Skyrim's existing AppID 489830 Proton prefix.",
        )
        self._add_task(
            tasks_layout,
            "restore_compiler",
            "Restore previous D3DCompiler",
            "Rolls back only Wyrd's verified compiler installation and restores the exact previous file or symlink.",
        )
        compiler_note = QLabel(
            "This repair changes only pfx/drive_c/windows/system32/d3dcompiler_47.dll. It does not reset or recreate "
            "the prefix. Close Skyrim and Steam before installing or restoring. Wyrd records a backup and offers rollback."
        )
        compiler_note.setObjectName("muted")
        compiler_note.setWordWrap(True)
        tasks_layout.addWidget(compiler_note)
        layout.addWidget(tasks_frame)

        progress_title = QLabel("TASK PROGRESS")
        progress_title.setObjectName("section")
        layout.addWidget(progress_title)

        self.progress_label = QLabel("Waiting for selection")
        self.progress_label.setObjectName("muted")
        layout.addWidget(self.progress_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        layout.addWidget(self.progress_bar)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Maintenance activity will appear here.")
        self.log.setMinimumHeight(120)
        self.log.setMaximumHeight(220)
        layout.addWidget(self.log)

        actions = QHBoxLayout()
        self.refresh_button = QPushButton("Refresh Scan")
        self.refresh_button.setObjectName("secondaryAction")
        self.refresh_button.clicked.connect(self._scan_setup)
        actions.addWidget(self.refresh_button)

        actions.addStretch(1)
        self.cancel_button = QPushButton("Cancel After Current Step")
        self.cancel_button.setObjectName("secondaryAction")
        self.cancel_button.clicked.connect(self._cancel_after_current_step)
        self.cancel_button.hide()
        actions.addWidget(self.cancel_button)

        self.run_button = QPushButton("Run Selected")
        self.run_button.setObjectName("primaryAction")
        self.run_button.clicked.connect(self._run_selected)
        actions.addWidget(self.run_button)
        layout.addLayout(actions)

        self._set_running(False)
        self._scan_setup()

    def _add_task(self, layout: QVBoxLayout, key: str, title: str, description: str) -> None:
        row = QHBoxLayout()
        row.setSpacing(10)
        checkbox = QCheckBox(title)
        checkbox.setEnabled(False)
        self._checkboxes[key] = checkbox
        row.addWidget(checkbox, 1)
        status = QLabel("SCANNING")
        status.setObjectName("instanceTarget")
        status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        status.setMinimumWidth(112)
        self._task_statuses[key] = status
        row.addWidget(status)
        layout.addLayout(row)

        detail = QLabel(description)
        detail.setObjectName("muted")
        detail.setWordWrap(True)
        detail.setContentsMargins(22, 0, 0, 2)
        layout.addWidget(detail)

    def _set_task_status(self, key: str, label: str, state: str = "muted") -> None:
        status = self._task_statuses.get(key)
        if status is None:
            return
        object_name = {
            "applied": "launchReady",
            "attention": "launchBlocked",
            "muted": "instanceTarget",
        }.get(state, "instanceTarget")
        status.setObjectName(object_name)
        status.setText(label)
        # Re-polish so the existing Wyrd status palette applies immediately.
        status.style().unpolish(status)
        status.style().polish(status)

    def set_game_path(self, game_path: Path | None) -> None:
        """Update the selected Skyrim path and refresh the inline maintenance state."""
        if self.worker and self.worker.isRunning():
            return
        resolved = Path(game_path) if game_path else None
        if resolved == self.game_path:
            return
        self.game_path = resolved
        self._scan_setup()

    def _scan_setup(self) -> None:
        if self.worker and self.worker.isRunning():
            return
        if self.game_path is None:
            self.status_label.setText("Waiting for Skyrim detection")
            self.scan_summary.setText(
                "Open Launch and refresh the environment scan. Maintenance checks become available "
                "when Wyrd detects the Skyrim installation."
            )
            self.log.appendPlainText("Scan skipped: Skyrim has not been detected.")
            for key, checkbox in self._checkboxes.items():
                checkbox.setEnabled(False)
                checkbox.setChecked(False)
                self._set_task_status(key, "WAITING", "muted")
            self.run_button.setEnabled(False)
            self.refresh_button.setEnabled(True)
            return
        self.status_label.setText("Scanning the current ReShade setup…")
        self.scan_summary.setText("")
        self.run_button.setEnabled(False)
        for key, checkbox in self._checkboxes.items():
            checkbox.setEnabled(False)
            checkbox.setChecked(False)
            self._set_task_status(key, "SCANNING", "muted")
        try:
            runtime = inspect_reshade_installation(self.game_path)
            shaders = inspect_shader_pack(self.game_path)
            paths = inspect_reshade_search_paths(self.game_path)
            presets = inspect_preset_packages(self.game_path)
            compiler = inspect_native_compiler(self.game_path)
        except Exception as error:
            self.status_label.setText("Maintenance scan failed")
            self.scan_summary.setText(str(error))
            self.log.appendPlainText(f"Scan failed: {error}")
            for key in self._checkboxes:
                self._set_task_status(key, "SCAN FAILED", "attention")
            self.run_button.setEnabled(False)
            self.refresh_button.setEnabled(True)
            return

        effects = int(shaders.get("effect_count", 0))
        textures = int(shaders.get("texture_count", 0))
        runtime_state = runtime.get("state", "unknown")
        shader_state = shaders.get("state", "unknown")
        path_state = paths.get("state", "unknown")
        compiler_state = compiler.get("state", "unknown")
        compiler_status = compiler.get("message", "Compiler status unavailable.")
        mask_state = (
            "present (Wyrd-managed)" if shaders.get("uimask_managed")
            else "present (unmanaged)" if shaders.get("uimask_present")
            else "missing"
        )
        summary = (
            f"Runtime: {runtime_state}. "
            f"Shaders: {effects} effects and {textures} textures ({shader_state}). "
            f"Search paths: {path_state}. UI mask: {mask_state}. "
            f"Imported presets: {len(presets)}. "
            f"Microsoft compiler: {compiler_state}."
        )
        self.scan_summary.setText(summary)
        self.status_label.setText("Scan complete — choose the repairs or checks you want to run.")
        self.log.appendPlainText("Read-only scan finished.")
        self.log.appendPlainText(summary)

        repair_paths = (
            effects > 0 and path_state == "needs_configuration"
            and shader_state in {"installed", "existing"}
        )
        repair_applied = path_state == "configured"
        self._configure_task(
            "repair_paths",
            repair_paths and not repair_applied,
            "Search paths are already configured." if repair_applied
            else "No effect files are available or ReShade.ini cannot be edited safely."
            if not repair_paths else "Search paths need repair.",
            default=repair_paths and not repair_applied,
        )
        self._set_task_status(
            "repair_paths",
            "✓ APPLIED" if repair_applied else "NEEDS REPAIR" if repair_paths else "NOT AVAILABLE",
            "applied" if repair_applied else "attention" if repair_paths else "muted",
        )

        mask_present = bool(shaders.get("uimask_present", False))
        mask_managed = bool(shaders.get("uimask_managed", False))
        add_mask = shader_state == "installed" and not mask_present
        self._configure_task(
            "add_blank_mask",
            add_mask,
            "UI mask already exists, or the shader collection is not verified as Wyrd-managed."
            if not add_mask else "A blank UIMask.png can be added safely.",
            default=False,
        )
        self._set_task_status(
            "add_blank_mask",
            "✓ APPLIED" if mask_present and mask_managed
            else "PRESENT" if mask_present else "AVAILABLE" if add_mask else "NOT AVAILABLE",
            "applied" if mask_present else "muted",
        )

        self._configure_task(
            "check_presets",
            bool(presets),
            "No imported preset packages were found." if not presets
            else f"Check dependencies for {len(presets)} imported preset package(s).",
            default=bool(presets),
        )
        self._set_task_status(
            "check_presets",
            f"{len(presets)} TO CHECK" if presets else "NO PRESETS",
            "muted",
        )

        compiler_install_available = compiler_state == "needs_install"
        compiler_already_applied = compiler_state in {"managed_installed", "verified_native"}
        self._configure_task(
            "install_compiler",
            compiler_install_available and not compiler_already_applied,
            compiler_status,
            default=False,
        )
        compiler_status_label = (
            "✓ APPLIED" if compiler_state == "managed_installed"
            else "ALREADY PRESENT" if compiler_state == "verified_native"
            else "NEEDS INSTALL" if compiler_install_available
            else "CHANGED — REVIEW" if compiler_state == "modified"
            else "UNAVAILABLE"
        )
        compiler_status_style = (
            "applied" if compiler_already_applied
            else "attention" if compiler_install_available or compiler_state == "modified"
            else "muted"
        )
        self._set_task_status(
            "install_compiler", compiler_status_label, compiler_status_style
        )
        compiler_restore_available = (
            compiler_state == "managed_installed" and compiler.get("rollback_available", False)
        )
        self._configure_task(
            "restore_compiler",
            compiler_restore_available,
            "Restore Wyrd's previous compiler backup." if compiler_restore_available
            else "No Wyrd-managed compiler backup is available.",
            default=False,
        )
        self._set_task_status(
            "restore_compiler",
            "ROLLBACK READY" if compiler_restore_available else "NO BACKUP",
            "attention" if compiler_restore_available else "muted",
        )

        self._scan_state = {
            "runtime": runtime,
            "shaders": shaders,
            "paths": paths,
            "presets": presets,
            "compiler": compiler,
        }
        self.run_button.setEnabled(any(
            checkbox.isEnabled() for checkbox in self._checkboxes.values()
        ))
        self.refresh_button.setEnabled(True)

    def _configure_task(self, key: str, enabled: bool, description: str, default: bool) -> None:
        checkbox = self._checkboxes[key]
        checkbox.setEnabled(enabled)
        checkbox.setChecked(default)
        checkbox.setToolTip(description)

    def _run_selected(self) -> None:
        if self.worker and self.worker.isRunning():
            return
        state = getattr(self, "_scan_state", {})
        game = self.game_path
        jobs: list[tuple[str, str, Callable[[Callable[[int, str], None]], dict]]] = []

        if self._checkboxes["repair_paths"].isChecked():
            jobs.append((
                "repair_paths",
                "Repairing ReShade search paths",
                lambda progress: (progress(50, "Updating ReShade.ini search paths"), configure_reshade_search_paths(game))[1],
            ))
        if self._checkboxes["add_blank_mask"].isChecked():
            jobs.append((
                "add_blank_mask",
                "Adding the blank UI mask",
                lambda progress: (progress(50, "Adding the neutral UI mask texture"), add_default_uimask_texture(game))[1],
            ))
        if self._checkboxes["check_presets"].isChecked():
            jobs.append((
                "check_presets",
                "Checking imported preset dependencies",
                lambda progress: (progress(40, "Inspecting preset effect and resource dependencies"), self._check_preset_dependencies(game))[1],
            ))

        install_compiler = self._checkboxes["install_compiler"].isChecked()
        restore_compiler = self._checkboxes["restore_compiler"].isChecked()
        if install_compiler and restore_compiler:
            QMessageBox.warning(
                self, "Choose one compiler action",
                "Install and restore cannot run in the same maintenance pass.",
            )
            return
        if install_compiler or restore_compiler:
            answer = QMessageBox.warning(
                self,
                "Modify Skyrim's Proton prefix",
                "Wyrd will modify only AppID 489830's existing pfx/drive_c/windows/system32/"
                "d3dcompiler_47.dll. Any existing file or symlink is backed up before replacement. "
                "The download is SHA-256 pinned and checked as a 64-bit PE DLL.\n\n"
                "Close Skyrim and Steam completely before continuing. This does not reset or "
                "recreate the prefix. You can restore the previous compiler from this panel. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        if install_compiler:
            jobs.append((
                "install_compiler",
                "Installing Microsoft D3DCompiler 47",
                lambda progress: install_native_compiler(game, progress),
            ))
        if restore_compiler:
            jobs.append((
                "restore_compiler",
                "Restoring the previous D3DCompiler",
                lambda progress: (progress(70, "Restoring the verified backup"), restore_previous_compiler(game))[1],
            ))

        if not jobs:
            QMessageBox.information(
                self, "Nothing selected",
                "Select at least one available repair or check. Disabled options are unavailable for this setup.",
            )
            return

        self._jobs = jobs
        self._set_running(True)
        self.progress_bar.setValue(0)
        self.log.appendPlainText("")
        self.log.appendPlainText("Starting selected maintenance tasks…")
        self.worker = _MaintenanceWorker(game, jobs, self)
        self.worker.progress.connect(self._update_progress)
        self.worker.log_line.connect(self.log.appendPlainText)
        self.worker.completed.connect(self._maintenance_completed)
        self.worker.start()

    @staticmethod
    def _check_preset_dependencies(game_path: Path) -> dict:
        packages = inspect_preset_packages(game_path)
        reports = []
        for package in packages:
            report = package.get("report", {})
            unresolved = sum(
                len(report.get(key, []))
                for key in ("missing_effects", "missing_techniques", "missing_includes", "missing_textures")
            )
            reports.append({
                "name": package.get("name", package.get("package_id", "Unknown preset")),
                "verified": package.get("state") == "verified",
                "unresolved": unresolved,
                "details": report,
            })
        problem_count = sum(1 for item in reports if not item["verified"] or item["unresolved"])
        return {
            "ok": True,
            "message": (
                f"Checked {len(reports)} imported preset(s); "
                f"{problem_count} package(s) have integrity or dependency warnings."
            ),
            "packages": reports,
        }

    def _update_progress(self, value: int, label: str) -> None:
        self.progress_bar.setValue(max(0, min(100, value)))
        self.progress_label.setText(label)

    def _maintenance_completed(self, result: dict) -> None:
        self.progress_bar.setValue(100 if not result.get("cancelled") else self.progress_bar.value())
        if result.get("cancelled"):
            self.status_label.setText("Maintenance stopped after the current operation.")
        else:
            self.status_label.setText("Maintenance finished.")
        for key, item in result.get("results", {}).items():
            if key == "check_presets":
                packages = item.get("packages", [])
                for package in packages:
                    detail = package.get("details", {})
                    issues = []
                    for label, source_key in (
                        ("effects", "missing_effects"),
                        ("techniques", "missing_techniques"),
                        ("includes", "missing_includes"),
                        ("textures", "missing_textures"),
                    ):
                        values = detail.get(source_key, [])
                        if values:
                            issues.append(f"{label}: {', '.join(values)}")
                    self.log.appendPlainText(
                        f"  {package['name']}: "
                        + ("; ".join(issues) if issues else "no missing shader/resource references")
                    )
        self._set_running(False)
        self._scan_setup()

    def _set_running(self, running: bool) -> None:
        self.run_button.setEnabled(not running)
        self.refresh_button.setEnabled(not running)
        self.cancel_button.setVisible(running)
        self.cancel_button.setEnabled(running)
        if running:
            self.run_button.setText("Working…")
            self.cancel_button.setText("Cancel After Current Step")
        else:
            self.run_button.setText("Run Selected")

    def _cancel_after_current_step(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.request_cancel()
            self.cancel_button.setEnabled(False)
            self.progress_label.setText(
                "Cancellation requested; finishing the current safe operation…"
            )
