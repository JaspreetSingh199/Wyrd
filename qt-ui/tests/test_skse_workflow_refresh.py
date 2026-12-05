"""SKSE installation must refresh both detection and MO2 launch inventory."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import skse_workflow
from skse_workflow import SkseWorkflowMixin


class SkseWorkflowRefreshTests(unittest.TestCase):
    @staticmethod
    def _window():
        class Window(SkseWorkflowMixin):
            pass

        window = Window()
        window.game_state = {"found": True, "game_dir": "/tmp/Skyrim Special Edition"}
        window.skse_status_label = SimpleNamespace(
            setText=Mock(), text=Mock(return_value="SKSE detected.")
        )
        window.skse_details_label = SimpleNamespace(
            setText=Mock(), text=Mock(return_value="Steam · 1.6.1170.0")
        )
        window.skse_install_button = SimpleNamespace(setEnabled=Mock())
        window.refresh_all = Mock()
        window.refresh_skse_detection = Mock()
        window._log = Mock()
        return window

    def test_successful_skse_install_refreshes_environment_and_skse_detection(self):
        window = self._window()
        detected = {"runtime": "1.6.1170.0"}

        with (
            patch.object(skse_workflow.QMessageBox, "question", return_value=skse_workflow.QMessageBox.StandardButton.Yes),
            patch.object(skse_workflow, "inspect_skse_installation", return_value=detected),
            patch.object(skse_workflow, "install_skse", return_value={"ok": True, "message": "Installed SKSE 2.2.6."}) as install,
            patch.object(skse_workflow.QMessageBox, "information"),
        ):
            SkseWorkflowMixin.install_skse_from_page(window)

        install.assert_called_once()
        window.refresh_all.assert_called_once_with()
        window.refresh_skse_detection.assert_called_once_with()

    def test_verify_action_refreshes_environment_and_skse_status(self):
        window = self._window()
        window.skse_status_label.text = Mock(return_value="SKSE detected.")
        window.skse_details_label.text = Mock(return_value="Steam · 1.6.1170.0")

        with patch.object(skse_workflow.QMessageBox, "information"):
            SkseWorkflowMixin.verify_skse_from_page(window)

        window.refresh_all.assert_called_once_with()
        window.refresh_skse_detection.assert_called_once_with()

    def test_failed_skse_install_still_refreshes_environment_state(self):
        window = self._window()
        detected = {"runtime": "1.6.1170.0"}

        with (
            patch.object(skse_workflow.QMessageBox, "question", return_value=skse_workflow.QMessageBox.StandardButton.Yes),
            patch.object(skse_workflow, "inspect_skse_installation", return_value=detected),
            patch.object(skse_workflow, "install_skse", return_value={"ok": False, "message": "Install safely refused."}),
            patch.object(skse_workflow.QMessageBox, "warning"),
        ):
            SkseWorkflowMixin.install_skse_from_page(window)

        window.refresh_all.assert_called_once_with()
        window.refresh_skse_detection.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
