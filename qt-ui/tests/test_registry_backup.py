from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import registry_backup


class RegistryBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / "steamapps" / "compatdata" / "489830"
        self.pfx = self.prefix / "pfx"
        self.pfx.mkdir(parents=True)
        self.game = self.root / "steamapps" / "common" / "Skyrim Special Edition"
        self.game.mkdir(parents=True)
        (self.game / "SkyrimSE.exe").write_bytes(b"game")
        self.storage = self.root / "data" / "wyrd"
        self.storage.mkdir(parents=True)

    def _patch_paths(self):
        return (
            patch.object(registry_backup, "_prefix_for_game", return_value=self.prefix),
            patch.object(registry_backup, "managed_paths", return_value={"root": self.storage}),
        )

    def test_create_and_discover_verified_registry_snapshot(self):
        (self.pfx / "user.reg").write_bytes(b"user hive")
        (self.pfx / "system.reg").write_bytes(b"system hive")
        with self._patch_paths()[0], self._patch_paths()[1]:
            created = registry_backup.create_registry_backup(self.game)
            entries = registry_backup.discover_registry_backups(self.game)
        self.assertTrue(created["ok"])
        self.assertEqual(len(entries), 1)
        self.assertTrue(entries[0]["can_restore"])
        self.assertIn("2 hive(s)", entries[0]["state"])

    def test_tampered_hive_is_not_offered_for_restore(self):
        (self.pfx / "user.reg").write_bytes(b"user hive")
        with self._patch_paths()[0], self._patch_paths()[1]:
            created = registry_backup.create_registry_backup(self.game)
            (Path(created["path"]) / "user.reg").write_bytes(b"tampered")
            entries = registry_backup.discover_registry_backups(self.game)
        self.assertEqual(entries, [])

    def test_restore_creates_safety_snapshot_and_verifies_bytes(self):
        (self.pfx / "user.reg").write_bytes(b"old user")
        with self._patch_paths()[0], self._patch_paths()[1]:
            created = registry_backup.create_registry_backup(self.game)
            (self.pfx / "user.reg").write_bytes(b"new user")
            result = registry_backup.restore_registry_backup(self.game, Path(created["path"]))
        self.assertEqual((self.pfx / "user.reg").read_bytes(), b"old user")
        self.assertTrue(Path(result["safety_backup"]).is_dir())
        self.assertEqual((Path(result["safety_backup"]) / "user.reg").read_bytes(), b"new user")

    def test_restore_rejects_backup_outside_wyrd_storage(self):
        outside = self.root / "not-managed"
        outside.mkdir()
        with self._patch_paths()[0], self._patch_paths()[1]:
            with self.assertRaisesRegex(RuntimeError, "outside Wyrd"):
                registry_backup.restore_registry_backup(self.game, outside)


if __name__ == "__main__":
    unittest.main()
