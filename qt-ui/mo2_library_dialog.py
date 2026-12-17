"""Read-only MO2 environment inventory widgets.

Wyrd discovers MO2 instances from the live filesystem. It does not maintain
an instance registry, claim ownership of external installations, or edit
MO2 storage configuration.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout, QVBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QPushButton, QToolButton, QWidget, QFrame, QComboBox, QSizePolicy,
    QDialog, QDialogButtonBox, QMessageBox,
)
from ui_components import style_combo_popup
from pandora_health import inspect_pandora_instance


def _instance_label(instance: dict) -> str:
    name = instance.get("name") or "Unnamed MO2 instance"
    profile = instance.get("selected_profile") or "No profile selected"
    game = (
        "Skyrim SE" if instance.get("is_skyrim_se")
        else f"Other / unknown game ({instance.get('game_name') or 'not configured'})"
    )
    return f"{name} · {profile} · {game}"


class Mo2LibraryDialog(QFrame):
    """Compact, read-only picker for instances found by the current scan."""

    def __init__(
        self, parent=None, *, prefix_path="", install_path="", game_path="",
        proton_path="", selected_instance_id="",
    ):
        super().__init__(parent)
        # Qt reparents widgets to the page that owns their layout. Keep an
        # explicit reference to MainWindow; QWidget.parent() is not stable
        # after the widget is inserted into the setup-page layout.
        self._owner_window = parent
        self.setObjectName("mo2InstancePicker")
        self.prefix_path = str(prefix_path or "")
        self.install_path = str(install_path or "")
        self.game_path = str(game_path or "")
        self.proton_path = str(proton_path or "")
        self.mo2_installed = False
        self.preferred_instance_id = selected_instance_id
        self.discovery: dict = {}
        self.selected_instance_record: dict | None = None
        self.on_launch_requested = None

        layout = QVBoxLayout(self)
        # Align the instance section, cards and unmodded-launch strip to the
        # same horizontal content edge. Keep the existing vertical breathing
        # room so the section's rhythm does not change.
        layout.setContentsMargins(0, 16, 0, 16)
        layout.setSpacing(14)
        heading_row = QHBoxLayout()
        heading = QLabel("MO2 Instances")
        heading.setObjectName("instanceSectionTitle")
        heading_row.addWidget(heading)
        self.instance_count = QLabel("0 Instances")
        self.instance_count.setObjectName("instanceCount")
        heading_row.addWidget(self.instance_count)
        heading_row.addStretch(1)
        self.open_mo2_button = QPushButton("Open MO2")
        self.open_mo2_button.setObjectName("secondaryAction")
        self.open_mo2_button.setToolTip(
            "Open a discovered Skyrim Special Edition MO2 instance to review its mods and profiles."
        )
        self.open_mo2_button.clicked.connect(lambda _checked=False: self._open_selected_mo2())
        heading_row.addWidget(self.open_mo2_button, 0, Qt.AlignmentFlag.AlignRight)
        layout.addLayout(heading_row)
        self.setup_status = QLabel("MO2 instances are discovered automatically.")
        self.setup_status.setObjectName("muted")
        self.setup_status.setWordWrap(True)
        layout.addWidget(self.setup_status)

        self.instances = QListWidget()
        self.instances.setObjectName("mo2Instances")
        self.instances.setMinimumHeight(120)
        self.instances.setSpacing(5)
        self.instances.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.instances.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.instances.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.instances.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        layout.addWidget(self.instances, 1)

        self.recovery_toggle = QToolButton()
        self.recovery_toggle.setObjectName("disclosureToggle")
        self.recovery_toggle.setText("TROUBLESHOOTING & RECOVERY")
        self.recovery_toggle.setCheckable(True)
        self.recovery_toggle.setChecked(False)
        self.recovery_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.recovery_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.recovery_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.recovery_toggle.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.recovery_toggle.clicked.connect(self._toggle_recovery_panel)
        layout.addWidget(self.recovery_toggle)
        self.recovery_panel = QFrame()
        self.recovery_panel.setObjectName("statusPanel")
        recovery_layout = QVBoxLayout(self.recovery_panel)
        recovery_layout.setContentsMargins(12, 10, 12, 10)
        recovery_layout.setSpacing(8)
        self.recovery_summary = QLabel(
            "Run read-only checks first. Wyrd will show the detected issue and only offer repairs "
            "that are supported for the selected Skyrim/MO2 environment."
        )
        self.recovery_summary.setObjectName("muted")
        self.recovery_summary.setWordWrap(True)
        recovery_layout.addWidget(self.recovery_summary)
        recovery_actions = QHBoxLayout()
        self.recovery_refresh_button = QPushButton("Refresh checks")
        self.recovery_refresh_button.setObjectName("secondaryAction")
        self.recovery_refresh_button.clicked.connect(self._refresh_recovery_checks)
        recovery_actions.addWidget(self.recovery_refresh_button)
        self.recovery_skyrim_button = QPushButton("Repair Skyrim path")
        self.recovery_skyrim_button.setObjectName("secondaryAction")
        self.recovery_skyrim_button.setToolTip(
            "Uses Wyrd's verified Proton mapping to repair only Skyrim's Bethesda Installed Path "
            "in the existing AppID 489830 prefix."
        )
        self.recovery_skyrim_button.clicked.connect(self._repair_skyrim_path)
        recovery_actions.addWidget(self.recovery_skyrim_button)
        self.recovery_mo2_button = QPushButton("Repair MO2 instance")
        self.recovery_mo2_button.setObjectName("secondaryAction")
        self.recovery_mo2_button.clicked.connect(self._repair_selected_mo2)
        recovery_actions.addWidget(self.recovery_mo2_button)
        recovery_actions.addStretch(1)
        recovery_layout.addLayout(recovery_actions)
        self.recovery_panel.hide()
        layout.addWidget(self.recovery_panel)

        unmodded_panel = QFrame()
        unmodded_panel.setObjectName("unmoddedLaunchPanel")
        unmodded_row = QHBoxLayout(unmodded_panel)
        unmodded_row.setContentsMargins(14, 9, 14, 9)
        unmodded_row.setSpacing(5)
        steam_mark = QLabel("◉")
        steam_mark.setObjectName("steamMark")
        steam_mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        unmodded_row.addWidget(steam_mark, 0, Qt.AlignmentFlag.AlignVCenter)
        unmodded_title = QLabel("Unmodded Launch")
        unmodded_title.setObjectName("unmoddedTitle")
        unmodded_row.addWidget(unmodded_title, 0, Qt.AlignmentFlag.AlignVCenter)
        self.launch_unmodded_button = QPushButton("▶  Launch Skyrim (Steam)")
        self.launch_unmodded_button.setObjectName("secondaryAction")
        self.launch_unmodded_button.clicked.connect(self._launch_unmodded)
        unmodded_row.addWidget(self.launch_unmodded_button)
        unmodded_description = QLabel("Launch directly through Steam, without MO2.")
        unmodded_description.setObjectName("muted")
        unmodded_row.addWidget(unmodded_description, 1)
        layout.addWidget(unmodded_panel)
        self._launch_ready = False

    def update_context(self, *, prefix_path="", install_path="", game_path="", proton_path="", installed=False):
        self.prefix_path = str(prefix_path or "")
        self.install_path = str(install_path or "")
        self.game_path = str(game_path or "")
        self.proton_path = str(proton_path or "")
        self.mo2_installed = bool(installed)
        self.open_mo2_button.setText("Open MO2" if self.mo2_installed else "Install MO2")
        self.open_mo2_button.setToolTip(
            "Open MO2 Instance Manager to create or manage instances." if self.mo2_installed
            else "Install MO2. Existing instance data will be preserved."
        )
        self._show_inventory()

    def discover(self):
        refresh = getattr(self._owner_window, "refresh_all", None)
        if callable(refresh):
            refresh()
        self._show_inventory()

    def set_launch_ready(self, ready: bool) -> None:
        self._launch_ready = bool(ready)
        self._show_inventory()

    def _show_inventory(self):
        inventory = getattr(self._owner_window, "instance_state", {}) or {}
        instances = inventory.get("instances", [])
        if not self.mo2_installed:
            self.instances.clear()
            self.instances.hide()
            self.instance_count.setText("MO2 not installed")
            self.setup_status.setText(
                "Mod Organizer 2 is not installed. Existing instance folders have been left untouched "
                "and will be rediscovered after MO2 is installed again."
            )
            self.setup_status.show()
            return
        selected_path = (
            self.selected_instance_record.get("path")
            if self.selected_instance_record else None
        )
        self.instances.clear()
        self.selected_instance_record = None
        for instance in instances:
            item = QListWidgetItem()
            row = QFrame()
            row.setObjectName("mo2InstanceRow")
            row.setMinimumHeight(94)
            row_layout = QVBoxLayout(row)
            row_layout.setContentsMargins(10, 8, 10, 8)
            row_layout.setSpacing(7)

            profile_name = instance.get("selected_profile") or "No profile selected"
            mode = "Portable" if instance.get("portable") else "MO2 instance"

            reason_getter = getattr(self._owner_window, "mo2_launch_block_reason", None)
            block_reason = (
                reason_getter(instance) if callable(reason_getter)
                else (None if self._launch_ready and instance.get("is_skyrim_se")
                      else "Wyrd's environment checks have not marked modded launch ready.")
            )

            preflight_result = getattr(self._owner_window, "_last_mo2_launch_preflight", {}) or {}
            target_state = preflight_result.get("targets") or {}
            verified_targets = target_state.get("targets", []) if isinstance(target_state, dict) else []
            if verified_targets:
                target_names = [
                    f"{target.get('title', 'Unnamed target')} ({Path(target.get('binary', '')).name})"
                    for target in verified_targets
                ]
                target_text = "VERIFIED EXECUTABLES  ·  " + "  /  ".join(target_names)
            elif preflight_result.get("failed_check") == "mo2_executable_target":
                target_text = "EXECUTABLE TARGET  ·  NOT VERIFIED"
            elif preflight_result.get("failed_check"):
                failed_stage = str(preflight_result["failed_check"]).replace("_", " ").upper()
                target_text = f"EXECUTABLE CHECK  ·  NOT REACHED ({failed_stage})"
            else:
                target_text = "EXECUTABLE CHECK  ·  AWAITING ENVIRONMENT SCAN"

            # Line one: instance identity and readiness.
            identity_row = QHBoxLayout()
            identity_row.setSpacing(10)
            name = QLabel(instance.get("name") or "Unnamed MO2 instance")
            name.setObjectName("instanceName")
            identity_row.addWidget(name)
            # Tool health is independent of Skyrim launch readiness. Inspect
            # Pandora separately for every discovered MO2 instance.
            try:
                health = inspect_pandora_instance(
                    instance,
                    Path(self.prefix_path),
                    Path(self.install_path),
                    Path(self.game_path),
                )
            except Exception as error:
                health = {
                    "ok": False,
                    "tooltip": f"Pandora health could not be checked: {error}",
                }
            pandora_health = QLabel("●")
            pandora_health.setObjectName("toolHealthIndicator")
            pandora_health.setStyleSheet(
                "color: #55c982;" if health.get("ok") else "color: #ef6262;"
            )
            pandora_health.setToolTip("Pandora · " + (
                "All checks passed." if health.get("ok") else "Needs attention."
            ) + "\\n\\n" + str(health.get("tooltip") or "No diagnostic details available."))
            identity_row.addWidget(pandora_health)
            if not health.get("ok"):
                repair_pandora = QToolButton()
                repair_pandora.setObjectName("instanceToolRepair")
                repair_pandora.setText("🔧")
                repair_pandora.setCursor(Qt.CursorShape.PointingHandCursor)
                repair_pandora.setAutoRaise(True)
                repair_pandora.setToolTip(
                    "Troubleshoot Pandora for this MO2 instance. Wyrd checks the package, "
                    "profile and registration, then asks before any supported repair."
                )
                repair_pandora.setAccessibleName(
                    "Repair Pandora in " + str(instance.get("name") or "this MO2 instance")
                )
                repair_pandora.clicked.connect(
                    lambda _checked=False, record=dict(instance):
                        self._open_pandora_troubleshooter(record)
                )
                identity_row.addWidget(repair_pandora)
            meta = QLabel(f"◈  {mode}")
            meta.setObjectName("instanceMeta")
            identity_row.addWidget(meta)
            identity_row.addStretch(1)

            readiness = QLabel("✓  Ready" if block_reason is None else "⚠  Check Required")
            readiness.setObjectName("launchReady" if block_reason is None else "launchBlocked")
            readiness.setMinimumWidth(122)
            readiness.setFixedHeight(28)
            readiness.setAlignment(Qt.AlignmentFlag.AlignCenter)
            detail_getter = getattr(self._owner_window, "mo2_launch_status_detail", None)
            status_detail = (
                detail_getter(instance) if callable(detail_getter)
                else block_reason or "All required launch preflight checks currently pass."
            )
            readiness.setToolTip(f"{status_detail}\n\n{target_text}")
            identity_row.addWidget(readiness, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row_layout.addLayout(identity_row)

            # Line two: launch and utility actions, followed by the profile picker.
            action_row = QHBoxLayout()
            action_row.setSpacing(8)
            launch = QPushButton("▶  Launch Modded Skyrim")
            launch.setObjectName("primaryAction")
            launch.setMinimumHeight(36)
            launch.setEnabled(block_reason is None)
            launch.setToolTip(
                block_reason or
                "Choose one of this instance's verified Skyrim/SKSE executables in the launch prompt."
            )
            action_row.addWidget(launch)

            open_mo2 = QPushButton("Open MO2 Mod List")
            open_mo2.setMinimumHeight(36)
            open_mo2.setToolTip(
                "Open MO2 in Skyrim's existing Proton prefix to review or change this instance's mod list."
            )
            action_row.addWidget(open_mo2)

            open_folder = QPushButton("▱  Open Folder")
            open_folder.setMinimumHeight(36)
            open_folder.clicked.connect(
                lambda _checked=False, record=dict(instance): self._open_instance_folder(record)
            )
            action_row.addWidget(open_folder)

            repair_mo2 = QPushButton("⚙  Repair")
            repair_mo2.setObjectName("secondaryAction")
            repair_mo2.setMinimumHeight(36)
            repair_mo2.setToolTip(
                "Run the MO2 instance troubleshooter. It checks the instance configuration "
                "and standard storage folders, then offers safe repairs for missing folders."
            )
            repair_mo2.clicked.connect(
                lambda _checked=False, record=dict(instance): self._repair_mo2_instance(record)
            )
            action_row.addWidget(repair_mo2)
            action_row.addStretch(1)

            profile_picker = QComboBox()
            profile_picker.setObjectName("profilePicker")
            style_combo_popup(profile_picker)
            # Let the profile selector contract on narrow desktop widths
            # while retaining enough space for normal profile names.
            profile_picker.setMinimumWidth(112)
            profile_picker.setMaximumWidth(150)
            profile_picker.setSizePolicy(
                QSizePolicy.Policy.MinimumExpanding,
                QSizePolicy.Policy.Fixed,
            )
            profile_picker.setMinimumHeight(36)
            profile_names = list(instance.get("profiles") or [])
            if profile_names:
                profile_picker.addItems(profile_names)
                if profile_name in profile_names:
                    profile_picker.setCurrentText(profile_name)
                profile_picker.setToolTip(
                    "Choose the MO2 profile for this launch. Wyrd saves it as this instance's preferred profile."
                )
            else:
                profile_picker.addItem("No verified profiles")
                profile_picker.setEnabled(False)
                profile_picker.setToolTip(
                    "No profile folders could be safely verified for this instance. MO2's current profile will be used."
                )
            action_row.addWidget(profile_picker)
            row_layout.addLayout(action_row)

            open_mo2.clicked.connect(
                lambda _checked=False, record=dict(instance), picker=profile_picker:
                    self._open_mo2(
                        str(record.get("name") or ""),
                        picker.currentText() if picker.isEnabled() else None,
                    )
            )

            # Keep the original launch handler and its profile argument intact.
            launch.clicked.connect(
                lambda _checked=False, record=dict(instance), picker=profile_picker:
                    self._launch_instance(record, picker.currentText() if picker.isEnabled() else None)
            )
            item.setData(Qt.ItemDataRole.UserRole, instance)
            self.instances.addItem(item)
            self.instances.setItemWidget(item, row)
            item.setSizeHint(row.sizeHint())
            if selected_path and instance.get("path") == selected_path:
                self.selected_instance_record = dict(instance)

        self.instances.setVisible(bool(instances))
        self.instance_count.setText(f"{len(inventory.get('skyrim_instances', []))} Instances")
        self.instances.setVisible(bool(instances))
        if instances:
            self.setup_status.setText("")
            self.setup_status.hide()
        else:
            self.setup_status.show()
            message = inventory.get("message", "No MO2 instances were found in the known locations.")
            roots = inventory.get("scan_roots", [])
            errors = inventory.get("errors", [])
            if roots:
                message += "\n\nLocations checked:\n" + "\n".join(roots)
            if errors:
                message += "\n\nRead errors:\n" + "\n".join(errors[:6])
            self.setup_status.setText(message)

    def _toggle_recovery_panel(self, expanded: bool) -> None:
        self.recovery_panel.setVisible(bool(expanded))
        self.recovery_toggle.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )
        if expanded:
            self._refresh_recovery_checks()

    def _refresh_recovery_checks(self) -> None:
        refresh = getattr(self._owner_window, "refresh_all", None)
        if callable(refresh):
            self.recovery_summary.setText(
                "Running Wyrd's read-only Skyrim, Proton, MO2 and instance checks…"
            )
            refresh()
        else:
            self.recovery_summary.setText("Environment refresh is unavailable.")

    def _repair_skyrim_path(self) -> None:
        repair = getattr(self._owner_window, "repair_skyrim_registry", None)
        if callable(repair):
            repair()
        else:
            self.recovery_summary.setText("Skyrim path repair is unavailable.")

    def _repair_selected_mo2(self) -> None:
        instance = self.selected_instance_record
        if not instance:
            self.recovery_summary.setText("Select an MO2 instance first.")
            return
        repair = getattr(self._owner_window, "open_mo2_instance_troubleshooter", None)
        if callable(repair):
            repair(dict(instance))
        else:
            self.recovery_summary.setText(
                "MO2 instance repair is unavailable. Use the repair action on the instance row."
            )

    def _open_pandora_troubleshooter(self, instance: dict) -> None:
        handler = getattr(self._owner_window, "open_pandora_troubleshooter_for_instance", None)
        if callable(handler):
            handler(dict(instance))
        else:
            QMessageBox.warning(
                self, "Pandora Troubleshooter",
                "The Pandora troubleshooter is unavailable. Refresh Wyrd and try again.",
            )

    def _open_selected_mo2(self) -> None:
        """Delegate to the established MainWindow Open MO2 workflow.

        Keep instance selection and launch validation in one place so the
        header action follows the same path as the original Environment action.
        """
        owner = self._owner_window
        if not self.mo2_installed:
            install_action = getattr(owner, "install_mo2", None)
            if callable(install_action):
                install_action()
            else:
                self.setup_status.setText("Wyrd's MO2 installer is unavailable. Refresh and try again.")
                self.setup_status.show()
            return
        launch_action = getattr(owner, "open_mo2_instance", None)
        if not callable(launch_action):
            self.setup_status.setText("Wyrd's Open MO2 action is unavailable. Refresh the environment and try again.")
            self.setup_status.show()
            log = getattr(owner, "_log", None)
            if callable(log):
                log("Open MO2 action failed: MainWindow.open_mo2_instance is unavailable.")
            return
        log = getattr(owner, "_log", None)
        if callable(log):
            log("Open MO2 header action clicked.")
        launch_action()

    def _open_mo2(self, instance_name: str, profile_name: str | None = None) -> None:
        """Open this instance and its currently selected profile in MO2."""
        launch = getattr(self._owner_window, "open_mo2_instance", None)
        if callable(launch):
            launch(instance_name=instance_name, profile_name=profile_name)

    def _launch_unmodded(self) -> None:
        launch = getattr(self._owner_window, "start_skyrim_direct", None)
        if callable(launch):
            launch()

    def _launch_instance(self, instance: dict, profile_name: str | None = None) -> None:
        if not instance.get("is_skyrim_se"):
            return

        instance_name = str(instance.get("name") or "<unnamed>")
        selected_profile = profile_name or "<MO2 saved selection>"
        message = (
            "[WYRD] Launch Modded Skyrim button clicked: "
            f"instance={instance_name!r}, profile={selected_profile!r}, "
            f"instance_path={instance.get('path')!r}"
        )
        # Visible in the terminal that started run.sh and in Wyrd's Maintenance log.
        print(message, flush=True)
        owner_log = getattr(self._owner_window, "_log", None)
        if callable(owner_log):
            owner_log(message)

        # Keep the click event alongside the Proton/MO2 launch output so a
        # click that fails preflight is still visible in the same diagnostic file.
        try:
            from proton_runtime import managed_paths
            diagnostics = managed_paths(Path.home())["root"] / "logs" / "skyrim-launch.log"
            diagnostics.parent.mkdir(parents=True, exist_ok=True)
            with diagnostics.open("a", encoding="utf-8") as log:
                log.write("\n=== WYRD UI ACTION ===\n")
                log.write(message + "\n")
        except (OSError, KeyError, TypeError) as error:
            warning = f"[WYRD] Could not append click event to launch log: {error}"
            print(warning, flush=True)
            if callable(owner_log):
                owner_log(warning)

        launch = getattr(self._owner_window, "start_skyrim", None)
        if callable(launch):
            launch(instance_name=instance_name, profile_name=profile_name)

    def _repair_mo2_instance(self, instance: dict) -> None:
        """Run a conservative, per-instance MO2 troubleshooter."""
        from pathlib import Path

        raw_path = str(instance.get("path") or "").strip()
        checks: list[tuple[str, bool, str]] = []
        missing: list[Path] = []
        root: Path | None = None
        try:
            candidate = Path(raw_path).expanduser()
            if not raw_path or candidate.is_symlink() or not candidate.is_dir():
                raise OSError("The instance folder is missing or unsafe.")
            root = candidate.resolve(strict=True)
            if root.is_symlink() or not (root / "ModOrganizer.ini").is_file():
                checks.append((
                    "Instance configuration",
                    False,
                    "ModOrganizer.ini is missing. Automatic repair is disabled because this may be a non-standard or incomplete instance.",
                ))
            else:
                checks.append(("Instance configuration", True, "ModOrganizer.ini is present."))
            for folder_name in ("mods", "profiles", "downloads", "overwrite"):
                folder = root / folder_name
                if folder.is_symlink():
                    checks.append((folder_name, False, "Folder is a symlink; Wyrd will not follow or replace it."))
                elif folder.is_dir():
                    checks.append((folder_name, True, "Folder is present."))
                elif folder.exists():
                    checks.append((folder_name, False, "A non-directory item occupies this storage path."))
                else:
                    checks.append((folder_name, False, "Folder is missing."))
                    missing.append(folder)
        except (OSError, RuntimeError, ValueError) as error:
            checks.append(("Instance path", False, str(error)))

        dialog = QDialog(self)
        dialog.setWindowTitle("MO2 Troubleshooter")
        dialog.setMinimumWidth(520)
        dialog_layout = QVBoxLayout(dialog)
        heading = QLabel(f"Troubleshooting · {instance.get('name') or 'MO2 instance'}")
        heading.setObjectName("instanceSectionTitle")
        dialog_layout.addWidget(heading)
        intro = QLabel(
            "Wyrd checks this instance without changing your mods, profiles, downloads, "
            "executable registrations or game files. Only missing standard storage folders "
            "inside a verified instance can be created automatically."
        )
        intro.setWordWrap(True)
        intro.setObjectName("muted")
        dialog_layout.addWidget(intro)
        report = QListWidget()
        report.setMinimumHeight(190)
        for name, passed, detail in checks:
            marker = "✓" if passed else "⚠"
            item = QListWidgetItem(f"{marker}  {name}: {detail}")
            report.addItem(item)
        dialog_layout.addWidget(report)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        repair_button = buttons.addButton("Repair missing folders", QDialogButtonBox.ButtonRole.ActionRole)
        repair_button.setObjectName("primaryAction")
        repair_allowed = bool(root and (root / "ModOrganizer.ini").is_file() and missing)
        repair_button.setEnabled(repair_allowed)
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(dialog.accept)
        buttons.button(QDialogButtonBox.StandardButton.Close).clicked.connect(dialog.accept)
        dialog_layout.addWidget(buttons)

        def repair_missing() -> None:
            if root is None or root.is_symlink() or not (root / "ModOrganizer.ini").is_file():
                QMessageBox.warning(dialog, "Repair blocked", "The instance could not be verified safely.")
                return
            created: list[Path] = []
            try:
                for folder in missing:
                    if folder.parent.resolve(strict=True) != root or folder.is_symlink() or folder.exists():
                        raise OSError(f"Refusing to create an unsafe or changed path: {folder}")
                    folder.mkdir()
                    created.append(folder)
            except OSError as error:
                QMessageBox.warning(
                    dialog, "Repair incomplete",
                    f"Created {len(created)} folder(s), then stopped safely:\n{error}",
                )
            else:
                QMessageBox.information(
                    dialog, "Repair complete",
                    "Created missing standard folders:\n" + "\n".join(path.name for path in created),
                )
            dialog.accept()
            self.discover()

        repair_button.clicked.connect(repair_missing)
        dialog.exec()

    def _open_instance_folder(self, instance: dict) -> None:
        raw_path = instance.get("path")
        try:
            if not raw_path:
                raise OSError("The instance path is unavailable.")
            path = Path(raw_path).expanduser()
            if path.is_symlink() or not path.is_dir():
                raise OSError("The instance folder is missing or is a symlink.")
            resolved = path.resolve(strict=True)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(resolved))):
                raise OSError("The desktop environment could not open the instance folder.")
        except (OSError, RuntimeError) as error:
            self.setup_status.setText(f"Could not open instance folder: {error}")

