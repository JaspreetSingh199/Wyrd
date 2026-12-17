from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import wine_theme


_THEME = Path(__file__).resolve().parents[1] / "assets" / "wine-themes" / "wyrd-nordic-brass.theme"


class WineThemeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.prefix = self.root / "compatdata" / "489830"
        self.pfx = self.prefix / "pfx"
        self.pfx.mkdir(parents=True)
        (self.pfx / "user.reg").write_text("WINE REGISTRY Version 2\n", encoding="utf-8")
        self.steam = self.root / "steam"
        self.steam.mkdir()
        self.proton = self.root / "proton"
        self.proton.mkdir()
        launcher = self.proton / "proton"
        launcher.write_text("#!/bin/sh\n", encoding="utf-8")
        launcher.chmod(0o755)

    def tearDown(self):
        self.temp.cleanup()

    def _prefix_patch(self):
        return patch.object(wine_theme, "steam_compat_prefix", return_value=self.prefix)

    def test_open_winecfg_uses_selected_proton_and_existing_prefix(self):
        with (
            self._prefix_patch(),
            patch.object(wine_theme, "_runtime_environment", return_value={}) as runtime_env,
            patch.object(wine_theme.subprocess, "Popen") as popen,
        ):
            popen.return_value.pid = 4321
            result = wine_theme.open_proton_winecfg(self.prefix, self.steam, self.proton)

        self.assertTrue(result["ok"], result)
        self.assertEqual(result["pid"], 4321)
        args, kwargs = popen.call_args
        self.assertEqual(args[0], [str(self.proton / "proton"), "runinprefix", "winecfg"])
        self.assertEqual(kwargs["cwd"], str(self.steam))
        self.assertEqual(kwargs["env"]["STEAM_COMPAT_DATA_PATH"], str(self.prefix))
        runtime_env.assert_called_once()

    def test_open_winecfg_refuses_wrong_prefix_without_launching(self):
        other = self.root / "not-skyrim"
        other.mkdir()
        with self._prefix_patch(), patch.object(wine_theme.subprocess, "Popen") as popen:
            result = wine_theme.open_proton_winecfg(other, self.steam, self.proton)
        self.assertFalse(result["ok"])
        popen.assert_not_called()

    def test_theme_palette_is_complete_and_rgb_values_are_valid(self):
        colors = wine_theme._parse_theme(_THEME)
        self.assertGreaterEqual(len(colors), 20)
        self.assertEqual(colors["Window"], "16 25 31")
        self.assertEqual(colors["Hilight"], "128 100 67")

    def test_install_copies_theme_into_selected_prefix(self):
        with self._prefix_patch():
            result = wine_theme.install_wyrd_theme(self.prefix, self.steam, _THEME)
        self.assertTrue(result["ok"], result)
        installed = Path(result["path"])
        self.assertEqual(installed.read_bytes(), _THEME.read_bytes())
        self.assertEqual(installed.parent, self.pfx / "drive_c/windows/resources/themes/Wyrd")

    def test_install_does_not_overwrite_an_unrelated_existing_file(self):
        target = self.pfx / "drive_c/windows/resources/themes/Wyrd/wyrd-nordic-brass.theme"
        target.parent.mkdir(parents=True)
        target.write_text("user-owned theme", encoding="utf-8")
        with self._prefix_patch():
            result = wine_theme.install_wyrd_theme(self.prefix, self.steam, _THEME)
        self.assertFalse(result["ok"])
        self.assertEqual(target.read_text(encoding="utf-8"), "user-owned theme")

    def test_install_refuses_a_symlinked_theme_destination(self):
        target = self.pfx / "drive_c"
        target.symlink_to(self.root, target_is_directory=True)
        with self._prefix_patch():
            result = wine_theme.install_wyrd_theme(self.prefix, self.steam, _THEME)
        self.assertFalse(result["ok"])

    def test_theme_operation_refuses_a_different_compatdata_prefix(self):
        other = self.root / "other-prefix"
        other.mkdir()
        with self._prefix_patch():
            result = wine_theme.install_wyrd_theme(other, self.steam, _THEME)
        self.assertFalse(result["ok"])
        self.assertFalse((self.pfx / "drive_c").exists())

    def test_set_backs_up_registry_and_verifies_live_export(self):
        colors = wine_theme._parse_theme(_THEME)
        before = (self.pfx / "user.reg").read_bytes()

        def fake_run(args, **kwargs):
            if "query" in args:
                output = "\n".join(f"{key}    REG_SZ    {value}" for key, value in colors.items())
                return type("Completed", (), {"returncode": 0, "stdout": output, "stderr": ""})()
            if "/E" in args:
                export = Path(args[args.index("/E") + 1])
                lines = [
                    "Windows Registry Editor Version 5.00",
                    "",
                    r"[HKEY_CURRENT_USER\Control Panel\Colors]",
                ]
                lines.extend(f'"{key}"="{value}"' for key, value in colors.items())
                export.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return type("Completed", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        with self._prefix_patch(), \
             patch.object(wine_theme, "_runtime_environment", return_value={}), \
             patch.object(wine_theme.subprocess, "run", side_effect=fake_run):
            result = wine_theme.set_wyrd_theme(self.prefix, self.steam, self.proton, _THEME)

        self.assertTrue(result["ok"], result)
        self.assertEqual(Path(result["backup"]).read_bytes(), before)
        self.assertEqual((self.pfx / "user.reg").read_bytes(), before)

    def test_set_decorations_only_applies_and_verifies_title_frame_colors(self):
        colors = wine_theme._parse_theme(_THEME)
        decoration_keys = {
            "ActiveBorder", "ActiveTitle", "GradientActiveTitle",
            "GradientInactiveTitle", "InactiveBorder", "InactiveTitle",
            "InactiveTitleText", "TitleText", "WindowFrame",
        }
        before = (self.pfx / "user.reg").read_bytes()
        calls = []

        def fake_run(args, **kwargs):
            calls.append(args)
            if "query" in args:
                output = "\n".join(
                    f"{key}    REG_SZ    {colors[key]}" for key in sorted(decoration_keys)
                )
                return type("Completed", (), {"returncode": 0, "stdout": output, "stderr": ""})()
            if "/E" in args:
                export = Path(args[args.index("/E") + 1])
                lines = [
                    "Windows Registry Editor Version 5.00",
                    "",
                    r"[HKEY_CURRENT_USER\Control Panel\Colors]",
                ]
                lines.extend(f'"{key}"="{colors[key]}"' for key in sorted(decoration_keys))
                export.write_bytes(("\n".join(lines) + "\n").encode("utf-16"))
            return type("Completed", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        with (
            self._prefix_patch(),
            patch.object(wine_theme, "_runtime_environment", return_value={}),
            patch.object(wine_theme.subprocess, "run", side_effect=fake_run),
        ):
            result = wine_theme.set_wyrd_theme(
                self.prefix, self.steam, self.proton, _THEME, decoration_only=True
            )

        self.assertTrue(result["ok"], result)
        self.assertEqual(Path(result["backup"]).read_bytes(), before)
        add_calls = [call for call in calls if "add" in call]
        self.assertEqual(len(add_calls), len(decoration_keys))
        self.assertTrue(all("runinprefix" in call for call in add_calls))
        self.assertFalse(any("/S" in call for call in calls))
        self.assertEqual((self.pfx / "user.reg").read_bytes(), before)

    def test_color_export_parser_accepts_utf16_without_bom_and_hku_alias(self):
        colors = wine_theme._parse_theme(_THEME)
        payload = (
            "Windows Registry Editor Version 5.00\n"
            "[HKEY_USERS\\S-1-5-21-123\\Control Panel\\Colors]\n"
            + f'"ActiveTitle"="{colors["ActiveTitle"]}"\n'
            + f'"InactiveTitle"="{colors["InactiveTitle"]}"\n'
        ).encode("utf-16-le")
        export = self.root / "colors.reg"
        export.write_bytes(payload)

        actual = wine_theme._read_exported_colors(export)

        self.assertEqual(actual["ActiveTitle"], colors["ActiveTitle"])
        self.assertEqual(actual["InactiveTitle"], colors["InactiveTitle"])

    def test_decoration_export_is_verified_when_encoded_as_utf16(self):
        colors = wine_theme._parse_theme(_THEME)
        keys = {"ActiveBorder", "ActiveTitle", "GradientActiveTitle", "GradientInactiveTitle",
                "InactiveBorder", "InactiveTitle", "InactiveTitleText", "TitleText", "WindowFrame"}
        before = (self.pfx / "user.reg").read_bytes()
        calls = []

        def fake_run(args, **kwargs):
            calls.append(args)
            if "query" in args:
                output = "\n".join(f"{key}    REG_SZ    {colors[key]}" for key in keys)
                return type("Completed", (), {"returncode": 0, "stdout": output, "stderr": ""})()
            if "/E" in args:
                export = Path(args[args.index("/E") + 1])
                lines = ["Windows Registry Editor Version 5.00", "",
                         r"[HKEY_CURRENT_USER\Control Panel\Colors]"]
                lines.extend(f'"{key}"="{colors[key]}"' for key in keys)
                export.write_bytes(("\n".join(lines) + "\n").encode("utf-16"))
            return type("Completed", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        with (
            self._prefix_patch(),
            patch.object(wine_theme, "_runtime_environment", return_value={}),
            patch.object(wine_theme.subprocess, "run", side_effect=fake_run),
        ):
            result = wine_theme.set_wyrd_theme(
                self.prefix, self.steam, self.proton, _THEME, decoration_only=True
            )

        self.assertTrue(result["ok"], result)
        self.assertTrue(any("reg.exe" in call and "add" in call for call in calls))
        self.assertEqual((self.pfx / "user.reg").read_bytes(), before)

    def test_set_decorations_only_uses_reg_add_for_each_color(self):
        colors = wine_theme._parse_theme(_THEME)
        decoration_keys = {
            "ActiveBorder", "ActiveTitle", "GradientActiveTitle",
            "GradientInactiveTitle", "InactiveBorder", "InactiveTitle",
            "InactiveTitleText", "TitleText", "WindowFrame",
        }
        before = (self.pfx / "user.reg").read_bytes()
        calls = []

        def fake_run(args, **kwargs):
            if "query" in args:
                output = "\n".join(f"{key}    REG_SZ    {colors[key]}" for key in sorted(decoration_keys))
                return type("Completed", (), {"returncode": 0, "stdout": output, "stderr": ""})()
            if "add" in args:
                calls.append(args)
            if "/E" in args:
                export = Path(args[args.index("/E") + 1])
                lines = [
                    "Windows Registry Editor Version 5.00",
                    "",
                    r"[HKEY_CURRENT_USER\Control Panel\Colors]",
                ]
                lines.extend(f'"{key}"="{colors[key]}"' for key in sorted(decoration_keys))
                export.write_bytes(("\n".join(lines) + "\n").encode("utf-16"))
            return type("Completed", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        with (
            self._prefix_patch(),
            patch.object(wine_theme, "_runtime_environment", return_value={}),
            patch.object(wine_theme.subprocess, "run", side_effect=fake_run),
        ):
            result = wine_theme.set_wyrd_theme(
                self.prefix, self.steam, self.proton, _THEME, decoration_only=True
            )

        self.assertTrue(result["ok"], result)
        self.assertEqual(len(calls), len(decoration_keys))
        self.assertTrue(all("add" in call for call in calls))
        self.assertTrue(all("runinprefix" in call for call in calls))
        self.assertTrue(all(r"HKCU\Control Panel\Colors" in call for call in calls))
        self.assertEqual((self.pfx / "user.reg").read_bytes(), before)

    def test_set_decorations_queries_registry_after_reg_add(self):
        colors = wine_theme._parse_theme(_THEME)
        decoration_keys = {
            "ActiveBorder", "ActiveTitle", "GradientActiveTitle",
            "GradientInactiveTitle", "InactiveBorder", "InactiveTitle",
            "InactiveTitleText", "TitleText", "WindowFrame",
        }
        before = (self.pfx / "user.reg").read_bytes()
        calls = []

        def fake_run(args, **kwargs):
            calls.append(args)
            if "query" in args:
                lines = [r"HKEY_CURRENT_USER\Control Panel\Colors"]
                lines.extend(f"{key}    REG_SZ    {colors[key]}" for key in sorted(decoration_keys))
                return type("Completed", (), {
                    "returncode": 0, "stdout": "\n".join(lines), "stderr": ""
                })()
            if "/E" in args:
                export = Path(args[args.index("/E") + 1])
                lines = ["Windows Registry Editor Version 5.00", "",
                         r"[HKEY_CURRENT_USER\Control Panel\Colors]"]
                lines.extend(f'"{key}"="{colors[key]}"' for key in sorted(decoration_keys))
                export.write_bytes(("\n".join(lines) + "\n").encode("utf-16"))
            return type("Completed", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        with (
            self._prefix_patch(),
            patch.object(wine_theme, "_runtime_environment", return_value={}),
            patch.object(wine_theme.subprocess, "run", side_effect=fake_run),
        ):
            result = wine_theme.set_wyrd_theme(
                self.prefix, self.steam, self.proton, _THEME, decoration_only=True
            )

        self.assertTrue(result["ok"], result)
        self.assertTrue(any("query" in call for call in calls))
        self.assertEqual((self.pfx / "user.reg").read_bytes(), before)

    def test_revert_ignores_restored_marker_files_and_rejects_invalid_registry(self):
        valid = self.pfx / "user.reg.wyrd-theme-backup-20261215T195429544832Z"
        # A standalone restored marker must be ignored, while the valid backup
        # remains unmarked and therefore eligible for restoration.
        marker = self.pfx / "user.reg.wyrd-theme-backup-20261214T100140789248Z.restored"
        invalid_newer = self.pfx / "user.reg.wyrd-theme-backup-20261216T103808621848Z"
        valid.write_bytes(b"WINE REGISTRY Version 2\n;; valid registry\n")
        marker.write_text("20261216T100140789248Z", encoding="ascii")
        invalid_newer.write_text("20261216T102737072792Z", encoding="ascii")
        live = self.pfx / "user.reg"
        live.write_text("20261216T103858799828Z", encoding="ascii")

        with self._prefix_patch():
            result = wine_theme.revert_wyrd_theme(self.prefix, self.steam)

        self.assertTrue(result["ok"], result)
        self.assertEqual(live.read_bytes(), valid.read_bytes())
        self.assertTrue(marker.exists())
        self.assertEqual(invalid_newer.read_text(encoding="ascii"), "20261216T102737072792Z")
        self.assertTrue(Path(result["backup"]).exists())

    def test_revert_refuses_when_only_marker_or_invalid_files_exist(self):
        live = self.pfx / "user.reg"
        original = b"leave current bytes alone\\n"
        live.write_bytes(original)
        marker = self.pfx / "user.reg.wyrd-theme-backup-20261216T103808621848Z.restored"
        marker.write_text("timestamp", encoding="ascii")
        invalid = self.pfx / "user.reg.wyrd-theme-backup-20261216T103808621848Z"
        invalid.write_text("timestamp", encoding="ascii")

        result = wine_theme.revert_wyrd_theme(self.prefix, self.steam)

        self.assertFalse(result["ok"])
        self.assertEqual(live.read_bytes(), original)

    def test_revert_mo2_font_fix_restores_only_valid_font_backup(self):
        live = self.pfx / "user.reg"
        original = b"WINE REGISTRY Version 2\n;; before font fix\n"
        live.write_bytes(b"WINE REGISTRY Version 2\n;; after font fix\n")
        backup = self.pfx / "user.reg.wyrd-mo2-appearance-backup-20261216T120000Z"
        backup.write_bytes(original)

        with self._prefix_patch():
            result = wine_theme.revert_mo2_wine_appearance(self.prefix, self.steam)

        self.assertTrue(result["ok"], result)
        self.assertEqual(live.read_bytes(), original)
        self.assertTrue(Path(result["backup"]).exists())
        self.assertTrue(Path(str(backup) + ".restored").exists())

    def test_revert_mo2_font_fix_refuses_invalid_backup_without_changing_live_registry(self):
        live = self.pfx / "user.reg"
        original = live.read_bytes()
        invalid = self.pfx / "user.reg.wyrd-mo2-appearance-backup-20261216T120000Z"
        invalid.write_text("timestamp marker, not a Wine registry", encoding="ascii")

        result = wine_theme.revert_mo2_wine_appearance(self.prefix, self.steam)

        self.assertFalse(result["ok"])
        self.assertEqual(live.read_bytes(), original)
        self.assertFalse(Path(str(invalid) + ".restored").exists())

    def test_registry_helper_operations_use_runinprefix_not_game_run(self):
        colors = wine_theme._parse_theme(_THEME)
        decoration_keys = {
            "ActiveBorder", "ActiveTitle", "GradientActiveTitle",
            "GradientInactiveTitle", "InactiveBorder", "InactiveTitle",
            "InactiveTitleText", "TitleText", "WindowFrame",
        }
        calls = []

        def fake_run(args, **kwargs):
            calls.append(args)
            if "query" in args:
                lines = [r"HKEY_CURRENT_USER\Control Panel\Colors"]
                lines.extend(f"{key}    REG_SZ    {colors[key]}" for key in sorted(decoration_keys))
                return type("Completed", (), {"returncode": 0, "stdout": "\n".join(lines), "stderr": ""})()
            if "/E" in args:
                export = Path(args[args.index("/E") + 1])
                lines = ["Windows Registry Editor Version 5.00", "",
                         r"[HKEY_CURRENT_USER\Control Panel\Colors]"]
                lines.extend(f'"{key}"="{colors[key]}"' for key in sorted(decoration_keys))
                export.write_bytes(("\n".join(lines) + "\n").encode("utf-16"))
            return type("Completed", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        with (
            self._prefix_patch(),
            patch.object(wine_theme, "_runtime_environment", return_value={}),
            patch.object(wine_theme.subprocess, "run", side_effect=fake_run),
        ):
            result = wine_theme.set_wyrd_theme(
                self.prefix, self.steam, self.proton, _THEME, decoration_only=True
            )

        self.assertTrue(result["ok"], result)
        self.assertTrue(calls)
        self.assertTrue(all(call[1] == "runinprefix" for call in calls))

    def test_set_refuses_missing_registry_without_creating_backup(self):
        (self.pfx / "user.reg").unlink()
        with self._prefix_patch():
            result = wine_theme.set_wyrd_theme(self.prefix, self.steam, self.proton, _THEME)
        self.assertFalse(result["ok"])
        self.assertEqual(list(self.pfx.glob("user.reg.wyrd-theme-backup-*")), [])

    def test_mo2_appearance_uses_prefix_wide_font_and_caption_settings(self):
        before = (self.pfx / "user.reg").read_bytes()
        imported_text = {}

        def fake_run(args, **kwargs):
            if "/S" in args:
                imported_text["value"] = Path(args[-1]).read_text(encoding="utf-8")
            if "/E" in args:
                export = Path(args[args.index("/E") + 1])
                export.write_bytes(
                    (
                        "Windows Registry Editor Version 5.00\n"
                        "[HKEY_LOCAL_MACHINE\\Software\\Microsoft\\Windows NT\\CurrentVersion\\FontSubstitutes]\n"
                        '"MS Shell Dlg 2"="Noto Sans"\n'
                    ).encode("utf-16")
                )
            return type("Completed", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        with (
            self._prefix_patch(),
            patch.object(wine_theme, "_runtime_environment", return_value={}),
            patch.object(wine_theme.subprocess, "run", side_effect=fake_run),
        ):
            result = wine_theme.apply_mo2_wine_appearance(self.prefix, self.steam, self.proton)

        self.assertTrue(result["ok"], result)
        self.assertEqual(Path(result["backup"]).read_bytes(), before)
        self.assertIn(r"[HKEY_CURRENT_USER\Control Panel\Desktop\WindowMetrics]", imported_text["value"])
        self.assertIn(r'"CaptionHeight"="-300"', imported_text["value"])
        self.assertIn(r'"CaptionWidth"="-300"', imported_text["value"])
        self.assertIn("HKEY_LOCAL_MACHINE", imported_text["value"])
        self.assertIn("FontSubstitutes", imported_text["value"])
        self.assertIn(r'"MS Shell Dlg 2"="Noto Sans"', imported_text["value"])
        self.assertNotIn(r'"MS Shell Dlg"="Noto Sans"', imported_text["value"])


if __name__ == "__main__":
    unittest.main()
