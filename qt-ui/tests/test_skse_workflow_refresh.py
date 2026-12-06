"""SKSE installation stays responsive and refreshes Wyrd when it finishes."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import skse_workflow
from skse_workflow import SkseWorkflowMixin


class FakeSignal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def emit(self, *args):
        for callback in self.callbacks:
            callback(*args)


class FakePrepareWorker:
    instances = []

    def __init__(self, game_path, archive_path=None, parent=None):
        self.game_path = Path(game_path)
        self.archive_path = archive_path
        self.parent = parent
        self.progress = FakeSignal()
        self.completed = FakeSignal()
        self.finished = FakeSignal()
        self.started = False
        self.deleted = False
        self.__class__.instances.append(self)

    def start(self):
        self.started = True

    def isRunning(self):
        return self.started and not self.deleted

    def deleteLater(self):
        self.deleted = True


class FakeProgressDialog:
    instances = []

    def __init__(self, label, cancel_text, minimum, maximum, parent):
        self.label = label
        self.window_title = None
        self.shown = False
        self.closed = False
        self.deleted = False
        self.__class__.instances.append(self)

    def setWindowTitle(self, value):
        self.window_title = value

    def setCancelButton(self, value):
        self.cancel_button = value

    def setWindowModality(self, value):
        self.modality = value

    def setMinimumDuration(self, value):
        self.minimum_duration = value

    def setAutoClose(self, value):
        self.auto_close = value

    def setAutoReset(self, value):
        self.auto_reset = value

    def setWindowFlag(self, *args):
        self.window_flag = args

    def show(self):
        self.shown = True

    def setLabelText(self, value):
        self.label = value

    def close(self):
        self.closed = True

    def deleteLater(self):
        self.deleted = True


class SkseWorkflowRefreshTests(unittest.TestCase):
    def setUp(self):
        FakePrepareWorker.instances.clear()
        FakeProgressDialog.instances.clear()

    @staticmethod
    def _window():
        class Window(SkseWorkflowMixin):
            pass

        window = Window()
        window.game_state = {"found": True, "game_dir": "/tmp/Skyrim Special Edition"}
        window.skse_status_label = Mock()
        window.skse_details_label = Mock()
        window.skse_prepare_button = Mock()
        window.skse_download_button = Mock()
        window.skse_verify_button = Mock()
        window.skse_remove_layer_button = Mock()
        window.refresh_all = Mock()
        window.refresh_skse_detection = Mock()
        window.refresh_reshade_detection = Mock()
        window.refresh_enb_manager_state = Mock()
        window._log = Mock()
        return window

    def _start_prepare(self, window):
        def dialog_factory(*args):
            return FakeProgressDialog(*args)

        with (
            patch.object(
                skse_workflow.QMessageBox,
                "question",
                return_value=skse_workflow.QMessageBox.StandardButton.Yes,
            ),
            patch.object(
                skse_workflow, "inspect_skse_virtual_layer",
                return_value={"runtime": "1.6.1170.0", "requires_archive": False},
            ),
            patch.object(skse_workflow, "SksePrepareWorker", FakePrepareWorker),
            patch.object(skse_workflow, "QProgressDialog", side_effect=dialog_factory),
        ):
            window.prepare_skse_from_page()

    def test_prepare_starts_background_worker_and_shows_live_progress(self):
        window = self._window()
        with patch.object(skse_workflow.QMessageBox, "information"):
            self._start_prepare(window)

            worker = FakePrepareWorker.instances[-1]
            dialog = FakeProgressDialog.instances[-1]
            self.assertTrue(worker.started)
            self.assertEqual(dialog.window_title, "Preparing SKSE")
            self.assertTrue(dialog.shown)
            self.assertFalse(dialog.closed)
            window.skse_prepare_button.setEnabled.assert_called_once_with(False)
            window.refresh_all.assert_not_called()

            worker.progress.emit("Extracting SKSE files…")
            self.assertEqual(dialog.label, "Extracting SKSE files…")
            window.skse_details_label.setText.assert_called_with("Extracting SKSE files…")

            worker.completed.emit({
                "ok": True,
                "message": "SKSE 2.2.6 prepared.",
            })
            worker.finished.emit()

        self.assertTrue(dialog.closed)
        self.assertTrue(dialog.deleted)
        self.assertTrue(worker.deleted)
        window.refresh_all.assert_called_once_with()
        window.refresh_skse_detection.assert_called_once_with()

    def test_failed_preparation_also_closes_progress_dialog_and_refreshes(self):
        window = self._window()
        with patch.object(skse_workflow.QMessageBox, "warning") as warning:
            self._start_prepare(window)
            worker = FakePrepareWorker.instances[-1]
            dialog = FakeProgressDialog.instances[-1]
            worker.completed.emit({
                "ok": False,
                "message": "Preparation safely refused.",
            })
            worker.finished.emit()

        warning.assert_called_once()
        self.assertTrue(dialog.closed)
        window.refresh_all.assert_called_once_with()
        window.refresh_skse_detection.assert_called_once_with()

    def test_refresh_populates_initial_panel_and_enables_matching_build_actions(self):
        window = self._window()
        status = {
            "ok": False,
            "state": "not_prepared",
            "runtime": "1.6.1170.0",
            "distribution": "steam",
            "available_skse_version": "2.2.6",
            "download_url": None,
            "requires_archive": False,
            "file_count": 0,
            "message": "Skyrim 1.6.1170.0 is detected. SKSE 2.2.6 has not been prepared.",
        }
        with patch.object(skse_workflow, "inspect_skse_virtual_layer", return_value=status) as inspect:
            SkseWorkflowMixin.refresh_skse_detection(window)

        inspect.assert_called_once_with(Path("/tmp/Skyrim Special Edition"))
        window.skse_status_label.setText.assert_called_once_with(
            "SKSE has not been prepared for this Skyrim version."
        )
        detail = window.skse_details_label.setText.call_args.args[0]
        self.assertIn("Skyrim runtime: 1.6.1170.0", detail)
        self.assertIn("Matching SKSE build: 2.2.6", detail)
        self.assertIn("private OverlayFS mount", detail)
        window.skse_prepare_button.setEnabled.assert_called_once_with(True)
        window.skse_prepare_button.setText.assert_called_once_with("Download && Extract SKSE")
        window.skse_download_button.setEnabled.assert_called_once_with(False)
        window.skse_verify_button.setEnabled.assert_called_once_with(True)
        window.skse_remove_layer_button.setEnabled.assert_called_once_with(False)

    def test_refresh_marks_external_archive_build_for_manual_archive_selection(self):
        window = self._window()
        status = {
            "ok": False,
            "state": "not_prepared",
            "runtime": "1.7.104.0",
            "distribution": "steam",
            "available_skse_version": "2.3.1",
            "download_url": "https://www.nexusmods.com/skyrimspecialedition/mods/30379?tab=files",
            "requires_archive": True,
            "file_count": 0,
            "message": "Select the matching archive from the official Nexus file page.",
        }
        with patch.object(skse_workflow, "inspect_skse_virtual_layer", return_value=status):
            SkseWorkflowMixin.refresh_skse_detection(window)

        window.skse_prepare_button.setEnabled.assert_called_once_with(True)
        window.skse_prepare_button.setText.assert_called_once_with("Select && Prepare SKSE")
        window.skse_download_button.setEnabled.assert_called_once_with(True)
        self.assertIn("matching SKSE download page", window.skse_download_button.setToolTip.call_args.args[0])

    def test_refresh_removed_layer_offers_explicit_reprepare_and_mo2_cleanup(self):
        window = self._window()
        status = {
            "ok": False,
            "state": "disabled",
            "disabled_by_user": True,
            "runtime": "1.6.640.0",
            "distribution": "steam",
            "available_skse_version": "2.2.3",
            "download_url": None,
            "requires_archive": False,
            "file_count": 0,
            "message": "SKSE was explicitly removed.",
        }
        with patch.object(skse_workflow, "inspect_skse_virtual_layer", return_value=status):
            SkseWorkflowMixin.refresh_skse_detection(window)

        window.skse_status_label.setText.assert_called_once_with(
            "SKSE has been removed from Wyrd's virtual deployment."
        )
        detail = window.skse_details_label.setText.call_args.args[0]
        self.assertIn("will not add SKSE back automatically", detail)
        window.skse_prepare_button.setEnabled.assert_called_once_with(True)
        window.skse_prepare_button.setText.assert_called_once_with("Download && Extract SKSE")
        window.skse_remove_layer_button.setText.assert_called_once_with("Clean MO2 SKSE Entry")
        window.skse_remove_layer_button.setEnabled.assert_called_once_with(True)

    def test_disabled_cleanup_action_removes_stale_mo2_entry_without_repeating_layer_removal(self):
        window = self._window()
        cleanup_result = {
            "ok": True,
            "removed_count": 1,
            "updated_config_count": 1,
            "backup_paths": ["/tmp/ModOrganizer.ini.wyrd-backup-test"],
            "message": "Removed one stale SKSE executable entry from one MO2 instance.",
        }
        with (
            patch.object(skse_workflow, "inspect_skse_virtual_layer",
                         return_value={"state": "disabled", "disabled_by_user": True}),
            patch.object(
                skse_workflow.QMessageBox, "question",
                return_value=skse_workflow.QMessageBox.StandardButton.Yes,
            ),
            patch.object(skse_workflow, "remove_skse_virtual_layer") as remove_layer,
            patch.object(skse_workflow, "cleanup_mo2_skse_executables",
                         return_value=cleanup_result) as clean_mo2,
            patch.object(skse_workflow.QMessageBox, "information") as information,
            patch.object(SkseWorkflowMixin, "_refresh_skse_environment") as refresh,
        ):
            SkseWorkflowMixin.remove_skse_layer_from_page(window)

        remove_layer.assert_not_called()
        clean_mo2.assert_called_once_with(Path("/tmp/Skyrim Special Edition"))
        information.assert_called_once()
        self.assertIn("Removed one stale SKSE executable entry", information.call_args.args[2])
        refresh.assert_called_once_with(window)

    def test_prepared_removal_cleans_virtual_layer_then_mo2_entry(self):
        window = self._window()
        order = []
        layer_result = {"ok": True, "message": "Wyrd SKSE layer removed."}
        mo2_result = {
            "ok": True, "removed_count": 1, "updated_config_count": 1,
            "backup_paths": ["/tmp/backup"], "message": "MO2 entry removed.",
        }
        with (
            patch.object(skse_workflow, "inspect_skse_virtual_layer",
                         return_value={"state": "prepared", "file_count": 64}),
            patch.object(
                skse_workflow.QMessageBox, "question",
                return_value=skse_workflow.QMessageBox.StandardButton.Yes,
            ),
            patch.object(skse_workflow, "remove_skse_virtual_layer",
                         side_effect=lambda _path: (order.append("layer"), layer_result)[1]),
            patch.object(skse_workflow, "cleanup_mo2_skse_executables",
                         side_effect=lambda _path: (order.append("mo2"), mo2_result)[1]),
            patch.object(skse_workflow.QMessageBox, "information"),
            patch.object(SkseWorkflowMixin, "_refresh_skse_environment"),
        ):
            SkseWorkflowMixin.remove_skse_layer_from_page(window)

        self.assertEqual(order, ["layer", "mo2"])

    def test_refresh_prepared_layer_enables_only_verify_and_remove_actions(self):
        window = self._window()
        status = {
            "ok": True,
            "state": "prepared",
            "runtime": "1.6.1170.0",
            "distribution": "steam",
            "available_skse_version": "2.2.6",
            "skse_version": "2.2.6",
            "download_url": None,
            "requires_archive": False,
            "file_count": 64,
            "layer_id": "a" * 64,
            "message": "Verified SKSE 2.2.6 is ready.",
        }
        with patch.object(skse_workflow, "inspect_skse_virtual_layer", return_value=status):
            SkseWorkflowMixin.refresh_skse_detection(window)

        window.skse_status_label.setText.assert_called_once_with(
            "SKSE is prepared for virtual launch."
        )
        window.skse_prepare_button.setEnabled.assert_called_once_with(False)
        window.skse_prepare_button.setText.assert_called_once_with("SKSE Prepared")
        window.skse_verify_button.setEnabled.assert_called_once_with(True)
        window.skse_remove_layer_button.setText.assert_called_once_with("Remove SKSE")
        window.skse_remove_layer_button.setEnabled.assert_called_once_with(True)

    def test_refresh_without_detected_game_disables_skse_actions_cleanly(self):
        window = self._window()
        window.game_state = {"found": False}
        SkseWorkflowMixin.refresh_skse_detection(window)

        window.skse_status_label.setText.assert_called_once_with(
            "Skyrim installation not detected"
        )
        window.skse_prepare_button.setEnabled.assert_called_once_with(False)
        window.skse_download_button.setEnabled.assert_called_once_with(False)
        window.skse_verify_button.setEnabled.assert_called_once_with(False)
        window.skse_remove_layer_button.setEnabled.assert_called_once_with(False)

    def test_entering_modding_tools_refreshes_the_selected_skse_tab(self):
        window = self._window()
        window.tabs = Mock()
        window.tabs.currentIndex.return_value = 4
        window.modding_tools_tabs = Mock()
        window.modding_tools_tabs.currentIndex.return_value = 0

        SkseWorkflowMixin._refresh_modding_tools_tab(window, 0)

        window.refresh_skse_detection.assert_called_once_with()
        window.refresh_reshade_detection.assert_not_called()
        window.refresh_enb_manager_state.assert_not_called()

    def test_other_top_level_pages_do_not_trigger_skse_refresh(self):
        window = self._window()
        window.tabs = Mock()
        window.tabs.currentIndex.return_value = 0
        window.modding_tools_tabs = Mock()
        window.modding_tools_tabs.currentIndex.return_value = 0

        SkseWorkflowMixin._refresh_modding_tools_tab(window, 0)

        window.refresh_skse_detection.assert_not_called()

    def test_nexus_action_uses_virtual_layer_inspector(self):
        window = self._window()
        status = {
            "runtime": "1.7.104.0",
            "download_url": "https://www.nexusmods.com/skyrimspecialedition/mods/30379?tab=files",
        }
        with (
            patch.object(skse_workflow, "inspect_skse_virtual_layer", return_value=status) as inspect,
            patch.object(skse_workflow.QDesktopServices, "openUrl", return_value=True) as open_url,
        ):
            SkseWorkflowMixin.open_skse_download_page(window)

        inspect.assert_called_once_with(Path("/tmp/Skyrim Special Edition"))
        open_url.assert_called_once()
        self.assertEqual(open_url.call_args.args[0].toString(), status["download_url"])

    def test_verify_action_refreshes_environment_and_skse_status(self):
        window = self._window()
        window.skse_status_label.text = Mock(return_value="SKSE detected.")
        window.skse_details_label.text = Mock(return_value="Steam · 1.6.1170.0")

        with patch.object(skse_workflow.QMessageBox, "information"):
            SkseWorkflowMixin.verify_skse_from_page(window)

        window.refresh_all.assert_called_once_with()
        window.refresh_skse_detection.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
