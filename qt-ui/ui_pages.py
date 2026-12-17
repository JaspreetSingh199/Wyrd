"""MainWindow page construction, kept separate from window lifecycle/state."""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QPlainTextEdit,
    QPushButton, QToolButton, QVBoxLayout, QGridLayout, QWidget, QScrollArea,
    QTabWidget, QTabBar, QSizePolicy, QProgressBar, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView, QStackedWidget,
)
from mo2_library_dialog import Mo2LibraryDialog
from ui_artwork import ArtworkFrame
from ui_components import add_info_button, panel, style_combo_popup
from ui_path_helpers import initial_mo2_dialog_paths
from reshade_maintenance import ReShadeMaintenancePanel


class _LoginQrOverlayHost(QFrame):
    """A child overlay that covers the login controls without opening a dialog."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.qr_overlay = QFrame(self)
        self.qr_overlay.setObjectName("downgraderQrOverlay")
        self.qr_overlay.hide()

    def show_qr_overlay(self, visible: bool) -> None:
        self.setMinimumHeight(268 if visible else 0)
        self.qr_overlay.setGeometry(self.rect())
        self.qr_overlay.setVisible(visible)
        if visible:
            self.qr_overlay.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.qr_overlay.setGeometry(self.rect())
        if self.qr_overlay.isVisible():
            self.qr_overlay.raise_()


class _EvenTabBar(QTabBar):
    """Give a small tool-tab row equal-width tabs across its available width."""

    def tabSizeHint(self, index):
        hint = QTabBar.tabSizeHint(self, index)
        count = self.count()
        if count > 1:
            common_width = max(
                QTabBar.tabSizeHint(self, tab_index).width()
                for tab_index in range(count)
            )
            hint.setWidth(common_width)
        return hint


class _AnimatedDisclosure(QWidget):
    """Full-width, animated disclosure row for secondary page content."""

    def __init__(
        self, title: str, content: QWidget, parent=None, *, expanded: bool = False
    ) -> None:
        super().__init__(parent)
        self._content = content
        self._expanded = bool(expanded)
        self._animation = QPropertyAnimation(content, b"maximumHeight", self)
        self._animation.setDuration(180)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.finished.connect(self._finish_animation)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.button = QToolButton()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.button.setObjectName("disclosureToggle")
        self.button.setStyleSheet(
            "QToolButton#disclosureToggle {"
            " text-align: left; padding: 8px 14px; border: 1px solid #64777b;"
            " border-radius: 7px; background: #192a30; color: #d8dfdc; font-weight: 600;"
            "}"
            "QToolButton#disclosureToggle:hover { background: #243a40; border-color: #b49a68; }"
            "QToolButton#disclosureToggle:checked { background: #263c41; border-color: #b49a68; }"
        )
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.setText(title)
        self.button.setCheckable(True)
        self.button.setChecked(self._expanded)
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.button.setArrowType(
            Qt.ArrowType.DownArrow if self._expanded else Qt.ArrowType.RightArrow
        )
        self.button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.button.setFixedHeight(38)
        self.button.clicked.connect(self.set_expanded)
        layout.addWidget(self.button)

        if self._expanded:
            content.setMaximumHeight(16777215)
            content.show()
        else:
            content.setMaximumHeight(0)
            content.hide()
        layout.addWidget(content)

    def is_expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self._animation.stop()
        self.button.setArrowType(
            Qt.ArrowType.DownArrow if self._expanded else Qt.ArrowType.RightArrow
        )
        self.button.setChecked(self._expanded)
        if self._expanded:
            self._content.setVisible(True)
            self._content.layout().activate()
            target = max(1, self._content.sizeHint().height())
            start = self._content.maximumHeight()
            if start >= 16777215:
                start = 0
                self._content.setMaximumHeight(0)
            self._animation.setStartValue(start)
            self._animation.setEndValue(target)
        else:
            self._animation.setStartValue(self._content.height())
            self._animation.setEndValue(0)
        self._animation.start()

    def _finish_animation(self) -> None:
        if self._expanded:
            self._content.setMaximumHeight(16777215)
        else:
            self._content.hide()
            self._content.setMaximumHeight(0)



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

        # Compact tool-health summary on the Launch page. The status dot is
        # read-only; the adjacent spanner opens the tool's guarded recovery flow.
        self.main_tool_health_panel = QFrame()
        self.main_tool_health_panel.setObjectName("statusPanel")
        health_layout = QVBoxLayout(self.main_tool_health_panel)
        health_layout.setContentsMargins(16, 11, 16, 11)
        health_layout.setSpacing(7)
        health_heading = QLabel("TOOL HEALTH")
        health_heading.setObjectName("section")
        health_layout.addWidget(health_heading)
        self.main_tool_health_rows = QVBoxLayout()
        self.main_tool_health_rows.setSpacing(5)
        health_layout.addLayout(self.main_tool_health_rows)
        self.main_tool_health_status = QLabel("Tool checks will appear after the environment scan.")
        self.main_tool_health_status.setObjectName("muted")
        self.main_tool_health_status.setWordWrap(True)
        health_layout.addWidget(self.main_tool_health_status)
        setup_layout.addWidget(self.main_tool_health_panel)

        decoration_note = QLabel(
            "WINDOW DECORATIONS  ·  MO2's title bar and minimize, maximize and close buttons "
            "are drawn by your desktop environment's window decoration (through Wine/Proton), "
            "not Wyrd's application theme. Change their appearance in your desktop environment's "
            "window decoration settings. This may also affect other applications."
        )
        decoration_note.setObjectName("muted")
        decoration_note.setWordWrap(True)
        setup_layout.addWidget(decoration_note)

        setup_scroll = QScrollArea()
        setup_scroll.setWidgetResizable(True)
        setup_scroll.setFrameShape(QFrame.Shape.NoFrame)
        setup_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        setup_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        setup_scroll.setWidget(setup_page)
        self.tabs.addTab(setup_scroll, "LAUNCH")


        troubleshooting_page = QWidget()
        troubleshooting_layout = QVBoxLayout(troubleshooting_page)
        troubleshooting_layout.setContentsMargins(18, 20, 18, 18)
        troubleshooting_layout.setSpacing(18)
        troubleshooting_layout.addWidget(self.precheck_panel)

        maintenance_page = QWidget()
        maintenance_layout = QVBoxLayout(maintenance_page)
        maintenance_layout.setContentsMargins(18, 20, 18, 18)
        maintenance_layout.setSpacing(18)

        reshade_support_panel = panel(
            "RESHADE MAINTENANCE",
            "Check and repair ReShade directly from this page. Select the tasks you need, watch live progress, "
            "and review the activity log below. Compiler installation is optional and can be rolled back."
        )
        self.reshade_maintenance_panel = ReShadeMaintenancePanel(None, reshade_support_panel)
        reshade_support_panel.layout().addWidget(self.reshade_maintenance_panel)
        troubleshooting_layout.addWidget(reshade_support_panel)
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
        troubleshooting_layout.addWidget(mo2_tools_panel)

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
        troubleshooting_layout.addWidget(registry_panel)

        mo2_font_panel = panel(
            "MO2 APPEARANCE",
            "If MO2's text or controls are difficult to read, try changing the Style under MO2 Settings → Theme. "
            "Different themes may provide a more comfortable font size and overall appearance."
        )
        mo2_font_actions = QHBoxLayout()
        self.wine_theme_decorations_button = QPushButton("Set Title Bar Colours")
        self.wine_theme_decorations_button.setObjectName("secondaryAction")
        self.wine_theme_decorations_button.setToolTip(
            "Backs up user.reg and applies Wyrd's active/inactive title-bar and frame colours. Does not replace window buttons or alter KDE decorations."
        )
        self.wine_theme_decorations_button.clicked.connect(self.set_wyrd_wine_decorations)
        mo2_font_actions.addWidget(self.wine_theme_decorations_button)
        self.wine_theme_decorations_revert_button = QPushButton("Revert Title Bar Colours")
        self.wine_theme_decorations_revert_button.setObjectName("secondaryAction")
        self.wine_theme_decorations_revert_button.clicked.connect(self.revert_wyrd_wine_decorations)
        mo2_font_actions.addWidget(self.wine_theme_decorations_revert_button)
        self.winecfg_button = QPushButton("Open Wine Configuration")
        self.winecfg_button.setObjectName("secondaryAction")
        self.winecfg_button.setToolTip(
            "Opens winecfg through the selected Proton runtime inside Skyrim's existing AppID 489830 prefix."
        )
        self.winecfg_button.clicked.connect(self.open_proton_winecfg)
        mo2_font_actions.addWidget(self.winecfg_button)
        mo2_font_actions.addStretch(1)
        mo2_font_panel.layout().addLayout(mo2_font_actions)
        troubleshooting_layout.addWidget(mo2_font_panel)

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
        troubleshooting_layout.addLayout(diagnostics_grid)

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

        # Central backup inventory belongs with maintenance and recovery, not version switching.
        backup_manager_panel = panel(
            "BACKUP MANAGER",
            "One inventory for Wyrd's persistent recovery copies. Restore and delete actions re-check ownership and integrity; "
            "backups required by an active protection or recovery transaction remain protected.",
        )
        backup_manager_panel.setObjectName("backupManagerPanel")
        self.backup_inventory_tabs = QTabWidget()
        self.backup_inventory_tabs.setObjectName("backupInventoryTabs")
        self.backup_inventory_tables = {}
        backup_categories = (
            ("Skyrim", "game"),
            ("MO2", "mo2"),
            ("MO2 Profile", "mo2_profile"),
            ("Steam", "manifest"),
            ("ContentCatalog", "catalog"),
            ("ReShade", "reshade"),
            ("ENB", "enb"),
            ("Registry", "registry"),
        )
        for tab_label, category in backup_categories:
            table = QTableWidget(0, 5)
            table.setObjectName(f"backupInventoryTable_{category}")
            table.setHorizontalHeaderLabels(
                ["Type", "Backup", "Modified", "Size", "State"]
            )
            table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.setAlternatingRowColors(True)
            table.setShowGrid(False)
            table.verticalHeader().setVisible(False)
            table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
            table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
            table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
            table.setMinimumHeight(185)
            table.itemSelectionChanged.connect(self._update_backup_manager_controls)
            self.backup_inventory_tables[category] = table
            self.backup_inventory_tabs.addTab(table, tab_label)
        self.backup_inventory_table = self.backup_inventory_tables["game"]
        self.backup_inventory_tabs.currentChanged.connect(self._select_backup_inventory_tab)
        backup_manager_panel.layout().addWidget(self.backup_inventory_tabs)
        backup_actions = QHBoxLayout()
        self.backup_registry_button = QPushButton("Back up Registry")
        self.backup_registry_button.setObjectName("secondaryAction")
        self.backup_registry_button.setToolTip("Create a verified snapshot of the existing Skyrim AppID 489830 Proton registry hives.")
        self.backup_registry_button.clicked.connect(self.create_registry_backup_from_manager)
        backup_actions.addWidget(self.backup_registry_button)
        self.backup_refresh_button = QPushButton("Refresh")
        self.backup_refresh_button.setObjectName("secondaryAction")
        self.backup_refresh_button.clicked.connect(self.refresh_backup_inventory)
        backup_actions.addWidget(self.backup_refresh_button)
        self.backup_open_button = QPushButton("Open Folder")
        self.backup_open_button.setObjectName("secondaryAction")
        self.backup_open_button.clicked.connect(self.open_selected_backup_folder)
        self.backup_open_button.setEnabled(False)
        backup_actions.addWidget(self.backup_open_button)
        self.backup_restore_button = QPushButton("Restore")
        self.backup_restore_button.setObjectName("primaryAction")
        self.backup_restore_button.clicked.connect(self.restore_selected_backup)
        self.backup_restore_button.setEnabled(False)
        backup_actions.addWidget(self.backup_restore_button)
        self.backup_delete_button = QPushButton("Delete")
        self.backup_delete_button.setObjectName("dangerAction")
        self.backup_delete_button.clicked.connect(self.delete_selected_backup)
        self.backup_delete_button.setEnabled(False)
        backup_actions.addWidget(self.backup_delete_button)
        backup_actions.addStretch(1)
        backup_manager_panel.layout().addLayout(backup_actions)
        self.backup_inventory_status = QLabel("Refresh to discover Wyrd-managed recovery copies.")
        self.backup_inventory_status.setObjectName("muted")
        self.backup_inventory_status.setWordWrap(True)
        backup_manager_panel.layout().addWidget(self.backup_inventory_status)
        maintenance_layout.addWidget(backup_manager_panel)
        maintenance_layout.addStretch(1)
        troubleshooting_layout.addStretch(1)
        troubleshooting_scroll = QScrollArea()
        troubleshooting_scroll.setWidgetResizable(True)
        troubleshooting_scroll.setFrameShape(QFrame.Shape.NoFrame)
        troubleshooting_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        troubleshooting_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        troubleshooting_scroll.setWidget(troubleshooting_page)
        self.tabs.addTab(troubleshooting_scroll, "TROUBLESHOOTING")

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

        downgrader_page = QWidget()
        downgrader_layout = QVBoxLayout(downgrader_page)
        downgrader_layout.setContentsMargins(16, 16, 16, 16)
        downgrader_layout.setSpacing(14)

        downgrader_heading = QLabel("SKYRIM VERSION MANAGER")
        downgrader_heading.setObjectName("heading")
        downgrader_layout.addWidget(downgrader_heading)
        downgrader_intro = QLabel(
            "Download a pinned, complete Skyrim Special Edition depot set. "
            "Wyrd validates the payload and stages it separately before any explicit game replacement."
        )
        downgrader_intro.setObjectName("muted")
        downgrader_intro.setWordWrap(True)
        downgrader_layout.addWidget(downgrader_intro)

        downloader_panel = panel(
            "DEPOTDOWNLOADER",
            "Steam authentication and depot transfer are handled by the verified SteamRE DepotDownloader 3.4.0 release."
        )
        downloader_layout = downloader_panel.layout()

        target_row = QHBoxLayout()
        target_label = QLabel("Target Skyrim version")
        target_label.setObjectName("environmentPath")
        target_row.addWidget(target_label)
        self._downgrader_target_combo = QComboBox()
        self._downgrader_target_combo.setObjectName("runtimePicker")
        for version, description in (
            ("1.5.97", "1.5.97 · Skyrim SE"),
            ("1.6.640", "1.6.640 · Skyrim SE"),
            ("1.6.1170", "1.6.1170 · Skyrim SE"),
        ):
            self._downgrader_target_combo.addItem(description, version)
        initial_target = self._downgrader_target_combo.findData("1.5.97")
        if initial_target >= 0:
            self._downgrader_target_combo.setCurrentIndex(initial_target)
        style_combo_popup(self._downgrader_target_combo)
        self._downgrader_target_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        target_row.addWidget(self._downgrader_target_combo, 1)
        target_row.addStretch(1)
        downloader_layout.addLayout(target_row)

        self._downgrader_login_host = _LoginQrOverlayHost()
        self._downgrader_login_host.setObjectName("downgraderLoginArea")
        login_host_layout = QVBoxLayout(self._downgrader_login_host)
        login_host_layout.setContentsMargins(0, 0, 0, 0)
        login_host_layout.setSpacing(8)

        login_row = QHBoxLayout()
        self._downgrader_remember_checkbox = QCheckBox("Remember Steam login (-remember-password)")
        self._downgrader_remember_checkbox.setToolTip(
            "When enabled, requests a persistent DepotDownloader Steam auth session and reuses "
            "the saved session on later downloads. The first remembered login is approved by QR."
        )
        self._downgrader_remember_checkbox.toggled.connect(
            self._save_downgrader_remember_preference
        )
        login_row.addWidget(self._downgrader_remember_checkbox)

        login_account = QLabel("Steam account: jasper180001")
        login_account.setObjectName("muted")
        login_row.addWidget(login_account)
        login_row.addStretch(1)
        login_host_layout.addLayout(login_row)

        auth_disclosure = QLabel(
            "Authentication storage: DepotDownloader writes refresh-token and Guard data to its own "
            ".NET per-user Isolated Storage after sign-in, even when this checkbox is off. "
            "Checking the box additionally requests a persistent session for reuse. "
            "Wyrd never reads, copies, backs up or deletes that account store. "
            "Uncheck the box to use QR authentication on each run."
        )
        auth_disclosure.setObjectName("muted")
        auth_disclosure.setWordWrap(True)
        login_host_layout.addWidget(auth_disclosure)
        downloader_layout.addWidget(self._downgrader_login_host)

        # This is an in-page child overlay, never a top-level window. The ×
        # button follows the same confirmation and cancellation path as Cancel
        # download; only the DepotDownloader child process is stopped.
        qr_overlay_layout = QHBoxLayout(self._downgrader_login_host.qr_overlay)
        qr_overlay_layout.setContentsMargins(14, 12, 14, 12)
        qr_overlay_layout.setSpacing(18)

        self._downgrader_qr_image = QLabel()
        self._downgrader_qr_image.setObjectName("downgraderQrImage")
        self._downgrader_qr_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._downgrader_qr_image.setFixedSize(236, 236)
        self._downgrader_qr_image.setText("Waiting for QR…")
        qr_overlay_layout.addWidget(self._downgrader_qr_image)

        qr_text_column = QVBoxLayout()
        qr_text_column.setSpacing(8)
        qr_header_row = QHBoxLayout()
        qr_title = QLabel("STEAM MOBILE SIGN-IN")
        qr_title.setObjectName("downgraderQrHeading")
        qr_header_row.addWidget(qr_title)
        qr_header_row.addStretch(1)

        self._downgrader_qr_close_button = QToolButton()
        self._downgrader_qr_close_button.setObjectName("downgraderQrClose")
        self._downgrader_qr_close_button.setText("×")
        self._downgrader_qr_close_button.setToolTip(
            "Cancel Steam sign-in and stop this DepotDownloader download."
        )
        self._downgrader_qr_close_button.setAutoRaise(True)
        self._downgrader_qr_close_button.clicked.connect(self._cancel_depot_download)
        qr_header_row.addWidget(self._downgrader_qr_close_button)
        qr_text_column.addLayout(qr_header_row)

        qr_detail = QLabel(
            "Scan this QR code with the Steam mobile app, then approve the sign-in request."
        )
        qr_detail.setObjectName("downgraderQrDetail")
        qr_detail.setWordWrap(True)
        qr_text_column.addWidget(qr_detail)

        self._downgrader_qr_status = QLabel("Waiting for Steam to provide its sign-in QR code…")
        self._downgrader_qr_status.setObjectName("downgraderQrStatus")
        self._downgrader_qr_status.setWordWrap(True)
        qr_text_column.addWidget(self._downgrader_qr_status)

        qr_hint = QLabel(
            "Use × or Cancel download to stop Steam sign-in and the DepotDownloader process. "
            "Steam, MO2 and Skyrim are not terminated."
        )
        qr_hint.setObjectName("muted")
        qr_hint.setWordWrap(True)
        qr_text_column.addWidget(qr_hint)
        qr_text_column.addStretch(1)
        qr_overlay_layout.addLayout(qr_text_column, 1)

        self._downgrader_readiness_label = QLabel(
            "Checking for previously downloaded Skyrim files…"
        )
        self._downgrader_readiness_label.setObjectName("muted")
        self._downgrader_readiness_label.setWordWrap(True)
        downloader_layout.addWidget(self._downgrader_readiness_label)

        self._downgrader_next_step_label = QLabel("Next step: waiting for download check…")
        self._downgrader_next_step_label.setObjectName("muted")
        self._downgrader_next_step_label.setWordWrap(True)
        downloader_layout.addWidget(self._downgrader_next_step_label)

        self._downgrader_manifest_status_label = QLabel(
            "Steam manifest protection: checking saved state…"
        )
        self._downgrader_manifest_status_label.setObjectName("muted")
        self._downgrader_manifest_status_label.setWordWrap(True)
        downloader_layout.addWidget(self._downgrader_manifest_status_label)

        self._downgrader_progress = QProgressBar()
        self._downgrader_progress.setRange(0, 1)
        self._downgrader_progress.setValue(0)
        downloader_layout.addWidget(self._downgrader_progress)

        self._downgrader_status_label = QLabel("Ready. Select a target and start a depot download.")
        self._downgrader_status_label.setObjectName("muted")
        self._downgrader_status_label.setWordWrap(True)
        downloader_layout.addWidget(self._downgrader_status_label)

        # Keep version-switch operations separate from recovery and protection tools.
        downgrade_row = QHBoxLayout()
        downgrade_row.setSpacing(8)

        self._downgrader_download_button = QPushButton("Download && Prepare")
        self._downgrader_download_button.setObjectName("primaryAction")
        self._downgrader_download_button.setToolTip(
            "Download the selected three-depot set when needed, then validate it and prepare the separate install folder. "
            "A matching saved download is reused."
        )
        self._downgrader_download_button.clicked.connect(self._start_download_and_prepare)
        downgrade_row.addWidget(self._downgrader_download_button)

        self._downgrader_cancel_button = QPushButton("Cancel")
        self._downgrader_cancel_button.setObjectName("secondaryAction")
        self._downgrader_cancel_button.setEnabled(False)
        self._downgrader_cancel_button.clicked.connect(self._cancel_depot_download)
        downgrade_row.addWidget(self._downgrader_cancel_button)

        self._downgrader_stage_button = QPushButton("Prepare Install Folder")
        self._downgrader_stage_button.setObjectName("secondaryAction")
        self._downgrader_stage_button.setToolTip(
            "Recheck saved depot files and rebuild the separate install-ready Skyrim folder without downloading again."
        )
        self._downgrader_stage_button.setEnabled(False)
        self._downgrader_stage_button.clicked.connect(self._start_downgrade_staging)
        self._downgrader_stage_button.hide()

        self._downgrader_backup_button = QPushButton("Backup Skyrim")
        self._downgrader_backup_button.setObjectName("secondaryAction")
        self._downgrader_backup_button.setToolTip(
            "Create a separate verified backup of the currently installed Skyrim folder."
        )
        self._downgrader_backup_button.setEnabled(False)
        self._downgrader_backup_button.clicked.connect(self._start_pre_apply_backup)
        downgrade_row.addWidget(self._downgrader_backup_button)

        self._downgrader_apply_button = QPushButton("Switch version")
        self._downgrader_apply_button.setObjectName("primaryAction")
        self._downgrader_apply_button.setEnabled(False)
        self._downgrader_apply_button.clicked.connect(self._apply_skyrim_downgrade)
        downgrade_row.addWidget(self._downgrader_apply_button)

        downloader_layout.addLayout(downgrade_row)

        catalog_help = QLabel(
            "After switching Skyrim versions, crashes before the main menu? A newer (1.7+) ContentCatalog.txt can be incompatible "
            "with older 1.6.x runtimes. Try the reversible workaround below: Wyrd backs it up before disabling it. "
            "This is one possible cause, not a guaranteed fix."
        )
        catalog_help.setObjectName("muted")
        catalog_help.setWordWrap(True)
        downloader_layout.addWidget(catalog_help)

        tools_row = QHBoxLayout()
        tools_row.setSpacing(8)
        self._downgrader_manifest_button = QPushButton("Protect Manifest")
        self._downgrader_manifest_button.setObjectName("secondaryAction")
        self._downgrader_manifest_button.setToolTip(
            "Back up and protect Skyrim's Steam appmanifest. Steam, MO2 and Skyrim must be closed."
        )
        self._downgrader_manifest_button.setEnabled(False)
        self._downgrader_manifest_button.clicked.connect(self._protect_skyrim_manifest)
        tools_row.addWidget(self._downgrader_manifest_button)

        self._downgrader_restore_manifest_button = QPushButton("Restore original manifest")
        self._downgrader_restore_manifest_button.setObjectName("secondaryAction")
        self._downgrader_restore_manifest_button.setEnabled(False)
        self._downgrader_restore_manifest_button.setToolTip(
            "Restore the exact original appmanifest_489830.acf backup and its previous file permissions."
        )
        self._downgrader_restore_manifest_button.clicked.connect(self._restore_skyrim_manifest)
        tools_row.addWidget(self._downgrader_restore_manifest_button)
        self._downgrader_restore_manifest_button.hide()

        self._downgrader_catalog_deactivate_button = QPushButton("Try Catalog Workaround")
        self._downgrader_catalog_deactivate_button.setObjectName("secondaryAction")
        self._downgrader_catalog_deactivate_button.setToolTip(
            "Create a verified recovery copy, then reversibly deactivate ContentCatalog.txt in the AppID 489830 prefix. "
            "Use this only as a troubleshooting step when a version-switched game crashes before the main menu. "
            "Steam, MO2 and Skyrim must be closed."
        )
        self._downgrader_catalog_deactivate_button.clicked.connect(self._deactivate_content_catalog)
        tools_row.addWidget(self._downgrader_catalog_deactivate_button)

        self._downgrader_catalog_restore_button = QPushButton("Restore Original Catalog")
        self._downgrader_catalog_restore_button.setObjectName("secondaryAction")
        self._downgrader_catalog_restore_button.setToolTip(
            "Restore the original ContentCatalog from Wyrd's verified recovery copy."
        )
        self._downgrader_catalog_restore_button.clicked.connect(self._restore_content_catalog)
        tools_row.addWidget(self._downgrader_catalog_restore_button)
        self._downgrader_catalog_restore_button.hide()
        downloader_layout.addLayout(tools_row)

        downgrader_layout.addWidget(downloader_panel)

        output_panel = panel(
            "LIVE DOWNLOADER OUTPUT",
            "Wyrd attempts to render DepotDownloader's Steam QR challenge over the login controls; QR scanning still needs runtime confirmation. This console contains transfer output only and is not written to Wyrd's persistent logs."
        )
        self._downgrader_output = QPlainTextEdit()
        self._downgrader_output.setReadOnly(True)
        self._downgrader_output.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self._downgrader_output.setMaximumBlockCount(2500)
        self._downgrader_output.setFont(
            QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        )
        self._downgrader_output.setPlaceholderText(
            "DepotDownloader transfer output will appear here. Wyrd attempts to render Steam QR challenges over the login controls above."
        )
        output_panel.layout().addWidget(self._downgrader_output, 1)
        output_panel.hide()
        output_disclosure = _AnimatedDisclosure("Downloader output", output_panel)
        self._downgrader_output_toggle = output_disclosure.button
        downgrader_layout.addWidget(output_disclosure)

        secondary_panels = QGridLayout()
        secondary_panels.setHorizontalSpacing(16)
        secondary_panels.setVerticalSpacing(14)
        secondary_panels.setColumnStretch(0, 1)
        secondary_panels.setColumnStretch(1, 1)
        jobs_panel = panel(
            "SAVED DOWNLOADS && STAGING",
            "Manage saved downloads and prepared install folders. Delete depots && stage removes both payload folders for the selected job, but keeps its history, installed Skyrim and all recovery backups."
        )
        jobs_layout = jobs_panel.layout()
        self._downgrader_jobs_combo = QComboBox()
        self._downgrader_jobs_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self._downgrader_jobs_combo.setPlaceholderText("No saved version jobs")
        style_combo_popup(self._downgrader_jobs_combo)
        jobs_layout.addWidget(self._downgrader_jobs_combo)
        self._downgrader_jobs_summary = QLabel("Checking saved jobs…")
        self._downgrader_jobs_summary.setObjectName("muted")
        self._downgrader_jobs_summary.setWordWrap(True)
        jobs_layout.addWidget(self._downgrader_jobs_summary)
        jobs_actions = QGridLayout()
        jobs_actions.setHorizontalSpacing(8)
        jobs_actions.setVerticalSpacing(8)
        refresh_jobs_button = QPushButton("Refresh jobs")
        refresh_jobs_button.setObjectName("secondaryAction")
        refresh_jobs_button.clicked.connect(self._refresh_downgrader_jobs)
        jobs_actions.addWidget(refresh_jobs_button, 0, 0)
        delete_depots_button = QPushButton("Delete depot files")
        delete_depots_button.setObjectName("secondaryAction")
        delete_depots_button.clicked.connect(
            lambda: self._cleanup_selected_downgrader_job(depots=True, stage=False)
        )
        jobs_actions.addWidget(delete_depots_button, 0, 1)
        delete_stage_button = QPushButton("Delete staging")
        delete_stage_button.setObjectName("secondaryAction")
        delete_stage_button.clicked.connect(
            lambda: self._cleanup_selected_downgrader_job(depots=False, stage=True)
        )
        jobs_actions.addWidget(delete_stage_button, 1, 0)
        delete_both_button = QPushButton("Delete depots && stage")
        delete_both_button.setObjectName("secondaryAction")
        delete_both_button.clicked.connect(
            lambda: self._cleanup_selected_downgrader_job(depots=True, stage=True)
        )
        jobs_actions.addWidget(delete_both_button, 1, 1)
        jobs_layout.addLayout(jobs_actions)
        secondary_panels.addWidget(jobs_panel, 0, 0)
        restore_panel = panel(
            "RECOVERY && RESTORE",
            "Restore a previous Skyrim installation or undo version-switch protection and ContentCatalog changes. The current game is retained as a sibling folder when restoring a backup."
        )
        self._downgrader_backup_combo = QComboBox()
        self._downgrader_backup_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self._downgrader_backup_combo.setToolTip("Choose one of the discovered Wyrd game backups. The current Skyrim installation is retained separately when restoring.")
        style_combo_popup(self._downgrader_backup_combo)
        restore_panel.layout().addWidget(self._downgrader_backup_combo)
        restore_row = QHBoxLayout()
        self._downgrader_restore_button = QPushButton("Restore game backup")
        self._downgrader_restore_button.setObjectName("secondaryAction")
        self._downgrader_restore_button.setEnabled(False)
        self._downgrader_restore_button.clicked.connect(self._restore_skyrim_backup)
        restore_row.addWidget(self._downgrader_restore_button)
        self._downgrader_delete_backup_button = QPushButton("Delete selected backup")
        self._downgrader_delete_backup_button.setObjectName("dangerAction")
        self._downgrader_delete_backup_button.setEnabled(False)
        self._downgrader_delete_backup_button.setToolTip(
            "Permanently delete only the selected Wyrd game backup. Installed Skyrim and other recovery data are retained."
        )
        self._downgrader_delete_backup_button.clicked.connect(self._delete_selected_skyrim_backup)
        restore_row.addWidget(self._downgrader_delete_backup_button)
        restore_panel.layout().addLayout(restore_row)
        self._downgrader_backup_combo.currentIndexChanged.connect(
            self._update_downgrader_controls
        )
        secondary_panels.addWidget(restore_panel, 0, 1)
        secondary_content = QWidget()
        secondary_content.setLayout(secondary_panels)
        # Keep recovery and storage tools directly visible; the extra disclosure
        # added a click without hiding enough content to justify it.
        self._downgrader_manage_toggle = None
        downgrader_layout.addWidget(secondary_content)
        downgrader_scroll = QScrollArea()
        downgrader_scroll.setWidgetResizable(True)
        downgrader_scroll.setFrameShape(QFrame.Shape.NoFrame)
        downgrader_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        downgrader_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        downgrader_scroll.setWidget(downgrader_page)
        self.tabs.addTab(downgrader_scroll, "VERSION MANAGER")




        # Modding Tools keeps Wyrd-managed runtime tools separate from the
        # remaining utilities, which are configured and launched through MO2.
        modding_tools_page = QWidget()
        modding_tools_layout = QVBoxLayout(modding_tools_page)
        modding_tools_layout.setContentsMargins(0, 0, 0, 0)
        modding_tools_layout.setSpacing(0)
        self.modding_tools_tabs = QTabWidget()
        self.modding_tools_tabs.setDocumentMode(True)
        self.modding_tools_tabs.setObjectName("moddingToolsTabs")
        self.modding_tools_tabs.setTabBar(_EvenTabBar())
        self.modding_tools_tabs.tabBar().setExpanding(True)
        self.modding_tools_tabs.tabBar().setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )

        skse_page = QWidget()
        skse_layout = QVBoxLayout(skse_page)
        skse_layout.setContentsMargins(18, 18, 18, 18)
        skse_layout.setSpacing(13)

        skse_runtime_panel = panel(
            "SKSE RUNTIME",
            "Prepare the build that matches Skyrim's detected runtime. Wyrd stores SKSE separately and exposes "
            "its loader, runtime DLL and base scripts through a private OverlayFS session. Third-party plugins "
            "and Address Library remain ordinary MO2 mods.",
        )
        skse_runtime_panel.setObjectName("skseRuntimePanel")
        self.skse_runtime_panel = skse_runtime_panel
        self.skse_status_label = QLabel("SKSE has not been inspected")
        self.skse_status_label.setObjectName("toolStatusPrimary")
        self.skse_status_label.setWordWrap(True)
        skse_runtime_panel.layout().addWidget(self.skse_status_label)
        self.skse_details_label = QLabel(
            "Detect Skyrim's executable version to find a matching official SKSE build."
        )
        self.skse_details_label.setObjectName("muted")
        self.skse_details_label.setWordWrap(True)
        skse_runtime_panel.layout().addWidget(self.skse_details_label)

        skse_actions = QGridLayout()
        skse_actions.setHorizontalSpacing(9)
        skse_actions.setVerticalSpacing(9)
        self.skse_prepare_button = QPushButton("Download && Extract SKSE")
        self.skse_prepare_button.setObjectName("primaryAction")
        self.skse_prepare_button.setToolTip(
            "Download the matching official SKSE archive, verify and extract it into Wyrd storage, "
            "then mount it through OverlayFS only for the launch. No physical Skyrim files are changed."
        )
        self.skse_prepare_button.clicked.connect(self.prepare_skse_from_page)
        self.skse_prepare_button.setEnabled(False)
        skse_actions.addWidget(self.skse_prepare_button, 0, 0)

        self.skse_download_button = QPushButton("Get SKSE from Nexus")
        self.skse_download_button.setObjectName("secondaryAction")
        self.skse_download_button.setToolTip(
            "Open the matching official SKSE download page. Download the archive there, "
            "then select it in Wyrd so it can be verified and extracted into the virtual layer."
        )
        self.skse_download_button.clicked.connect(self.open_skse_download_page)
        self.skse_download_button.setEnabled(False)
        skse_actions.addWidget(self.skse_download_button, 0, 1)

        self.skse_verify_button = QPushButton("Refresh && Verify")
        self.skse_verify_button.setObjectName("secondaryAction")
        self.skse_verify_button.setToolTip(
            "Refresh Skyrim detection and MO2 launch targets, then verify the prepared SKSE archive layer, "
            "runtime identity and every payload file hash."
        )
        self.skse_verify_button.clicked.connect(self.verify_skse_from_page)
        self.skse_verify_button.setEnabled(False)
        skse_actions.addWidget(self.skse_verify_button, 1, 0)

        self.skse_remove_layer_button = QPushButton("Remove SKSE")
        self.skse_remove_layer_button.setObjectName("dangerAction")
        self.skse_remove_layer_button.setToolTip(
            "Remove Wyrd's verified SKSE virtual layer and matching stale MO2 executable entries. "
            "Wyrd backs up each affected ModOrganizer.ini and preserves unrelated entries and physical Skyrim files."
        )
        self.skse_remove_layer_button.clicked.connect(self.remove_skse_layer_from_page)
        self.skse_remove_layer_button.setEnabled(False)
        skse_actions.addWidget(self.skse_remove_layer_button, 1, 1)
        skse_actions.setColumnStretch(0, 1)
        skse_actions.setColumnStretch(1, 1)
        skse_runtime_panel.layout().addLayout(skse_actions)

        self.skse_remove_hint = QLabel(
            "After removing SKSE, MO2 may show a blank executable selector. "
            "Select another executable in MO2 to restore it."
        )
        self.skse_remove_hint.setObjectName("muted")
        self.skse_remove_hint.setWordWrap(True)
        skse_runtime_panel.layout().addWidget(self.skse_remove_hint)
        skse_layout.addWidget(skse_runtime_panel)

        skse_how_content = QWidget()
        skse_how_content.setObjectName("skseHowItWorksContent")
        skse_how_layout = QVBoxLayout(skse_how_content)
        skse_how_layout.setContentsMargins(12, 9, 12, 9)
        skse_how_layout.setSpacing(7)
        skse_how_text = QLabel(
            "Wyrd downloads and verifies the matching official SKSE archive, then keeps the loader, runtime DLL "
            "and base scripts in its own versioned storage. They are mounted into a private OverlayFS session "
            "only for a Wyrd-managed launch. Nothing is installed into, removed from or overwritten in the "
            "physical Skyrim directory. MO2 and Skyrim must be closed before preparing or removing the layer. "
            "The existing Steam AppID 489830 prefix, Proton selection and saves are not reset or modified. "
            "A system 7-Zip command (7zz or 7z) is required. SKSE does not publish an archive SHA-256; Wyrd "
            "validates the official HTTPS source, 7-Zip CRC integrity, x64 PE files, exact runtime DLL name "
            "and a local SHA-256 inventory. Steam 1.5.97.0, 1.6.640.0 and 1.6.1170.0 builds are catalogued; "
            "GOG 1.6.1179.0 is catalogued but not runtime-tested. Steam 1.7.104 currently requires a "
            "user-provided archive."
        )
        skse_how_text.setObjectName("toolHowItWorksText")
        skse_how_text.setWordWrap(True)
        skse_how_layout.addWidget(skse_how_text)
        self.skse_how_it_works = _AnimatedDisclosure(
            "How It Works", skse_how_content
        )
        self.skse_how_it_works.setObjectName("skseHowItWorks")
        skse_layout.addWidget(self.skse_how_it_works)
        skse_layout.addStretch(1)

        skse_scroll = QScrollArea()
        skse_scroll.setWidgetResizable(True)
        skse_scroll.setFrameShape(QFrame.Shape.NoFrame)
        skse_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        skse_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        skse_scroll.setWidget(skse_page)
        self.modding_tools_tabs.addTab(skse_scroll, "ᚨ   SKSE")

        reshade_page = QWidget()
        reshade_layout = QVBoxLayout(reshade_page)
        reshade_layout.setContentsMargins(18, 18, 18, 18)
        reshade_layout.setSpacing(13)

        reshade_runtime_panel = panel(
            "RESHADE RUNTIME",
            "Installs the ReShade overlay inside Skyrim. Wyrd verifies the official download and will not replace an "
            "unmanaged dxgi.dll. The add-on build is only for integrations that explicitly need add-on support."
        )
        reshade_runtime_panel.setObjectName("reshadeRuntimePanel")
        self.reshade_runtime_panel = reshade_runtime_panel
        self.reshade_status_label = QLabel("Not inspected")
        self.reshade_status_label.setObjectName("toolStatusPrimary")
        self.reshade_status_label.setWordWrap(True)
        reshade_runtime_panel.layout().addWidget(self.reshade_status_label)
        self.reshade_details_label = QLabel(
            "Inspect the detected Skyrim installation and selected Proton runtime."
        )
        self.reshade_details_label.setObjectName("muted")
        self.reshade_details_label.setWordWrap(True)
        reshade_runtime_panel.layout().addWidget(self.reshade_details_label)
        reshade_actions = QHBoxLayout()
        self.reshade_install_button = QPushButton("Install Standard Build")
        self.reshade_install_button.setObjectName("primaryAction")
        self.reshade_install_button.clicked.connect(self.install_official_reshade)
        self.reshade_install_button.setEnabled(False)
        reshade_actions.addWidget(self.reshade_install_button)
        self.reshade_remove_button = QPushButton("Remove ReShade Runtime")
        self.reshade_remove_button.setObjectName("dangerAction")
        self.reshade_remove_button.clicked.connect(self.uninstall_official_reshade)
        self.reshade_remove_button.setEnabled(False)
        self.reshade_remove_button.setToolTip(
            "Removes only Wyrd's verified ReShade runtime. Imported presets and shader effects are kept."
        )
        reshade_actions.addWidget(self.reshade_remove_button)
        self.reshade_addon_button = QPushButton("Switch to Add-on Build")
        self.reshade_addon_button.setObjectName("secondaryAction")
        self.reshade_addon_button.setToolTip(
            "Switches the Wyrd-managed runtime to full add-on support. Use this when Community Shaders or a ReShade add-on requires it; ordinary ReShade presets do not need it."
        )
        self.reshade_addon_button.clicked.connect(self.install_reshade_addon_support)
        self.reshade_addon_button.setEnabled(False)
        reshade_actions.addWidget(self.reshade_addon_button)
        self.reshade_inspect_button = QPushButton("Refresh Status")
        self.reshade_inspect_button.setObjectName("secondaryAction")
        self.reshade_inspect_button.clicked.connect(self.refresh_reshade_detection)
        reshade_actions.addWidget(self.reshade_inspect_button)
        reshade_actions.addStretch(1)
        reshade_runtime_panel.layout().addLayout(reshade_actions)
        reshade_layout.addWidget(reshade_runtime_panel)

        reshade_shader_panel = panel(
            "SHADER EFFECTS",
            "Install the starter .fx effects here. The UI mask action adds a tiny blank UIMask.png so UIMask.fx can load; "
            "it does not hide any UI until you provide a custom mask image. This is not a visual preset."
        )
        self.reshade_shader_status = QLabel("Shader collection not inspected")
        self.reshade_shader_status.setObjectName("muted")
        self.reshade_shader_status.setWordWrap(True)
        reshade_shader_panel.layout().addWidget(self.reshade_shader_status)
        self.reshade_shader_panel = reshade_shader_panel
        shader_actions = QHBoxLayout()
        shader_actions.setSpacing(9)
        self.reshade_shader_actions = shader_actions
        self.reshade_shader_install_button = QPushButton("Install Default Shaders")
        self.reshade_shader_install_button.setObjectName("primaryAction")
        self.reshade_shader_install_button.clicked.connect(self.install_reshade_shaders)
        self.reshade_shader_install_button.setEnabled(False)
        self.reshade_shader_install_button.setToolTip(
            "Install Wyrd's small starter collection of ReShade .fx effects."
        )
        shader_actions.addWidget(self.reshade_shader_install_button)
        self.reshade_shader_remove_button = QPushButton("Remove Default Shaders")
        self.reshade_shader_remove_button.setObjectName("dangerAction")
        self.reshade_shader_remove_button.clicked.connect(self.remove_reshade_shaders)
        self.reshade_shader_remove_button.setEnabled(False)
        self.reshade_shader_remove_button.setToolTip(
            "Remove only unchanged shader files installed by Wyrd. Other shader files and presets are retained."
        )
        shader_actions.addWidget(self.reshade_shader_remove_button)
        self.reshade_shader_config_button = QPushButton("Configure Search Paths")
        self.reshade_shader_config_button.setObjectName("secondaryAction")
        self.reshade_shader_config_button.setToolTip(
            "Tell ReShade where Wyrd's Shaders and Textures folders are. Existing search paths are preserved."
        )
        self.reshade_shader_config_button.clicked.connect(self.configure_reshade_shader_paths)
        self.reshade_shader_config_button.setEnabled(False)
        self.reshade_shader_config_button.setToolTip(
            "Adds Wyrd's Shaders and Textures folders to ReShade.ini without removing your existing paths."
        )
        shader_actions.addWidget(self.reshade_shader_config_button)
        shader_actions.addStretch(1)
        reshade_shader_panel.layout().addLayout(shader_actions)

        uimask_heading = QLabel("UI MASK TEXTURE")
        uimask_heading.setObjectName("section")
        reshade_shader_panel.layout().addWidget(uimask_heading)
        uimask_help = QLabel(
            "A blank mask only stops the missing-file error; it does not hide UI. For a real mask, upload your own PNG "
            "made for your Skyrim UI and display resolution. Start from a screenshot with the UI visible: paint UI areas "
            "white (protected from effects) and the areas where effects should remain black. Save as UIMask.png."
        )
        uimask_help.setObjectName("muted")
        uimask_help.setWordWrap(True)
        reshade_shader_panel.layout().addWidget(uimask_help)
        uimask_actions = QHBoxLayout()
        self.reshade_uimask_button = QPushButton("Add Blank Mask")
        self.reshade_uimask_button.setObjectName("secondaryAction")
        self.reshade_uimask_button.setToolTip(
            "Adds a neutral 1×1 black UIMask.png so UIMask.fx can load. It does not mask any UI."
        )
        self.reshade_uimask_button.clicked.connect(self.add_reshade_uimask_texture)
        self.reshade_uimask_button.setEnabled(False)
        uimask_actions.addWidget(self.reshade_uimask_button)
        self.reshade_uimask_upload_button = QPushButton("Upload Custom Mask PNG")
        self.reshade_uimask_upload_button.setObjectName("primaryAction")
        self.reshade_uimask_upload_button.setToolTip(
            "Choose your own UIMask PNG. White areas protect UI from effects; black areas remain affected. "
            "Wyrd validates it and replaces only a mask already managed by Wyrd."
        )
        self.reshade_uimask_upload_button.clicked.connect(self.upload_reshade_uimask_texture)
        self.reshade_uimask_upload_button.setEnabled(False)
        uimask_actions.addWidget(self.reshade_uimask_upload_button)
        self.reshade_uimask_remove_button = QPushButton("Remove UI Mask PNG")
        self.reshade_uimask_remove_button.setObjectName("dangerAction")
        self.reshade_uimask_remove_button.setToolTip(
            "Remove only the unchanged UIMask.png recorded in Wyrd's shader ownership manifest."
        )
        self.reshade_uimask_remove_button.clicked.connect(self.remove_reshade_uimask_texture)
        self.reshade_uimask_remove_button.setEnabled(False)
        uimask_actions.addWidget(self.reshade_uimask_remove_button)
        uimask_actions.addStretch(1)
        reshade_shader_panel.layout().addLayout(uimask_actions)
        reshade_layout.addWidget(reshade_shader_panel)

        reshade_preset_panel = panel(
            "PRESETS",
            "A preset (.ini) chooses which effects to use and how they look. Import an .ini or ZIP to Wyrd's managed "
            "library, select it below, then click Apply to ReShade. Wyrd updates ReShade.ini to point at the preset "
            "and its bundled shader/texture folders. Close Skyrim before applying, then relaunch it."
        )
        reshade_preset_panel.setObjectName("reshadePresetsPanel")
        self.reshade_presets_panel = reshade_preset_panel
        preset_actions = QHBoxLayout()
        preset_actions.setSpacing(9)
        import_preset_button = QPushButton("Import Preset (.ini / .zip)")
        import_preset_button.setObjectName("primaryAction")
        import_preset_button.setToolTip(
            "Import a preset or repair an existing Wyrd package whose preset file or bundled assets are missing/modified. "
            "Wyrd keeps the previous damaged package as a recovery copy."
        )
        import_preset_button.clicked.connect(self.import_reshade_preset)
        preset_actions.addWidget(import_preset_button)
        open_presets_button = QPushButton("Open Preset Library")
        open_presets_button.setObjectName("secondaryAction")
        open_presets_button.clicked.connect(self.open_reshade_preset_library)
        preset_actions.addWidget(open_presets_button)
        preset_actions.addStretch(1)
        reshade_preset_panel.layout().addLayout(preset_actions)

        preset_select_row = QHBoxLayout()
        preset_select_row.setSpacing(9)
        managed_preset_label = QLabel("Imported preset")
        managed_preset_label.setObjectName("muted")
        preset_select_row.addWidget(managed_preset_label)
        self.reshade_preset_combo = QComboBox()
        self.reshade_preset_combo.setMinimumWidth(220)
        self.reshade_preset_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.reshade_preset_combo.setEnabled(False)
        style_combo_popup(self.reshade_preset_combo)
        self.reshade_preset_combo.currentIndexChanged.connect(
            lambda _index: self._update_reshade_preset_summary()
        )
        preset_select_row.addWidget(self.reshade_preset_combo, 1)
        reshade_preset_panel.layout().addLayout(preset_select_row)

        preset_manage_actions = QGridLayout()
        preset_manage_actions.setHorizontalSpacing(9)
        preset_manage_actions.setVerticalSpacing(9)
        self.reshade_preset_check_button = QPushButton("Check Requirements")
        self.reshade_preset_check_button.setObjectName("secondaryAction")
        self.reshade_preset_check_button.clicked.connect(self.check_reshade_preset_dependencies)
        self.reshade_preset_check_button.setEnabled(False)
        preset_manage_actions.addWidget(self.reshade_preset_check_button, 0, 0)

        self.reshade_preset_apply_button = QPushButton("Apply to ReShade")
        self.reshade_preset_apply_button.setObjectName("primaryAction")
        self.reshade_preset_apply_button.setToolTip(
            "Set this imported preset as ReShade's active preset and add its bundled shader/texture folders to ReShade.ini. "
            "Restart Skyrim to load it."
        )
        self.reshade_preset_apply_button.clicked.connect(self.apply_reshade_preset_package)
        self.reshade_preset_apply_button.setEnabled(False)
        preset_manage_actions.addWidget(self.reshade_preset_apply_button, 0, 1)

        self.reshade_preset_open_button = QPushButton("Open Preset Folder")
        self.reshade_preset_open_button.setObjectName("secondaryAction")
        self.reshade_preset_open_button.clicked.connect(self.open_reshade_preset_package)
        self.reshade_preset_open_button.setEnabled(False)
        preset_manage_actions.addWidget(self.reshade_preset_open_button, 1, 0)

        self.reshade_preset_remove_button = QPushButton("Remove Preset")
        self.reshade_preset_remove_button.setObjectName("dangerAction")
        self.reshade_preset_remove_button.setToolTip(
            "Remove this imported preset package from Wyrd's library. Active presets must be switched first."
        )
        self.reshade_preset_remove_button.clicked.connect(self.remove_reshade_preset_package)
        self.reshade_preset_remove_button.setEnabled(False)
        preset_manage_actions.addWidget(self.reshade_preset_remove_button, 1, 1)
        preset_manage_actions.setColumnStretch(0, 1)
        preset_manage_actions.setColumnStretch(1, 1)
        reshade_preset_panel.layout().addLayout(preset_manage_actions)

        self.reshade_preset_status = QLabel("No imported presets")
        self.reshade_preset_status.setObjectName("muted")
        self.reshade_preset_status.setWordWrap(True)
        reshade_preset_panel.layout().addWidget(self.reshade_preset_status)
        reshade_layout.addWidget(reshade_preset_panel)

        reshade_safety_content = QWidget()
        reshade_safety_content.setObjectName("reshadeSafetyContent")
        reshade_safety_layout = QVBoxLayout(reshade_safety_content)
        reshade_safety_layout.setContentsMargins(12, 9, 12, 9)
        reshade_safety_text = QLabel(
            "Wyrd installs only when dxgi.dll is absent and removes it only while its content hash matches "
            "Wyrd's record. Existing hook files are never overwritten. The AppID 489830 prefix and global "
            "Vulkan layers are not modified. ReShade activation is applied at the existing SteamCompat "
            "launch boundary and preserves other DLL overrides. Standard ReShade is enough for ordinary "
            "presets; use the add-on build only when Community Shaders or a specific add-on requires it."
        )
        reshade_safety_text.setObjectName("toolHowItWorksText")
        reshade_safety_text.setWordWrap(True)
        reshade_safety_layout.addWidget(reshade_safety_text)
        self.reshade_safety_disclosure = _AnimatedDisclosure(
            "Installation Safety", reshade_safety_content
        )
        self.reshade_safety_disclosure.setObjectName("reshadeSafetyDisclosure")
        reshade_layout.addWidget(self.reshade_safety_disclosure)
        reshade_layout.addStretch(1)

        reshade_scroll = QScrollArea()
        reshade_scroll.setWidgetResizable(True)
        reshade_scroll.setFrameShape(QFrame.Shape.NoFrame)
        reshade_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        reshade_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        reshade_scroll.setWidget(reshade_page)
        self.modding_tools_tabs.addTab(reshade_scroll, "ᛊ   ReShade")

        # ENB V1 keeps one logical wrapper and user-managed named profile folders.
        # The wrapper actions live in the launch summary; the profile panel switches
        # between a first-use empty state and the regular table/actions.
        enb_page = QWidget()
        enb_layout = QVBoxLayout(enb_page)
        enb_layout.setContentsMargins(18, 18, 18, 18)
        enb_layout.setSpacing(13)

        enb_stack_panel = panel(
            "NEXT MO2 LAUNCH",
            "The wrapper and selected profile are exposed only in Wyrd-managed MO2 OverlayFS sessions. "
            "The physical Skyrim folder is never modified by these controls.",
        )
        enb_stack_panel.setObjectName("enbLaunchPanel")
        self.enb_stack_panel = enb_stack_panel
        enb_stack_panel.layout().setSpacing(9)
        self.enb_stack_status = QLabel("ENB: Not Active")
        self.enb_stack_status.setObjectName("enbLaunchStatus")
        self.enb_stack_status.setWordWrap(True)
        enb_stack_panel.layout().addWidget(self.enb_stack_status)

        enb_stack_row = QHBoxLayout()
        enb_stack_row.setSpacing(22)
        self.enb_wrapper_active_label = QLabel("Wrapper: Not installed")
        self.enb_wrapper_active_label.setObjectName("enbStackItem")
        self.enb_preset_active_label = QLabel("Profile: Not selected")
        self.enb_preset_active_label.setObjectName("enbStackItem")
        enb_stack_row.addWidget(self.enb_wrapper_active_label, 1)
        enb_stack_row.addWidget(self.enb_preset_active_label, 1)
        enb_stack_panel.layout().addLayout(enb_stack_row)

        self.enb_stack_details = QLabel("Refresh the Launch environment to inspect ENB state.")
        self.enb_stack_details.setObjectName("muted")
        self.enb_stack_details.setWordWrap(True)
        enb_stack_panel.layout().addWidget(self.enb_stack_details)

        enb_wrapper_actions = QHBoxLayout()
        enb_wrapper_actions.setSpacing(9)
        self.enb_import_wrapper_button = QPushButton("Import / Update Wrapper")
        self.enb_import_wrapper_button.setObjectName("primaryAction")
        self.enb_import_wrapper_button.setToolTip(
            "Import an ENB wrapper archive or replace the current wrapper."
        )
        self.enb_import_wrapper_button.clicked.connect(self.import_enb_wrapper_from_page)
        self.enb_import_wrapper_button.setEnabled(False)
        enb_wrapper_actions.addWidget(self.enb_import_wrapper_button)
        self.enb_wrapper_toggle_button = QPushButton("Enable Wrapper")
        self.enb_wrapper_toggle_button.setObjectName("secondaryAction")
        self.enb_wrapper_toggle_button.setToolTip(
            "Enable or disable the current wrapper for the next Wyrd-managed MO2 launch."
        )
        self.enb_wrapper_toggle_button.clicked.connect(self.toggle_enb_wrapper_from_page)
        self.enb_wrapper_toggle_button.setEnabled(False)
        enb_wrapper_actions.addWidget(self.enb_wrapper_toggle_button)
        enb_wrapper_actions.addStretch(1)
        enb_stack_panel.layout().addLayout(enb_wrapper_actions)

        self.enb_reset_selection_button = QPushButton("Reset ENB Selection")
        self.enb_reset_selection_button.setObjectName("secondaryAction")
        self.enb_reset_selection_button.clicked.connect(self.reset_enb_selection_from_page)
        self.enb_reset_selection_button.setVisible(False)
        enb_stack_panel.layout().addWidget(self.enb_reset_selection_button)

        self.enb_library_status = QLabel("Import a wrapper archive to make ENB available.")
        self.enb_library_status.setObjectName("muted")
        self.enb_library_status.setWordWrap(True)
        enb_stack_panel.layout().addWidget(self.enb_library_status)

        # Kept as an internal package-selection model. The user sees one logical
        # wrapper; retained immutable revisions are not exposed as choices/counts.
        self.enb_library_table = QTableWidget(0, 4)
        self.enb_library_table.setObjectName("enbLibraryTableInternal")
        self.enb_library_table.setHorizontalHeaderLabels(["Type", "Wrapper", "Files", "State"])
        self.enb_library_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.enb_library_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.enb_library_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.enb_library_table.setVisible(False)
        enb_layout.addWidget(enb_stack_panel)

        enb_profiles_panel = panel(
            "ENB PROFILES",
            "Create a profile and add the author's ENB files and folders exactly as supplied.",
        )
        enb_profiles_panel.setObjectName("enbProfilesPanel")
        self.enb_profiles_stack = QStackedWidget()
        self.enb_profiles_stack.setObjectName("enbProfilesStack")

        enb_empty_page = QFrame()
        enb_empty_page.setObjectName("enbEmptyState")
        enb_empty_layout = QVBoxLayout(enb_empty_page)
        enb_empty_layout.setContentsMargins(18, 22, 18, 22)
        enb_empty_layout.setSpacing(8)
        enb_empty_layout.addStretch(1)
        enb_empty_icon = QLabel("◇")
        enb_empty_icon.setObjectName("enbEmptyGlyph")
        enb_empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        enb_empty_layout.addWidget(enb_empty_icon)
        enb_empty_title = QLabel("No ENB Profiles Yet")
        enb_empty_title.setObjectName("enbEmptyTitle")
        enb_empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        enb_empty_layout.addWidget(enb_empty_title)
        enb_empty_detail = QLabel("Create a profile to get started.")
        enb_empty_detail.setObjectName("enbEmptyText")
        enb_empty_detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        enb_empty_layout.addWidget(enb_empty_detail)
        self.enb_profile_empty_create_button = QPushButton("+  Create Profile")
        self.enb_profile_empty_create_button.setObjectName("primaryAction")
        self.enb_profile_empty_create_button.setMinimumWidth(190)
        self.enb_profile_empty_create_button.clicked.connect(self.create_enb_profile_from_page)
        enb_empty_layout.addWidget(
            self.enb_profile_empty_create_button, 0, Qt.AlignmentFlag.AlignHCenter
        )
        enb_empty_layout.addStretch(1)
        self.enb_profiles_stack.addWidget(enb_empty_page)

        enb_profiles_list_page = QWidget()
        enb_profiles_list_page.setObjectName("enbProfilesListPage")
        enb_profiles_list_layout = QVBoxLayout(enb_profiles_list_page)
        enb_profiles_list_layout.setContentsMargins(0, 0, 0, 0)
        enb_profiles_list_layout.setSpacing(9)
        self.enb_profiles_table = QTableWidget(0, 2)
        self.enb_profiles_table.setObjectName("enbProfilesTable")
        self.enb_profiles_table.setHorizontalHeaderLabels(["Profile", "State"])
        self.enb_profiles_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.enb_profiles_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.enb_profiles_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.enb_profiles_table.setAlternatingRowColors(True)
        self.enb_profiles_table.setShowGrid(False)
        self.enb_profiles_table.verticalHeader().setVisible(False)
        self.enb_profiles_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.enb_profiles_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.enb_profiles_table.setMinimumHeight(150)
        self.enb_profiles_table.setMaximumHeight(250)
        self.enb_profiles_table.itemSelectionChanged.connect(self._on_enb_profile_selection_changed)
        enb_profiles_list_layout.addWidget(self.enb_profiles_table)

        profile_row = QHBoxLayout()
        profile_row.setSpacing(9)
        self.enb_profile_create_button = QPushButton("Create Profile")
        self.enb_profile_create_button.setObjectName("primaryAction")
        self.enb_profile_create_button.clicked.connect(self.create_enb_profile_from_page)
        profile_row.addWidget(self.enb_profile_create_button)
        self.enb_profile_open_button = QPushButton("Open Folder")
        self.enb_profile_open_button.setObjectName("secondaryAction")
        self.enb_profile_open_button.clicked.connect(self.open_selected_enb_profile_folder)
        profile_row.addWidget(self.enb_profile_open_button)
        self.enb_profile_rename_button = QPushButton("Rename")
        self.enb_profile_rename_button.setObjectName("secondaryAction")
        self.enb_profile_rename_button.clicked.connect(self.rename_enb_profile_from_page)
        profile_row.addWidget(self.enb_profile_rename_button)
        self.enb_profile_toggle_button = QPushButton("Use in MO2")
        self.enb_profile_toggle_button.setObjectName("primaryAction")
        self.enb_profile_toggle_button.clicked.connect(self.toggle_selected_enb_profile)
        profile_row.addWidget(self.enb_profile_toggle_button)
        self.enb_profile_delete_button = QPushButton("Delete")
        self.enb_profile_delete_button.setObjectName("dangerAction")
        self.enb_profile_delete_button.clicked.connect(self.delete_enb_profile_from_page)
        profile_row.addWidget(self.enb_profile_delete_button)
        enb_profiles_list_layout.addLayout(profile_row)
        self.enb_profiles_stack.addWidget(enb_profiles_list_page)
        self.enb_profiles_stack.setCurrentIndex(0)
        enb_profiles_panel.layout().addWidget(self.enb_profiles_stack)
        enb_layout.addWidget(enb_profiles_panel, 1)

        enb_how_content = QWidget()
        enb_how_content.setObjectName("enbHowItWorksContent")
        enb_how_layout = QVBoxLayout(enb_how_content)
        enb_how_layout.setContentsMargins(12, 9, 12, 9)
        enb_how_layout.setSpacing(7)
        for detail in (
            "1. Create a profile, then open its folder.",
            "2. Extract the preset archive, then copy its files and subfolders into the open profile folder. Keep the author's folder structure.",
            "3. Do not add the wrapper DLLs here; import those separately with Import / Update Wrapper.",
            "4. Return to Wyrd and select Use in MO2. The wrapper and profile are exposed through a temporary OverlayFS session.",
            "Wyrd uses the profile contents as supplied and does not edit them. The physical Skyrim folder remains untouched.",
        ):
            line = QLabel(detail)
            line.setObjectName("enbHowItWorksText")
            line.setWordWrap(True)
            enb_how_layout.addWidget(line)
        self.enb_how_it_works = _AnimatedDisclosure(
            "How It Works", enb_how_content, expanded=True
        )
        self.enb_how_it_works.setObjectName("enbHowItWorks")
        enb_layout.addWidget(self.enb_how_it_works)
        enb_layout.addStretch(1)

        enb_scroll = QScrollArea()
        enb_scroll.setWidgetResizable(True)
        enb_scroll.setFrameShape(QFrame.Shape.NoFrame)
        enb_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        enb_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        enb_scroll.setWidget(enb_page)
        self.modding_tools_tabs.addTab(enb_scroll, "ᛖ   ENB")

        # MO2-managed generators live together: Wyrd guides and verifies their
        # registrations, while MO2 remains responsible for USVFS execution.
        mo2_tools_page = QWidget()
        mo2_tools_layout = QVBoxLayout(mo2_tools_page)
        mo2_tools_layout.setContentsMargins(18, 18, 18, 18)
        mo2_tools_layout.setSpacing(13)

        mo2_tools_intro = panel(
            "MO2-MANAGED TOOLS",
            "Register executables in the selected Mod Organizer 2 instance, then launch them through MO2. "
            "Known generators receive tool-specific safety checks; other registered Windows executables "
            "appear as Custom executable and use the common path/profile checks."
        )
        mo2_tools_intro.setObjectName("mo2ManagedToolsIntro")
        mo2_tools_intro_status = QLabel(
            "Add an executable here and Wyrd will register it only in the selected MO2 instance. MO2 must be closed; Wyrd backs up the instance configuration before writing."
        )
        mo2_tools_intro_status.setObjectName("muted")
        mo2_tools_intro_status.setWordWrap(True)
        mo2_tools_intro.layout().addWidget(mo2_tools_intro_status)
        mo2_tools_layout.addWidget(mo2_tools_intro)

        mo2_tools_context_panel = panel(
            "SELECTED MO2 INSTANCE",
            "Choose the Skyrim instance whose executable registrations and active profile should be checked."
        )
        context_row = QHBoxLayout()
        context_row.setSpacing(9)
        context_row.addWidget(QLabel("Instance"))
        self.mo2_tools_instance_combo = QComboBox()
        self.mo2_tools_instance_combo.setObjectName("mo2ToolsInstanceCombo")
        self.mo2_tools_instance_combo.setMinimumWidth(300)
        self.mo2_tools_instance_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        context_row.addWidget(self.mo2_tools_instance_combo, 1)
        self.mo2_tools_open_button = QPushButton("Add executable")
        self.mo2_tools_open_button.setObjectName("secondaryAction")
        self.mo2_tools_open_button.setToolTip(
            "Add a Windows executable to this selected MO2 instance. MO2 must be closed."
        )
        self.mo2_tools_open_button.clicked.connect(self.add_mo2_tool_executable)
        context_row.addWidget(self.mo2_tools_open_button)
        self.mo2_tools_refresh_button = QPushButton("Refresh && Verify")
        self.mo2_tools_refresh_button.setObjectName("primaryAction")
        self.mo2_tools_refresh_button.clicked.connect(self.refresh_mo2_tool_inventory)
        context_row.addWidget(self.mo2_tools_refresh_button)
        mo2_tools_context_panel.layout().addLayout(context_row)

        self.mo2_tools_profile_label = QLabel("Selected profile: awaiting MO2 discovery.")
        self.mo2_tools_profile_label.setObjectName("muted")
        mo2_tools_context_panel.layout().addWidget(self.mo2_tools_profile_label)
        self.mo2_tools_context_status = QLabel(
            "Select a discovered Skyrim MO2 instance, then refresh to inspect registered tools."
        )
        self.mo2_tools_context_status.setObjectName("muted")
        self.mo2_tools_context_status.setWordWrap(True)
        mo2_tools_context_panel.layout().addWidget(self.mo2_tools_context_status)
        self.mo2_tool_run_status = QLabel("No generator has been launched in this session.")
        self.mo2_tool_run_status.setObjectName("toolStatusSecondary")
        self.mo2_tool_run_status.setWordWrap(True)
        mo2_tools_context_panel.layout().addWidget(self.mo2_tool_run_status)
        self.mo2_tools_instance_combo.currentIndexChanged.connect(self.refresh_mo2_tool_inventory)
        mo2_tools_layout.addWidget(mo2_tools_context_panel)

        mo2_tool_grid = QGridLayout()
        mo2_tool_grid.setHorizontalSpacing(13)
        mo2_tool_grid.setVerticalSpacing(13)
        mo2_tool_grid.setColumnStretch(0, 1)
        mo2_tool_grid.setColumnStretch(1, 1)

        pandora_panel = panel(
            "PANDORA BEHAVIOUR ENGINE+",
            "Behaviour generation from the active MO2 mod set."
        )
        pandora_panel.setObjectName("mo2ToolPandora")
        pandora_detail = QLabel(
            "Install Pandora as an MO2 mod, register its executable in MO2, and direct generated files "
            "to a dedicated Pandora Output mod using Pandora's explicit -o argument."
        )
        pandora_detail.setObjectName("muted")
        pandora_detail.setWordWrap(True)
        pandora_panel.layout().addWidget(pandora_detail)
        pandora_state = QLabel("MO2 executable registration required")
        pandora_state.setObjectName("toolStatusSecondary")
        self.mo2_tool_pandora_state = pandora_state
        pandora_panel.layout().addWidget(pandora_state)
        pandora_actions = QHBoxLayout()
        self.mo2_pandora_install_button = QPushButton("Install Pandora")
        self.mo2_pandora_install_button.setObjectName("primaryAction")
        self.mo2_pandora_install_button.clicked.connect(self.install_pandora_from_page)
        pandora_actions.addWidget(self.mo2_pandora_install_button)
        self.mo2_pandora_remove_button = QPushButton("Remove Pandora")
        self.mo2_pandora_remove_button.setObjectName("secondaryAction")
        self.mo2_pandora_remove_button.clicked.connect(self.remove_pandora_from_page)
        pandora_actions.addWidget(self.mo2_pandora_remove_button)
        self.mo2_pandora_troubleshoot_button = QPushButton("Troubleshoot / Repair")
        self.mo2_pandora_troubleshoot_button.setObjectName("secondaryAction")
        self.mo2_pandora_troubleshoot_button.setToolTip(
            "Check Pandora package integrity, selected-profile activation, output folder and MO2 registration, then offer safe confirmed repairs."
        )
        self.mo2_pandora_troubleshoot_button.clicked.connect(self.troubleshoot_pandora_from_page)
        pandora_actions.addWidget(self.mo2_pandora_troubleshoot_button)
        self.mo2_pandora_repair_button = QPushButton("Repair Pandora registration")
        self.mo2_pandora_repair_button.setObjectName("secondaryAction")
        self.mo2_pandora_repair_button.setToolTip(
            "Rebuild the reserved Pandora executable entry from Wyrd's verified installation, even if MO2 cannot parse its current path."
        )
        self.mo2_pandora_repair_button.clicked.connect(self.repair_pandora_registration_from_page)
        pandora_actions.addWidget(self.mo2_pandora_repair_button)
        pandora_panel.layout().addLayout(pandora_actions)
        add_info_button(
            pandora_actions, self, "Pandora title-bar workaround",
            "If Pandora's title bar is clipped when launched from Steam, open Steam → Skyrim → Properties → Launch Options. "
            "Optional workaround: PROTON_NO_WM_DECORATION=1 %command% . "
            "If options already exist, preserve them and add the variable to the existing command; do not replace other options. "
            "Wyrd does not edit Steam launch options automatically."
        )
        mo2_tool_grid.addWidget(pandora_panel, 0, 0)

        bodyslide_panel = panel(
            "BODYSLIDE / OUTFIT STUDIO",
            "Build body and outfit meshes using the active MO2 profile."
        )
        bodyslide_panel.setObjectName("mo2ToolBodySlide")
        bodyslide_detail = QLabel(
            "Install BodySlide through MO2 and register BodySlide x64 and, if needed, Outfit Studio "
            "from MO2's Data view. Configure its game Data path and a dedicated BodySlide Output mod "
            "inside BodySlide."
        )
        bodyslide_detail.setObjectName("muted")
        bodyslide_detail.setWordWrap(True)
        bodyslide_panel.layout().addWidget(bodyslide_detail)
        bodyslide_state = QLabel("MO2 executable registration required")
        bodyslide_state.setObjectName("toolStatusSecondary")
        self.mo2_tool_bodyslide_state = bodyslide_state
        bodyslide_panel.layout().addWidget(bodyslide_state)
        mo2_tool_grid.addWidget(bodyslide_panel, 0, 1)

        dyndolod_panel = panel(
            "DYNDOLOD 3 / TEXGEN",
            "Generate LOD assets from the active MO2 virtual Data view."
        )
        dyndolod_panel.setObjectName("mo2ToolDynDOLOD")
        dyndolod_detail = QLabel(
            "Keep the standalone tools outside Skyrim and MO2 storage, then register TexGen and DynDOLOD "
            "separately in MO2. Generate into a dedicated external staging folder; install each finished "
            "output as its own MO2 mod. Run TexGen before DynDOLOD."
        )
        dyndolod_detail.setObjectName("muted")
        dyndolod_detail.setWordWrap(True)
        dyndolod_panel.layout().addWidget(dyndolod_detail)
        dyndolod_state = QLabel("MO2 executable registration required")
        dyndolod_state.setObjectName("toolStatusSecondary")
        self.mo2_tool_dyndolod_state = dyndolod_state
        dyndolod_panel.layout().addWidget(dyndolod_state)
        mo2_tool_grid.addWidget(dyndolod_panel, 1, 0, 1, 2)

        mo2_tools_layout.addLayout(mo2_tool_grid)

        mo2_tool_entries_panel = panel(
            "REGISTERED EXECUTABLES",
            "Recognized generators receive their dedicated validation. Other named .exe registrations appear as Custom executable "
            "and receive common path/profile checks. Every Run action goes through MO2 so it supplies USVFS."
        )
        self.mo2_tool_entries_table = QTableWidget(0, 5)
        self.mo2_tool_entries_table.setObjectName("mo2ToolEntriesTable")
        self.mo2_tool_entries_table.setHorizontalHeaderLabels(
            ["Type", "MO2 executable title", "Binary", "Verification", "Action"]
        )
        self.mo2_tool_entries_table.verticalHeader().setVisible(False)
        self.mo2_tool_entries_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.mo2_tool_entries_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.mo2_tool_entries_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.mo2_tool_entries_table.setWordWrap(False)
        self.mo2_tool_entries_table.setMinimumHeight(190)
        self.mo2_tool_entries_table.setAlternatingRowColors(True)
        tool_header = self.mo2_tool_entries_table.horizontalHeader()
        tool_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        tool_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        tool_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        tool_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        tool_header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        mo2_tool_entries_panel.layout().addWidget(self.mo2_tool_entries_table)
        mo2_tools_layout.addWidget(mo2_tool_entries_panel)
        mo2_tools_layout.addStretch(1)

        mo2_tools_scroll = QScrollArea()
        mo2_tools_scroll.setWidgetResizable(True)
        mo2_tools_scroll.setFrameShape(QFrame.Shape.NoFrame)
        mo2_tools_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        mo2_tools_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        mo2_tools_scroll.setWidget(mo2_tools_page)
        self.modding_tools_tabs.addTab(mo2_tools_scroll, "ᛗ   MO2 TOOLS")

        modding_tools_layout.addWidget(self.modding_tools_tabs)
        self.tabs.addTab(modding_tools_page, "MODDING TOOLS")
        self.modding_tools_tabs.currentChanged.connect(self._refresh_modding_tools_tab)

