"""Regression tests for ReShade preset Apply guidance and ambiguous techniques."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import reshade_workflow
from reshade_workflow import ReShadeWorkflowMixin


class _Combo:
    def __init__(self, value):
        self.value = value

    def currentData(self):
        return self.value


class _Button:
    def __init__(self):
        self.enabled = None

    def setEnabled(self, value):
        self.enabled = bool(value)


class ReShadePresetWorkflowTests(unittest.TestCase):
    def test_ambiguous_techniques_are_reported_and_user_can_continue(self):
        window = SimpleNamespace(
            reshade_preset_combo=_Combo("true-light-test"),
            game_state={"found": True, "game_dir": "/tmp/Skyrim Special Edition"},
            _log=Mock(),
            refresh_reshade_preset_state=Mock(),
        )
        report = {
            "ok": True,
            "manifest_verified": True,
            "ambiguous_techniques": ["Sharpen"],
            "missing_effects": [],
            "missing_techniques": [],
            "missing_includes": [],
            "missing_textures": [],
        }

        with (
            patch.object(
                reshade_workflow.QMessageBox,
                "warning",
                side_effect=[
                    reshade_workflow.QMessageBox.StandardButton.Yes,
                    reshade_workflow.QMessageBox.StandardButton.Yes,
                ],
            ) as warning,
            patch.object(
                reshade_workflow, "analyze_preset_package",
                return_value=report,
            ),
            patch.object(
                reshade_workflow, "activate_preset_package",
                return_value={"ok": True, "message": "Preset activated."},
            ) as activate,
            patch.object(reshade_workflow.QMessageBox, "information"),
        ):
            ReShadeWorkflowMixin.apply_reshade_preset_package(window)

        self.assertEqual(warning.call_count, 2)
        self.assertIn("Techniques mapped to multiple .fx files: Sharpen", warning.call_args_list[1].args[2])
        activate.assert_called_once_with(Path("/tmp/Skyrim Special Edition"), "true-light-test")
        window.refresh_reshade_preset_state.assert_called_once_with()

    def test_unverified_preset_shows_reason_and_keeps_apply_disabled(self):
        class Window(ReShadeWorkflowMixin):
            pass

        window = Window()
        window.reshade_preset_combo = _Combo("true-light-test")
        window.game_state = {"found": True, "game_dir": "/tmp/Skyrim Special Edition"}
        window.reshade_preset_status = Mock()
        window.reshade_preset_remove_button = _Button()
        window.reshade_preset_apply_button = _Button()
        window.reshade_preset_open_button = _Button()
        window.reshade_preset_check_button = _Button()

        report = {
            "ok": True,
            "manifest_verified": False,
            "verification_message": "Package file changed or is missing: Shaders/Sharpen.fx",
            "missing_effects": [],
            "missing_techniques": [],
            "missing_includes": [],
            "missing_textures": [],
            "ambiguous_techniques": [],
            "requires_community_shaders": False,
            "weather_mods": [],
        }

        with (
            patch.object(reshade_workflow, "analyze_preset_package", return_value=report),
            patch.object(reshade_workflow, "is_preset_package_active", return_value=False),
        ):
            ReShadeWorkflowMixin._update_reshade_preset_summary(window)

        self.assertFalse(window.reshade_preset_apply_button.enabled)
        self.assertFalse(window.reshade_preset_remove_button.enabled)
        status = window.reshade_preset_status.setText.call_args.args[0]
        self.assertIn("Effect files and assets resolved", status)
        self.assertIn("Wyrd package integrity is not verified", status)
        self.assertIn("Shaders/Sharpen.fx", status)


if __name__ == "__main__":
    unittest.main()
