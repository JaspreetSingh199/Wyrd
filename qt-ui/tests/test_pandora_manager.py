from __future__ import annotations

import hashlib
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


if __name__ == "__main__":
    unittest.main()