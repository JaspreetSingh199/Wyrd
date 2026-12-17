from __future__ import annotations

import configparser
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mo2_profile_output import (
    configure_executable_output_mod, read_executable_output_mod,
    rollback_executable_output_mod,
)


class Mo2ProfileOutputTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / "prefix"
        self.profile = self.prefix / "profiles" / "Default"
        self.mods = self.prefix / "mods"
        self.profile.mkdir(parents=True)
        self.mods.mkdir()
        (self.mods / "Pandora Output").mkdir()
        self.ini = self.profile / "settings.ini"
        self.ini.write_text("[General]\nfoo=bar\n", encoding="utf-8")
        self.instance = {
            "selected_profile_status": "verified",
            "selected_profile_path": str(self.profile),
        }

    def test_configures_profile_scoped_custom_overwrite_and_creates_backup(self):
        with patch("mo2_profile_output.detect_mo2_processes", return_value={"ok": True, "processes": []}):
            result = configure_executable_output_mod(
                self.instance, self.prefix, title="Pandora Behaviour Engine",
                output_mod="Pandora Output", mods_root=self.mods,
            )
        self.assertTrue(result["ok"], result.get("message"))
        self.assertTrue(Path(result["backup"]).is_file())
        backup = Path(result["backup"])
        original = b"[General]\nfoo=bar\n"
        self.assertRegex(
            backup.name,
            r"settings\.ini\.wyrd-output-backup-\d{8}T\d{12}Z-[a-f0-9]{10}",
        )
        self.assertEqual(hashlib.sha256(original).hexdigest()[:10], backup.name.rsplit("-", 1)[-1])
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(
            read_executable_output_mod(self.instance, self.prefix, "Pandora Behaviour Engine"),
            "Pandora Output",
        )


    def test_reads_mo2_url_encoded_executable_title_key(self):
        self.ini.write_text(
            "[General]\\n"
            "[custom_overwrites]\\n"
            "Pandora%20Behaviour%20Engine=Pandora Output\\n",
            encoding="utf-8",
        )
        self.assertEqual(
            read_executable_output_mod(
                self.instance, self.prefix, "Pandora Behaviour Engine"
            ),
            "Pandora Output",
        )

    def test_readback_failure_rolls_back_exact_original_settings_bytes(self):
        original = self.ini.read_bytes()
        with (
            patch("mo2_profile_output.detect_mo2_processes", return_value={"ok": True, "processes": []}),
            patch("mo2_profile_output.configparser.ConfigParser.read", return_value=[]),
        ):
            result = configure_executable_output_mod(
                self.instance, self.prefix, title="Pandora Behaviour Engine",
                output_mod="Pandora Output", mods_root=self.mods,
            )
        self.assertFalse(result["ok"])
        self.assertIn("failed read-back", result["message"])
        self.assertEqual(self.ini.read_bytes(), original)

    def test_rollback_restores_exact_original_settings_bytes(self):
        original = self.ini.read_bytes()
        with patch("mo2_profile_output.detect_mo2_processes", return_value={"ok": True, "processes": []}):
            configured = configure_executable_output_mod(
                self.instance, self.prefix, title="Pandora Behaviour Engine",
                output_mod="Pandora Output", mods_root=self.mods,
            )
            rolled_back = rollback_executable_output_mod(
                self.instance, self.prefix,
                expected_bytes=configured["expected_bytes"],
                original_bytes=configured["original_bytes"],
            )
        self.assertTrue(configured["changed"])
        self.assertTrue(rolled_back["ok"], rolled_back.get("message"))
        self.assertEqual(self.ini.read_bytes(), original)

    def test_rollback_refuses_to_overwrite_settings_changed_after_configuration(self):
        with patch("mo2_profile_output.detect_mo2_processes", return_value={"ok": True, "processes": []}):
            configured = configure_executable_output_mod(
                self.instance, self.prefix, title="Pandora Behaviour Engine",
                output_mod="Pandora Output", mods_root=self.mods,
            )
            self.ini.write_text("[General]\\nuser_change=keep\\n", encoding="utf-8")
            rolled_back = rollback_executable_output_mod(
                self.instance, self.prefix,
                expected_bytes=configured["expected_bytes"],
                original_bytes=configured["original_bytes"],
            )
        self.assertFalse(rolled_back["ok"])
        self.assertIn("changed since Wyrd", rolled_back["message"])
        self.assertIn("user_change=keep", self.ini.read_text(encoding="utf-8"))

    def test_rollback_removes_only_settings_file_created_by_configuration(self):
        self.ini.unlink()
        with patch("mo2_profile_output.detect_mo2_processes", return_value={"ok": True, "processes": []}):
            configured = configure_executable_output_mod(
                self.instance, self.prefix, title="Pandora Behaviour Engine",
                output_mod="Pandora Output", mods_root=self.mods,
            )
            rolled_back = rollback_executable_output_mod(
                self.instance, self.prefix,
                expected_bytes=configured["expected_bytes"],
                original_bytes=configured["original_bytes"],
            )
        self.assertTrue(rolled_back["ok"], rolled_back.get("message"))
        self.assertFalse(self.ini.exists())

    def test_rejects_unverified_profile_and_missing_output_mod(self):
        unverified = dict(self.instance, selected_profile_status="unverified")
        with self.assertRaisesRegex(RuntimeError, "not verified"):
            read_executable_output_mod(unverified, self.prefix, "Pandora Behaviour Engine")
        with patch("mo2_profile_output.detect_mo2_processes", return_value={"ok": True, "processes": []}):
            result = configure_executable_output_mod(
                self.instance, self.prefix, title="Pandora Behaviour Engine",
                output_mod="Missing Output", mods_root=self.mods,
            )
        self.assertFalse(result["ok"])


if __name__ == "__main__":
    unittest.main()
