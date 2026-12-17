from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pandora_manager import PANDORA_MARKER, PANDORA_MOD_DIR, PANDORA_SHA256, PANDORA_VERSION
from pandora_health import inspect_pandora_instance


class PandoraHealthTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / "prefix"
        self.install = self.root / "mo2"
        self.game = self.root / "game"
        self.mods = self.install / "mods"
        self.profile = self.install / "profiles" / "Default"
        for path in (self.prefix, self.install, self.game, self.mods, self.profile):
            path.mkdir(parents=True, exist_ok=True)
        self.mod = self.mods / PANDORA_MOD_DIR
        self.mod.mkdir()
        payload = self.mod / "Pandora Behaviour Engine+.exe"
        payload.write_bytes(b"pandora fixture")
        self.marker = {
            "owner": "Wyrd",
            "tool": "pandora-behaviour-engine-plus",
            "version": PANDORA_VERSION,
            "archive_sha256": PANDORA_SHA256,
            "executable": payload.name,
            "files": [{
                "path": payload.name,
                "size": payload.stat().st_size,
                "sha256": hashlib.sha256(payload.read_bytes()).hexdigest(),
            }],
        }
        (self.mod / PANDORA_MARKER).write_text(json.dumps(self.marker), encoding="utf-8")
        (self.profile / "modlist.txt").write_text("+" + PANDORA_MOD_DIR + "\n+Pandora Output\n", encoding="utf-8")
        (self.mods / "Pandora Output").mkdir()
        self.instance = {
            "name": "Portable",
            "path": str(self.install),
            "selected_profile_status": "verified",
            "selected_profile_path": str(self.profile),
            "storage": {"mods": {"path": str(self.mods), "status": "available"}},
        }

    def _registered(self, instance, prefix, install, game):
        return {"ok": True, "entries": [{
            "tool_id": "pandora", "run_allowed": True, "reason": ""
        }]}

    def test_reports_healthy_only_when_package_profile_and_registration_pass(self):
        with patch("mo2_tool_integration.inspect_mo2_tool_entries", side_effect=self._registered):
            result = inspect_pandora_instance(self.instance, self.prefix, self.install, self.game)
        self.assertTrue(result["ok"], result["tooltip"])
        self.assertEqual(len(result["checks"]), 4)
        output_check = next(check for check in result["checks"] if check["name"] == "Pandora Output mod")
        self.assertTrue(output_check["ok"], output_check["detail"])

    def test_absent_pandora_is_optional_when_no_registration_exists(self):
        import shutil
        shutil.rmtree(self.mod)
        with patch(
            "mo2_tool_integration.inspect_mo2_tool_entries",
            return_value={"ok": True, "entries": []},
        ):
            result = inspect_pandora_instance(
                self.instance, self.prefix, self.install, self.game
            )
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "not_installed")
        self.assertEqual(result["checks"], [])
        self.assertIn("not installed", result["tooltip"])

    def test_absent_pandora_with_stale_registration_is_not_marked_uninstalled(self):
        import shutil
        shutil.rmtree(self.mod)
        with patch(
            "mo2_tool_integration.inspect_mo2_tool_entries",
            return_value={
                "ok": True,
                "entries": [{"tool_id": "pandora", "run_allowed": False}],
            },
        ):
            result = inspect_pandora_instance(
                self.instance, self.prefix, self.install, self.game
            )
        self.assertNotEqual(result["status"], "not_installed")
        self.assertFalse(result["ok"])

    def test_detects_missing_executable_registration(self):
        with patch("mo2_tool_integration.inspect_mo2_tool_entries", return_value={"ok": True, "entries": []}):
            result = inspect_pandora_instance(self.instance, self.prefix, self.install, self.game)
        self.assertFalse(result["ok"])
        self.assertIn("Expected exactly one Pandora executable registration", result["tooltip"])

    def test_detects_missing_pandora_output_folder(self):
        (self.mods / "Pandora Output").rmdir()
        with patch("mo2_tool_integration.inspect_mo2_tool_entries", side_effect=self._registered):
            result = inspect_pandora_instance(self.instance, self.prefix, self.install, self.game)
        self.assertFalse(result["ok"])
        output_check = next(check for check in result["checks"] if check["name"] == "Pandora Output mod")
        self.assertFalse(output_check["ok"])
        self.assertIn("missing or unsafe", output_check["detail"])

    def test_detects_disabled_pandora_output_mod(self):
        (self.profile / "modlist.txt").write_text(
            "+" + PANDORA_MOD_DIR + "\n-Pandora Output\n", encoding="utf-8"
        )
        with patch("mo2_tool_integration.inspect_mo2_tool_entries", side_effect=self._registered):
            result = inspect_pandora_instance(self.instance, self.prefix, self.install, self.game)
        self.assertFalse(result["ok"])
        output_check = next(check for check in result["checks"] if check["name"] == "Pandora Output mod")
        self.assertFalse(output_check["ok"])
        self.assertIn("not enabled", output_check["detail"])

    def test_detects_disabled_profile_mod(self):
        (self.profile / "modlist.txt").write_text("-" + PANDORA_MOD_DIR + "\n", encoding="utf-8")
        with patch("mo2_tool_integration.inspect_mo2_tool_entries", side_effect=self._registered):
            result = inspect_pandora_instance(self.instance, self.prefix, self.install, self.game)
        self.assertFalse(result["ok"])
        self.assertIn("disabled", result["tooltip"])

    def test_detects_marker_for_different_pinned_release(self):
        marker = dict(self.marker, archive_sha256="0" * 64)
        (self.mod / PANDORA_MARKER).write_text(json.dumps(marker), encoding="utf-8")
        with patch("mo2_tool_integration.inspect_mo2_tool_entries", side_effect=self._registered):
            result = inspect_pandora_instance(self.instance, self.prefix, self.install, self.game)
        self.assertFalse(result["ok"])
        self.assertIn("pinned Wyrd release", result["tooltip"])


    def test_detects_unexpected_empty_package_directory(self):
        unexpected = self.mod / "unowned-user-data"
        unexpected.mkdir()
        with patch("mo2_tool_integration.inspect_mo2_tool_entries", side_effect=self._registered):
            result = inspect_pandora_instance(self.instance, self.prefix, self.install, self.game)
        self.assertFalse(result["ok"])
        self.assertIn("unexpected or missing files or directories", result["tooltip"])
        self.assertTrue(unexpected.is_dir())

    def test_detects_launcher_manifest_path_mismatch(self):
        marker = dict(self.marker, executable="../outside.exe")
        (self.mod / PANDORA_MARKER).write_text(json.dumps(marker), encoding="utf-8")
        with patch("mo2_tool_integration.inspect_mo2_tool_entries", side_effect=self._registered):
            result = inspect_pandora_instance(self.instance, self.prefix, self.install, self.game)
        self.assertFalse(result["ok"])
        self.assertIn("launcher path", result["tooltip"])

    def test_detects_modified_managed_file(self):
        (self.mod / "Pandora Behaviour Engine+.exe").write_bytes(b"changed")
        with patch("mo2_tool_integration.inspect_mo2_tool_entries", side_effect=self._registered):
            result = inspect_pandora_instance(self.instance, self.prefix, self.install, self.game)
        self.assertFalse(result["ok"])
        self.assertIn("size changed", result["tooltip"])


if __name__ == "__main__":
    unittest.main()
