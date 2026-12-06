"""Dialogs for composing saved ENB profiles from imported components."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QPushButton, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout,
)


class EnbProfileBuilderDialog(QDialog):
    """Choose one base component and an ordered list of optional overlays."""

    def __init__(self, components: list[dict], parent=None):
        super().__init__(parent)
        self.components = [
            item for item in components
            if item.get("state") == "verified"
            and item.get("package_type", "component") != "profile"
        ]
        self.setWindowTitle("Create ENB Profile")
        self.setMinimumSize(680, 570)
        self.resize(760, 620)

        layout = QVBoxLayout(self)
        heading = QLabel("Compose a reusable ENB profile")
        heading.setObjectName("heading")
        layout.addWidget(heading)
        intro = QLabel(
            "Choose one required base component, then add optional components in the order they should be layered. "
            "Later overlays win when two components provide the same destination file."
        )
        intro.setWordWrap(True)
        intro.setObjectName("muted")
        layout.addWidget(intro)

        name_label = QLabel("Profile name")
        name_label.setObjectName("section")
        layout.addWidget(name_label)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("e.g. NVT Full Quality + Rain")
        self.name_edit.setMaxLength(100)
        layout.addWidget(self.name_edit)

        base_label = QLabel("Required base component")
        base_label.setObjectName("section")
        layout.addWidget(base_label)
        self.base_combo = QComboBox()
        self.base_combo.setObjectName("runtimePicker")
        for item in self.components:
            self.base_combo.addItem(
                f'{item["name"]}  ({item.get("file_count", 0)} files)',
                item["package_id"],
            )
        layout.addWidget(self.base_combo)

        overlays_heading = QLabel("Optional overlays — checked items are included")
        overlays_heading.setObjectName("section")
        layout.addWidget(overlays_heading)
        self.overlay_list = QListWidget()
        self.overlay_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        for item in self.components:
            overlay = QListWidgetItem(
                f'{item["name"]}  ({item.get("file_count", 0)} files)'
            )
            overlay.setData(Qt.ItemDataRole.UserRole, item["package_id"])
            overlay.setFlags(
                overlay.flags()
                | Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
            )
            overlay.setCheckState(Qt.CheckState.Unchecked)
            self.overlay_list.addItem(overlay)
        self.overlay_list.itemChanged.connect(self._refresh_summary)
        layout.addWidget(self.overlay_list, 1)

        order_row = QHBoxLayout()
        self.move_up_button = QPushButton("Move Up")
        self.move_up_button.clicked.connect(lambda: self._move_selected(-1))
        order_row.addWidget(self.move_up_button)
        self.move_down_button = QPushButton("Move Down")
        self.move_down_button.clicked.connect(lambda: self._move_selected(1))
        order_row.addWidget(self.move_down_button)
        order_row.addStretch(1)
        layout.addLayout(order_row)

        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setObjectName("muted")
        layout.addWidget(self.summary)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        self.create_button = buttons.addButton(
            "Preview Profile", QDialogButtonBox.ButtonRole.AcceptRole,
        )
        self.create_button.setObjectName("primaryAction")
        self.create_button.setEnabled(bool(self.components))
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self._accept_request)
        layout.addWidget(buttons)

        self._refresh_summary()
        self.name_edit.textChanged.connect(self._refresh_summary)

    def _move_selected(self, delta: int) -> None:
        row = self.overlay_list.currentRow()
        destination = row + delta
        if row < 0 or destination < 0 or destination >= self.overlay_list.count():
            return
        item = self.overlay_list.takeItem(row)
        self.overlay_list.insertItem(destination, item)
        self.overlay_list.setCurrentRow(destination)
        self._refresh_summary()

    def _selected_overlays(self) -> list[str]:
        base_id = self.base_combo.currentData()
        return [
            self.overlay_list.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(self.overlay_list.count())
            if self.overlay_list.item(index).checkState() == Qt.CheckState.Checked
            and self.overlay_list.item(index).data(Qt.ItemDataRole.UserRole) != base_id
        ]

    def _refresh_summary(self, *_args) -> None:
        base_id = self.base_combo.currentData()
        base_name = self.base_combo.currentText().split("  (", 1)[0]
        overlays = self._selected_overlays()
        names = []
        for package_id in overlays:
            for item in self.components:
                if item["package_id"] == package_id:
                    names.append(item["name"])
                    break
        text = f"Base: {base_name}"
        if names:
            text += "\nOverlay order: " + " → ".join(names)
        else:
            text += "\nNo optional overlays selected."
        text += "\nLater overlays take precedence on matching file paths."
        self.summary.setText(text)
        self.create_button.setEnabled(bool(self.components) and bool(self.name_edit.text().strip()) and bool(base_id))

    def request(self) -> dict:
        return {
            "name": self.name_edit.text().strip(),
            "base_package_id": self.base_combo.currentData(),
            "overlay_package_ids": self._selected_overlays(),
        }

    def _accept_request(self) -> None:
        request = self.request()
        if request["name"] and request["base_package_id"]:
            self.accept()


class EnbProfilePreviewDialog(QDialog):
    """Show component order and the exact winner for every file collision."""

    def __init__(self, plan: dict, parent=None):
        super().__init__(parent)
        self.plan = plan
        self.setWindowTitle("Preview ENB Profile Composition")
        self.setMinimumSize(760, 560)
        self.resize(900, 650)

        layout = QVBoxLayout(self)
        heading = QLabel(f'Profile: {plan["name"]}')
        heading.setObjectName("heading")
        layout.addWidget(heading)

        summary = QLabel(
            f'{len(plan["components"])} component(s) · {plan["file_count"]} resolved file(s) · '
            f'{len(plan["conflicts"])} file conflict(s) · {plan["total_size"] / (1024 * 1024):.1f} MiB'
        )
        summary.setObjectName("section")
        layout.addWidget(summary)

        layers_label = QLabel("Composition order")
        layers_label.setObjectName("section")
        layout.addWidget(layers_label)
        self.layers = QTreeWidget()
        self.layers.setHeaderLabels(["Component", "Role", "Files"])
        self.layers.setMaximumHeight(170)
        for component in plan["components"]:
            QTreeWidgetItem(self.layers, [
                component["name"], component["role"].capitalize(),
                str(component["file_count"]),
            ])
        layout.addWidget(self.layers)

        conflict_label = QLabel("File collisions")
        conflict_label.setObjectName("section")
        layout.addWidget(conflict_label)
        self.conflicts_tree = QTreeWidget()
        self.conflicts_tree.setHeaderLabels(["Destination file", "Included from", "Winner"])
        for conflict in plan["conflicts"]:
            for index, source in enumerate(conflict["sources"]):
                QTreeWidgetItem(self.conflicts_tree, [
                    conflict["path"] if index == 0 else "",
                    source["component_name"],
                    "Yes" if source["package_id"] == conflict["winner_package_id"] else "",
                ])
        if not plan["conflicts"]:
            QTreeWidgetItem(self.conflicts_tree, [
                "No file collisions", "All selected components contribute unique paths", "",
            ])
        layout.addWidget(self.conflicts_tree, 1)

        explanation = QLabel(
            "Every collision is visible above. The base is applied first; overlays are applied in the displayed order. "
            "The last component providing a file wins. Creating this profile only saves a composed package in Wyrd; "
            "it does not change Skyrim. You can review the final Skyrim destination tree when you later click Apply."
        )
        explanation.setWordWrap(True)
        explanation.setObjectName("muted")
        layout.addWidget(explanation)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, parent=self)
        self.create_button = buttons.addButton(
            "Create Saved Profile", QDialogButtonBox.ButtonRole.AcceptRole,
        )
        self.create_button.setObjectName("primaryAction")
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)


__all__ = ["EnbProfileBuilderDialog", "EnbProfilePreviewDialog"]
