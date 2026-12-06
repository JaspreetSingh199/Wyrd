"""Tests for archive-first SKSE preparation without physical game-folder writes."""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import skse_virtual_layer
from skse_virtual_layer import (\n    inspect_skse_virtual_layer,\n    prepare_skse_virtual_layer,\n    remove_skse_virtual_layer,\n)


class SkseVirtualLayerPreparationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.game = self.root / "steamapps" / "common" / "Skyrim Special Edition"
        self.game.mkdir(parents=True)
        (self.game / "SkyrimSE.exe").write_bytes(b"fixture Skyrim executable")
        manifest = self.root / "steamapps" / "appmanifest_489830.acf"
        manifest.write_text('"AppState" { "appid" "489830" }', encoding="utf-8")
        self.data_root = self.root / "wyrd-data"
        self.physical_before = {
            item.relative_to(self.game).as_posix(): item.read_bytes()
            for item in self.game.rglob("*") if item.is_file()
        }
        self.payload = {
            "skse64_loader.exe": b"fixture loader bytes",
            "skse64_1_6_1170.dll": b"fixture runtime dll bytes",
            "Data/Scripts/actor.pex": b"fixture SKSE script bytes",
        }
        self.download_calls = []
        self.patches = [
            patch.object(skse_virtual_layer, "managed_paths", return_value={"root": self.data_root}),
            patch.object(skse_virtual_layer, "read_skyrim_runtime_version", return_value="1.6.1170.0"),
            patch.object(skse_virtual_layer, "detect_skyrim_distribution", return_value="steam"),
            patch.object(skse_virtual_layer, "inspect_downgrade_quiescence", return_value={"ok": True}),
            patch.object(skse_virtual_layer, "_download_archive", side_effect=self._download),
            patch.object(skse_virtual_layer, "_extract_payload", side_effect=self._extract),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def _download(self, url, destination, maximum, progress_callback=None):
        self.download_calls.append((url, destination, maximum))
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"official archive fixture")
        return hashlib.sha256(destination.read_bytes()).hexdigest()

    def _extract(self, archive, build, work_root, progress_callback=None):
        extract_root = work_root / "extract-fixture"
        extract_root.mkdir(parents=True, exist_ok=True)
        output = {}
        for relative, content in self.payload.items():
            target = extract_root.joinpath(*relative.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            output[relative] = target
        return output, extract_root

    def _assert_physical_game_unchanged(self):
        after = {
            item.relative_to(self.game).as_posix(): item.read_bytes()
            for item in self.game.rglob("*") if item.is_file()
        }
        self.assertEqual(after, self.physical_before)
        self.assertFalse((self.game / "skse64_loader.exe").exists())
        self.assertFalse(list(self.game.glob("skse64_*.dll")))

    def test_downloads_extracts_and_verifies_payload_only_in_wyrd_storage(self):
        result = prepare_skse_virtual_layer(self.game)

        self.assertTrue(result["ok"], result)
        self.assertEqual(result["state"], "prepared")
        self.assertEqual(result["runtime"], "1.6.1170.0")
        self.assertEqual(result["skse_version"], "2.2.6")
        self.assertEqual(result["file_count"], 3)
        self.assertFalse(result["game_files_changed"])
        self.assertEqual(len(self.download_calls), 1)
        self.assertEqual(
            self.download_calls[0][0],
            "https://skse.silverlock.org/download/archive/skse64_2_02_06.7z",
        )
        layer = Path(result["layer_path"])
        for relative, expected in self.payload.items():
            self.assertEqual(layer.joinpath(*relative.split("/")).read_bytes(), expected)
        manifest = json.loads((layer.parent / "layer.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["managed_by"], "Wyrd-SKSE-VirtualLayer")
        self.assertEqual(manifest["game_runtime"], "1.6.1170.0")
        self._assert_physical_game_unchanged()

    def test_reuses_existing_verified_layer_without_downloading_again(self):
        first = prepare_skse_virtual_layer(self.game)
        second = prepare_skse_virtual_layer(self.game)

        self.assertTrue(first["ok"], first)
        self.assertTrue(second["ok"], second)
        self.assertTrue(second["already_prepared"])
        self.assertEqual(first["layer_id"], second["layer_id"])
        self.assertEqual(len(self.download_calls), 1)
        self._assert_physical_game_unchanged()

    def test_tampered_layer_fails_closed_and_is_not_replaced(self):
        first = prepare_skse_virtual_layer(self.game)
        self.assertTrue(first["ok"], first)
        loader = Path(first["layer_path"]) / "skse64_loader.exe"
        loader.write_bytes(b"tampered")

        status = inspect_skse_virtual_layer(self.game)
        second = prepare_skse_virtual_layer(self.game)

        self.assertFalse(status["ok"])
        self.assertEqual(status["state"], "modified")
        self.assertFalse(second["ok"])
        self.assertEqual(second["state"], "modified")
        self.assertEqual(len(self.download_calls), 1)
        self._assert_physical_game_unchanged()

    def test_legacy_staged_copy_without_archive_provenance_is_not_accepted(self):
        first = prepare_skse_virtual_layer(self.game)
        self.assertTrue(first["ok"], first)
        manifest_path = Path(first["layer_path"]).parent / "layer.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest.pop("archive_name")
        manifest.pop("archive_sha256")
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

        status = inspect_skse_virtual_layer(self.game)
        retry = prepare_skse_virtual_layer(self.game)

        self.assertFalse(status["ok"])
        self.assertEqual(status["state"], "not_prepared")
        self.assertFalse(retry["ok"])
        self.assertIn("does not match the verified source archive", retry["message"])
        self._assert_physical_game_unchanged()

    def test_remove_clears_only_verified_virtual_layer(self):
        prepared = prepare_skse_virtual_layer(self.game)
        self.assertTrue(prepared["ok"], prepared)
        payload = Path(prepared["layer_path"])
        layer_dir = payload.parent
        downloads = layer_dir.parent.parent / "downloads"

        removed = remove_skse_virtual_layer(self.game)

        self.assertTrue(removed["ok"], removed)
        self.assertFalse(removed["game_files_changed"])
        self.assertFalse(layer_dir.exists())
        self.assertTrue(downloads.is_dir())
        self._assert_physical_game_unchanged()

    def test_archive_extraction_failure_does_not_change_game_directory(self):
        with patch.object(
            skse_virtual_layer,
            "_extract_payload",
            side_effect=ValueError("archive is missing the runtime DLL"),
        ):
            result = prepare_skse_virtual_layer(self.game)

        self.assertFalse(result["ok"])
        self.assertFalse(result["game_files_changed"])
        self.assertIn("runtime DLL", result["message"])
        self.assertFalse(list((self.data_root / "virtual-deployment").rglob("layer.json"))
                         if (self.data_root / "virtual-deployment").exists() else [])
        self._assert_physical_game_unchanged()

    def test_archive_changed_during_extraction_is_rejected(self):
        def extract_and_mutate(archive, build, work_root, progress_callback=None):
            payload, extract_root = self._extract(archive, build, work_root, progress_callback)
            archive.write_bytes(b"changed after download verification")
            return payload, extract_root

        with patch.object(
            skse_virtual_layer,
            "_extract_payload",
            side_effect=extract_and_mutate,
        ):
            result = prepare_skse_virtual_layer(self.game)

        self.assertFalse(result["ok"])
        self.assertFalse(result["game_files_changed"])
        self.assertIn("archive changed", result["message"])
        self.assertFalse(list((self.data_root / "virtual-deployment").rglob("layer.json"))
                         if (self.data_root / "virtual-deployment").exists() else [])
        self._assert_physical_game_unchanged()

    def test_unknown_runtime_is_not_guessed(self):
        with patch.object(
            skse_virtual_layer,
            "read_skyrim_runtime_version",
            return_value="9.9.9.9",
        ):
            result = prepare_skse_virtual_layer(self.game)

        self.assertFalse(result["ok"])
        self.assertFalse(result["game_files_changed"])
        self.assertIn("No catalogued SKSE build", result["message"])
        self.assertFalse(self.data_root.exists())
        self._assert_physical_game_unchanged()


if __name__ == "__main__":
    unittest.main()
