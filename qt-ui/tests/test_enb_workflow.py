"""Regressions for the ENB wrapper and folder-profile UI."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import Qt
import enb_workflow
from enb_workflow import EnbWorkflowMixin


class FakeButton:
    def __init__(self):
        self.enabled = True
        self.visible = True
        self.tooltip = ""
    def setEnabled(self, value): self.enabled = bool(value)
    def setVisible(self, value): self.visible = bool(value)
    def setToolTip(self, value): self.tooltip = value


class FakeTableItem:
    def __init__(self, text):
        self.text = text
        self._flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsEditable
        self._data = {}
    def flags(self): return self._flags
    def setFlags(self, value): self._flags = value
    def setData(self, role, value): self._data[role] = value
    def data(self, role): return self._data.get(role)


class FakeTable:
    def __init__(self):
        self.rows = []
        self.selected_row = -1
        self.signals_blocked = False
    def blockSignals(self, value):
        old = self.signals_blocked
        self.signals_blocked = bool(value)
        return old
    def setRowCount(self, count):
        self.rows = self.rows[:count]
        while len(self.rows) < count: self.rows.append([])
        if count == 0: self.selected_row = -1
    def insertRow(self, row): self.rows.insert(row, [])
    def rowCount(self): return len(self.rows)
    def setItem(self, row, column, item):
        while len(self.rows[row]) <= column: self.rows[row].append(None)
        self.rows[row][column] = item
    def item(self, row, column):
        if row < 0 or row >= len(self.rows) or column >= len(self.rows[row]): return None
        return self.rows[row][column]
    def selectRow(self, row): self.selected_row = row
    def currentRow(self): return self.selected_row


class FakeCombo:
    def __init__(self):
        self.items = []
        self.index = -1
        self.blocked = False
    def blockSignals(self, value):
        old = self.blocked
        self.blocked = bool(value)
        return old
    def clear(self): self.items = []; self.index = -1
    def addItem(self, label, data): self.items.append((label, data))
    def currentData(self): return self.items[self.index][1] if 0 <= self.index < len(self.items) else None
    def findData(self, data):
        return next((i for i, item in enumerate(self.items) if item[1] == data), -1)
    def setCurrentIndex(self, index): self.index = index
    def count(self): return len(self.items)


class EnbWorkflowUiTests(unittest.TestCase):
    def _window(self):
        class Window(EnbWorkflowMixin):
            pass
        w = Window()
        w.game_state = {"found": True, "game_dir": "/tmp/Skyrim Special Edition"}
        w._enb_inventory = {"activation_error": None}
        w._enb_active_ids = {"wrapper": None, "preset": None, "profile": None}
        w._enb_packages_by_id = {}
        w._enb_profiles_by_id = {}
        w.enb_library_table = FakeTable()
        w.enb_profile_combo = FakeCombo()
        for name in (
            "enb_library_status", "enb_stack_status", "enb_stack_details",
            "enb_wrapper_active_label", "enb_preset_active_label",
        ):
            setattr(w, name, Mock())
        for name in (
            "enb_import_wrapper_button", "enb_refresh_button", "enb_open_library_button",
            "enb_reset_selection_button", "enb_use_button", "enb_disable_button",
            "enb_update_button", "enb_remove_button", "enb_profile_create_button",
            "enb_profile_rename_button", "enb_profile_delete_button",
            "enb_profile_select_button", "enb_profile_disable_button",
            "enb_profile_open_button",
        ):
            setattr(w, name, FakeButton())
        w._enb_operation_worker = None
        return w

    def _wrapper(self, *, active=False, state="verified"):
        return {"package_id": "wrapper-id", "package_type": "wrapper", "name": "ENBSeries wrapper",
                "file_count": 2, "state": state, "active": active}

    def test_wrapper_library_renders_and_preserves_selection(self):
        w = self._window()
        wrapper = self._wrapper(active=True)
        w._enb_packages_by_id = {wrapper["package_id"]: wrapper}
        with patch.object(enb_workflow, "QTableWidgetItem", FakeTableItem):
            EnbWorkflowMixin._render_enb_package_table(w, [wrapper], "wrapper-id")
        self.assertEqual(w.enb_library_table.rowCount(), 1)
        self.assertEqual(w.enb_library_table.item(0, 0).text, "Wrapper")
        self.assertEqual(w.enb_library_table.item(0, 3).text, "Selected for next MO2 launch")
        self.assertEqual(w.enb_library_table.currentRow(), 0)
        self.assertFalse(w.enb_library_table.signals_blocked)

    def test_profile_combo_and_active_stack_are_clear(self):
        w = self._window()
        wrapper = self._wrapper(active=True)
        profile = {"profile_id": "profile-id", "name": "Nolvus", "active": True}
        w._enb_packages_by_id = {"wrapper-id": wrapper}
        w._enb_profiles_by_id = {"profile-id": profile}
        w._enb_active_ids = {"wrapper": "wrapper-id", "preset": None, "profile": "profile-id"}
        EnbWorkflowMixin._render_enb_profiles(w, [profile])
        EnbWorkflowMixin._render_enb_active_stack(w, {"activation_error": None})
        self.assertEqual(w.enb_profile_combo.currentData(), "profile-id")
        w.enb_wrapper_active_label.setText.assert_called_with("Wrapper: ENBSeries wrapper")
        w.enb_preset_active_label.setText.assert_called_with("Profile: Nolvus")
        self.assertIn("Configured for the next", w.enb_stack_status.setText.call_args.args[0])

    def test_profile_selection_requires_verified_active_wrapper(self):
        w = self._window()
        profile = {"profile_id": "profile-id", "name": "Nolvus"}
        w._enb_profiles_by_id = {"profile-id": profile}
        w.enb_profile_combo.addItem("Nolvus", "profile-id")
        w.enb_profile_combo.setCurrentIndex(0)
        EnbWorkflowMixin._set_enb_controls_enabled(w)
        self.assertFalse(w.enb_profile_select_button.enabled)
        self.assertIn("verified ENB wrapper", w.enb_profile_select_button.tooltip)

    def test_wrapper_cannot_be_disabled_while_profile_is_active(self):
        w = self._window()
        wrapper = self._wrapper(active=True)
        w._enb_packages_by_id = {"wrapper-id": wrapper}
        w._enb_active_ids = {"wrapper": "wrapper-id", "profile": "profile-id"}
        with patch.object(enb_workflow, "QTableWidgetItem", FakeTableItem):
            EnbWorkflowMixin._render_enb_package_table(w, [wrapper], "wrapper-id")
        EnbWorkflowMixin._set_enb_controls_enabled(w)
        self.assertFalse(w.enb_disable_button.enabled)

    def test_damaged_activation_blocks_mutations_and_exposes_reset(self):
        w = self._window()
        wrapper = self._wrapper()
        w._enb_packages_by_id = {"wrapper-id": wrapper}
        w._enb_inventory = {"activation_error": "activation manifest is invalid"}
        with patch.object(enb_workflow, "QTableWidgetItem", FakeTableItem):
            EnbWorkflowMixin._render_enb_package_table(w, [wrapper], "wrapper-id")
        EnbWorkflowMixin._render_enb_active_stack(w, w._enb_inventory)
        EnbWorkflowMixin._set_enb_controls_enabled(w)
        self.assertFalse(w.enb_use_button.enabled)
        self.assertFalse(w.enb_remove_button.enabled)
        self.assertTrue(w.enb_reset_selection_button.visible)
        self.assertTrue(w.enb_reset_selection_button.enabled)

    def test_missing_skyrim_clears_library_and_disables_profile_controls(self):
        w = self._window()
        w.game_state = {"found": False}
        w.enb_library_table.rows = [[FakeTableItem("stale")]]
        w.enb_library_table.selected_row = 0
        w.enb_profile_combo.addItem("stale", "stale")
        w.enb_reset_selection_button.visible = True
        EnbWorkflowMixin.refresh_enb_manager_state(w)
        self.assertEqual(w.enb_library_table.rowCount(), 0)
        self.assertEqual(w.enb_profile_combo.count(), 0)
        self.assertFalse(w.enb_reset_selection_button.visible)
        self.assertFalse(w.enb_import_wrapper_button.enabled)
        self.assertFalse(w.enb_profile_create_button.enabled)


if __name__ == "__main__":
    unittest.main()
