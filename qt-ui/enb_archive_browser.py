"""MO2-inspired selectable tree for inspecting user-supplied ENB archives."""
from __future__ import annotations

from pathlib import PurePosixPath

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPushButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from enb_manager import ENB_DLL_ALLOWLIST


_PATH_ROLE = int(Qt.ItemDataRole.UserRole)
_DIRECTORY_ROLE = _PATH_ROLE + 1
_SIZE_ROLE = _PATH_ROLE + 2
_WARNING_ROLE = _PATH_ROLE + 3
_RATIO_ROLE = _PATH_ROLE + 4


def _format_size(value: int) -> str:
    amount = float(value)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if amount < 1024 or unit == "GiB":
            return f"{amount:.0f} {unit}" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} GiB"


def _common_destination_root(paths: list[str]) -> str | None:
    """Return the common parent directory to strip from selected archive paths."""
    if not paths:
        return None
    parents = [PurePosixPath(path).parts[:-1] for path in paths]
    common: list[str] = []
    for components in zip(*parents):
        if len({part.casefold() for part in components}) != 1:
            break
        common.append(components[0])
    return "/".join(common) or None


class EnbArchiveBrowserDialog(QDialog):
    """Browse, select and preview the exact archive entries to import."""

    def __init__(self, preview: dict, kind: str, parent=None):
        super().__init__(parent)
        if kind not in {"binaries", "setups"}:
            raise ValueError("Unknown ENB archive browser mode.")
        self.kind = kind
        self.preview = preview
        self._updating_checks = False
        self._items_by_path: dict[str, QTreeWidgetItem] = {}
        self._file_paths: set[str] = set()

        title = "Browse ENB binaries archive" if kind == "binaries" else "Browse ENB setup archive"
        self.setWindowTitle(title)
        self.setMinimumSize(760, 560)
        self.resize(900, 680)

        layout = QVBoxLayout(self)
        heading = QLabel(preview.get("archive_name", "Selected archive"))
        heading.setObjectName("heading")
        layout.addWidget(heading)

        help_text = (
            "Select the ENB DLL files to manage. Unsupported DLLs and non-DLL files are excluded."
            if kind == "binaries" else
            "Browse the archive like a folder. Select a setup folder or individual files. "
            "The selected folder becomes the installation root; its contents keep their relative paths."
        )
        help_label = QLabel(help_text)
        help_label.setWordWrap(True)
        help_label.setObjectName("muted")
        layout.addWidget(help_label)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Archive contents", "Expanded size", "Compression"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setItemsExpandable(True)
        self.tree.setSortingEnabled(False)
        self.tree.setColumnWidth(0, 520)
        self.tree.setColumnWidth(1, 115)
        self.tree.setColumnWidth(2, 145)
        self.tree.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self.tree, 1)

        self.warning_label = QLabel()
        self.warning_label.setWordWrap(True)
        self.warning_label.setObjectName("muted")
        warning_entries = [
            item for item in preview.get("entries", [])
            if not item.get("directory") and item.get("compression_warning")
            and self._eligible(item)
        ]
        if warning_entries:
            examples = ", ".join(item["path"] for item in warning_entries[:3])
            extra = len(warning_entries) - min(3, len(warning_entries))
            suffix = f" (+{extra} more)" if extra else ""
            self.warning_label.setText(
                f"Compression warning: {len(warning_entries)} file(s) have a high ratio "
                f"({examples}{suffix}). High ratios alone do not block import. "
                "Expanded-size limits and streamed extraction checks still apply."
            )
        else:
            self.warning_label.setText(
                "Archive paths, links, encryption and expanded-size limits are checked before staging."
            )
        layout.addWidget(self.warning_label)

        self.selection_label = QLabel("Nothing selected")
        self.selection_label.setObjectName("section")
        layout.addWidget(self.selection_label)

        actions = QHBoxLayout()
        self.select_all_button = QPushButton("Select All")
        self.select_all_button.clicked.connect(self.select_all)
        actions.addWidget(self.select_all_button)
        self.clear_button = QPushButton("Clear Selection")
        self.clear_button.clicked.connect(self.clear_selection)
        actions.addWidget(self.clear_button)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        self.use_button = self.buttons.addButton(
            "Use Selected Files", QDialogButtonBox.ButtonRole.AcceptRole,
        )
        self.use_button.setObjectName("primaryAction")
        self.use_button.setEnabled(False)
        self.buttons.rejected.connect(self.reject)
        self.buttons.accepted.connect(self._accept_selection)
        layout.addWidget(self.buttons)

        self._populate(preview.get("entries", []))
        if kind == "binaries":
            self.select_all() if self._file_paths else None
        else:
            self.clear_selection()
        self.tree.expandToDepth(1)
        self._update_summary()

    def _eligible(self, entry: dict) -> bool:
        path = str(entry.get("path", ""))
        if entry.get("directory"):
            return True
        if self.kind == "binaries":
            return PurePosixPath(path).name.casefold() in ENB_DLL_ALLOWLIST
        return not path.casefold().endswith(".dll")

    def _populate(self, entries: list[dict]) -> None:
        self.tree.blockSignals(True)
        root = self.tree.invisibleRootItem()
        eligible_files = [
            entry for entry in entries
            if not entry.get("directory") and self._eligible(entry)
        ]
        for entry in sorted(eligible_files, key=lambda row: row["path"].casefold()):
            parts = PurePosixPath(entry["path"]).parts
            parent = root
            parent_path: list[str] = []
            for part in parts[:-1]:
                parent_path.append(part)
                folder_path = "/".join(parent_path)
                folder = self._items_by_path.get(folder_path.casefold())
                if folder is None:
                    folder = QTreeWidgetItem(parent, [part, "", ""])
                    folder.setData(0, _PATH_ROLE, folder_path)
                    folder.setData(0, _DIRECTORY_ROLE, True)
                    folder.setFlags(
                        Qt.ItemFlag.ItemIsEnabled
                        | Qt.ItemFlag.ItemIsSelectable
                        | Qt.ItemFlag.ItemIsUserCheckable
                    )
                    folder.setCheckState(0, Qt.CheckState.Unchecked)
                    folder.setToolTip(0, folder_path)
                    self._items_by_path[folder_path.casefold()] = folder
                parent = folder
            path = entry["path"]
            size = int(entry.get("size", 0))
            warning = bool(entry.get("compression_warning"))
            ratio = entry.get("compression_ratio")
            if warning:
                compression_label = "⚠ high ratio"
                if ratio is not None:
                    compression_label += f" ({ratio:.0f}:1)"
            elif ratio is not None:
                compression_label = f"{ratio:.1f}:1"
            else:
                compression_label = "—"
            item = QTreeWidgetItem(parent, [
                parts[-1], _format_size(size), compression_label,
            ])
            item.setData(0, _PATH_ROLE, path)
            item.setData(0, _DIRECTORY_ROLE, False)
            item.setData(0, _SIZE_ROLE, size)
            item.setData(0, _WARNING_ROLE, warning)
            item.setData(0, _RATIO_ROLE, ratio)
            item.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            item.setCheckState(0, Qt.CheckState.Unchecked)
            item.setToolTip(0, path)
            if warning:
                packed = int(entry.get("packed_size", 0) or 0)
                item.setToolTip(
                    2,
                    f"High compression ratio. Expanded: {_format_size(size)}; "
                    f"packed: {_format_size(packed)}. The ratio is a warning only; "
                    "hard expanded-size and extraction limits remain active.",
                )
            self._items_by_path[path.casefold()] = item
            self._file_paths.add(path)
        self.tree.blockSignals(False)

    def _set_descendants(self, item: QTreeWidgetItem, state: Qt.CheckState) -> None:
        for index in range(item.childCount()):
            child = item.child(index)
            if child.data(0, _DIRECTORY_ROLE):
                self._set_descendants(child, state)
                child.setCheckState(0, state)
            else:
                child.setCheckState(0, state)

    def _update_parent_states(self, item: QTreeWidgetItem | None) -> None:
        while item is not None:
            states = [
                item.child(index).checkState(0)
                for index in range(item.childCount())
            ]
            if states and all(state == Qt.CheckState.Checked for state in states):
                next_state = Qt.CheckState.Checked
            elif states and all(state == Qt.CheckState.Unchecked for state in states):
                next_state = Qt.CheckState.Unchecked
            else:
                next_state = Qt.CheckState.PartiallyChecked
            item.setCheckState(0, next_state)
            item = item.parent()

    def _sync_directory_states(self, item: QTreeWidgetItem) -> None:
        for index in range(item.childCount()):
            child = item.child(index)
            if child.data(0, _DIRECTORY_ROLE):
                self._sync_directory_states(child)
        states = [
            item.child(index).checkState(0)
            for index in range(item.childCount())
        ]
        if states and all(state == Qt.CheckState.Checked for state in states):
            item.setCheckState(0, Qt.CheckState.Checked)
        elif states and all(state == Qt.CheckState.Unchecked for state in states):
            item.setCheckState(0, Qt.CheckState.Unchecked)
        else:
            item.setCheckState(0, Qt.CheckState.PartiallyChecked)

    def _on_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if self._updating_checks or column != 0:
            return
        self._updating_checks = True
        try:
            if item.data(0, _DIRECTORY_ROLE):
                state = item.checkState(0)
                if state != Qt.CheckState.PartiallyChecked:
                    self._set_descendants(item, state)
            self._update_parent_states(item.parent())
        finally:
            self._updating_checks = False
        self._update_summary()

    def selected_paths(self) -> list[str]:
        selected = []
        for path in self._file_paths:
            item = self._items_by_path.get(path.casefold())
            if item is not None and item.checkState(0) == Qt.CheckState.Checked:
                selected.append(path)
        return sorted(selected, key=str.casefold)

    def selection(self) -> dict:
        paths = self.selected_paths()
        sizes = {
            path: int(self._items_by_path[path.casefold()].data(0, _SIZE_ROLE) or 0)
            for path in paths
        }
        return {
            "selected_paths": paths,
            "destination_root": _common_destination_root(paths),
            "selected_size": sum(sizes.values()),
        }

    def _update_summary(self) -> None:
        selection = self.selection()
        count = len(selection["selected_paths"])
        self.selection_label.setText(
            f"{count} file(s) selected · {_format_size(selection['selected_size'])}"
            if count else "Nothing selected — choose a folder or individual files."
        )
        self.use_button.setEnabled(count > 0)

    def select_all(self) -> None:
        self._updating_checks = True
        self.tree.blockSignals(True)
        try:
            for path in self._file_paths:
                item = self._items_by_path[path.casefold()]
                item.setCheckState(0, Qt.CheckState.Checked)
            roots = [
                item for item in self._items_by_path.values()
                if item.data(0, _DIRECTORY_ROLE) and item.parent() is None
            ]
            for item in roots:
                self._sync_directory_states(item)
        finally:
            self.tree.blockSignals(False)
            self._updating_checks = False
        self._update_summary()

    def clear_selection(self) -> None:
        self._updating_checks = True
        self.tree.blockSignals(True)
        try:
            for path in self._file_paths:
                self._items_by_path[path.casefold()].setCheckState(0, Qt.CheckState.Unchecked)
            for item in self._items_by_path.values():
                if item.data(0, _DIRECTORY_ROLE):
                    item.setCheckState(0, Qt.CheckState.Unchecked)
        finally:
            self.tree.blockSignals(False)
            self._updating_checks = False
        self._update_summary()

    def _accept_selection(self) -> None:
        if self.selected_paths():
            self.accept()
