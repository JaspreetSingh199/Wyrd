"""ReShade shader recovery state and responsive install workflow regressions."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import reshade_workflow
from reshade_workflow import ReShadeWorkflowMixin


class FakeSignal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def emit(self, *args):
        for callback in self.callbacks:
            callback(*args)


class FakeButton:
    def __init__(self):
        self.enabled = True
        self.text = ""

    def setEnabled(self, value):
        self.enabled = bool(value)

    def setText(self, value):
        self.text = value

    def setToolTip(self, value):
        self.tooltip = value

    def isEnabled(self):
        return self.enabled


class FakeProgressDialog:
    instances = []

    def __init__(self, label, cancel_text, minimum, maximum, parent):
        self.label = label
        self.parent = parent
        self.closed = False
        self.deleted = False
        self.shown = False
        self.__class__.instances.append(self)

    def setWindowTitle(self, value):
        self.title = value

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


class FakeOperationWorker:
    instances = []

    def __init__(self, operation, parent=None):
        self.operation = operation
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


class ReShadeShaderWorkflowTests(unittest.TestCase):
    def setUp(self):
        FakeProgressDialog.instances.clear()
        FakeOperationWorker.instances.clear()

    @staticmethod
    def _window():
        class Window(ReShadeWorkflowMixin):
            def refresh_reshade_preset_state(self):
                self.preset_refreshes += 1

            def refresh_reshade_detection(self):
                self.detection_refreshes += 1

        window = Window()
        window.game_state = {"found": True, "game_dir": "/tmp/Skyrim Special Edition"}
        window.reshade_shader_status = Mock()
        window.reshade_shader_install_button = FakeButton()
        window.reshade_shader_remove_button = FakeButton()
        window.reshade_shader_config_button = FakeButton()
        window.reshade_uimask_button = FakeButton()
        window.reshade_uimask_upload_button = FakeButton()
        window.reshade_uimask_remove_button = FakeButton()
        window.reshade_status_label = Mock()
        window.reshade_details_label = Mock()
        window.reshade_install_button = FakeButton()
        window.reshade_remove_button = FakeButton()
        window.reshade_addon_button = FakeButton()
        window.reshade_preset_check_button = FakeButton()
        window.reshade_preset_apply_button = FakeButton()
        window.reshade_preset_open_button = FakeButton()
        window.reshade_preset_remove_button = FakeButton()
        window.preset_refreshes = 0
        window.detection_refreshes = 0
        window._log = Mock()
        return window

    def test_missing_wyrd_managed_shader_folder_enables_restore_button(self):
        window = self._window()
        missing = {
            "state": "missing",
            "recoverable": True,
            "effect_count": 0,
            "texture_count": 0,
            "uimask_present": False,
            "message": "The previous Wyrd shader folder is missing.",
        }

        with (
            patch.object(
                reshade_workflow, "inspect_reshade_installation",
                return_value={"state": "installed"},
            ),
            patch.object(reshade_workflow, "inspect_shader_pack", return_value=missing),
            patch.object(
                reshade_workflow, "inspect_reshade_search_paths",
                return_value={"state": "needs_configuration"},
            ),
        ):
            ReShadeWorkflowMixin.refresh_reshade_shader_state(window)

        self.assertTrue(window.reshade_shader_install_button.enabled)
        self.assertFalse(window.reshade_shader_remove_button.enabled)
        self.assertIn("ownership record is intact", window.reshade_shader_status.setText.call_args.args[0])
        self.assertEqual(window.preset_refreshes, 1)

    def test_unmanaged_existing_shader_folder_stays_protected(self):
        window = self._window()
        existing = {
            "state": "existing",
            "effect_count": 0,
            "texture_count": 0,
            "uimask_present": False,
            "message": "Existing unmanaged shader folder.",
        }

        with (
            patch.object(
                reshade_workflow, "inspect_reshade_installation",
                return_value={"state": "installed"},
            ),
            patch.object(reshade_workflow, "inspect_shader_pack", return_value=existing),
            patch.object(
                reshade_workflow, "inspect_reshade_search_paths",
                return_value={"state": "needs_configuration"},
            ),
        ):
            ReShadeWorkflowMixin.refresh_reshade_shader_state(window)

        self.assertFalse(window.reshade_shader_install_button.enabled)
        self.assertFalse(window.reshade_shader_remove_button.enabled)

    def test_default_shaders_stay_disabled_without_reshade_runtime(self):
        window = self._window()
        not_installed = {
            "state": "not_installed",
            "effect_count": 0,
            "texture_count": 0,
            "uimask_present": False,
            "message": "No Wyrd-managed shader collection is installed.",
        }

        with (
            patch.object(
                reshade_workflow, "inspect_reshade_installation",
                return_value={"state": "not_installed"},
            ),
            patch.object(reshade_workflow, "inspect_shader_pack", return_value=not_installed),
            patch.object(
                reshade_workflow, "inspect_reshade_search_paths",
                return_value={"state": "needs_configuration"},
            ),
        ):
            ReShadeWorkflowMixin.refresh_reshade_shader_state(window)

        self.assertFalse(window.reshade_shader_install_button.enabled)
        self.assertIn("Install the ReShade runtime first", window.reshade_shader_install_button.tooltip)
        self.assertIn("shader installation is disabled", window.reshade_shader_status.setText.call_args.args[0])
        self.assertFalse(window.reshade_shader_config_button.enabled)

    def test_missing_shader_recovery_waits_for_reshade_runtime(self):
        window = self._window()
        missing = {
            "state": "missing",
            "recoverable": True,
            "effect_count": 0,
            "texture_count": 0,
            "uimask_present": False,
            "message": "The previous Wyrd shader folder is missing.",
        }

        with (
            patch.object(
                reshade_workflow, "inspect_reshade_installation",
                return_value={"state": "not_installed"},
            ),
            patch.object(reshade_workflow, "inspect_shader_pack", return_value=missing),
            patch.object(
                reshade_workflow, "inspect_reshade_search_paths",
                return_value={"state": "needs_configuration"},
            ),
        ):
            ReShadeWorkflowMixin.refresh_reshade_shader_state(window)

        self.assertFalse(window.reshade_shader_install_button.enabled)
        status = window.reshade_shader_status.setText.call_args.args[0]
        self.assertIn("Install the ReShade runtime first", status)
        self.assertNotIn("is enabled", status)

    def test_install_action_refuses_when_runtime_was_removed_after_refresh(self):
        window = self._window()
        with (
            patch.object(
                reshade_workflow, "inspect_reshade_installation",
                return_value={"state": "not_installed"},
            ),
            patch.object(reshade_workflow.QMessageBox, "information") as info,
            patch.object(window, "refresh_reshade_shader_state") as refresh,
            patch.object(reshade_workflow.QMessageBox, "question") as question,
        ):
            ReShadeWorkflowMixin.install_reshade_shaders(window)

        info.assert_called_once()
        self.assertIn("Install the official ReShade runtime", info.call_args.args[2])
        refresh.assert_called_once()
        question.assert_not_called()
        self.assertFalse(FakeOperationWorker.instances)

    def test_shader_install_uses_background_worker_and_live_progress(self):
        window = self._window()
        with (
            patch.object(
                reshade_workflow, "inspect_reshade_installation",
                return_value={"state": "installed"},
            ),
            patch.object(
                reshade_workflow.QMessageBox,
                "question",
                return_value=reshade_workflow.QMessageBox.StandardButton.Yes,
            ),
            patch.object(reshade_workflow, "ReShadeOperationWorker", FakeOperationWorker),
            patch.object(reshade_workflow, "QProgressDialog", FakeProgressDialog),
            patch.object(reshade_workflow.QMessageBox, "information"),
        ):
            ReShadeWorkflowMixin.install_reshade_shaders(window)

            worker = FakeOperationWorker.instances[-1]
            dialog = FakeProgressDialog.instances[-1]
            self.assertTrue(worker.started)
            self.assertTrue(dialog.shown)
            self.assertEqual(dialog.title, "Installing default ReShade shaders")
            self.assertFalse(window.reshade_shader_install_button.enabled)

            worker.progress.emit("Extracting ReShade shader files… 200 of 800 archive entries")
            self.assertEqual(dialog.label, "Extracting ReShade shader files… 200 of 800 archive entries")
            window.reshade_shader_status.setText.assert_called_with(
                "Extracting ReShade shader files… 200 of 800 archive entries"
            )

            with (
                patch.object(
                    reshade_workflow, "install_default_shader_pack",
                    return_value={"ok": True, "message": "Installed shader files."},
                ) as install,
                patch.object(
                    reshade_workflow, "configure_reshade_search_paths",
                    return_value={"ok": True, "message": "Search paths configured."},
                ) as configure,
            ):
                result = worker.operation(lambda _message: None)
            install.assert_called_once()
            configure.assert_called_once()
            self.assertTrue(result["ok"])
            self.assertIn("Search paths configured.", result["message"])

            worker.completed.emit({"ok": True, "message": "Installed shader files."})
            worker.finished.emit()

        self.assertTrue(dialog.closed)
        self.assertTrue(dialog.deleted)
        self.assertTrue(worker.deleted)
        self.assertEqual(window.detection_refreshes, 1)


if __name__ == "__main__":
    unittest.main()
