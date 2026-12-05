"""SKSE detection must recognize existing loader files before catalogue gating."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import skse_manager


class UnmanagedSkseDetectionTests(unittest.TestCase):
    def test_existing_skse_files_are_detected_even_without_store_or_runtime_catalogue(self):
        with tempfile.TemporaryDirectory() as temp:
            game = Path(temp) / "Skyrim Special Edition"
            game.mkdir()
            (game / "SkyrimSE.exe").write_bytes(b"fixture executable")
            (game / "skse64_loader.exe").write_bytes(b"fixture loader")
            (game / "skse64_1_6_640.dll").write_bytes(b"fixture runtime DLL")

            with (
                patch.object(skse_manager, "read_skyrim_runtime_version", return_value="1.6.640.0"),
                patch.object(skse_manager, "detect_skyrim_distribution", return_value=None),
                patch.object(skse_manager, "_load_manifest", return_value=None),
            ):
                result = skse_manager.inspect_skse_installation(game)

        self.assertEqual(result["state"], "unmanaged")
        self.assertIn("skse64_loader.exe", result["unmanaged_files"])
        self.assertIn("skse64_1_6_640.dll", result["unmanaged_files"])
        self.assertIn("left untouched", result["message"].lower())

    def test_unsupported_runtime_still_reports_existing_skse_files(self):
        with tempfile.TemporaryDirectory() as temp:
            game = Path(temp) / "Skyrim Special Edition"
            game.mkdir()
            (game / "SkyrimSE.exe").write_bytes(b"fixture executable")
            (game / "skse64_loader.exe").write_bytes(b"fixture loader")
            (game / "skse64_unknown.dll").write_bytes(b"fixture runtime DLL")

            with (
                patch.object(skse_manager, "read_skyrim_runtime_version", return_value="1.6.9999.0"),
                patch.object(skse_manager, "detect_skyrim_distribution", return_value="steam"),
                patch.object(skse_manager, "_load_manifest", return_value=None),
            ):
                result = skse_manager.inspect_skse_installation(game)

        self.assertEqual(result["state"], "unmanaged")
        self.assertIn("skse64_loader.exe", result["unmanaged_files"])
        self.assertIn("skse64_unknown.dll", result["unmanaged_files"])


if __name__ == "__main__":
    unittest.main()
