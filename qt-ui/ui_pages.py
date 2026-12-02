"""MainWindow page construction, kept separate from window lifecycle/state."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
    QProgressBar, QPushButton, QVBoxLayout, QGridLayout, QWidget, QScrollArea,
    QTabWidget, QSizePolicy,
)
from mo2_library_dialog import Mo2LibraryDialog
from ui_artwork import ArtworkFrame
from ui_components import add_info_button, panel, style_combo_popup
from ui_path_helpers import initial_mo2_dialog_paths
from steam_client_downloader import steam_console_commands


class MainWindowPagesMixin:
    def _build_pages(self, outer) -> None:
        setup_page = QWidget()
        setup_layout = QVBoxLayout(setup_page)
        setup_layout.setContentsMargins(16, 14, 16, 18)
        setup_layout.setSpacing(15)

        # Fill the hero frame edge-to-edge without distorting the artwork.
        # Cover scales proportionally and crops only what the shallow banner
        # cannot show; labels remain layered above the painted image.
        hero_banner = ArtworkFrame("azura_night_hero.jpg", fit="cover")
        hero_banner.setObjectName("heroBanner")
        hero_layout = QVBoxLayout(hero_banner)
        hero_layout.setContentsMargins(28, 18, 30, 16)
        hero_layout.setSpacing(5)

        # Keep the MO2 identity and live session state on one shared top row.
        # This is presentation-only; session monitoring and launch state stay
        # exactly as before.
        hero_header = QHBoxLayout()
        hero_header.setSpacing(24)

        identity_column = QVBoxLayout()
        identity_column.setSpacing(5)
        hero_eyebrow = QLabel("THE NORDIC MODDING WORKSPACE")
        hero_eyebrow.setObjectName("heroEyebrow")
        hero_title = QLabel("MO2 Manager")
        hero_title.setObjectName("heroTitle")
        hero_subtitle = QLabel("Skyrim Special Edition")
        hero_subtitle.setObjectName("heroSubtitle")
        # Explicitly align each label to the same left edge; avoid relying on
        # QLabel's individual size hints when the hero is resized.
        for identity_label in (hero_eyebrow, hero_title, hero_subtitle):
            identity_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            identity_label.setContentsMargins(0, 0, 0, 0)
            identity_column.addWidget(identity_label)
        hero_header.addLayout(identity_column, 1)

        session_column = QVBoxLayout()
        session_column.setSpacing(7)
        session_top = QHBoxLayout()
        session_top.setSpacing(10)
        session_top.addStretch(1)
        session_heading = QLabel("SESSION")
        session_heading.setObjectName("sessionHeading")
        session_top.addWidget(session_heading)
        self.session_status_label = QLabel("Idle")
        self.session_status_label.setObjectName("sessionStatus")
        session_top.addWidget(self.session_status_label)
        session_column.addLayout(session_top)
        self.session_detail_label = QLabel("No MO2 or Skyrim process detected in the selected Skyrim prefix.")
        self.session_detail_label.setObjectName("sessionDetail")
        self.session_detail_label.setWordWrap(True)
        self.session_detail_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        session_column.addWidget(self.session_detail_label)
        session_column.addStretch(1)
        hero_header.addLayout(session_column)
        hero_layout.addLayout(hero_header)
        setup_layout.addWidget(hero_banner)

        # Preserve the environment checklist and its Maintenance actions.
        self.precheck_panel = QFrame()
        self.precheck_panel.setObjectName("statusPanel")
        precheck_layout = QVBoxLayout(self.precheck_panel)
        precheck_layout.setContentsMargins(18, 14, 18, 14)
        precheck_layout.setSpacing(10)
        precheck_top = QHBoxLayout()
        precheck_heading = QLabel("ENVIRONMENT CHECKS")
        precheck_heading.setObjectName("section")
        precheck_top.addWidget(precheck_heading)
        precheck_top.addStretch(1)
        self.precheck_status = QLabel("Checking your setup…")
        self.precheck_status.setObjectName("muted")
        self.precheck_status.setWordWrap(True)
        precheck_top.addWidget(self.precheck_status)
        precheck_layout.addLayout(precheck_top)
        readiness_grid = QGridLayout()
        readiness_grid.setHorizontalSpacing(22)
        readiness_grid.setVerticalSpacing(9)
        self.precheck_rows = []
        for index, label in enumerate((
            "Skyrim installation",
            "Compatible Proton runtime",
            "Skyrim Steam prefix and MO2 installation",
            "MO2 instances",
            "Active Wyrd environment",
        )):
            checkbox = QCheckBox(label)
            checkbox.setEnabled(False)
            readiness_grid.addWidget(checkbox, index // 3, index % 3)
            self.precheck_rows.append(checkbox)
        precheck_layout.addLayout(readiness_grid)
        self.precheck_progress = QProgressBar()
        self.precheck_progress.setRange(0, len(self.precheck_rows))
        self.precheck_progress.setValue(0)
        self.precheck_progress.hide()

        self.check_mo2_button = QPushButton("Check installation")
        self.check_mo2_button.setObjectName("secondaryAction")
        self.check_mo2_button.setToolTip(
            "Check whether Skyrim's Proton prefix, MO2 installation and MO2 instances exist."
        )
        self.check_mo2_button.clicked.connect(self.check_mo2_installation)
        self.open_mo2_install_folder_button = QPushButton("Open MO2 installation folder")
        self.open_mo2_install_folder_button.setObjectName("secondaryAction")
        self.open_mo2_install_folder_button.setToolTip(
            "Open the verified MO2 program directory in your file manager."
        )
        self.open_mo2_install_folder_button.clicked.connect(self.open_mo2_installation_folder)

        # The existing progress widget remains the single progress surface used
        # by environment scans and setup operations.
        progress_panel = QFrame()
        progress_panel.setObjectName("runtimePanel")
        progress_layout = QVBoxLayout(progress_panel)
        progress_layout.setContentsMargins(16, 9, 16, 10)
        progress_layout.setSpacing(7)
        progress_header = QHBoxLayout()
        self.progress_label = QLabel("Ready")
        self.progress_label.setObjectName("section")
        progress_header.addWidget(self.progress_label, 1)
        progress_layout.addLayout(progress_header)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setMinimumHeight(22)
        self.progress.setMinimumWidth(260)
        progress_layout.addWidget(self.progress)
        self.progress_panel = progress_panel
        progress_panel.hide()
        setup_layout.addWidget(progress_panel)

        configuration_grid = QGridLayout()
        configuration_grid.setHorizontalSpacing(16)
        configuration_grid.setVerticalSpacing(14)

        # Preserve game_panel.detail_label: EnvironmentWorkflowMixin updates it
        # after each read-only Skyrim discovery pass.
        self.game_panel = QFrame()
        self.game_panel.setObjectName("environmentCard")
        game_layout = QHBoxLayout(self.game_panel)
        game_layout.setContentsMargins(17, 14, 17, 14)
        game_layout.setSpacing(15)
        game_icon = QLabel("ᛟ")
        game_icon.setObjectName("environmentIcon")
        game_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        game_layout.addWidget(game_icon)
        game_details = QVBoxLayout()
        game_details.setSpacing(6)
        game_eyebrow = QLabel("GAME INSTALLATION")
        game_eyebrow.setObjectName("environmentEyebrow")
        game_details.addWidget(game_eyebrow)
        game_heading = QLabel("Skyrim Special Edition")
        game_heading.setObjectName("environmentHeading")
        game_details.addWidget(game_heading)
        self.game_panel.detail_label = QLabel("Waiting for the initial Steam library scan…")
        self.game_panel.detail_label.setObjectName("environmentPath")
        self.game_panel.detail_label.setWordWrap(True)
        game_details.addWidget(self.game_panel.detail_label)
        game_layout.addLayout(game_details, 1)
        self.game_panel.setMinimumHeight(118)
        configuration_grid.addWidget(self.game_panel, 0, 0)

        runtime_panel = QFrame()
        runtime_panel.setObjectName("environmentCard")
        runtime_layout = QHBoxLayout(runtime_panel)
        runtime_layout.setContentsMargins(17, 14, 17, 14)
        runtime_layout.setSpacing(15)
        runtime_icon = QLabel("⚗")
        runtime_icon.setObjectName("environmentIcon")
        runtime_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        runtime_layout.addWidget(runtime_icon)
        runtime_details = QVBoxLayout()
        runtime_details.setSpacing(6)
        runtime_eyebrow = QLabel("COMPATIBILITY LAYER")
        runtime_eyebrow.setObjectName("environmentEyebrow")
        runtime_details.addWidget(runtime_eyebrow)
        runtime_heading = QLabel("Proton Runtime")
        runtime_heading.setObjectName("environmentHeading")
        runtime_details.addWidget(runtime_heading)
        runtime_caption = QLabel("Runtime used by MO2 and Skyrim.")
        runtime_caption.setObjectName("environmentPath")
        runtime_details.addWidget(runtime_caption)
        self.proton_combo = QComboBox()
        self.proton_combo.setObjectName("runtimePicker")
        style_combo_popup(self.proton_combo)
        self.proton_combo.setMinimumWidth(180)
        self.proton_combo.setSizePolicy(
            QSizePolicy.Policy.MinimumExpanding,
            QSizePolicy.Policy.Fixed,
        )
        self.proton_combo.setMinimumHeight(36)
        self.proton_combo.currentIndexChanged.connect(self._save_selection)
        runtime_details.addWidget(self.proton_combo)
        self.runtime_status = QLabel("Looking for Proton…")
        self.runtime_status.setObjectName("environmentStatus")
        self.runtime_status.setWordWrap(True)
        runtime_details.addWidget(self.runtime_status)
        runtime_layout.addLayout(runtime_details, 1)
        runtime_panel.setMinimumHeight(118)
        configuration_grid.addWidget(runtime_panel, 0, 1)
        configuration_grid.setColumnStretch(0, 1)
        configuration_grid.setColumnStretch(1, 1)
        setup_layout.addLayout(configuration_grid)

        self.mo2_panel = panel("MOD ORGANIZER 2", "Checking the installation…")
        prefix_path, install_path, game_path = initial_mo2_dialog_paths(self.mo2_state)
        self.mo2_library_widget = Mo2LibraryDialog(
            self, prefix_path=prefix_path, install_path=install_path,
            game_path=game_path, proton_path=self._saved_settings.get("proton", ""),
        )
        setup_layout.addWidget(self.mo2_library_widget, 1)

        setup_scroll = QScrollArea()
        setup_scroll.setWidgetResizable(True)
        setup_scroll.setFrameShape(QFrame.Shape.NoFrame)
        setup_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        setup_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        setup_scroll.setWidget(setup_page)
        self.tabs.addTab(setup_scroll, "LAUNCH")

        modding_page = QWidget()
        modding_layout = QVBoxLayout(modding_page)
        modding_layout.setContentsMargins(18, 18, 18, 18)
        modding_layout.setSpacing(16)

        downgrader_intro = QLabel(
            "Prepare a supported Skyrim runtime using your already signed-in Steam client. "
            "Wyrd copies Steam Console commands but never asks for or handles your Steam "
            "password or Steam Guard code. MO2 remains in charge of mods, profiles and load order."
        )
        downgrader_intro.setObjectName("muted")
        downgrader_intro.setWordWrap(True)
        modding_layout.addWidget(downgrader_intro)

        runtime_panel = panel(
            "DETECTED SKYRIM RUNTIME",
            "The version is read from SkyrimSE.exe without launching Proton or changing the game."
        )
        self.downgrader_runtime_label = QLabel("Waiting for the Steam library scan…")
        self.downgrader_runtime_label.setObjectName("environmentPath")
        self.downgrader_runtime_label.setWordWrap(True)
        runtime_panel.layout().addWidget(self.downgrader_runtime_label)
        modding_layout.addWidget(runtime_panel)

        downgrader_panel = panel(
            "SKYRIM SE DOWNGRADER",
            "Steam edition only · Uses the signed-in Steam client · Targets: 1.5.97, 1.6.640 and 1.6.1170."
        )
        downgrader_form = QGridLayout()
        downgrader_form.setHorizontalSpacing(14)
        downgrader_form.setVerticalSpacing(12)

        target_label = QLabel("Target runtime")
        target_label.setObjectName("environmentEyebrow")
        self.downgrader_target_picker = QComboBox()
        self.downgrader_target_picker.setObjectName("downgraderTargetPicker")
        style_combo_popup(self.downgrader_target_picker)
        from skyrim_depot_catalog import supported_downgrade_targets
        for target in supported_downgrade_targets():
            self.downgrader_target_picker.addItem(
                f"{target.executable_version}  ·  ~{target.estimated_download_gb} GB download",
                target.key,
            )
        downgrader_form.addWidget(target_label, 0, 0)
        downgrader_form.addWidget(self.downgrader_target_picker, 0, 1)

        downgrader_form.setColumnStretch(1, 1)
        downgrader_panel.layout().addLayout(downgrader_form)

        commands_panel = QFrame()
        commands_panel.setObjectName("downgraderCommandsPanel")
        commands_layout = QVBoxLayout(commands_panel)
        commands_layout.setContentsMargins(0, 8, 0, 4)
        commands_layout.setSpacing(8)
        commands_heading = QLabel("STEAM CONSOLE COMMANDS")
        commands_heading.setObjectName("environmentEyebrow")
        commands_layout.addWidget(commands_heading)
        commands_hint = QLabel(
            "Commands for the selected runtime. Copy each one, run it in Steam Console, "
            "then confirm its completion before moving to the next depot."
        )
        commands_hint.setObjectName("muted")
        commands_hint.setWordWrap(True)
        commands_layout.addWidget(commands_hint)

        self.downgrader_depot_command_fields = {}
        self.downgrader_depot_copy_buttons = {}
        self.downgrader_depot_complete_buttons = {}
        self.downgrader_depot_status_labels = {}
        selected_target = self.downgrader_target_picker.currentData()
        for index, command_info in enumerate(steam_console_commands(selected_target), start=1):
            depot_id = command_info["depot_id"]
            command_row = QHBoxLayout()
            command_row.setSpacing(8)

            number_label = QLabel(f"{index}.")
            number_label.setObjectName("environmentEyebrow")
            number_label.setFixedWidth(22)
            command_row.addWidget(number_label)

            depot_label = QLabel(depot_id)
            depot_label.setObjectName("muted")
            depot_label.setFixedWidth(58)
            command_row.addWidget(depot_label)

            command_field = QLineEdit(command_info["command"])
            command_field.setObjectName(f"depotCommandField{depot_id}")
            command_field.setReadOnly(True)
            command_field.setClearButtonEnabled(False)
            command_field.setToolTip("Exact Steam Console command for this Skyrim depot and selected manifest.")
            self.downgrader_depot_command_fields[depot_id] = command_field
            command_row.addWidget(command_field, 1)

            copy_button = QPushButton("Copy")
            copy_button.setObjectName(f"depotCopyButton{depot_id}")
            copy_button.setFixedWidth(76)
            copy_button.clicked.connect(
                lambda checked=False, current=depot_id: self.copy_skyrim_depot_command(current)
            )
            self.downgrader_depot_copy_buttons[depot_id] = copy_button
            command_row.addWidget(copy_button)

            complete_button = QPushButton("Mark complete")
            complete_button.setObjectName(f"depotCompleteButton{depot_id}")
            complete_button.setFixedWidth(122)
            complete_button.clicked.connect(
                lambda checked=False, current=depot_id: self.confirm_skyrim_depot_complete(current)
            )
            self.downgrader_depot_complete_buttons[depot_id] = complete_button
            command_row.addWidget(complete_button)

            status_label = QLabel("Not started")
            status_label.setObjectName("muted")
            status_label.setMinimumWidth(104)
            self.downgrader_depot_status_labels[depot_id] = status_label
            command_row.addWidget(status_label)

            commands_layout.addLayout(command_row)

        downgrader_panel.layout().addWidget(commands_panel)
        self.downgrader_target_picker.currentIndexChanged.connect(
            self._refresh_downgrader_summary
        )

        automation_row = QHBoxLayout()
        self.downgrader_automation_probe_button = QPushButton("Inspect Steam Console bridge")
        self.downgrader_automation_probe_button.setObjectName("secondaryAction")
        self.downgrader_automation_probe_button.setToolTip(
            "Read-only SharedJSContext inspection over loopback CDP. Checks Steam Console API "
            "availability without sending any console command."
        )
        self.downgrader_automation_probe_button.clicked.connect(self.check_steam_automation_support)
        automation_row.addWidget(self.downgrader_automation_probe_button)

        self.downgrader_spew_probe_button = QPushButton("Test Steam output listener (15s)")
        self.downgrader_spew_probe_button.setObjectName("secondaryAction")
        self.downgrader_spew_probe_button.setToolTip(
            "Temporarily counts Steam backend spew and CEF Console API events for 15 seconds. "
            "Run the read-only Steam Console query 'find download_depot' during that window. "
            "Wyrd stores categories and counts only, never event text."
        )
        self.downgrader_spew_probe_button.clicked.connect(self.test_steam_spew_listener)
        automation_row.addWidget(self.downgrader_spew_probe_button)
        automation_row.addStretch(1)
        downgrader_panel.layout().addLayout(automation_row)

        install_row = QHBoxLayout()
        self.downgrader_download_button = QPushButton("Start / resume download")
        self.downgrader_download_button.setObjectName("primaryAction")
        self.downgrader_download_button.setToolTip(
            "Checks free space for the estimated Steam depot download, a full staging-copy "
            "proxy based on the current game folder, and a safety reserve before starting. "
            "Then starts Steam if needed, opens its Console and copies the first command. "
            "Existing sessions resume without resetting depot progress."
        )
        self.downgrader_download_button.clicked.connect(self.start_skyrim_downgrade_download)
        install_row.addWidget(self.downgrader_download_button)
        self.downgrader_stage_button = QPushButton("Verify depots & stage")
        self.downgrader_stage_button.setObjectName("secondaryAction")
        self.downgrader_stage_button.setToolTip(
            "After all three depots are confirmed and Steam is closed, checks the exact unique "
            "staged payload size plus a safety reserve before writing the staging directory."
        )
        self.downgrader_stage_button.clicked.connect(self.prepare_skyrim_downgrade)
        install_row.addWidget(self.downgrader_stage_button)
        self.downgrader_apply_button = QPushButton("Apply verified downgrade")
        self.downgrader_apply_button.setObjectName("primaryAction")
        self.downgrader_apply_button.setToolTip(
            "Available after the staged Skyrim executable matches the selected target."
        )
        self.downgrader_apply_button.clicked.connect(self.apply_skyrim_downgrade)
        install_row.addWidget(self.downgrader_apply_button)
        self.downgrader_restore_button = QPushButton("Restore original game")
        self.downgrader_restore_button.setObjectName("secondaryAction")
        self.downgrader_restore_button.setToolTip(
            "Restores a retained Wyrd backup of the original Skyrim game folder."
        )
        self.downgrader_restore_button.clicked.connect(self.restore_skyrim_backup)
        install_row.addWidget(self.downgrader_restore_button)
        downgrader_panel.layout().addLayout(install_row)

        self.downgrader_progress = QProgressBar()
        self.downgrader_progress.setRange(0, 100)
        self.downgrader_progress.setValue(0)
        self.downgrader_progress.hide()
        downgrader_panel.layout().addWidget(self.downgrader_progress)
        self.downgrader_status_label = QLabel(
            "Three numbered depot commands are shown above. Copy, run and confirm each one; staging unlocks when all three are complete."
        )
        self.downgrader_status_label.setObjectName("muted")
        self.downgrader_status_label.setWordWrap(True)
        downgrader_panel.layout().addWidget(self.downgrader_status_label)
        modding_layout.addWidget(downgrader_panel)

        safety_panel = panel(
            "BEFORE APPLYING A DOWNGRADE",
            "Before downloading, Wyrd estimates room for the depot payload plus a full staging copy. "
            "Before staging, it measures the actual unique depot payload and requires an additional safety reserve. "
            "The Apply confirmation shows the staged size, file count and exact backup destination. "
            "Wyrd requires Steam, MO2 and Skyrim to be closed for staging/apply/restore and will not terminate them. "
            "The complete current game folder is retained as a sibling backup. The AppID "
            "489830 Proton prefix, saves, MO2 instances and profiles are not modified. "
            "Steam may update the game again unless you manage its update policy yourself."
        )
        modding_layout.addWidget(safety_panel)
        modding_layout.addStretch(1)

        modding_scroll = QScrollArea()
        modding_scroll.setWidgetResizable(True)
        modding_scroll.setFrameShape(QFrame.Shape.NoFrame)
        modding_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        modding_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        modding_scroll.setWidget(modding_page)
        self.tabs.addTab(modding_scroll, "MODDING TOOLS")

        maintenance_page = QWidget()
        maintenance_layout = QVBoxLayout(maintenance_page)
        maintenance_layout.setContentsMargins(18, 20, 18, 18)
        maintenance_layout.setSpacing(18)
        maintenance_layout.addWidget(self.precheck_panel)
        mo2_tools_panel = panel(
            "MO2 INSTALLATION TOOLS",
            "Inspect the current MO2 installation or open its verified program folder. "
            "These actions do not modify your instances, profiles or mod data."
        )
        mo2_tools_actions = QHBoxLayout()
        mo2_tools_actions.setSpacing(10)
        mo2_tools_actions.addWidget(self.check_mo2_button)
        add_info_button(
            mo2_tools_actions, self, "Check installation",
            "Runs a read-only diagnostic of Skyrim, its Proton prefix, the MO2 program files and discovered MO2 instances. It does not install, remove or modify anything."
        )
        mo2_tools_actions.addSpacing(8)
        mo2_tools_actions.addWidget(self.open_mo2_install_folder_button)
        add_info_button(
            mo2_tools_actions, self, "Open MO2 installation folder",
            "Opens the verified MO2 program installation directory in your file manager. This is the application folder, not an instance's mods, profiles or downloads."
        )
        mo2_tools_actions.addStretch(1)
        mo2_tools_panel.layout().addLayout(mo2_tools_actions)
        maintenance_layout.addWidget(mo2_tools_panel)

        registry_panel = panel(
            "SKYRIM GAME-PATH REPAIR",
            "Repair the Bethesda Installed Path in Skyrim's existing Steam prefix when MO2 "
            "shows an outdated drive path. This is an explicit, verified action; refresh remains read-only."
        )
        registry_actions = QHBoxLayout()
        self.repair_skyrim_registry_button = QPushButton("Repair Skyrim Registry Path")
        self.repair_skyrim_registry_button.setObjectName("secondaryAction")
        self.repair_skyrim_registry_button.setToolTip(
            "Checks the existing Bethesda Installed Path first. If it already matches, regedit is skipped; otherwise uses the dynamically verified Proton drive mapping to update only Skyrim's Bethesda "
            "Installed Path in AppID 489830 compatdata, then verifies the persisted value directly in system.reg."
        )
        self.repair_skyrim_registry_button.clicked.connect(self.repair_skyrim_registry)
        registry_actions.addWidget(self.repair_skyrim_registry_button)
        add_info_button(
            registry_actions, self, "Repair Skyrim Registry Path",
            "Requires Skyrim to be closed; Steam and MO2 may remain open. Checks the current value first and skips regedit when it already matches. Updates only the Bethesda Installed Path "
            "registry value in Skyrim's existing AppID 489830 prefix. Wyrd imports it through Proton "
            "and verifies the persisted value in system.reg. It does not reset the prefix or touch saves, MO2 data or game files."
        )
        registry_actions.addStretch(1)
        registry_panel.layout().addLayout(registry_actions)
        maintenance_layout.addWidget(registry_panel)

        diagnostics_grid = QGridLayout()
        diagnostics_grid.setHorizontalSpacing(18)
        diagnostics_grid.setVerticalSpacing(18)

        proton_diagnostics_panel = panel(
            "PROTON DIAGNOSTICS",
            "Check the selected runtime locally. This does not launch Skyrim or prove in-game compatibility."
        )
        proton_diagnostics_row = QHBoxLayout()
        self.test_proton_button = QPushButton("Test selected Proton")
        self.test_proton_button.setObjectName("secondaryAction")
        self.test_proton_button.clicked.connect(self.test_selected_proton)
        proton_diagnostics_row.addWidget(self.test_proton_button)
        add_info_button(proton_diagnostics_row, self, "Test selected Proton", "Runs a local, read-only preflight of the selected Proton runtime. It checks that the runtime folder, executable launcher and payload are present. It does not launch Skyrim, modify the prefix, or prove that a game will work.")
        proton_diagnostics_row.addStretch(1)
        proton_diagnostics_panel.layout().addLayout(proton_diagnostics_row)
        diagnostics_grid.addWidget(proton_diagnostics_panel, 0, 0)

        self.audio_panel = panel(
            "AUDIO OPTIONS",
            "Optional launch-time compatibility setting. This does not inspect or modify Wine/Proton audio libraries."
        )
        audio_layout = self.audio_panel.layout()
        audio_actions = QHBoxLayout()
        self.xaudio_override_checkbox = QCheckBox("Enable XAudio2 compatibility override")
        self.xaudio_override_checkbox.setChecked(bool(self._saved_settings.get("xaudio2_compat", False)))
        self.xaudio_override_checkbox.toggled.connect(self._save_audio_option)
        audio_actions.addWidget(self.xaudio_override_checkbox)
        add_info_button(
            audio_actions, self, "XAudio2 compatibility override",
            "Adds the XAudio2 compatibility override to Wyrd's existing SteamCompat launch. "
            "Leave it disabled unless you need it for Skyrim audio troubleshooting."
        )
        audio_actions.addStretch(1)
        audio_layout.addLayout(audio_actions)
        diagnostics_grid.addWidget(self.audio_panel, 0, 1)
        diagnostics_grid.setObjectName("maintenanceDiagnosticsGrid")
        # Keep both diagnostic panels visible; without attaching this grid,
        # Qt destroys the local Proton diagnostics panel and leaves Audio Options
        # orphaned outside the Maintenance page.
        maintenance_layout.addLayout(diagnostics_grid)

        recovery_panel = panel(
            "RECOVERY & MAINTENANCE",
            "Rarely needed actions. Wyrd's Python packages are separate from MO2's Proton installation; reset actions do not remove Skyrim saves or Steam files."
        )
        maintenance_row = QHBoxLayout()
        self.reset_mo2_button = QPushButton("Remove MO2 Completely")
        self.reset_mo2_button.setToolTip(
            "Removes the MO2 program and all discovered MO2 instances/data inside Skyrim's AppID 489830 prefix. Skyrim's prefix, game files and saves are preserved."
        )
        self.reset_mo2_button.clicked.connect(self.reset_managed_mo2)
        maintenance_row.addWidget(self.reset_mo2_button)
        add_info_button(
            maintenance_row, self, "Remove MO2 Completely",
            "Removes MO2 program files and all discovered instance folders in the existing Skyrim AppID 489830 prefix, including profiles, mods, downloads, overwrite and cache stored inside those folders. Removes Wyrd's exact MO2 installer cache. Requires MO2 and Skyrim to be closed; Steam may remain open. Clears MO2's stale CurrentInstance pointer while preserving Skyrim's Bethesda Installed Path registry value for Bethesda-launched workflows. Wyrd checks that value on first launch and before opening MO2, and only runs regedit when it is missing or incorrect. External custom storage outside the listed MO2 folders is shown in the confirmation and left untouched. Skyrim's Steam prefix itself, game files and saves are never deleted."
        )
        self.reset_settings_button = QPushButton("Reset Wyrd Settings")
        self.reset_settings_button.setToolTip(
            "Resets Wyrd preferences; MO2 files and existing instances are left untouched. First-launch setup appears on the next application launch."
        )
        self.reset_settings_button.clicked.connect(self.reset_wyrd_preferences)
        maintenance_row.addWidget(self.reset_settings_button)
        add_info_button(maintenance_row, self, "Reset Wyrd Settings", "Resets Wyrd preferences without changing MO2 files or instances. It does not launch first-time setup immediately; setup is offered on the next application launch.")
        maintenance_row.addStretch(1)
        recovery_panel.layout().addLayout(maintenance_row)
        maintenance_layout.addWidget(recovery_panel)
        maintenance_layout.addStretch(1)
        maintenance_scroll = QScrollArea()
        maintenance_scroll.setWidgetResizable(True)
        maintenance_scroll.setFrameShape(QFrame.Shape.NoFrame)
        maintenance_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        maintenance_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        maintenance_scroll.setWidget(maintenance_page)
        self.tabs.addTab(maintenance_scroll, "MAINTENANCE")

        logs_page = QWidget()
        logs_layout = QVBoxLayout(logs_page)
        logs_layout.setContentsMargins(16, 16, 16, 16)
        logs_layout.setSpacing(16)
        self.logs_tabs = QTabWidget()
        self.logs_tabs.setObjectName("logsTabs")

        application_page = QWidget()
        application_layout = QVBoxLayout(application_page)
        application_layout.setContentsMargins(8, 8, 8, 8)
        application_layout.setSpacing(12)
        application_panel = panel(
            "APPLICATION ACTIVITY",
            "Wyrd detection, installation, settings and application errors. Persistent, newest entries at the bottom."
        )
        application_header = QHBoxLayout()
        application_header.addStretch(1)
        self.refresh_application_logs_button = QPushButton("Refresh")
        self.refresh_application_logs_button.setObjectName("secondaryAction")
        self.refresh_application_logs_button.clicked.connect(self.refresh_application_log_view)
        application_header.addWidget(self.refresh_application_logs_button)
        application_panel.layout().addLayout(application_header)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(1000)
        self.log_view.setPlaceholderText("Wyrd messages will appear here as you use the application.")
        application_panel.layout().addWidget(self.log_view, 1)
        application_layout.addWidget(application_panel, 1)
        self.logs_tabs.addTab(application_page, "Application")

        launch_page = QWidget()
        launch_layout = QVBoxLayout(launch_page)
        launch_layout.setContentsMargins(8, 8, 8, 8)
        launch_layout.setSpacing(12)
        launch_panel = panel(
            "STEAMCOMPAT LAUNCH",
            "Persistent output from the MO2 to Proton to Skyrim launch handoff."
        )
        launch_header = QHBoxLayout()
        launch_header.addStretch(1)
        self.refresh_launch_logs_button = QPushButton("Refresh")
        self.refresh_launch_logs_button.setObjectName("secondaryAction")
        self.refresh_launch_logs_button.clicked.connect(self.refresh_launch_log_view)
        launch_header.addWidget(self.refresh_launch_logs_button)
        launch_panel.layout().addLayout(launch_header)
        self.launch_log_view = QPlainTextEdit()
        self.launch_log_view.setReadOnly(True)
        self.launch_log_view.setMaximumBlockCount(3000)
        self.launch_log_view.setPlaceholderText("The persistent Skyrim launch log will appear here.")
        launch_panel.layout().addWidget(self.launch_log_view, 1)
        launch_layout.addWidget(launch_panel, 1)
        self.logs_tabs.addTab(launch_page, "Launch")

        system_page = QWidget()
        system_layout = QVBoxLayout(system_page)
        system_layout.setContentsMargins(8, 8, 8, 8)
        system_layout.setSpacing(12)
        system_panel = panel(
            "SYSTEM SNAPSHOT",
            "Read-only host memory and Wine / Proton process inventory. This is a diagnostic snapshot, not a complete system journal."
        )
        system_header = QHBoxLayout()
        system_header.addStretch(1)
        self.refresh_system_logs_button = QPushButton("Refresh snapshot")
        self.refresh_system_logs_button.setObjectName("secondaryAction")
        self.refresh_system_logs_button.clicked.connect(self.refresh_system_log_view)
        system_header.addWidget(self.refresh_system_logs_button)
        system_panel.layout().addLayout(system_header)
        self.system_log_view = QPlainTextEdit()
        self.system_log_view.setReadOnly(True)
        self.system_log_view.setMaximumBlockCount(500)
        self.system_log_view.setPlaceholderText("Refresh to inspect current host memory and Wine / Proton processes.")
        system_panel.layout().addWidget(self.system_log_view, 1)
        system_layout.addWidget(system_panel, 1)
        self.logs_tabs.addTab(system_page, "System")

        logs_layout.addWidget(self.logs_tabs, 1)
        logs_scroll = QScrollArea()
        logs_scroll.setWidgetResizable(True)
        logs_scroll.setFrameShape(QFrame.Shape.NoFrame)
        logs_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        logs_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        logs_scroll.setWidget(logs_page)
        self.tabs.addTab(logs_scroll, "LOGS")

