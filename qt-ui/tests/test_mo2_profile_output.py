from __future__ import annotations

import configparser
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mo2_profile_output import configure_executable_output_mod, read_executable_output_mod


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
        self.assertEqual(
            read_executable_output_mod(self.instance, self.prefix, "Pandora Behaviour Engine"),
            "Pandora Output",
        )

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
