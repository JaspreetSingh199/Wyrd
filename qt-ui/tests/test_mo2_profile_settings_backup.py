from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import backup_manager


class Mo2ProfileSettingsBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.game = self.root / "Skyrim"
        self.game.mkdir()
        self.prefix = self.root / "steam" / "steamapps" / "compatdata" / "489830"
        self.prefix.mkdir(parents=True)
        self.profile = self.prefix / "pfx" / "drive_c" / "MO2" / "profiles" / "Default"
        self.profile.mkdir(parents=True)
        (self.profile / "modlist.txt").write_text("+Pandora\n", encoding="utf-8")
        self.settings = self.profile / "settings.ini"
        self.original = b"[General]\nfoo=before\n"
        self.settings.write_bytes(self.original)
        self.backup_payload = b"[General]\nfoo=restored\n"
        self.backup = self._make_backup(self.backup_payload)

    def _make_backup(self, payload: bytes) -> Path:
        stamp = "20261217T123456123456Z"
        digest = hashlib.sha256(payload).hexdigest()[:10]
        path = self.profile / f"settings.ini.wyrd-output-backup-{stamp}-{digest}"
        path.write_bytes(payload)
        return path

    def _patches(self):
        return (
            patch("proton_runtime._steam_root_for_game", return_value=self.root / "steam"),
            patch("steam_prefix.steam_compat_prefix", return_value=self.prefix),
            patch("backup_manager._require_mo2_backup_quiescence"),
        )

    def test_settings_ini_output_backup_is_in_central_backup_inventory(self):
        with (
            patch("proton_runtime._steam_root_for_game", return_value=self.root / "steam"),
            patch("steam_prefix.steam_compat_prefix", return_value=self.prefix),
        ):
            entries = backup_manager._mo2_profile_output_backup_inventory(self.game)
        matching = [item for item in entries if item["path"] == str(self.backup)]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0]["kind"], "mo2_profile_settings")
        self.assertTrue(matching[0]["can_restore"])
        self.assertTrue(matching[0]["can_delete"])

    def test_restore_preserves_current_settings_and_verifies_selected_backup(self):
        with self._patches()[0], self._patches()[1], self._patches()[2]:
            result = backup_manager.restore_mo2_profile_settings_backup(self.game, self.backup)
        self.assertEqual(self.settings.read_bytes(), self.backup_payload)
        safety = Path(result["safety_backup"])
        self.assertTrue(safety.is_file())
        self.assertEqual(safety.read_bytes(), self.original)
        self.assertIn("wyrd-output-backup-", safety.name)

    def test_restore_creates_only_profile_settings_when_original_was_absent(self):
        self.settings.unlink()
        with self._patches()[0], self._patches()[1], self._patches()[2]:
            result = backup_manager.restore_mo2_profile_settings_backup(self.game, self.backup)
        self.assertEqual(self.settings.read_bytes(), self.backup_payload)
        self.assertIsNone(result["safety_backup"])

    def test_delete_removes_only_selected_verified_backup(self):
        with self._patches()[0], self._patches()[1], self._patches()[2]:
            result = backup_manager.delete_mo2_profile_settings_backup(self.game, self.backup)
        self.assertFalse(self.backup.exists())
        self.assertEqual(self.settings.read_bytes(), self.original)
        self.assertEqual(result["removed_path"], str(self.backup))

    def test_restore_refuses_if_live_settings_change_during_quiescence_scan(self):
        def concurrent_edit():
            self.settings.write_bytes(b"[General]\nuser_change=keep\n")
        with (
            patch("proton_runtime._steam_root_for_game", return_value=self.root / "steam"),
            patch("steam_prefix.steam_compat_prefix", return_value=self.prefix),
            patch("backup_manager._require_mo2_backup_quiescence", side_effect=concurrent_edit),
        ):
            with self.assertRaisesRegex(RuntimeError, "changed during restore preflight"):
                backup_manager.restore_mo2_profile_settings_backup(self.game, self.backup)
        self.assertEqual(self.settings.read_bytes(), b"[General]\nuser_change=keep\n")

    def test_restore_rejects_hash_mismatch_without_changing_live_settings(self):
        self.backup.write_bytes(b"tampered")
        with self._patches()[0], self._patches()[1], self._patches()[2]:
            with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                backup_manager.restore_mo2_profile_settings_backup(self.game, self.backup)
        self.assertEqual(self.settings.read_bytes(), self.original)

    def test_restore_rejects_legacy_timestamp_only_backup(self):
        legacy = self.profile / "settings.ini.wyrd-output-backup-20261217T123456123456Z"
        legacy.write_bytes(self.backup_payload)
        with self._patches()[0], self._patches()[1], self._patches()[2]:
            with self.assertRaisesRegex(RuntimeError, "hashed"):
                backup_manager.restore_mo2_profile_settings_backup(self.game, legacy)
        self.assertEqual(self.settings.read_bytes(), self.original)

    def test_restore_refuses_profile_outside_existing_prefix(self):
        outside = self.root / "outside"
        outside.mkdir()
        payload = b"[General]\nunsafe=yes\n"
        digest = hashlib.sha256(payload).hexdigest()[:10]
        escaped = outside / f"settings.ini.wyrd-output-backup-20261217T123456123456Z-{digest}"
        escaped.write_bytes(payload)
        with self._patches()[0], self._patches()[1], self._patches()[2]:
            with self.assertRaisesRegex(RuntimeError, "outside"):
                backup_manager.restore_mo2_profile_settings_backup(self.game, escaped)
        self.assertEqual(self.settings.read_bytes(), self.original)


if __name__ == "__main__":
    unittest.main()
