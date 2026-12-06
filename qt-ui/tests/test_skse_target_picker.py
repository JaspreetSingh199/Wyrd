"""Regression coverage for hiding explicitly removed SKSE from Wyrd's picker."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import launch_workflow
from launch_workflow import LaunchWorkflowMixin


class LaunchPickerWindow(LaunchWorkflowMixin):
    def __init__(self):
        self._run_launch_preflight = Mock(return_value=False)
        self._log = Mock()


class RemovedSksePickerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.game = Path(self.temp.name)

    def _targets(self):
        return {
            "ok": True,
            "targets": [
                {
                    "title": "SKSE",
                    "binary": str(self.game / "skse64_loader.exe"),
                    "requires_virtual_skse": True,
                    "verified": False,
                },
                {
                    "title": "Skyrim",
                    "binary": str(self.game / "SkyrimSE.exe"),
                    "requires_virtual_skse": False,
                    "verified": True,
                },
            ],
        }

    def test_removed_skse_is_hidden_but_skyrim_remains_selectable(self):
        window = LaunchPickerWindow()
        with (
            patch.object(
                launch_workflow,
                "inspect_skse_virtual_layer",
                return_value={"state": "disabled", "disabled_by_user": True},
            ),
            patch.object(
                launch_workflow.QInputDialog,
                "getItem",
                return_value=("Skyrim", True),
            ) as get_item,
        ):
            window._launch_skyrim_target_from_inventory(
                "Portable",
                self._targets(),
                self.game,
                self.game,
                self.game,
                self.game,
                True,
                self.game,
            )

        options = get_item.call_args.args[3]
        self.assertEqual(options, ["Skyrim"])
        window._run_launch_preflight.assert_called_once()
        selected_target = window._run_launch_preflight.call_args.args[2]
        self.assertEqual(selected_target["title"], "Skyrim")

    def test_removed_skse_is_not_offered_when_it_is_the_only_configured_target(self):
        window = LaunchPickerWindow()
        target_state = {
            "ok": True,
            "targets": [self._targets()["targets"][0]],
        }
        with (
            patch.object(
                launch_workflow,
                "inspect_skse_virtual_layer",
                return_value={"state": "disabled", "disabled_by_user": True},
            ),
            patch.object(launch_workflow.QInputDialog, "getItem") as get_item,
            patch.object(launch_workflow.QMessageBox, "warning") as warning,
        ):
            window._launch_skyrim_target_from_inventory(
                "Portable",
                target_state,
                self.game,
                self.game,
                self.game,
                self.game,
                True,
                self.game,
            )

        get_item.assert_not_called()
        warning.assert_called_once()
        self.assertIn("explicitly removed", warning.call_args.args[2])
        self.assertIn("prepare skse again", warning.call_args.args[2].casefold())
        window._run_launch_preflight.assert_not_called()

    def test_prepared_skse_remains_in_the_picker(self):
        window = LaunchPickerWindow()
        with (
            patch.object(
                launch_workflow,
                "inspect_skse_virtual_layer",
                return_value={"state": "ready", "ok": True, "disabled_by_user": False},
            ),
            patch.object(
                launch_workflow.QInputDialog,
                "getItem",
                return_value=("Skyrim", True),
            ) as get_item,
        ):
            window._launch_skyrim_target_from_inventory(
                "Portable",
                self._targets(),
                self.game,
                self.game,
                self.game,
                self.game,
                True,
                self.game,
            )

        self.assertEqual(get_item.call_args.args[3], ["SKSE", "Skyrim"])


if __name__ == "__main__":
    unittest.main()
