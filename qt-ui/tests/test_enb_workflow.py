"""Consolidated ENB Manager UI state and action-gating regressions."""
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

    def setEnabled(self, value):
        self.enabled = bool(value)

    def setVisible(self, value):
        self.visible = bool(value)

    def setToolTip(self, value):
        self.tooltip = value


class FakeTableItem:
    def __init__(self, text):
        self.text = text
        self._flags = (
            Qt.ItemFlag.ItemIsSelectable
            | Qt.ItemFlag.ItemIsEnabled
            | Qt.ItemFlag.ItemIsEditable
        )
        self._data = {}

    def flags(self):
        return self._flags

    def setFlags(self, value):
        self._flags = value

    def setData(self, role, value):
        self._data[role] = value

    def data(self, role):
        return self._data.get(role)


class FakeTable:
    def __init__(self):
        self.rows = []
        self.selected_row = -1
        self.signals_blocked = False

    def blockSignals(self, value):
        previous = self.signals_blocked
        self.signals_blocked = bool(value)
        return previous

    def setRowCount(self, count):
        self.rows = self.rows[:count]
        while len(self.rows) < count:
            self.rows.append([])
        if count == 0:
            self.selected_row = -1

    def insertRow(self, row):
        self.rows.insert(row, [])

    def rowCount(self):
        return len(self.rows)

    def setItem(self, row, column, item):
        while len(self.rows[row]) <= column:
            self.rows[row].append(None)
        self.rows[row][column] = item

    def item(self, row, column):
        if row < 0 or row >= len(self.rows) or column >= len(self.rows[row]):
            return None
        return self.rows[row][column]

    def selectRow(self, row):
        self.selected_row = row

    def currentRow(self):
        return self.selected_row


