from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandora_manager


class PandoraArchiveCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.payload = b"verified Pandora archive fixture"
        self.digest = hashlib.sha256(self.payload).hexdigest()

    def _download(self, destination, progress_callback=None):
        destination.write_bytes(self.payload)

    def test_downloaded_archive_is_kept_and_reused_when_checksum_matches(self):
        with (
            patch("proton_runtime.managed_paths", return_value={"root": self.root}),
            patch.object(pandora_manager, "PANDORA_SHA256", self.digest),
            patch.object(pandora_manager, "_download_verified", side_effect=self._download) as download,
        ):
            first, reused_first = pandora_manager._cached_verified_archive()
            second, reused_second = pandora_manager._cached_verified_archive()

        self.assertFalse(reused_first)
        self.assertTrue(reused_second)
        self.assertEqual(first, second)
        self.assertTrue(first.is_file())
        self.assertEqual(first.read_bytes(), self.payload)
        download.assert_called_once()

    def test_corrupt_cached_archive_is_replaced_after_verification(self):
        cache = self.root / "downloads" / "pandora"
        cache.mkdir(parents=True)
        archive = cache / f"Pandora_Behaviour_Engine_{pandora_manager.PANDORA_VERSION}.zip"
        archive.write_bytes(b"corrupt")
        with (
            patch("proton_runtime.managed_paths", return_value={"root": self.root}),
            patch.object(pandora_manager, "PANDORA_SHA256", self.digest),
            patch.object(pandora_manager, "_download_verified", side_effect=self._download) as download,
        ):
            result, reused = pandora_manager._cached_verified_archive()
        self.assertFalse(reused)
        self.assertEqual(result.read_bytes(), self.payload)
        download.assert_called_once()

    def test_updated_release_uses_new_versioned_cache_and_preserves_old_archive(self):
        cache = self.root / "downloads" / "pandora"
        cache.mkdir(parents=True)
        old_version = pandora_manager.PANDORA_VERSION
        old_archive = cache / f"Pandora_Behaviour_Engine_{old_version}.zip"
        old_bytes = b"previous verified release"
        old_archive.write_bytes(old_bytes)
        new_payload = b"new verified Pandora release"
        new_digest = hashlib.sha256(new_payload).hexdigest()

        def download_new(destination, progress_callback=None):
            destination.write_bytes(new_payload)

        with (
            patch("proton_runtime.managed_paths", return_value={"root": self.root}),
            patch.object(pandora_manager, "PANDORA_VERSION", "5.1.0"),
            patch.object(pandora_manager, "PANDORA_SHA256", new_digest),
            patch.object(pandora_manager, "_download_verified", side_effect=download_new) as download,
        ):
            new_archive, reused = pandora_manager._cached_verified_archive()

        self.assertFalse(reused)
        self.assertEqual(new_archive.name, "Pandora_Behaviour_Engine_5.1.0.zip")
        self.assertEqual(new_archive.read_bytes(), new_payload)
        self.assertTrue(old_archive.is_file())
        self.assertEqual(old_archive.read_bytes(), old_bytes)
        download.assert_called_once()
    def test_symlink_cache_entry_is_refused(self):
        cache = self.root / "downloads" / "pandora"
        cache.mkdir(parents=True)
        archive = cache / f"Pandora_Behaviour_Engine_{pandora_manager.PANDORA_VERSION}.zip"
        outside = self.root / "outside.zip"
        outside.write_bytes(self.payload)
        archive.symlink_to(outside)
        with (
            patch("proton_runtime.managed_paths", return_value={"root": self.root}),
            patch.object(pandora_manager, "PANDORA_SHA256", self.digest),
        ):
            with self.assertRaises(pandora_manager.PandoraInstallError):
                pandora_manager._cached_verified_archive()
        self.assertEqual(outside.read_bytes(), self.payload)



class PandoraProfileRollbackTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / "pfx"
        self.profile = self.prefix / "drive_c" / "MO2" / "profiles" / "Default"
        self.profile.mkdir(parents=True)
        self.modlist = self.profile / "modlist.txt"
        self.original = b"+Unofficial Skyrim Special Edition Patch\\n-Some Other Mod\\n"
        self.modlist.write_bytes(self.original)
        self.instance = {
            "selected_profile_status": "verified",
            "selected_profile_path": str(self.profile),
        }

    def test_profile_activation_can_be_safely_rolled_back_from_verified_backup(self):
        activation = pandora_manager.enable_pandora_in_selected_profile(
            self.instance, self.prefix
        )
        self.assertTrue(activation["changed"])
        self.assertIn(b"+" + pandora_manager.PANDORA_MOD_DIR.encode(), self.modlist.read_bytes())
        rolled_back = pandora_manager.rollback_pandora_profile_activation(
            self.instance, self.prefix,
            backup_path=activation["backup"],
            expected_sha256=activation["written_sha256"],
        )
        self.assertTrue(rolled_back["ok"], rolled_back.get("message"))
        self.assertEqual(self.modlist.read_bytes(), self.original)
        self.assertTrue(Path(activation["backup"]).is_file())

    def test_profile_rollback_preserves_modlist_changed_after_activation(self):
        activation = pandora_manager.enable_pandora_in_selected_profile(
            self.instance, self.prefix
        )
        user_edit = self.modlist.read_bytes() + b"+User Added Mod\\n"
        self.modlist.write_bytes(user_edit)
        rolled_back = pandora_manager.rollback_pandora_profile_activation(
            self.instance, self.prefix,
            backup_path=activation["backup"],
            expected_sha256=activation["written_sha256"],
        )
        self.assertFalse(rolled_back["ok"])
        self.assertIn("changed after Pandora activation", rolled_back["message"])
        self.assertEqual(self.modlist.read_bytes(), user_edit)

class PandoraRemovalOwnershipTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.mods = self.root / "mods"
        self.target = self.mods / pandora_manager.PANDORA_MOD_DIR
        self.payload = self.target / "bin" / "Pandora Behaviour Engine+.exe"
        self.payload.parent.mkdir(parents=True)
        self.payload.write_bytes(b"verified launcher")
        digest = hashlib.sha256(self.payload.read_bytes()).hexdigest()
        marker = {
            "owner": "Wyrd",
            "tool": "pandora-behaviour-engine-plus",
            "archive_sha256": pandora_manager.PANDORA_SHA256,
            "version": pandora_manager.PANDORA_VERSION,
            "executable": "bin/Pandora Behaviour Engine+.exe",
            "files": [{
                "path": "bin/Pandora Behaviour Engine+.exe",
                "size": self.payload.stat().st_size,
                "sha256": digest,
            }],
        }
        (self.target / pandora_manager.PANDORA_MARKER).write_text(
            json.dumps(marker), encoding="utf-8"
        )


    def test_package_verifier_accepts_exact_pinned_package(self):
        result = pandora_manager.verify_pandora_package(self.target)
        self.assertTrue(result["ok"])
        self.assertEqual(Path(result["executable"]), self.payload)
        self.assertEqual(result["file_count"], 1)

    def test_package_verifier_rejects_modified_payload(self):
        self.payload.write_bytes(b"tampered launcher")
        with self.assertRaisesRegex(pandora_manager.PandoraInstallError, "size changed|checksum changed"):
            pandora_manager.verify_pandora_package(self.target)

    def test_package_verifier_rejects_missing_payload(self):
        self.payload.unlink()
        with self.assertRaisesRegex(pandora_manager.PandoraInstallError, "missing or unsafe"):
            pandora_manager.verify_pandora_package(self.target)

    def test_package_verifier_rejects_unexpected_empty_directory(self):
        unexpected = self.target / "user-data"
        unexpected.mkdir()
        with self.assertRaisesRegex(pandora_manager.PandoraInstallError, "unexpected or missing"):
            pandora_manager.verify_pandora_package(self.target)
        self.assertTrue(unexpected.is_dir())

    def test_package_verifier_rejects_wrong_release_and_unsafe_launcher(self):
        marker_path = self.target / pandora_manager.PANDORA_MARKER
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
        marker["version"] = "other"
        marker_path.write_text(json.dumps(marker), encoding="utf-8")
        with self.assertRaisesRegex(pandora_manager.PandoraInstallError, "pinned Wyrd release"):
            pandora_manager.verify_pandora_package(self.target)


    def test_package_verifier_rejects_case_colliding_manifest_paths(self):
        marker_path = self.target / pandora_manager.PANDORA_MARKER
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
        duplicate = dict(marker["files"][0], path="BIN/Pandora Behaviour Engine+.exe")
        marker["files"].append(duplicate)
        marker_path.write_text(json.dumps(marker), encoding="utf-8")
        with self.assertRaisesRegex(pandora_manager.PandoraInstallError, "duplicate or case-colliding"):
            pandora_manager.verify_pandora_package(self.target)

    def test_remove_preserves_sibling_pandora_output_and_generated_data(self):
        output = self.mods / "Pandora Output"
        output.mkdir()
        generated = output / "generated.hkx"
        generated.write_bytes(b"user-generated output")
        result = pandora_manager.remove_pandora(self.mods)
        self.assertTrue(result["ok"])
        self.assertEqual(generated.read_bytes(), b"user-generated output")
        self.assertTrue(output.is_dir())

    def test_remove_refuses_and_preserves_unexpected_empty_directory(self):
        unexpected = self.target / "user-notes"
        unexpected.mkdir()

        with self.assertRaises(pandora_manager.PandoraInstallError):
            pandora_manager.remove_pandora(self.mods)

        self.assertTrue(unexpected.is_dir())
        self.assertTrue(self.payload.is_file())
        self.assertTrue((self.target / pandora_manager.PANDORA_MARKER).is_file())

    def test_remove_succeeds_for_exact_verified_package_tree(self):
        result = pandora_manager.remove_pandora(self.mods)

        self.assertTrue(result["ok"])
        self.assertFalse(self.target.exists())


if __name__ == "__main__":
    unittest.main()