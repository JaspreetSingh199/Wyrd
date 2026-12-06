"""Destination-tree preview for applying a managed ENB package."""
from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout,
)


def _format_size(value: int) -> str:
    amount = float(value)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if amount < 1024 or unit == "GiB":
            return f"{amount:.0f} {unit}" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} GiB"


def _action_label(action: str) -> str:
    if action == "create new file":
        return "Create"
    if action == "replace Wyrd-managed file":
        return "Replace"
    if action == "back up original ENBSeries config and adopt":
        return "Adopt + back up"
    if action == "remove previous Wyrd-managed file":
        return "Remove"
    return action.capitalize()


def _installer_root_warnings(targets: list[dict]) -> list[str]:
    """Find likely package/option wrappers that should not land in game root."""
    candidates = set()
    for target in targets:
        parts = PurePosixPath(target.get("path", "")).parts
        if not parts:
            continue
        name = parts[0]
        folded = name.casefold()
        if (
            re.match(r"^\d+[. _-]", name)
            and any(token in folded for token in (
                "main file", "install", "optional", "quality", "performance",
                "dof", "rain", "option",
            ))
        ):
            candidates.add(name)
    return sorted(candidates, key=str.casefold)


class EnbApplyPreviewDialog(QDialog):
    """Show the exact destination tree and operations before writing to Skyrim."""

    def __init__(self, game_path: Path, plan: dict, parent=None):
        super().__init__(parent)
        self.game_path = Path(game_path)
        self.plan = plan
        self.setWindowTitle("Preview ENB files to apply")
        self.setMinimumSize(820, 580)
        self.resize(980, 720)

        layout = QVBoxLayout(self)
        heading = QLabel("What will be written to Skyrim?")
        heading.setObjectName("heading")
        layout.addWidget(heading)

        package_label = QLabel(f"Package: {plan.get('package_name', 'ENB package')}")
        package_label.setObjectName("section")
        layout.addWidget(package_label)

        destination_label = QLabel(f"Destination: {self.game_path}")
        destination_label.setWordWrap(True)
        destination_label.setObjectName("muted")
        layout.addWidget(destination_label)

        targets = list(plan.get("targets", []))
        counts = {
            "Create": sum(item.get("action") == "create new file" for item in targets),
            "Replace": sum(item.get("action") == "replace Wyrd-managed file" for item in targets),
            "Adopt + back up": sum(
                item.get("action") == "back up original ENBSeries config and adopt"
                for item in targets
            ),
            "Remove": sum(
                item.get("action") == "remove previous Wyrd-managed file"
                for item in targets
            ),
        }
        selected_size = sum(
            int(item.get("size", 0) or 0)
            for item in targets
            if item.get("action") != "remove previous Wyrd-managed file"
        )
        summary = QLabel(
            f"{len(targets)} file operation(s) · "
            f"{counts['Create']} create · {counts['Replace']} replace · "
            f"{counts['Adopt + back up']} adopt · {counts['Remove']} remove · "
            f"{_format_size(selected_size)} to write"
        )
        summary.setWordWrap(True)
        summary.setObjectName("section")
        layout.addWidget(summary)

        self.warning_label = QLabel()
        self.warning_label.setWordWrap(True)
        self.warning_label.setObjectName("warning")
        self.installer_roots = _installer_root_warnings(targets)
        if self.installer_roots:
            self.warning_label.setText(
                "Possible installer/option folders are going to be copied directly into Skyrim's root: "
                + ", ".join(self.installer_roots)
                + ". This usually means the archive wrapper was selected instead of the actual preset "
                "folder. Cancel and re-import the intended preset folder unless this layout is deliberate."
            )
            self.warning_label.setVisible(True)
        else:
            self.warning_label.setVisible(False)
        layout.addWidget(self.warning_label)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Destination contents", "Operation", "Size"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setColumnWidth(0, 550)
        self.tree.setColumnWidth(1, 170)
        self.tree.setColumnWidth(2, 100)
        layout.addWidget(self.tree, 1)

        root = QTreeWidgetItem(self.tree, [self.game_path.name, "Game directory", ""])
        root.setFlags(root.flags() & ~Qt.ItemFlag.ItemIsSelectable)
        folder_nodes = {"": root}
        for entry in targets:
            relative = str(entry.get("path", ""))
            parts = PurePosixPath(relative).parts
            if not parts:
                continue
            parent_key = ""
            parent = root
            for part in parts[:-1]:
                parent_key = f"{parent_key}/{part}" if parent_key else part
                folder = folder_nodes.get(parent_key.casefold())
                if folder is None:
                    folder = QTreeWidgetItem(parent, [part, "Folder", ""])
                    folder_nodes[parent_key.casefold()] = folder
                parent = folder
            action = _action_label(str(entry.get("action", "inspect")))
            size_text = "" if action == "Remove" else _format_size(int(entry.get("size", 0) or 0))
            leaf = QTreeWidgetItem(parent, [parts[-1], action, size_text])
            leaf.setToolTip(0, relative)
            leaf.setToolTip(1, f"{entry.get('action', '')}\nDestination: {self.game_path / relative}")

        if plan.get("adoption_candidates"):
            note = QLabel(
                "Original ENBSeries-generated configuration files will be backed up before replacement "
                "and restored when this setup is deactivated."
            )
            note.setWordWrap(True)
            note.setObjectName("muted")
            layout.addWidget(note)

        safety_note = QLabel(
            "Close Skyrim and Mod Organizer 2 before applying. Wyrd changes only the listed game-folder files; "
            "it does not alter the Proton prefix, Steam settings, saves, ReShade DLL or MO2 data."
        )
        safety_note.setWordWrap(True)
        safety_note.setObjectName("muted")
        layout.addWidget(safety_note)

        instruction = QLabel(
            "Review the destination tree carefully. Nothing is copied to Skyrim until you click Apply."
        )
        instruction.setWordWrap(True)
        instruction.setObjectName("muted")
        layout.addWidget(instruction)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        self.apply_button = self.buttons.addButton(
            "Apply", QDialogButtonBox.ButtonRole.AcceptRole,
        )
        self.apply_button.setObjectName("primaryAction")
        self.buttons.rejected.connect(self.reject)
        self.buttons.accepted.connect(self.accept)
        layout.addWidget(self.buttons)

        self.tree.expandToDepth(1)


__all__ = ["EnbApplyPreviewDialog"]