class EnbWorkflowUiTests(unittest.TestCase):
    def _window(self):
        class Window(EnbWorkflowMixin):
            pass

        window = Window()
        window.game_state = {
            "found": True,
            "game_dir": "/tmp/Skyrim Special Edition",
        }
        window._enb_inventory = {"activation_error": None}
        window._enb_active_ids = {"wrapper": None, "preset": None}
        window._enb_packages_by_id = {}
        window.enb_library_table = FakeTable()
        window.enb_library_status = Mock()
        window.enb_stack_status = Mock()
        window.enb_stack_details = Mock()
        window.enb_wrapper_active_label = Mock()
        window.enb_preset_active_label = Mock()
        window.enb_import_wrapper_button = FakeButton()
        window.enb_import_preset_button = FakeButton()
        window.enb_refresh_button = FakeButton()
        window.enb_open_library_button = FakeButton()
        window.enb_reset_selection_button = FakeButton()
        window.enb_use_button = FakeButton()
        window.enb_disable_button = FakeButton()
        window.enb_update_button = FakeButton()
        window.enb_remove_button = FakeButton()
        window._enb_operation_worker = None
        return window

    @staticmethod
    def _package(package_id, package_type, name, *, active=False, state="verified"):
        return {
            "package_id": package_id,
            "package_type": package_type,
            "name": name,
            "file_count": 2 if package_type == "wrapper" else 18,
            "state": state,
            "active": active,
        }

    def test_library_renders_wrapper_and_preset_in_one_table_and_preserves_selection(self):
        window = self._window()
        wrapper = self._package("wrapper-id", "wrapper", "ENBSeries wrapper", active=True)
        preset = self._package("preset-id", "preset", "Community preset", active=True)
        window._enb_packages_by_id = {
            wrapper["package_id"]: wrapper,
            preset["package_id"]: preset,
        }
        packages = [wrapper, preset]
        with patch.object(enb_workflow, "QTableWidgetItem", FakeTableItem):
            EnbWorkflowMixin._render_enb_package_table(
                window, packages, selected_id="preset-id",
            )

        table = window.enb_library_table
        self.assertEqual(table.rowCount(), 2)
        self.assertEqual(table.item(0, 0).text, "Wrapper")
        self.assertEqual(table.item(1, 0).text, "Preset")
        self.assertEqual(table.item(0, 3).text, "Selected for next MO2 launch")
        self.assertEqual(table.item(1, 3).text, "Selected for next MO2 launch")
        self.assertEqual(table.item(1, 0).data(Qt.ItemDataRole.UserRole), "preset-id")
        self.assertEqual(table.currentRow(), 1)
        self.assertFalse(table.signals_blocked)
        window.enb_library_status.setText.assert_called_with(
            "2 verified package(s) in the Wyrd library."
        )

    def test_active_stack_summary_is_explicit_and_does_not_claim_runtime_success(self):
        window = self._window()
        wrapper = self._package("wrapper-id", "wrapper", "ENBSeries wrapper", active=True)
        preset = self._package("preset-id", "preset", "Community preset", active=True)
        window._enb_packages_by_id = {
            wrapper["package_id"]: wrapper,
            preset["package_id"]: preset,
        }
        window._enb_active_ids = {
            "wrapper": "wrapper-id",
            "preset": "preset-id",
        }

        EnbWorkflowMixin._render_enb_active_stack(window, {"activation_error": None})

        window.enb_wrapper_active_label.setText.assert_called_with("Wrapper: ENBSeries wrapper")
        window.enb_preset_active_label.setText.assert_called_with("Preset: Community preset")
        status = window.enb_stack_status.setText.call_args.args[0]
        detail = window.enb_stack_details.setText.call_args.args[0]
        self.assertIn("Configured for the next", status)
        self.assertIn("not yet confirmed", detail)
        self.assertNotIn("ENB is working", status)

    def test_preset_cannot_be_selected_until_a_verified_wrapper_is_active(self):
        window = self._window()
        wrapper = self._package("wrapper-id", "wrapper", "ENBSeries wrapper")
        preset = self._package("preset-id", "preset", "Community preset")
        window._enb_packages_by_id = {
            wrapper["package_id"]: wrapper,
            preset["package_id"]: preset,
        }
        window._enb_active_ids = {"wrapper": None, "preset": None}
        with patch.object(enb_workflow, "QTableWidgetItem", FakeTableItem):
            EnbWorkflowMixin._render_enb_package_table(
                window, [wrapper, preset], selected_id="preset-id",
            )
        EnbWorkflowMixin._set_enb_controls_enabled(window)

        self.assertFalse(window.enb_use_button.enabled)
        self.assertIn("Select and verify a wrapper", window.enb_use_button.tooltip)
        self.assertFalse(window.enb_disable_button.enabled)

    def test_wrapper_cannot_be_disabled_before_active_preset(self):
        window = self._window()
        wrapper = self._package("wrapper-id", "wrapper", "ENBSeries wrapper", active=True)
        preset = self._package("preset-id", "preset", "Community preset", active=True)
        window._enb_packages_by_id = {
            wrapper["package_id"]: wrapper,
            preset["package_id"]: preset,
        }
        window._enb_active_ids = {
            "wrapper": "wrapper-id",
            "preset": "preset-id",
        }
        with patch.object(enb_workflow, "QTableWidgetItem", FakeTableItem):
            EnbWorkflowMixin._render_enb_package_table(
                window, [wrapper, preset], selected_id="wrapper-id",
            )
        EnbWorkflowMixin._set_enb_controls_enabled(window)
        self.assertFalse(window.enb_disable_button.enabled)
        self.assertIn("Disable the active preset first", window.enb_disable_button.tooltip)

        with patch.object(enb_workflow, "QTableWidgetItem", FakeTableItem):
            EnbWorkflowMixin._render_enb_package_table(
                window, [wrapper, preset], selected_id="preset-id",
            )
        EnbWorkflowMixin._set_enb_controls_enabled(window)
        self.assertTrue(window.enb_disable_button.enabled)

    def test_damaged_activation_blocks_package_actions_and_exposes_explicit_reset(self):
        window = self._window()
        wrapper = self._package("wrapper-id", "wrapper", "ENBSeries wrapper")
        window._enb_packages_by_id = {wrapper["package_id"]: wrapper}
        window._enb_inventory = {"activation_error": "activation manifest hash is invalid"}
        with patch.object(enb_workflow, "QTableWidgetItem", FakeTableItem):
            EnbWorkflowMixin._render_enb_package_table(
                window, [wrapper], selected_id="wrapper-id",
            )
        EnbWorkflowMixin._render_enb_active_stack(
            window, window._enb_inventory,
        )
        EnbWorkflowMixin._set_enb_controls_enabled(window)

        self.assertFalse(window.enb_use_button.enabled)
        self.assertFalse(window.enb_update_button.enabled)
        self.assertFalse(window.enb_remove_button.enabled)
        self.assertTrue(window.enb_reset_selection_button.visible)
        self.assertTrue(window.enb_reset_selection_button.enabled)
        self.assertIn("needs attention", window.enb_stack_status.setText.call_args.args[0])

    def test_missing_skyrim_detection_clears_library_and_disables_import(self):
        window = self._window()
        window.game_state = {"found": False}
        window.enb_library_table.rows = [[FakeTableItem("stale")]]
        window.enb_library_table.selected_row = 0
        window.enb_reset_selection_button.visible = True

        EnbWorkflowMixin.refresh_enb_manager_state(window)

        self.assertEqual(window.enb_library_table.rowCount(), 0)
        self.assertEqual(window.enb_library_table.currentRow(), -1)
        self.assertFalse(window.enb_reset_selection_button.visible)
        self.assertFalse(window.enb_import_wrapper_button.enabled)
        self.assertFalse(window.enb_import_preset_button.enabled)


if __name__ == "__main__":
    unittest.main()
