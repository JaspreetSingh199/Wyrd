"""Application-wide Wyrd stylesheet: cold Nordic iron, carved stone and aged brass."""
from __future__ import annotations

from pathlib import Path


APP_STYLE = """
QWidget {
    background: #10191f;
    color: #e7dfcf;
    font-family: "Noto Sans", "DejaVu Sans", sans-serif;
    font-size: 13px;
}
QMainWindow, QDialog, QScrollArea, QTabWidget::pane { background: #10191f; }
QLabel { background: transparent; border: none; }
QFrame#appRoot { background: #0b1319; }
QWidget#contentRoot { background: #10191f; }
QFrame#sidebar {
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #0c171e, stop:1 #14232c);
    border-right: 1px solid #8d7957;
}
QFrame#sidebarCrestArt {
    background: transparent;
    border: none;
}
QLabel#sidebarBrand {
    color: #eee4d0; font-family: "Noto Serif", "DejaVu Serif", serif;
    font-size: 31px; font-weight: 700; letter-spacing: 4px; padding-top: 2px;
}
QLabel#sidebarSubtitle {
    color: #c0b39a; font-family: "Noto Serif", "DejaVu Serif", serif;
    font-size: 12px; letter-spacing: 1px; padding-bottom: 10px;
}
QFrame#sidebarDivider, QFrame#ornamentDivider { background: #887451; max-height: 1px; }
QLabel#sidebarVersion { color: #b2a78f; font-family: "Noto Serif", serif; padding-top: 11px; }
QPushButton#navButton {
    text-align: left; background: transparent; color: #ddd3c0;
    border: 1px solid transparent; border-radius: 7px; padding: 13px 16px;
    font-family: "Noto Serif", "DejaVu Serif", serif; font-size: 16px;
}
QPushButton#navButton:hover {
    background: #273c47; border-color: #887957; color: #fff5df;
}
QPushButton#navButton:checked {
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #314b58, stop:1 #203641);
    border: 1px solid #b49a68; color: #fff1d6;
}

QLabel#heading { color: #eee6d6; font-size: 26px; font-weight: 650; }
QLabel#heroEyebrow {
    color: #c6b38d; font-size: 10px; font-weight: 700; letter-spacing: 2px;
}
QLabel#heroTitle {
    color: #f0e6d4; font-family: "Noto Serif", "DejaVu Serif", serif;
    font-size: 32px; font-weight: 700; padding: 0;
}
QLabel#heroSubtitle {
    color: #e0d6c3; font-family: "Noto Serif", "DejaVu Serif", serif;
    font-size: 16px; padding: 0;
}
QFrame#heroBanner {
    background: #15242c; border: 1px solid #9c8358; border-radius: 5px;
}
QFrame#heroArtwork { background: #182b35; border: none; }
QWidget#heroContent { background: transparent; }
QFrame#heroShade {
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
        stop:0 rgba(5,12,17,235), stop:.46 rgba(7,15,20,175), stop:1 rgba(7,15,20,35));
    border: none;
}
QLabel#sessionHeading {
    color: #c4ad7e; font-size: 10px; font-weight: 700; letter-spacing: 1.5px;
}
QLabel#sessionStatus {
    color: #e7dfcf; background: rgba(27,42,49,220);
    border: 1px solid #7d8c8d; border-radius: 4px;
    padding: 4px 9px; font-size: 11px; font-weight: 700;
}
QLabel#sessionStatus[sessionState="active"] {
    color: #efdbad; background: rgba(65,52,32,230); border-color: #bd9b5c;
}
QLabel#sessionStatus[sessionState="running"] {
    color: #c4e2ad; background: rgba(36,61,42,230); border-color: #80a36d;
}
QLabel#sessionStatus[sessionState="failed"] {
    color: #f1c2b1; background: rgba(67,37,33,230); border-color: #ad6d5b;
}
QLabel#sessionDetail { color: #d2cbbb; font-size: 12px; }

QFrame#environmentCard {
    background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #1b2c35, stop:1 #13232b);
    border: 1px solid #6b7880; border-radius: 6px;
}
QFrame#environmentCard:hover { border-color: #a99061; }
QLabel#environmentIcon {
    color: #d5c29b; font-family: "Noto Serif", serif;
    font-size: 42px; min-width: 64px; max-width: 64px;
    border-right: 1px solid #746649; padding-right: 12px;
}
QLabel#environmentEyebrow {
    color: #b8a77f; font-size: 10px; font-weight: 700; letter-spacing: 1.6px;
}
QLabel#environmentHeading {
    color: #f0e6d4; font-family: "Noto Serif", "DejaVu Serif", serif;
    font-size: 21px; font-weight: 700;
}
QLabel#environmentPath { color: #d0c9bb; font-size: 12px; }
QLabel#environmentStatus { color: #b6d79a; font-size: 11px; }
QComboBox, QLineEdit {
    background: #111e25; color: #e8e0d0; border: 1px solid #78858a;
    border-radius: 5px; padding: 7px 10px; min-height: 21px;
    selection-background-color: #66563c;
}
QComboBox:hover, QLineEdit:focus { border-color: #c0a06a; }
QComboBox::drop-down {
    subcontrol-origin: padding; subcontrol-position: top right;
    width: 24px; border: none; background: transparent;
    border-top-right-radius: 5px; border-bottom-right-radius: 5px;
}
QComboBox::down-arrow {
    image: url("__WYRD_GOLD_DROPDOWN_ARROW__");
    width: 12px; height: 8px;
}
QFrame#comboPopupFrame {
    background: #192932;
    border: 1px solid #9b8259;
    border-radius: 6px;
}
QFrame#comboPopupFrame QListView {
    background: transparent; color: #e8e0d0;
    border: none; outline: none; padding: 3px;
}
QFrame#comboPopupFrame QListView::item {
    padding: 7px 10px; border: none; border-radius: 3px;
}
QFrame#comboPopupFrame QListView::item:selected {
    background: #66563c; color: #f0e6d4;
}
QFrame#comboPopupFrame QListView::item:hover {
    background: #47545a; color: #fff2dc;
}
QComboBox#profilePicker { background: #111e25; border-color: #92805f; min-width: 112px; }
QComboBox#runtimePicker { background: #111e25; border-color: #a18b65; min-width: 180px; }

QFrame#panel, QFrame#runtimePanel, QFrame#statusPanel {
    background: #182831; border: 1px solid #586972; border-radius: 6px;
}
QFrame#launchPanel { background: #1b2b33; border: 1px solid #9a8056; border-radius: 6px; }
QLabel#section {
    color: #e5d8bd; font-family: "Noto Serif", "DejaVu Serif", serif;
    font-size: 15px; font-weight: 700; letter-spacing: .35px;
}
QLabel#muted { color: #b8b7ac; }
QLabel#launchReady {
    color: #c8e5ae; background: #1d392b; border: 1px solid #80a66d;
    border-radius: 5px; padding: 5px 9px; font-size: 11px; font-weight: 700;
}
QLabel#launchBlocked {
    color: #f1d181; background: #3d321f; border: 1px solid #b49350;
    border-radius: 5px; padding: 5px 9px; font-size: 11px; font-weight: 700;
}
QLabel#instanceTarget {
    color: #c6b78e; font-size: 11px; padding: 2px 0;
}
QLabel#instanceTarget[verified="true"] { color: #b9d59c; }

QFrame#mo2InstancePicker { background: transparent; border: none; }
QLabel#instanceSectionTitle {
    color: #eee4cf; font-family: "Noto Serif", "DejaVu Serif", serif;
    font-size: 24px; font-weight: 700; padding: 5px 2px;
}
QLabel#instanceCount {
    color: #e6ddcd; background: #1c2b32; border: 1px solid #96805b;
    border-radius: 5px; padding: 6px 14px; font-family: "Noto Serif", serif;
}
QFrame#mo2InstanceRow {
    background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #1b2c35, stop:1 #14232b);
    border: 1px solid #64727a; border-radius: 7px;
}
QFrame#mo2InstanceRow:hover { border-color: #b19460; background: #20333d; }
QFrame#instanceControlsRail { background: transparent; border: none; }
QFrame#instanceArtwork { background: #182b35; border: 1px solid #96815b; border-radius: 5px; }
QLabel#instanceName {
    color: #f0e6d4; font-family: "Noto Serif", "DejaVu Serif", serif;
    font-size: 20px; font-weight: 700;
}
QLabel#instanceMeta { color: #c9bfac; font-family: "Noto Serif", serif; font-size: 12px; }
QFrame#unmoddedLaunchPanel {
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #1d2e36, stop:1 #14232b);
    border: 1px solid #9c8155; border-radius: 6px;
}
QLabel#steamMark { color: #e5e1d9; font-size: 23px; padding: 0; margin: -3px 0 0 0; }
QLabel#unmoddedTitle {
    color: #f0e5d1; font-family: "Noto Serif", serif; font-size: 18px;
    font-weight: 700; padding-right: 10px;
}

QPushButton {
    background: #263943; color: #eee5d5; border: 1px solid #839096;
    border-radius: 5px; padding: 8px 13px; min-height: 20px;
}
QPushButton:hover { background: #354b55; border-color: #c0a36d; color: #fff8e9; }
QPushButton:pressed { background: #172831; }
QPushButton:disabled { color: #7f8a8b; background: #202b31; border-color: #46545a; }
QPushButton#primaryAction {
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #806443, stop:1 #5a472f);
    color: #fff2d9; border: 1px solid #d0ad70; border-radius: 5px;
    padding: 9px 16px; font-family: "Noto Serif", "DejaVu Serif", serif;
    font-size: 14px; font-weight: 700;
}
QPushButton#primaryAction:hover {
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #96774f, stop:1 #745936);
    border-color: #f0cb8a;
}
QPushButton#primaryAction:disabled { background: #2c3333; color: #858b83; border-color: #59615c; }
QPushButton#secondaryAction { background: #1e3039; border-color: #849095; color: #e8e0d1; }
QPushButton#secondaryAction:disabled { background: #202b31; border-color: #46545a; color: #7f8a8b; }
QPushButton#infoButton {
    background: transparent; color: #c0aa7c; border: none; border-radius: 12px;
    padding: 0; min-height: 23px; max-height: 23px; min-width: 23px; max-width: 23px;
    font-size: 15px;
}
QPushButton#infoButton:hover { background: rgba(178,154,109,38); color: #fff0ce; }

QTabWidget#mainTabs::pane, QTabWidget#logsTabs::pane,
QTabWidget#moddingToolsTabs::pane { border: none; background: transparent; padding: 0; }
QTabWidget::pane { border: 1px solid #53636c; background: #172831; border-radius: 6px; padding: 8px; }
QTabBar::tab {
    background: #1d2d35; color: #b9b9b0; border: 1px solid #586871;
    border-radius: 5px; padding: 9px 17px; margin: 0 5px 3px 0;
}
QTabBar::tab:selected { background: #304752; color: #eee5d5; border-color: #b49a6a; }
QTabBar::tab:hover { color: #fff2dc; border-color: #9c865e; }

QProgressBar {
    background: #0d171d; border: 1px solid #78858a; border-radius: 5px;
    min-height: 20px; text-align: center; color: #e9e2d4; font-weight: 600;
}
QProgressBar::chunk { background: #ad8b54; border-radius: 4px; }
QProgressDialog#launchLoader {
    background: #101c23; color: #eee3d0; border: 1px solid #c1a06b;
}
QProgressDialog#launchLoader QLabel {
    color: #eee3d0; font-family: "Noto Serif", "DejaVu Serif", serif;
    font-size: 13px; padding: 8px 4px;
}
QProgressDialog#launchLoader QProgressBar {
    background: #10191f; border: 1px solid #8c7956; border-radius: 5px;
    min-height: 9px; max-height: 9px;
}
QProgressDialog#launchLoader QProgressBar::chunk { background: #c09b5d; }
QPlainTextEdit {
    background: #0e191f; color: #d7d2c6; border: 1px solid #52616a;
    border-radius: 5px; padding: 7px;
}
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: #111d23; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: #56666d; min-height: 24px; border-radius: 4px; }
QScrollBar::handle:vertical:hover { background: #a18b63; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }

QListWidget { background: #172831; color: #e5dfd2; border: 1px solid #596972; outline: none; }
QListWidget::item { padding: 7px; border-bottom: 1px solid #34464e; }
QListWidget::item:selected { background: #344b55; color: #fff0d7; }
QListWidget#mo2Instances { background: transparent; border: none; outline: none; }
QListWidget#mo2Instances::item { border: none; padding: 5px 0; }
QListWidget#mo2AdvancedCategories {
    background: #172831; border: 1px solid #596972; padding: 4px; outline: none;
}
QListWidget#mo2AdvancedCategories::item {
    color: #b9b9b0; padding: 11px 10px; border-bottom: 1px solid #34464e;
}
QListWidget#mo2AdvancedCategories::item:hover { color: #fff0d7; background: #263b45; }
QListWidget#mo2AdvancedCategories::item:selected {
    color: #fff0d7; background: #304752; border-left: 3px solid #b49a6a;
}
QCheckBox {
    spacing: 8px; color: #d9d3c7;
    background: transparent; border: none;
}
QCheckBox::indicator {
    width: 15px; height: 15px; background: #14232b;
    border: 1px solid #879397; border-radius: 3px;
}
QCheckBox::indicator:checked { background: #9d7d4c; border-color: #cfad70; }
QGroupBox {
    border: 1px solid #56666d; border-radius: 5px; margin-top: 12px;
    padding: 10px 8px 8px 8px; color: #cfb98e;
}
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; }
QMenu {
    background: #182832; color: #e8dfcf; border: 1px solid #9c835a;
}
QMenu::item:selected { background: #344b55; }
QToolButton {
    background: #1d3039; color: #e8dfcf; border: 1px solid #8b7959;
    border-radius: 5px; padding: 6px 9px;
}
QToolButton:hover { background: #334954; border-color: #c0a36d; }
QFrame#downgraderLoginArea {
    background: transparent; border: none; min-height: 72px;
}
QFrame#downgraderQrOverlay {
    background: rgba(18,31,38,250);
    border: 1px solid #b09666; border-radius: 6px;
}
QLabel#downgraderQrImage {
    background: #ffffff; color: #28343a;
    border: 3px solid #ffffff; border-radius: 4px;
    padding: 2px; font-size: 12px;
}
QLabel#downgraderQrHeading {
    color: #e3c48e; font-size: 16px; font-weight: 700;
    letter-spacing: 1px; background: transparent; border: none;
}
QLabel#downgraderQrDetail {
    color: #f0e8da; font-size: 13px;
    background: transparent; border: none;
}
QLabel#downgraderQrStatus {
    color: #d8bd87; font-size: 12px; font-weight: 600;
    background: transparent; border: none;
}
QToolButton#downgraderQrClose {
    color: #e8dfcf; background: rgba(5, 10, 13, 150);
    border: 1px solid #9e8a63; border-radius: 4px;
    padding: 2px; min-width: 28px; max-width: 28px;
    min-height: 28px; max-height: 28px;
    font-size: 20px; font-weight: 600;
}
QToolButton#downgraderQrClose:hover {
    color: #ffffff; background: #785f3b; border-color: #d1b47d;
}
QFrame#interactionOverlay { background: rgba(5,10,13,188); border: none; }
QFrame#interactionOverlayCard { background: #1b2a31; border: 1px solid #b09666; border-radius: 8px; }
QLabel#interactionOverlayTitle {
    color: #f0e5ce; font-family: "Noto Serif", "DejaVu Serif", serif;
    font-size: 21px; font-weight: 700; padding: 2px 0;
}
QLabel#interactionOverlayDetail { color: #d0c9b9; font-size: 13px; padding: 2px 8px; }

QFrame#enbProfilesPanel {
    background: #182831; border: 1px solid #586972; border-radius: 7px;
}
QStackedWidget#enbProfilesStack { background: transparent; border: none; }
QWidget#enbProfilesListPage { background: transparent; }
QFrame#enbLaunchPanel, QFrame#skseRuntimePanel, QFrame#reshadeRuntimePanel {
    background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #1b3039, stop:1 #14242c);
    border: 1px solid #9b835b; border-radius: 7px;
}
QFrame#reshadePresetsPanel {
    background: #182831; border: 1px solid #586972; border-radius: 7px;
}
QLabel#toolStatusPrimary {
    color: #ecd6a7; font-family: "Noto Serif", "DejaVu Serif", serif;
    font-size: 18px; font-weight: 700; padding: 2px 0;
}
QWidget#skseHowItWorksContent, QWidget#reshadeSafetyContent {
    background: #182831; border: 1px solid #586972; border-radius: 6px;
}
QLabel#toolHowItWorksText { color: #c9c5b9; padding: 2px 5px; }
QFrame#enbLaunchPanel {
    background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #1b3039, stop:1 #14242c);
    border: 1px solid #9b835b; border-radius: 7px;
}
QLabel#enbLaunchStatus {
    color: #ecd6a7; font-family: "Noto Serif", "DejaVu Serif", serif;
    font-size: 18px; font-weight: 700; padding: 2px 0;
}
QLabel#enbStackItem {
    color: #e5d8bd; font-family: "Noto Serif", "DejaVu Serif", serif;
    font-size: 15px; font-weight: 700;
}
QFrame#enbEmptyState {
    background: #111d24; border: 1px solid #44555d; border-radius: 7px;
}
QLabel#enbEmptyGlyph { color: #b79b67; font-size: 43px; }
QLabel#enbEmptyTitle {
    color: #eee4d0; font-family: "Noto Serif", "DejaVu Serif", serif;
    font-size: 20px; font-weight: 700;
}
QLabel#enbEmptyText { color: #b8b7ac; font-size: 13px; }
QWidget#enbHowItWorksContent {
    background: #182831; border: 1px solid #586972; border-radius: 6px;
}
QLabel#enbHowItWorksText { color: #c9c5b9; padding: 2px 5px; }
"""


# Resolve the custom SVG relative to this module so the arrow works even
# when Wyrd is launched from a different working directory.
_GOLD_DROPDOWN_ARROW = Path(__file__).resolve().parent / "assets" / "dropdown-arrow.svg"
APP_STYLE = APP_STYLE.replace(
    "__WYRD_GOLD_DROPDOWN_ARROW__",
    _GOLD_DROPDOWN_ARROW.as_posix(),
)
