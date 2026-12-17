from __future__ import annotations

import configparser
import hashlib
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mo2_executable_registration import register_mo2_executable, remove_mo2_executable


class Mo2ExecutableRegistrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / "prefix"
        self.prefix.mkdir()
        self.instance_path = self.prefix / "MO2"
        self.instance_path.mkdir()
        self.ini = self.instance_path / "ModOrganizer.ini"
        self.ini.write_text("[General]\ngameName=Skyrim Special Edition\n", encoding="utf-8")
        self.exe = self.root / "WyrdHi.exe"
        self.exe.write_bytes(b"fixture")
        self.instance = {
            "name": "Portable",
            "path": str(self.instance_path),
            "config": str(self.ini),
        }

    def register(self, **overrides):
        args = {
            "title": "WyrdHi",
            "binary": r"Z:\Tools\WyrdHi.exe",
            "arguments": "",
            "working_directory": "",
        }
        args.update(overrides)
        with patch("mo2_executable_registration.detect_mo2_processes",
                   return_value={"ok": True, "processes": []}):
            return register_mo2_executable(self.instance, self.prefix, **args)


    def test_encodes_windows_path_separators_for_qsettings(self):
        result = self.register(binary=r'Z:\Tools\Pandora.exe', arguments=r'-o "Z:\MO2\mods\Pandora Output"', working_directory=r'Z:\Skyrim\Data')
        self.assertTrue(result['ok'], result.get('message'))
        raw = self.ini.read_text(encoding='utf-8')
        self.assertIn('Z:/Tools/Pandora.exe', raw)
        self.assertIn('-o "Z:/MO2/mods/Pandora Output"', raw)
        self.assertIn('Z:/Skyrim/Data', raw)
        self.assertNotIn(r'Z:\Tools\Pandora.exe', raw)
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(self.ini, encoding='utf-8')
        self.assertEqual(parser['customExecutables'].get(r'1\binary'), 'Z:/Tools/Pandora.exe')
        self.assertEqual(parser['customExecutables'].get(r'1\arguments'), '-o "Z:/MO2/mods/Pandora Output"')
        self.assertEqual(parser['customExecutables'].get(r'1\workingDirectory'), 'Z:/Skyrim/Data')

    def test_removes_legacy_entry_by_unique_title_when_binary_was_mangled(self):
        self.ini.write_text(
            "[General]\ngameName=Skyrim Special Edition\n"
            "[customExecutables]\nsize=1\n"
            r"1\title=Pandora Behaviour Engine" "\n"
            "1\\binary=C:sersteamuserppDatacPandora.exe\n",
            encoding="utf-8",
        )
        with patch('mo2_executable_registration.detect_mo2_processes', return_value={'ok': True, 'processes': []}):
            result = remove_mo2_executable(self.instance, self.prefix, title='Pandora Behaviour Engine', binary='')
        self.assertTrue(result['ok'], result.get('message'))
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(self.ini, encoding='utf-8')
        self.assertEqual(parser['customExecutables'].get('size'), '0')
    def test_removes_exact_registration_and_reindexes_following_entries(self):
        self.ini.write_text(
            "[General]\ngameName=Skyrim Special Edition\n"
            "[customExecutables]\nsize=3\n"
            r"1\title=First" "\n"
            r"1\binary=Z:\Tools\First.exe" "\n"
            r"2\title=Pandora Behaviour Engine" "\n"
            r"2\binary=Z:\Tools\Pandora.exe" "\n"
            r"2\arguments=-o output" "\n"
            r"2\workingDirectory=Z:\Game\Data" "\n"
            r"3\title=Last" "\n"
            r"3\binary=Z:\Tools\Last.exe" "\n",
            encoding="utf-8",
        )
        with patch("mo2_executable_registration.detect_mo2_processes",
                   return_value={"ok": True, "processes": []}):
            result = remove_mo2_executable(
                self.instance, self.prefix,
                title="Pandora Behaviour Engine", binary=r"Z:\Tools\Pandora.exe",
            )
        self.assertTrue(result["ok"], result.get("message"))
        self.assertTrue(Path(result["backup"]).is_file())
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(self.ini, encoding="utf-8")
        section = parser["customExecutables"]
        self.assertEqual(section.get("size"), "2")
        self.assertEqual(section.get(r"1\title"), "First")
        self.assertEqual(section.get(r"2\title"), "Last")
        self.assertEqual(section.get(r"2\binary"), r"Z:\Tools\Last.exe")

    def test_removes_entry_when_section_header_has_indentation_and_comment(self):
        self.ini.write_text(
            "[General]\ngameName=Skyrim Special Edition\n"
            "  [customExecutables] ; QSettings section\n"
            "size=1\n"
            r"1\\title=Pandora Behaviour Engine" "\n"
            r"1\\binary=Z:/stale/Pandora.exe" "\n"
            r"1\\arguments=-o stale" "\n",
            encoding="utf-8",
        )
        with patch("mo2_executable_registration.detect_mo2_processes",
                   return_value={"ok": True, "processes": []}):
            result = remove_mo2_executable(
                self.instance, self.prefix,
                title="Pandora Behaviour Engine", binary="",
            )
        self.assertTrue(result["ok"], result.get("message"))
        saved_text = self.ini.read_text(encoding="utf-8")
        self.assertIn("  [customExecutables] ; QSettings section", saved_text)
        parser_text = re.sub(
            r"(?im)^[ \t]*\[customExecutables\][ \t]*(?:[;#].*)?$",
            "[customExecutables]",
            saved_text,
        )
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.read_string(parser_text)
        self.assertEqual(parser["customExecutables"].get("size"), "0")

    def test_indented_commented_section_survives_remove_readback(self):
        self.ini.write_text(
            "[General]\ngameName=Skyrim Special Edition\n"
            "  [customExecutables] ; QSettings section\n"
            "size=2\n"
            r"1\title=Pandora Behaviour Engine" "\n"
            r"1\binary=Z:/stale/Pandora.exe" "\n"
            r"2\title=Other Tool" "\n"
            r"2\binary=Z:/tools/Other.exe" "\n",
            encoding="utf-8",
        )
        with patch("mo2_executable_registration.detect_mo2_processes",
                   return_value={"ok": True, "processes": []}):
            result = remove_mo2_executable(
                self.instance, self.prefix,
                title="Pandora Behaviour Engine", binary="",
            )
        self.assertTrue(result["ok"], result.get("message"))
        text = self.ini.read_text(encoding="utf-8")
        self.assertIn("  [customExecutables] ; QSettings section", text)
        parser_text = re.sub(
            r"(?im)^[ \t]*\[customExecutables\][ \t]*(?:[;#].*)?$",
            "[customExecutables]",
            text,
        )
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.read_string(parser_text)
        section = parser["customExecutables"]
        self.assertEqual(section.get("size"), "1")
        self.assertEqual(section.get(r"1\title"), "Other Tool")

    def test_remove_refuses_when_mo2_is_running(self):
        self.register()
        with patch("mo2_executable_registration.detect_mo2_processes",
                   return_value={"ok": True, "processes": [{"pid": 42}]}):
            result = remove_mo2_executable(
                self.instance, self.prefix,
                title="WyrdHi", binary=r"Z:\Tools\WyrdHi.exe",
            )
        self.assertFalse(result["ok"])
        self.assertIn("Close MO2", result["message"])
        self.assertIn("WyrdHi", self.ini.read_text(encoding="utf-8"))

    def test_backup_creation_refuses_dangling_symlink_without_touching_target_or_ini(self):
        original = self.ini.read_bytes()
        timestamp = "20261217T123456789012Z"
        digest = hashlib.sha256(original).hexdigest()[:10]
        backup = self.ini.with_name(
            self.ini.name + f".wyrd-backup-{timestamp}-{digest}"
        )
        outside_target = self.root / "outside-backup-target.ini"
        backup.symlink_to(outside_target)
        with patch("mo2_executable_registration.datetime") as clock:
            clock.now.return_value.strftime.return_value = timestamp
            result = self.register()
        self.assertFalse(result["ok"])
        self.assertFalse(outside_target.exists())
        self.assertEqual(self.ini.read_bytes(), original)
        self.assertTrue(backup.is_symlink())

    def test_adds_executable_to_selected_instance_and_creates_backup(self):
        result = self.register()
        self.assertTrue(result["ok"], result.get("message"))
        backup = Path(result["backup"])
        self.assertTrue(backup.is_file())
        self.assertRegex(backup.name, r"^ModOrganizer\.ini\.wyrd-backup-\d{8}T\d{12}Z-[a-f0-9]{10}$")
        self.assertEqual(
            hashlib.sha256(backup.read_bytes()).hexdigest()[:10],
            backup.name.rsplit("-", 1)[-1],
        )
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(self.ini, encoding="utf-8")
        self.assertEqual(parser["customExecutables"]["size"], "1")
        self.assertEqual(parser["customExecutables"][r"1\title"], "WyrdHi")
        self.assertEqual(parser["customExecutables"][r"1\binary"], "Z:/Tools/WyrdHi.exe")

    def test_appends_without_replacing_existing_registration(self):
        self.ini.write_text(
            "[General]\ngameName=Skyrim Special Edition\n"
            "[customExecutables]\nsize=1\n1\\title=Existing\n1\\binary=Z:\\Tools\\Existing.exe\n",
            encoding="utf-8",
        )
        result = self.register()
        self.assertTrue(result["ok"], result.get("message"))
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(self.ini, encoding="utf-8")
        self.assertEqual(parser["customExecutables"]["size"], "2")
        self.assertEqual(parser["customExecutables"][r"1\title"], "Existing")
        self.assertEqual(parser["customExecutables"][r"2\title"], "WyrdHi")

    def test_refuses_when_mo2_is_running(self):
        with patch("mo2_executable_registration.detect_mo2_processes",
                   return_value={"ok": True, "processes": [{"pid": 10}]}):
            result = register_mo2_executable(
                self.instance, self.prefix, title="WyrdHi",
                binary=r"Z:\Tools\WyrdHi.exe",
            )
        self.assertFalse(result["ok"])
        self.assertIn("Close MO2", result["message"])
        self.assertFalse(list(self.instance_path.glob("*.wyrd-backup-*")))

    def test_refuses_config_outside_selected_instance(self):
        other = self.prefix / "Other"
        other.mkdir()
        other_ini = other / "ModOrganizer.ini"
        other_ini.write_text("[General]\n", encoding="utf-8")
        wrong = dict(self.instance, config=str(other_ini))
        with patch("mo2_executable_registration.detect_mo2_processes") as scan:
            result = register_mo2_executable(
                wrong, self.prefix, title="WyrdHi",
                binary=r"Z:\Tools\WyrdHi.exe",
            )
        self.assertFalse(result["ok"])
        self.assertIn("directly inside", result["message"])
        scan.assert_not_called()

    def test_refuses_duplicate_title(self):
        self.ini.write_text(
            "[customExecutables]\nsize=1\n1\\title=WyrdHi\n1\\binary=Z:\\Tools\\WyrdHi.exe\n",
            encoding="utf-8",
        )
        result = self.register()
        self.assertFalse(result["ok"])
        self.assertIn("already registered", result["message"])


    def test_registers_when_custom_executables_header_uses_crlf(self):
        self.ini.write_bytes(
            b"[General]\r\ngameName=Skyrim Special Edition\r\n"
            b"[customExecutables]\r\nsize=0\r\n"
        )
        result = self.register()
        self.assertTrue(result["ok"], result.get("message"))
        raw = self.ini.read_bytes()
        self.assertIn(b"[customExecutables]\r\n", raw)
        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(raw.decode("utf-8"))
        self.assertEqual(parser["customExecutables"].get("size"), "1")
        self.assertEqual(parser["customExecutables"].get(r"1\\title"), "WyrdHi")

    def test_removes_registration_when_custom_executables_header_uses_crlf(self):
        self.ini.write_bytes(
            b"[General]\r\ngameName=Skyrim Special Edition\r\n"
            b"[customExecutables]\r\nsize=1\r\n"
            b"1\\\\title=Pandora Behaviour Engine\r\n"
            b"1\\\\binary=Z:/stale/Pandora.exe\r\n"
        )
        with patch("mo2_executable_registration.detect_mo2_processes",
                   return_value={"ok": True, "processes": []}):
            result = remove_mo2_executable(
                self.instance, self.prefix,
                title="Pandora Behaviour Engine", binary="",
            )
        self.assertTrue(result["ok"], result.get("message"))
        raw = self.ini.read_bytes()
        self.assertIn(b"[customExecutables]\r\n", raw)
        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(raw.decode("utf-8"))
        self.assertEqual(parser["customExecutables"].get("size"), "0")


if __name__ == "__main__":
    unittest.main()
