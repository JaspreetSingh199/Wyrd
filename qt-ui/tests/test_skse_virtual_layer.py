"""Regression tests for staging verified Wyrd-owned SKSE files as a virtual layer."""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import skse_manager
from skse_manager import stage_skse_virtual_layer


class SkseVirtualLayerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.game = self.root / "Skyrim Special Edition"
        self.game.mkdir()
        (self.game / "SkyrimSE.exe").write_bytes(b"fixture game executable")
        self.data_root = self.root / "wyrd-data"
        self.source_files = {
            "skse64_loader.exe": b"fixture SKSE loader",
            "skse64_1_6_1170.dll": b"fixture SKSE runtime DLL",
            "Data/Scripts/actor.pex": b"fixture SKSE base script",
        }
        self.file_records = {}
        for relative, payload in self.source_files.items():
            target = self.game / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
            self.file_records[relative] = {
                "sha256": hashlib.sha256(payload).hexdigest(),
                "size": len(payload),
            }
        self.manifest = {
            "schema": 1,
            "managed_by": "Wyrd-SKSE",
            "game_path": str(self.game.resolve()),
            "game_runtime": "1.6.1170.0",
            "distribution": "steam",
            "skse_version": "2.2.6",
            "files": self.file_records,
            "rollback": {"snapshot": "fixture-backup"},
        }
        self.storage_patch = patch.object(
            skse_manager,
            "managed_paths",
            return_value={"root": self.data_root},
        )
        self.storage_patch.start()
        self.addCleanup(self.storage_patch.stop)
        state_root = skse_manager._state_root(self.game, create=True)
        skse_manager._write_json_atomic(state_root / "manifest.json", self.manifest)
        self.status = {
            "ok": True,
            "state": "installed",
            "runtime": "1.6.1170.0",
            "distribution": "steam",
            "skse_version": "2.2.6",
            "file_count": len(self.file_records),
        }
        self.status_patch = patch.object(
            skse_manager, "inspect_skse_installation", return_value=self.status,
        )
        self.status_patch.start()
        self.addCleanup(self.status_patch.stop)

    def _stage(self):
        return stage_skse_virtual_layer(self.game)

    def test_not_installed_state_explains_that_wyrd_install_must_precede_staging(self):
        status = {
            "ok": False,
            "state": "not_installed",
            "runtime": "1.6.1170.0",
            "distribution": "steam",
            "skse_version": "2.2.6",
            "message": "Skyrim 1.6.1170.0 is detected. Official SKSE 2.2.6 is available.",
        }
        with patch.object(skse_manager, "inspect_skse_installation", return_value=status):
            result = self._stage()

        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "not_installed")
        self.assertEqual(result["runtime"], "1.6.1170.0")
        self.assertEqual(result["available_skse_version"], "2.2.6")
        self.assertIn("Install the matching SKSE build through Wyrd", result["message"])
        self.assertFalse(result["game_files_changed"])
        self.assertFalse((self.data_root / "virtual-deployment").exists())

    def test_stages_only_manifest_owned_files_and_verifies_hashes(self):
        before = {
            relative: ((self.game / relative).read_bytes(), (self.game / relative).stat().st_mtime_ns)
            for relative in self.source_files
        }

        result = self._stage()

        self.assertTrue(result["ok"], result)
        self.assertFalse(result["already_staged"])
        self.assertFalse(result["game_files_changed"])
        self.assertEqual(result["file_count"], len(self.source_files))
        layer = Path(result["layer_path"])
        self.assertTrue((layer.parent / "layer.json").is_file())
        metadata = json.loads((layer.parent / "layer.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["managed_by"], "Wyrd-SKSE-VirtualLayer")
        self.assertEqual(metadata["source_game_path"], str(self.game.resolve()))
        for relative, payload in self.source_files.items():
            staged = layer / relative
            self.assertEqual(staged.read_bytes(), payload)
            self.assertEqual(
                hashlib.sha256(staged.read_bytes()).hexdigest(),
                self.file_records[relative]["sha256"],
            )
        after = {
            relative: ((self.game / relative).read_bytes(), (self.game / relative).stat().st_mtime_ns)
            for relative in self.source_files
        }
        self.assertEqual(after, before)
        self.assertEqual(
            (self.game / "SkyrimSE.exe").read_bytes(),
            b"fixture game executable",
        )

    def test_repeat_staging_reuses_the_same_verified_content_addressed_layer(self):
        first = self._stage()
        second = self._stage()

        self.assertTrue(first["ok"], first)
        self.assertTrue(second["ok"], second)
        self.assertFalse(first["already_staged"])
        self.assertTrue(second["already_staged"])
        self.assertEqual(first["layer_path"], second["layer_path"])
        self.assertEqual(first["layer_id"], second["layer_id"])

    def test_refuses_a_tampered_physical_skse_source_without_creating_layer(self):
        (self.game / "skse64_loader.exe").write_bytes(b"modified outside Wyrd")

        result = self._stage()

        self.assertFalse(result["ok"])
        self.assertFalse(result["game_files_changed"])
        self.assertIn("changed outside Wyrd", result["message"])
        self.assertFalse((self.data_root / "virtual-deployment").exists())

    def test_refuses_missing_ownership_manifest_even_if_status_is_mocked(self):
        (skse_manager._state_root(self.game) / "manifest.json").unlink()

        result = self._stage()

        self.assertFalse(result["ok"])
        self.assertFalse(result["game_files_changed"])
        self.assertIn("ownership manifest is missing", result["message"])

    def test_refuses_runtime_or_store_metadata_mismatch(self):
        (skse_manager._state_root(self.game) / "manifest.json").write_text(
            json.dumps({**self.manifest, "game_runtime": "1.5.97.0"}),
            encoding="utf-8",
        )

        result = self._stage()

        self.assertFalse(result["ok"])
        self.assertIn("metadata no longer matches", result["message"])

    def test_refuses_corrupted_existing_content_addressed_layer(self):
        first = self._stage()
        self.assertTrue(first["ok"], first)
        layer = Path(first["layer_path"])
        (layer / "skse64_loader.exe").write_bytes(b"modified staged content")

        result = self._stage()

        self.assertFalse(result["ok"])
        self.assertFalse(result["game_files_changed"])
        self.assertIn("failed hash verification", result["message"])

    def test_refuses_symlinked_virtual_deployment_storage(self):
        external = self.root / "external-storage"
        external.mkdir()
        (external / "keep.txt").write_text("do not touch", encoding="utf-8")
        self.data_root.mkdir(exist_ok=True)
        (self.data_root / "virtual-deployment").symlink_to(external, target_is_directory=True)

        result = self._stage()

        self.assertFalse(result["ok"])
        self.assertIn("contains a symlink", result["message"])
        self.assertEqual((external / "keep.txt").read_text(encoding="utf-8"), "do not touch")

    def test_rejects_storage_path_inside_game_before_creating_anything(self):
        source_manifest_path = skse_manager._manifest_path(self.game)
        with (
            patch.object(
                skse_manager,
                "managed_paths",
                return_value={"root": self.game / "wyrd-data"},
            ),
            patch.object(skse_manager, "_load_manifest", return_value=self.manifest),
            patch.object(skse_manager, "_manifest_path", return_value=source_manifest_path),
        ):
            result = self._stage()

        self.assertFalse(result["ok"])
        self.assertIn("overlaps the physical Skyrim game directory", result["message"])
        self.assertFalse((self.game / "wyrd-data").exists())

    def test_refuses_extra_files_in_existing_layer(self):
        first = self._stage()
        self.assertTrue(first["ok"], first)
        layer = Path(first["layer_path"])
        (layer / "untracked.dll").write_bytes(b"extra")

        result = self._stage()

        self.assertFalse(result["ok"])
        self.assertIn("unrecorded file", result["message"])


if __name__ == "__main__":
    unittest.main()
