"""Regression tests for the MO2-inspired ENB archive browser."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from enb_archive_browser import EnbArchiveBrowserDialog


_APP = QApplication.instance() or QApplication([])


class EnbArchiveBrowserTests(unittest.TestCase):
    def _preview(self):
        return {
            "archive_name": "NVT ENB Vanilla.7z",
            "entries": [
                {"path": "NVT", "directory": True, "size": 0},
                {"path": "NVT/1. Main File (Install)", "directory": True, "size": 0},
                {"path": "NVT/1. Main File (Install)/1. Full Quality", "directory": True, "size": 0},
                {
                    "path": "NVT/1. Main File (Install)/1. Full Quality/enbseries.ini",
                    "directory": False, "size": 2048, "packed_size": 32,
                    "compression_ratio": 64.0, "compression_warning": False,
                },
                {
                    "path": "NVT/1. Main File (Install)/1. Full Quality/enbseries/effect.fx",
                    "directory": False, "size": 4096, "packed_size": 1024,
                    "compression_ratio": 4.0, "compression_warning": False,
                },
                {
                    "path": "NVT/1. Main File (Install)/2. Performance/enbseries.ini",
                    "directory": False, "size": 2048, "packed_size": 64,
                    "compression_ratio": 32.0, "compression_warning": False,
                },
                {
                    "path": "NVT/WrapperVersion/d3d11.dll",
                    "directory": False, "size": 1024, "packed_size": 1024,
                    "compression_ratio": 1.0, "compression_warning": False,
                },
            ],
        }

    def test_selecting_quality_folder_selects_its_files_and_strips_that_root(self):
        browser = EnbArchiveBrowserDialog(self._preview(), "setups")
        folder = browser._items_by_path[
            "nvt/1. main file (install)/1. full quality"
        ]
        folder.setCheckState(0, Qt.CheckState.Checked)
        nested_folder = browser._items_by_path[
            "nvt/1. main file (install)/1. full quality/enbseries"
        ]
        self.assertEqual(nested_folder.checkState(0), Qt.CheckState.Checked)

        selection = browser.selection()
        self.assertEqual(
            selection["selected_paths"],
            [
                "NVT/1. Main File (Install)/1. Full Quality/enbseries.ini",
                "NVT/1. Main File (Install)/1. Full Quality/enbseries/effect.fx",
            ],
        )
        self.assertEqual(
            selection["destination_root"],
            "NVT/1. Main File (Install)/1. Full Quality",
        )
        self.assertEqual(selection["selected_size"], 6144)
        self.assertTrue(browser.use_button.isEnabled())
        browser.close()

    def test_unchecking_one_file_marks_its_parent_partially_selected(self):
        browser = EnbArchiveBrowserDialog(self._preview(), "setups")
        folder = browser._items_by_path[
            "nvt/1. main file (install)/1. full quality"
        ]
        folder.setCheckState(0, Qt.CheckState.Checked)
        file_item = browser._items_by_path[
            "nvt/1. main file (install)/1. full quality/enbseries.ini"
        ]
        file_item.setCheckState(0, Qt.CheckState.Unchecked)

        self.assertEqual(folder.checkState(0), Qt.CheckState.PartiallyChecked)
        self.assertEqual(len(browser.selected_paths()), 1)
        browser.close()

    def test_compression_warning_is_visible_and_does_not_prevent_selection(self):
        preview = self._preview()
        preview["entries"][3]["compression_ratio"] = 1200.0
        preview["entries"][3]["compression_warning"] = True
        browser = EnbArchiveBrowserDialog(preview, "setups")
        file_item = browser._items_by_path[
            "nvt/1. main file (install)/1. full quality/enbseries.ini"
        ]
        self.assertIn("high ratio", file_item.text(2))
        self.assertIn("warning only", file_item.toolTip(2))
        folder = browser._items_by_path[
            "nvt/1. main file (install)/1. full quality"
        ]
        folder.setCheckState(0, Qt.CheckState.Checked)
        self.assertIn("Compression warning", browser.warning_label.text())
        self.assertIn("enbseries.ini", browser.selected_paths()[0])
        browser.close()

    def test_binary_browser_only_offers_supported_enb_dlls(self):
        preview = self._preview()
        preview["entries"].append({
            "path": "NVT/WrapperVersion/d3dcompiler_46e.dll",
            "directory": False, "size": 2048, "packed_size": 2048,
            "compression_ratio": 1.0, "compression_warning": False,
        })
        preview["entries"].append({
            "path": "NVT/WrapperVersion/dxgi.dll",
            "directory": False, "size": 2048, "packed_size": 2048,
            "compression_ratio": 1.0, "compression_warning": False,
        })
        browser = EnbArchiveBrowserDialog(preview, "binaries")
        selected = browser.selected_paths()
        self.assertEqual(len(selected), 2)
        self.assertTrue(all(path.casefold().endswith(("d3d11.dll", "d3dcompiler_46e.dll")) for path in selected))
        self.assertNotIn("NVT/WrapperVersion/dxgi.dll", selected)
        browser.close()


if __name__ == "__main__":
    unittest.main()
