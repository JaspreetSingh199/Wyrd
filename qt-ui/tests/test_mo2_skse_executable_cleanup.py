"""Regression tests for exact-path MO2 SKSE executable cleanup."""
from __future__ import annotations

import configparser
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import mo2_skse_executable_cleanup as cleanup


class Mo2SkseExecutableCleanupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.game = self.root / "home/jaspreet/.local/share/Steam/steamapps/common/Skyrim Special Edition"
        self.game.mkdir(parents=True)
        self.steam_root = self.root / "home/jaspreet/.local/share/Steam"
        self.steam_root.mkdir(parents=True, exist_ok=True)
        self.prefix = self.steam_root / "steamapps/compatdata/489830"
        self.prefix.mkdir(parents=True)
        self.config_path = (
            self.prefix / "pfx/drive_c/users/steamuser/AppData/Local/"
            "ModOrganizer/Portable/ModOrganizer.ini"
        )
        self.config_path.parent.mkdir(parents=True)
        self.original = (
            "[General]\n"
            "selected_profile=Test 2\n"
            "\n"
            "[customExecutables]\n"
            "size=4\n"
            "1\\title=Skyrim\n"
            "1\\binary=Z:\\home\\jaspreet\\.local\\share\\Steam\\steamapps\\common\\Skyrim Special Edition\\SkyrimSE.exe\n"
            "2\\title=Launcher (custom label)\n"
            "2\\binary=Z:\\home\\jaspreet\\.local\\share\\Steam\\steamapps\\common\\Skyrim Special Edition\\skse64_loader.exe\n"
            "3\\title=SKSE\n"
            "3\\binary=Z:\\home\\jaspreet\\Other Game\\skse64_loader.exe\n"
            "4\\title=Tool\n"
            "4\\binary=Z:\\tools\\tool.exe\n"
            "\n"
            "[Settings]\n"
            "base_directory=.\n"
        ).encode("utf-8")
        self.config_path.write_bytes(self.original)
        self.inventory = {
            "ok": True,
            "instances": [{"name": "Portable", "path": str(self.config_path.parent),
                           "config": str(self.config_path), "is_skyrim_se": True}],
            "errors": [],
        }

    def _resolve(self, raw, _prefix, _game, *, allow_missing_leaf=False):
        value = raw.casefold()
        if value.endswith(r"\skse64_loader.exe") and "skyrim special edition" in value:
            return self.game / "skse64_loader.exe"
        if value.endswith(r"\skse64_loader.exe"):
            return self.root / "home/jaspreet/Other Game/skse64_loader.exe"
        if value.endswith(r"\skyrimse.exe"):
            return self.game / "SkyrimSE.exe"
        return self.root / "tools/tool.exe"

    def _run(self, *, quiescence=None, inventory=None):
        with (
            patch.object(cleanup, "_steam_root_for_game", return_value=self.steam_root),
            patch.object(cleanup, "steam_compat_prefix", return_value=self.prefix),
            patch.object(cleanup, "_quiescence_check",
                         return_value=quiescence or {"ok": True, "message": "closed"}),
            patch.object(cleanup, "inspect_any_skyrim_prefix_mo2_instances",
                         return_value=inventory or self.inventory),
            patch.object(cleanup, "_resolve_windows_path", side_effect=self._resolve),
        ):
            return cleanup.cleanup_mo2_skse_executables(self.game, self.root / "home/jaspreet")

    def test_removes_only_exact_game_loader_path_and_compacts_array(self):
        result = self._run()

        self.assertTrue(result["ok"], result["message"])
        self.assertEqual(result["removed_count"], 1)
        self.assertEqual(result["updated_config_count"], 1)
        self.assertEqual(len(result["backup_paths"]), 1)
        self.assertEqual(Path(result["backup_paths"][0]).read_bytes(), self.original)

        parser = configparser.ConfigParser(interpolation=None)
        parser.read(self.config_path, encoding="utf-8")
        section = parser["customExecutables"]
        self.assertEqual(section.get("size"), "3")
        self.assertEqual(section.get(r"1\title"), "Skyrim")
        self.assertEqual(section.get(r"2\title"), "SKSE")
        self.assertEqual(section.get(r"2\binary"), r"Z:\home\jaspreet\Other Game\skse64_loader.exe")
        self.assertEqual(section.get(r"3\title"), "Tool")
        self.assertNotIn("Launcher (custom label)", self.config_path.read_text(encoding="utf-8"))

    def test_title_alone_never_causes_removal(self):
        original = self.original.replace(
            b"2\\binary=Z:\\home\\jaspreet\\.local\\share\\Steam\\steamapps\\common\\Skyrim Special Edition\\skse64_loader.exe",
            b"2\\binary=Z:\\home\\jaspreet\\Other Game\\launcher.exe",
        )
        self.config_path.write_bytes(original)

        result = self._run()

        self.assertTrue(result["ok"], result["message"])
        self.assertEqual(result["removed_count"], 0)
        self.assertEqual(self.config_path.read_bytes(), original)
        self.assertEqual(result["backup_paths"], [])

    def test_removing_only_entry_sets_array_size_to_zero(self):
        only_entry = (
            "[customExecutables]\n"
            "size=1\n"
            "1\\title=Anything\n"
            "1\\binary=Z:\\home\\jaspreet\\.local\\share\\Steam\\steamapps\\common\\Skyrim Special Edition\\skse64_loader.exe\n"
        ).encode()
        self.config_path.write_bytes(only_entry)

        result = self._run()

        self.assertTrue(result["ok"], result["message"])
        self.assertEqual(result["removed_count"], 1)
        text = self.config_path.read_text(encoding="utf-8")
        self.assertIn("size=0", text)
        self.assertNotIn("1\\binary=", text)
        self.assertNotIn("1\\title=", text)

    def test_nested_qsettings_array_is_removed_and_reindexed(self):
        nested = (
            "[customExecutables]\nsize=2\n"
            "[customExecutables\\1]\n"
            "title=SKSE\n"
            "binary=Z:\\home\\jaspreet\\.local\\share\\Steam\\steamapps\\common\\Skyrim Special Edition\\skse64_loader.exe\n"
            "[customExecutables\\2]\n"
            "title=Skyrim\n"
            "binary=Z:\\home\\jaspreet\\.local\\share\\Steam\\steamapps\\common\\Skyrim Special Edition\\SkyrimSE.exe\n"
        ).encode()
        self.config_path.write_bytes(nested)

        result = self._run()

        self.assertTrue(result["ok"], result["message"])
        self.assertEqual(result["removed_count"], 1)
        text = self.config_path.read_text(encoding="utf-8")
        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(text)
        self.assertEqual(parser["customExecutables"].get("size"), "1")
        self.assertEqual(parser[r"customExecutables\\1"].get("title"), "Skyrim")
        self.assertNotIn("skse64_loader.exe", text)

    def test_refuses_when_mo2_or_skyrim_is_running_without_backup_or_write(self):
        result = self._run(quiescence={
            "ok": False, "message": "Close MO2 before cleaning its settings."
        })

        self.assertFalse(result["ok"])
        self.assertIn("Close MO2", result["message"])
        self.assertEqual(self.config_path.read_bytes(), self.original)
        self.assertFalse(list(self.config_path.parent.glob("*.wyrd-backup-*")))

    def test_refuses_symlinked_configuration(self):
        external = self.root / "external.ini"
        external.write_bytes(self.original)
        self.config_path.unlink()
        self.config_path.symlink_to(external)

        result = self._run()

        self.assertFalse(result["ok"])
        self.assertIn("symlink", result["message"])
        self.assertEqual(external.read_bytes(), self.original)
        self.assertFalse(list(self.config_path.parent.glob("*.wyrd-backup-*")))

    def test_refuses_sparse_or_inconsistent_array(self):
        malformed = self.original.replace(b"size=4", b"size=5")
        self.config_path.write_bytes(malformed)

        result = self._run()

        self.assertFalse(result["ok"])
        self.assertIn("sparse or inconsistent", result["message"])
        self.assertEqual(self.config_path.read_bytes(), malformed)


if __name__ == "__main__":
    unittest.main()
