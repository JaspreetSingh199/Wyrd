"""Regression tests for safe Skyrim registry verification and Proton mappings."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import steam_drive_mapping
import steam_game_registry
from steam_prefix import steam_compat_prefix


class SteamDriveMappingRegressionTests(unittest.TestCase):
    def test_specific_steam_library_mapping_wins_over_z_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            steam = root / "Steam"
            library = root / "Library"
            game = library / "steamapps/common/Skyrim Special Edition"
            prefix = steam_compat_prefix(steam)
            dosdevices = prefix / "pfx/dosdevices"
            game.mkdir(parents=True)
            dosdevices.mkdir(parents=True)
            (game / "SkyrimSE.exe").write_bytes(b"fixture")
            steamapps = library / "steamapps"
            steamapps.mkdir(parents=True, exist_ok=True)
            manifest = steamapps / "appmanifest_489830.acf"
            manifest.write_text(
                '"AppState" { "appid" "489830" "installdir" "Skyrim Special Edition" }',
                encoding="utf-8",
            )
            (dosdevices / "s:").symlink_to(library, target_is_directory=True)
            (dosdevices / "z:").symlink_to(Path("/"), target_is_directory=True)

            with (
                patch.object(steam_drive_mapping, "steam_libraries", return_value=[steamapps]),
                patch.object(steam_drive_mapping, "_resolve_windows_path", return_value=game),
            ):
                result = steam_drive_mapping.discover_wine_game_path(prefix, game, steam)

            self.assertTrue(result["ok"], result)
            self.assertEqual(result["drive"], "S:")
            self.assertEqual(
                result["windows_game_path"],
                r"S:\steamapps\common\Skyrim Special Edition",
            )


class SkyrimRegistryAliasRegressionTests(unittest.TestCase):
    def _fixture(self, root: Path):
        steam = root / "Steam"
        game = steam / "steamapps/common/Skyrim Special Edition"
        game.mkdir(parents=True)
        (game / "SkyrimSE.exe").write_bytes(b"fixture")
        prefix = steam_compat_prefix(steam)
        pfx = prefix / "pfx"
        pfx.mkdir(parents=True)
        system_reg = pfx / "system.reg"
        system_reg.write_text("registry fixture", encoding="utf-8")
        proton = root / "Proton"
        proton.mkdir()
        (proton / "proton").write_text("#!/bin/sh\n", encoding="utf-8")
        return steam, game, prefix, proton, system_reg

    def test_existing_s_drive_registry_path_is_valid_when_new_mapping_is_z(self):
        with tempfile.TemporaryDirectory() as tmp:
            steam, game, prefix, proton, _system_reg = self._fixture(Path(tmp))
            existing = r"S:\steamapps\common\Skyrim Special Edition" + "\\"
            generated = r"Z:\home\user\Steam\steamapps\common\Skyrim Special Edition"
            with (
                patch.object(steam_game_registry, "_resolve_windows_path", return_value=game) as resolve,
                patch.object(steam_game_registry, "_read_installed_path", return_value=existing),
            ):
                result = steam_game_registry.configure_skyrim_se_registry(
                    prefix, game, steam, proton, generated,
                )

            self.assertTrue(result["ok"], result)
            self.assertTrue(result["already_configured"])
            self.assertEqual(resolve.call_count, 2)

    def test_registry_refresh_never_repairs_missing_or_mismatched_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            steam, game, prefix, proton, _system_reg = self._fixture(Path(tmp))
            generated = r"S:\steamapps\common\Skyrim Special Edition"
            with (
                patch.object(steam_game_registry, "_resolve_windows_path", return_value=game),
                patch.object(steam_game_registry, "_read_installed_path", return_value=None),
                patch.object(steam_game_registry.subprocess, "run") as run,
            ):
                result = steam_game_registry.configure_skyrim_se_registry(
                    prefix, game, steam, proton, generated,
                )

            self.assertFalse(result["ok"])
            self.assertIn("did not start Proton", result["message"])
            run.assert_not_called()

    def test_modded_skyrim_mo2_launch_checks_registry_before_starting_mo2(self):
        import inspect
        from launch_workflow import LaunchWorkflowMixin

        source = inspect.getsource(LaunchWorkflowMixin._poll_steam_before_modded_launch)
        self.assertIn("self.ensure_skyrim_registry(", source)
        self.assertIn("on_success=lambda launch=pending", source)
        self.assertLess(
            source.index("self.ensure_skyrim_registry("),
            source.index("self._start_modded_skyrim_after_steam("),
        )

    def test_environment_readiness_does_not_start_registry_repair_worker(self):
        from environment_workflow import EnvironmentWorkflowMixin
        import inspect

        source = inspect.getsource(EnvironmentWorkflowMixin.ensure_skyrim_registry)
        self.assertIn("QMessageBox.question(", source)
        self.assertIn('"Fix Skyrim\'s game location?"', source)
        self.assertIn("Would you like Wyrd to fix this now?", source)
        self.assertIn("StandardButton.Yes | QMessageBox.StandardButton.No", source)
        self.assertIn("if answer != QMessageBox.StandardButton.Yes:", source)
        self.assertIn("self.repair_skyrim_registry(on_success, confirmed=True)", source)
        repair_source = inspect.getsource(EnvironmentWorkflowMixin.repair_skyrim_registry)
        self.assertIn("if not confirmed:", repair_source)
        self.assertIn("_SkyrimRegistryRepairWorker(", repair_source)


if __name__ == "__main__":
    unittest.main()
