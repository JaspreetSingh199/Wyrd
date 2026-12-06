"""Tests for the ENB profile component builder and composition preview."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from enb_profile_dialogs import EnbProfileBuilderDialog, EnbProfilePreviewDialog


_APP = QApplication.instance() or QApplication([])


class EnbProfileDialogTests(unittest.TestCase):
    def _components(self):
        return [
            {"package_id": "base-id", "name": "Full Quality", "file_count": 55, "package_type": "component", "state": "verified"},
            {"package_id": "dof-id", "name": "DOF Extreme", "file_count": 8, "package_type": "component", "state": "verified"},
            {"package_id": "rain-id", "name": "Rain Textures", "file_count": 3, "package_type": "component", "state": "verified"},
            {"package_id": "profile-id", "name": "Existing Profile", "file_count": 60, "package_type": "profile", "state": "verified"},
            {"package_id": "bad-id", "name": "Broken", "file_count": 0, "package_type": "component", "state": "needs_attention"},
        ]

    def test_builder_offers_verified_components_but_not_profiles_or_invalid_packages(self):
        dialog = EnbProfileBuilderDialog(self._components())
        self.assertEqual(dialog.base_combo.count(), 3)
        ids = [
            dialog.overlay_list.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(dialog.overlay_list.count())
        ]
        self.assertEqual(ids, ["base-id", "dof-id", "rain-id"])
        dialog.close()

    def test_builder_returns_base_and_checked_overlay_order(self):
        dialog = EnbProfileBuilderDialog(self._components())
        dialog.name_edit.setText("NVT Full Quality + DOF + Rain")
        dialog.base_combo.setCurrentIndex(0)
        dof = dialog.overlay_list.item(1)
        rain = dialog.overlay_list.item(2)
        dof.setCheckState(Qt.CheckState.Checked)
        rain.setCheckState(Qt.CheckState.Checked)
        dialog.overlay_list.setCurrentRow(2)
        dialog._move_selected(-1)

        request = dialog.request()
        self.assertEqual(request["name"], "NVT Full Quality + DOF + Rain")
        self.assertEqual(request["base_package_id"], "base-id")
        self.assertEqual(request["overlay_package_ids"], ["rain-id", "dof-id"])
        self.assertTrue(dialog.create_button.isEnabled())
        dialog.close()

    def test_base_component_is_not_duplicated_if_also_checked_as_overlay(self):
        dialog = EnbProfileBuilderDialog(self._components())
        dialog.overlay_list.item(0).setCheckState(Qt.CheckState.Checked)
        self.assertEqual(dialog.request()["overlay_package_ids"], [])
        dialog.close()

    def test_preview_lists_component_order_and_collision_winner(self):
        plan = {
            "name": "NVT Full Quality + DOF",
            "file_count": 57,
            "total_size": 1024 * 1024,
            "components": [
                {"name": "Full Quality", "role": "base", "file_count": 55},
                {"name": "DOF Extreme", "role": "overlay", "file_count": 8},
            ],
            "conflicts": [
                {
                    "path": "enbseries.ini",
                    "sources": [
                        {"package_id": "base-id", "component_name": "Full Quality"},
                        {"package_id": "dof-id", "component_name": "DOF Extreme"},
                    ],
                    "winner_package_id": "dof-id",
                    "winner_component_name": "DOF Extreme",
                    "resolution": "later overlay wins",
                }
            ],
        }
        dialog = EnbProfilePreviewDialog(plan)
        self.assertEqual(dialog.layers.topLevelItem(0).text(0), "Full Quality")
        self.assertEqual(dialog.layers.topLevelItem(1).text(1), "Overlay")
        self.assertEqual(dialog.conflicts_tree.topLevelItem(0).text(0), "enbseries.ini")
        self.assertEqual(dialog.conflicts_tree.topLevelItem(1).text(2), "Yes")
        dialog.close()


if __name__ == "__main__":
    unittest.main()
