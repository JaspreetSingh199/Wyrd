"""Reusable small Qt UI construction helpers."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QFrame, QLabel, QPushButton, QVBoxLayout



def style_combo_popup(combo: QComboBox) -> None:
    """Give a combo box a rounded, translucent popup frame.

    The popup container owns the border; its QListView is borderless and
    transparent so the selected row cannot paint over the rounded corners.
    """
    view = combo.view()
    view.setFrameShape(QFrame.Shape.NoFrame)

    popup = view.window()
    if popup is combo:
        return
    popup.setObjectName("comboPopupFrame")
    popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    popup.setWindowFlags(popup.windowFlags() | Qt.WindowType.FramelessWindowHint)
    if isinstance(popup, QFrame):
        popup.setFrameShape(QFrame.Shape.NoFrame)
    popup.setContentsMargins(1, 1, 1, 1)


def add_info_button(layout, parent, title: str, explanation: str) -> QPushButton:
    """Add a compact hover-help control beside an advanced action."""
    info = QPushButton("ⓘ")
    info.setObjectName("infoButton")
    info.setFixedSize(23, 23)
    info.setToolTip(explanation)
    info.setToolTipDuration(15000)
    info.setAccessibleName(f"Information about {title}")
    layout.addWidget(info)
    return info


def panel(title: str, description: str) -> QFrame:
    frame = QFrame()
    frame.setObjectName("panel")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(17, 15, 17, 15)
    heading = QLabel(title)
    heading.setObjectName("section")
    detail = QLabel(description)
    detail.setObjectName("muted")
    detail.setWordWrap(True)
    layout.addWidget(heading)
    layout.addWidget(detail)
    frame.detail_label = detail
    return frame
