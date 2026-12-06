"""Regression coverage for an SKSE loader supplied only by OverlayFS."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import mo2_targets
from mo2_instances import _resolve_windows_path
from mo2_targets import inspect_skyrim_launch_targets


class VirtualSkseTargetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.game = self.root / "Skyrim Special Edition"
        self.game.mkdir()
        (self.game / "SkyrimSE.exe").write_bytes(b"fixture")
        self.prefix = self.root / "compatdata-489830"
        dosdevices = self.prefix / "pfx" / "dosdevices"
        dosdevices.mkdir(parents=True)
        (dosdevices / "z:").symlink_to(self.game, target_is_directory=True)

    def test_missing_leaf_resolution_is_opt_in_and_stays_inside_drive(self):
        raw = r"Z:\skse64_loader.exe"

        self.assertIsNone(_resolve_windows_path(raw, self.prefix))
        resolved = _resolve_windows_path(
            raw, self.prefix, allow_missing_leaf=True,
        )

        self.assertEqual(resolved, self.game / "skse64_loader.exe")
        self.assertFalse(resolved.exists())

    def test_mo2_skse_entry_is_discoverable_when_physical_loader_is_absent(self):
        inventory = {
            "ok": True,
            "skyrim_instances": [{
                "name": "Portable",
                "game_path": "Z:",
                "executables": [
                    {"title": "SKSE", "binary": r"Z:\skse64_loader.exe"},
                    {"title": "Skyrim", "binary": r"Z:\SkyrimSE.exe"},
                    {"title": "Unrelated missing app", "binary": r"Z:\missing.exe"},
                ],
            }],
        }
        with patch.object(mo2_targets, "inspect_mo2_instances", return_value=inventory):
            result = inspect_skyrim_launch_targets(
                self.prefix, self.game, instance_name="Portable",
                require_managed=False,
            )

        self.assertTrue(result["ok"], result)
        self.assertEqual([target["title"] for target in result["targets"]], ["SKSE", "Skyrim"])
        skse = result["targets"][0]
        self.assertEqual(Path(skse["binary"]), self.game / "skse64_loader.exe")
        self.assertTrue(skse["requires_virtual_skse"])
        self.assertFalse(skse["verified"])
        self.assertFalse((self.game / "skse64_loader.exe").exists())
        self.assertFalse((self.game / "missing.exe").exists())

    def test_missing_loader_outside_game_root_is_never_virtualized(self):
        outside = self.root / "outside"
        outside.mkdir()
        (self.game / "linked-outside").symlink_to(outside, target_is_directory=True)
        inventory = {
            "ok": True,
            "skyrim_instances": [{
                "name": "Portable",
                "game_path": "Z:",
                "executables": [
                    {"title": "Fake SKSE", "binary": r"Z:\linked-outside\skse64_loader.exe"},
                ],
            }],
        }
        with patch.object(mo2_targets, "inspect_mo2_instances", return_value=inventory):
            result = inspect_skyrim_launch_targets(
                self.prefix, self.game, instance_name="Portable",
                require_managed=False,
            )
        self.assertFalse(result["ok"])
        self.assertEqual(result["targets"], [])


if __name__ == "__main__":
    unittest.main()
