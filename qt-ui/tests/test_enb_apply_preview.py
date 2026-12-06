"""Tests for the exact destination preview shown before ENB Apply."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication, QLabel, QTreeWidgetItem

from enb_apply_preview import EnbApplyPreviewDialog, _installer_root_warnings


_APP = QApplication.instance() or QApplication([])


class EnbApplyPreviewTests(unittest.TestCase):
    def _plan(self, targets):
        return {
            "ok": True,
            "package_id": "package-1",
            "package_name": "Natural View Tamriel - Full Quality",
            "targets": targets,
            "adoption_candidates": [],
        }

    def test_preview_shows_exact_destination_tree_and_operations(self):
        game = Path("/games/Skyrim Special Edition")
        plan = self._plan([
            {"path": "enbseries.ini", "size": 2048, "action": "create new file"},
            {"path": "enbseries/effect.fx", "size": 4096, "action": "create new file"},
            {"path": "enblocal.ini", "size": 1024, "action": "back up original ENBSeries config and adopt"},
            {"path": "old-effect.fx", "size": 512, "action": "remove previous Wyrd-managed file"},
        ])
        dialog = EnbApplyPreviewDialog(game, plan)

        root = dialog.tree.topLevelItem(0)
        self.assertEqual(root.text(0), "Skyrim Special Edition")
        self.assertEqual(root.text(1), "Game directory")
        names = {
            root.child(index).text(0)
            for index in range(root.childCount())
        }
        self.assertEqual(names, {"enbseries.ini", "enbseries", "enblocal.ini", "old-effect.fx"})
        enbseries = next(
            root.child(index) for index in range(root.childCount())
            if root.child(index).text(0) == "enbseries"
        )
        self.assertEqual(enbseries.child(0).text(0), "effect.fx")
        self.assertEqual(enbseries.child(0).text(1), "Create")
        self.assertEqual(
            dialog.installer_roots, [],
        )
        dialog.close()

    def test_preview_warns_when_installer_and_optional_folders_would_land_in_game_root(self):
        targets = [
            {"path": "1. Main File (Install)/enbseries.ini", "size": 1024, "action": "create new file"},
            {"path": "2. Optional DOF Strengths/enbseries.ini", "size": 512, "action": "create new file"},
            {"path": "4. Optional Rain Textures/enbseries/rain.fx", "size": 2048, "action": "create new file"},
            {"path": "Ultra.ini", "size": 100, "action": "create new file"},
        ]
        dialog = EnbApplyPreviewDialog(
            Path("/games/Skyrim Special Edition"), self._plan(targets),
        )

        self.assertEqual(
            set(dialog.installer_roots),
            {
                "1. Main File (Install)",
                "2. Optional DOF Strengths",
                "4. Optional Rain Textures",
            },
        )
        self.assertTrue(dialog.warning_label.isVisible())
        self.assertIn("archive wrapper was selected", dialog.warning_label.text())
        dialog.close()

    def test_correct_preset_root_does_not_raise_installer_folder_warning(self):
        targets = [
            {"path": "enbseries.ini", "size": 1024, "action": "create new file"},
            {"path": "enblocal.ini", "size": 1024, "action": "create new file"},
            {"path": "enbseries/effect.fx", "size": 2048, "action": "create new file"},
            {"path": "enbseries/weather/weatherlist.ini", "size": 512, "action": "create new file"},
        ]
        dialog = EnbApplyPreviewDialog(
            Path("/games/Skyrim Special Edition"), self._plan(targets),
        )
        self.assertEqual(dialog.installer_roots, [])
        self.assertFalse(dialog.warning_label.isVisible())
        dialog.close()

    def test_adoption_notice_and_target_tooltips_are_present(self):
        plan = self._plan([
            {
                "path": "enblocal.ini", "size": 100,
                "action": "back up original ENBSeries config and adopt",
            },
        ])
        plan["adoption_candidates"] = ["enblocal.ini"]
        dialog = EnbApplyPreviewDialog(Path("/games/Skyrim Special Edition"), plan)
        labels = [label.text() for label in dialog.findChildren(QLabel)]
        self.assertTrue(any("Original ENBSeries-generated" in text for text in labels))
        leaf = dialog.tree.topLevelItem(0).child(0)
        self.assertIn("enblocal.ini", leaf.toolTip(1))
        dialog.close()

    def test_installer_warning_requires_numbered_option_or_main_folders(self):
        self.assertEqual(
            _installer_root_warnings([
                {"path": "enbseries/effect.fx"},
                {"path": "textures/weather.dds"},
                {"path": "1. Main File (Install)/enbseries.ini"},
            ]),
            ["1. Main File (Install)"],
        )


if __name__ == "__main__":
    unittest.main()
