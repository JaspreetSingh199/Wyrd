"""Tests for the standalone Skyrim registry diagnostic trace."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import diagnose_skyrim_registry as diagnostic


class RegistryDiagnosticScriptTests(unittest.TestCase):
    def test_system_registry_capture_finds_late_bethesda_section_and_lowercase_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = Path(tmp) / "system.reg"
            expected = r"Z:\home\user\Skyrim Special Edition" + "\\"
            escaped = expected.replace("\\", "\\\\")
            install_path = expected.rstrip("\\")
            escaped_install_path = install_path.replace("\\", "\\\\")
            registry.write_text(
                "[Software\\\\Unrelated\\\\LargeSection]\n"
                '"Padding="' + ("x" * 300000) + '"\n'
                "[HKEY_LOCAL_MACHINE\\\\SOFTWARE\\\\WOW6432Node\\\\Bethesda Softworks\\\\Skyrim Special Edition]\n"
                f'"Install path"="{escaped_install_path}"\n'
                f'"installed path"="{escaped}"\n'
                "\n[Software\\\\OtherVendor\\\\OtherGame]\n"
                '"Private Setting"="must not be captured"\n',
                encoding="utf-8",
            )

            captured = diagnostic._target_registry_section(registry)

            self.assertTrue(captured["target_section_found"])
            self.assertEqual(captured["parsed_installed_path"], expected)
            self.assertIn("installed path", captured["target_section_excerpt"])
            self.assertNotIn("Private Setting", captured["target_section_excerpt"])


    def test_read_only_export_is_only_ok_when_expected_value_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            expected = r"Z:\home\user\Skyrim Special Edition" + "\\"
            escaped = expected.replace("\\", "\\\\")
            install_path = expected.rstrip("\\")
            escaped_install_path = install_path.replace("\\", "\\\\")
            exported_text = (
                "Windows Registry Editor Version 5.00\n"
                "[HKEY_LOCAL_MACHINE\\SOFTWARE\\WOW6432Node\\Bethesda Softworks\\Skyrim Special Edition]\n"
                f'"Install path"="{escaped_install_path}"\n'
                f'"installed path"="{escaped}"\n'
            )

            def fake_run(command, **_kwargs):
                Path(command[4]).write_text(exported_text, encoding="utf-8")
                return subprocess.CompletedProcess(command, 0, "", "")

            context = {
                "proton": root / "Proton",
                "steam": root / "Steam",
                "prefix": root / "prefix",
                "mapping": {"windows_game_path": expected.rstrip("\\")},
            }
            report = {"subprocess_calls": []}
            with (
                patch.object(diagnostic, "_runtime_environment", return_value={}),
                patch.object(diagnostic.subprocess, "run", side_effect=fake_run),
            ):
                diagnostic._run_read_only_export(context, report)

            self.assertEqual(report["read_only_live_export"]["return_code"], 0)
            self.assertTrue(report["read_only_live_export"]["matches_expected_path"])
            self.assertEqual(
                report["read_only_live_export"]["exported_installed_path"], expected
            )

    def test_subprocess_tracer_records_import_and_export_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            import_file = root / "import.reg"
            export_file = root / "export.reg"
            import_file.write_text(
                "Windows Registry Editor Version 5.00\n"
                "[HKEY_LOCAL_MACHINE\\SOFTWARE\\WOW6432Node\\Bethesda Softworks\\Skyrim Special Edition]\n"
                '"Installed Path"="Z:\\\\home\\\\user\\\\Skyrim Special Edition\\\\"\n',
                encoding="utf-8",
            )
            exported_text = (
                "Windows Registry Editor Version 5.00\n"
                "[HKEY_LOCAL_MACHINE\\SOFTWARE\\WOW6432Node\\Bethesda Softworks\\Skyrim Special Edition]\n"
                '"Installed Path"="Z:\\\\home\\\\user\\\\Skyrim Special Edition\\\\"\n'
            )

            def fake_run(command, **_kwargs):
                if "/E" in command:
                    Path(command[4]).write_text(exported_text, encoding="utf-8")
                return subprocess.CompletedProcess(command, 0, "stdout fixture", "stderr fixture")

            events: list[dict] = []
            with patch.object(diagnostic.subprocess, "run", side_effect=fake_run):
                with diagnostic._command_tracer(events):
                    diagnostic.subprocess.run([
                        "/runtime/proton", "run", "regedit", "/S", str(import_file),
                    ], cwd=str(root), env={"STEAM_COMPAT_DATA_PATH": "/prefix"},
                       capture_output=True, text=True, timeout=120, check=False)
                    diagnostic.subprocess.run([
                        "/runtime/proton", "run", "regedit", "/E",
                        str(export_file), diagnostic.REGISTRY_KEY,
                    ], cwd=str(root), env={"STEAM_COMPAT_DATA_PATH": "/prefix"},
                       capture_output=True, text=True, timeout=120, check=False)

            self.assertEqual([item["operation"] for item in events],
                             ["registry_import", "registry_export"])
            self.assertIn('"Installed Path"', events[0]["import_file_before"]["text"])
            self.assertEqual(events[0]["return_code"], 0)
            self.assertEqual(events[1]["return_code"], 0)
            self.assertEqual(
                events[1]["exported_installed_path"],
                "Z:\\home\\user\\Skyrim Special Edition\\",
            )
            self.assertEqual(
                events[1]["environment"]["STEAM_COMPAT_DATA_PATH"], "/prefix"
            )


if __name__ == "__main__":
    unittest.main()
