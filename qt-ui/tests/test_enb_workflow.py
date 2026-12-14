"""Regressions for the single-wrapper, table-driven ENB profile UI."""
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
        self.text_value = ""
    def setEnabled(self, value): self.enabled = bool(value)
    def setVisible(self, value): self.visible = bool(value)
    def setToolTip(self, value): self.tooltip = value
    def setText(self, value): self.text_value = value


class FakeLabel:
    def __init__(self): self.value = ""
    def setText(self, value): self.value = value


class FakeTableItem:
    def __init__(self, text):
        self.text = text
        self._flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsEditable
        self._data = {}
    def flags(self): return self._flags
    def setFlags(self, value): self._flags = value
    def setData(self, role, value): self._data[role] = value
    def data(self, role): return self._data.get(role)


class FakeStack:
    def __init__(self):
        self.index = 0
        self.count_value = 2
    def setCurrentIndex(self, value): self.index = int(value)
    def currentIndex(self): return self.index
    def count(self): return self.count_value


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


class EnbWorkflowUiTests(unittest.TestCase):
    def _window(self):
        class Window(EnbWorkflowMixin):
            pass
        w = Window()
        w.game_state = {"found": True, "game_dir": "/tmp/Skyrim Special Edition"}
        w._enb_inventory = {"activation_error": None, "activation": {"preset_package_id": None}}
        w._enb_active_ids = {"wrapper": None, "preset": None, "profile": None}
        w._enb_packages_by_id = {}
        w._enb_profiles_by_id = {}
        w.enb_library_table = FakeTable()
        w.enb_profiles_table = FakeTable()
        w.enb_profiles_stack = FakeStack()
        for name in (
            "enb_library_status", "enb_stack_status", "enb_stack_details",
            "enb_wrapper_active_label", "enb_preset_active_label",
        ):
            setattr(w, name, FakeLabel())
        for name in (
            "enb_import_wrapper_button", "enb_wrapper_toggle_button",
            "enb_profile_create_button", "enb_profile_open_button",
            "enb_profile_rename_button", "enb_profile_toggle_button",
            "enb_profile_delete_button", "enb_profile_empty_create_button",
            "enb_reset_selection_button",
        ):
            setattr(w, name, FakeButton())
        w._enb_operation_worker = None
        return w

    def _wrapper(self, *, state="verified", created_at="2026-01-01"):
        return {"package_id": "wrapper-id", "package_type": "wrapper", "name": "ENBSeries wrapper",
                "file_count": 2, "state": state, "created_at": created_at}

    def _profile(self, *, active=False):
        return {"profile_id": "profile-id", "name": "Nolvus", "active": active, "path": "/tmp/profile"}

    def test_wrapper_is_presented_as_one_logical_control(self):
        w = self._window()
        wrapper = self._wrapper()
        w._enb_packages_by_id = {"wrapper-id": wrapper}
        with patch.object(enb_workflow, "QTableWidgetItem", FakeTableItem):
            EnbWorkflowMixin._render_enb_package_table(w, [wrapper], None)
        EnbWorkflowMixin._set_enb_controls_enabled(w)
        self.assertEqual(w.enb_library_table.rowCount(), 1)
        self.assertEqual(w._selected_enb_package()["package_id"], "wrapper-id")
        self.assertTrue(w.enb_wrapper_toggle_button.enabled)
        self.assertEqual(w.enb_wrapper_toggle_button.text_value, "Enable Wrapper")
        self.assertIn("verified and ready", w.enb_library_status.value.lower())
        self.assertNotIn("verified wrapper(s)", w.enb_library_status.value.lower())

    def test_profile_table_preserves_selection_and_marks_active_profile(self):
        w = self._window()
        profile = self._profile(active=True)
        w._enb_profiles_by_id = {"profile-id": profile}
        w._enb_active_ids["profile"] = "profile-id"
        with patch.object(enb_workflow, "QTableWidgetItem", FakeTableItem):
            EnbWorkflowMixin._render_enb_profiles(w, [profile])
        self.assertEqual(w.enb_profiles_table.currentRow(), 0)
        self.assertEqual(w._selected_enb_profile()["profile_id"], "profile-id")
        self.assertEqual(w.enb_profiles_table.item(0, 1).text, "Active for next launch")
        self.assertFalse(w.enb_profiles_table.signals_blocked)
        self.assertEqual(w.enb_profiles_stack.currentIndex(), 1)

    def test_empty_profiles_show_the_create_profile_state(self):
        w = self._window()
        with patch.object(enb_workflow, "QTableWidgetItem", FakeTableItem):
            EnbWorkflowMixin._render_enb_profiles(w, [])
        self.assertEqual(w.enb_profiles_stack.currentIndex(), 0)
        EnbWorkflowMixin._set_enb_controls_enabled(w)
        self.assertTrue(w.enb_profile_empty_create_button.enabled)

    def test_profile_cannot_be_enabled_without_selected_verified_wrapper(self):
        w = self._window()
        profile = self._profile()
        w._enb_profiles_by_id = {"profile-id": profile}
        with patch.object(enb_workflow, "QTableWidgetItem", FakeTableItem):
            EnbWorkflowMixin._render_enb_profiles(w, [profile])
        EnbWorkflowMixin._set_enb_controls_enabled(w)
        self.assertFalse(w.enb_profile_toggle_button.enabled)

    def test_wrapper_cannot_be_disabled_while_profile_is_active(self):
        w = self._window()
        wrapper = self._wrapper()
        w._enb_packages_by_id = {"wrapper-id": wrapper}
        w._enb_active_ids = {"wrapper": "wrapper-id", "profile": "profile-id"}
        with patch.object(enb_workflow, "QTableWidgetItem", FakeTableItem):
            EnbWorkflowMixin._render_enb_package_table(w, [wrapper], "wrapper-id")
        EnbWorkflowMixin._set_enb_controls_enabled(w)
        self.assertFalse(w.enb_wrapper_toggle_button.enabled)

    def test_damaged_activation_blocks_mutations_and_exposes_reset(self):
        w = self._window()
        wrapper = self._wrapper()
        w._enb_packages_by_id = {"wrapper-id": wrapper}
        w._enb_inventory = {"activation_error": "activation manifest is invalid", "activation": {}}
        with patch.object(enb_workflow, "QTableWidgetItem", FakeTableItem):
            EnbWorkflowMixin._render_enb_package_table(w, [wrapper], "wrapper-id")
        EnbWorkflowMixin._render_enb_active_stack(w, w._enb_inventory)
        EnbWorkflowMixin._set_enb_controls_enabled(w)
        self.assertFalse(w.enb_import_wrapper_button.enabled)
        self.assertFalse(w.enb_wrapper_toggle_button.enabled)
        self.assertTrue(w.enb_reset_selection_button.visible)
        self.assertTrue(w.enb_reset_selection_button.enabled)

    def test_opening_multiple_enb_profile_folders_is_allowed_and_tracked_independently(self):
        import inspect
        source = inspect.getsource(EnbWorkflowMixin.open_selected_enb_profile_folder)
        self.assertNotIn("Close the currently opened ENB profile folder first", source)
        self.assertIn("self._enb_folder_processes", source)
        self.assertIn("wyrd_enb_cleanup_profile_id", source)
        finished = inspect.getsource(EnbWorkflowMixin._on_enb_folder_process_finished)
        self.assertIn("process.property(\"wyrd_enb_cleanup_profile_id\")", finished)
        self.assertIn("process.property(\"wyrd_tracks_enb_window\")", finished)

    def test_open_profile_explains_file_structure_before_starting_file_manager(self):
        events = []

        class FakeSignal:
            def connect(self, callback):
                self.callback = callback

        class FakeProcess:
            def __init__(self, _parent):
                self.finished = FakeSignal()
                self.errorOccurred = FakeSignal()
                self.properties = {}
            def setProperty(self, key, value):
                self.properties[key] = value
            def start(self, program, args):
                events.append(("start", program, args))

        w = self._window()
        profile = self._profile()
        w._enb_profiles_by_id = {"profile-id": profile}
        w.enb_profiles_table.rows = [[FakeTableItem("Nolvus")]]
        w.enb_profiles_table.rows[0][0].setData(Qt.ItemDataRole.UserRole, "profile-id")
        w.enb_profiles_table.selected_row = 0
        w.enb_library_status = FakeLabel()
        w._enb_folder_processes = []

        def show_prompt(*args):
            events.append(("prompt", args[1], args[2]))
            return enb_workflow.QMessageBox.StandardButton.Ok

        with (
            patch.object(enb_workflow.QMessageBox, "information", side_effect=show_prompt),
            patch.object(enb_workflow.shutil, "which",
                         side_effect=lambda name: "/usr/bin/dolphin" if name == "dolphin" else None),
            patch.object(enb_workflow, "QProcess", FakeProcess),
        ):
            EnbWorkflowMixin.open_selected_enb_profile_folder(w, cleanup_profile_id="profile-id")

        self.assertEqual([event[0] for event in events], ["prompt", "start"])
        prompt_text = events[0][2]
        self.assertIn("Extract the ENB preset archive first", prompt_text)
        self.assertIn("Keep the author's folder structure", prompt_text)
        self.assertIn("wrapper DLLs", prompt_text)
        self.assertEqual(events[1][1], "/usr/bin/dolphin")
        self.assertIn("--new-window", events[1][2])

    def test_dismissing_profile_folder_prompt_does_not_start_file_manager(self):
        events = []

        class FakeSignal:
            def connect(self, callback):
                self.callback = callback

        class FakeProcess:
            def __init__(self, _parent):
                self.finished = FakeSignal()
                self.errorOccurred = FakeSignal()
            def setProperty(self, _key, _value):
                pass
            def start(self, *_args):
                events.append("start")

        w = self._window()
        profile = self._profile()
        w._enb_profiles_by_id = {"profile-id": profile}
        w.enb_profiles_table.rows = [[FakeTableItem("Nolvus")]]
        w.enb_profiles_table.rows[0][0].setData(Qt.ItemDataRole.UserRole, "profile-id")
        w.enb_profiles_table.selected_row = 0
        w.enb_library_status = FakeLabel()
        w._enb_folder_processes = []

        with (
            patch.object(enb_workflow.QMessageBox, "information",
                         return_value=enb_workflow.QMessageBox.StandardButton.NoButton),
            patch.object(enb_workflow.shutil, "which",
                         side_effect=lambda name: "/usr/bin/dolphin" if name == "dolphin" else None),
            patch.object(enb_workflow, "QProcess", FakeProcess),
        ):
            EnbWorkflowMixin.open_selected_enb_profile_folder(w)

        self.assertEqual(events, [])

    def test_shutdown_cleanup_removes_only_empty_new_profile_folders(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            empty_folder = root / "EmptyPreset"
            populated_folder = root / "PopulatedPreset"
            empty_folder.mkdir()
            populated_folder.mkdir()
            open_folder = root / "StillOpen"
            open_folder.mkdir()
            (populated_folder / "enbseries.ini").write_text("[GLOBAL]\n", encoding="utf-8")

            w = self._window()
            w.game_state = {"found": True, "game_dir": str(root / "game")}
            w._log = Mock()
            profiles = [
                {"profile_id": "empty-id", "name": "EmptyPreset", "path": str(empty_folder)},
                {"profile_id": "populated-id", "name": "PopulatedPreset", "path": str(populated_folder)},
                {"profile_id": "still-open-id", "name": "StillOpen", "path": str(open_folder)},
            ]

            class FakeProcess:
                def __init__(self, tracked, profile_id, *, running=False):
                    self.values = {
                        "wyrd_tracks_enb_window": tracked,
                        "wyrd_enb_cleanup_profile_id": profile_id,
                    }
                    self._running = running
                def property(self, key):
                    return self.values.get(key)
                def state(self):
                    return (
                        enb_workflow.QProcess.ProcessState.Running
                        if self._running else enb_workflow.QProcess.ProcessState.NotRunning
                    )

            w._enb_folder_processes = [
                FakeProcess(True, "empty-id"),
                FakeProcess(True, "populated-id"),
                FakeProcess(True, "still-open-id", running=True),
                FakeProcess(True, ""),  # Existing profile opened manually.
                FakeProcess(False, "untracked-id"),
            ]

            def delete_profile(_game, profile_id):
                self.assertEqual(profile_id, "empty-id")
                empty_folder.rmdir()
                return {"message": "Removed empty ENB profile 'EmptyPreset'."}

            with (
                patch.object(enb_workflow, "inspect_enb_profiles",
                             return_value={"profiles": profiles}),
                patch.object(enb_workflow, "delete_enb_profile", side_effect=delete_profile) as delete,
            ):
                EnbWorkflowMixin.cleanup_pending_enb_profile_folders(w)

            delete.assert_called_once()
            self.assertFalse(empty_folder.exists())
            self.assertTrue(populated_folder.is_dir())
            self.assertTrue((populated_folder / "enbseries.ini").is_file())
            self.assertTrue(open_folder.is_dir())

    def test_shutdown_cleanup_fails_closed_when_profile_inventory_cannot_be_verified(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as temporary:
            folder = Path(temporary) / "EmptyPreset"
            folder.mkdir()
            w = self._window()
            w.game_state = {"found": True, "game_dir": str(Path(temporary) / "game")}
            w._log = Mock()

            class FakeProcess:
                def property(self, key):
                    return {
                        "wyrd_tracks_enb_window": True,
                        "wyrd_enb_cleanup_profile_id": "empty-id",
                    }.get(key)
                def state(self):
                    return enb_workflow.QProcess.ProcessState.NotRunning

            w._enb_folder_processes = [FakeProcess()]
            with (
                patch.object(enb_workflow, "inspect_enb_profiles",
                             side_effect=RuntimeError("invalid profile index")),
                patch.object(enb_workflow, "delete_enb_profile") as delete,
            ):
                EnbWorkflowMixin.cleanup_pending_enb_profile_folders(w)

            delete.assert_not_called()
            self.assertTrue(folder.is_dir())

    def test_missing_skyrim_clears_tables_and_disables_profile_controls(self):
        w = self._window()
        w.game_state = {"found": False}
        w.enb_library_table.rows = [[FakeTableItem("stale")]]
        w.enb_library_table.selected_row = 0
        w.enb_profiles_table.rows = [[FakeTableItem("stale")]]
        w.enb_profiles_table.selected_row = 0
        w.enb_reset_selection_button.visible = True
        EnbWorkflowMixin.refresh_enb_manager_state(w)
        self.assertEqual(w.enb_library_table.rowCount(), 0)
        self.assertEqual(w.enb_profiles_table.rowCount(), 0)
        self.assertFalse(w.enb_reset_selection_button.visible)
        self.assertFalse(w.enb_import_wrapper_button.enabled)
        self.assertFalse(w.enb_profile_create_button.enabled)


if __name__ == "__main__":
    unittest.main()
