"""Regression tests for ENB's virtual launch-selection model."""
from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import enb_manager
from enb_manager import apply_enb_package, import_enb_archive
from enb_selection import (
    EnbSelectionError,
    assert_no_legacy_physical_enb,
    disable_enb_for_launch,
    inspect_enb_launch_selection,
    load_enb_launch_selection,
    remove_enb_launch_package,
    set_enb_launch_package,
)


class EnbSelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.game = self.root / "Skyrim Special Edition"
        self.game.mkdir()
        (self.game / "SkyrimSE.exe").write_bytes(b"fixture Skyrim executable")
        self.data = self.root / "wyrd-data"
        patcher = patch.object(enb_manager, "managed_paths", return_value={"root": self.data})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _archive(self, name: str, entries: dict[str, bytes]) -> Path:
        archive = self.root / name
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as handle:
            for path, content in entries.items():
                handle.writestr(path, content)
        return archive

    def _import(self, kind: str, name: str) -> str:
        if kind == "binaries":
            entries = {
                f"{name}/d3d11.dll": b"wrapper",
                f"{name}/d3dcompiler_46e.dll": b"compiler",
            }
        else:
            entries = {
                f"{name}/enbseries.ini": b"[GLOBAL]\n",
                f"{name}/enblocal.ini": b"[PROXY]\n",
                f"{name}/enbseries/effect.fx": b"effect",
            }
        archive = self._archive(f"{name}.zip", entries)
        result = import_enb_archive(self.game, archive, kind, display_name=name)
        self.assertTrue(result["ok"], result)
        return result["package_id"]

    def test_imported_packages_are_inactive_until_explicitly_selected(self):
        binary_id = self._import("binaries", "ENB Wrapper 0.505")
        setup_id = self._import("setups", "NVT Full Quality")

        state = inspect_enb_launch_selection(self.game)

        self.assertTrue(state["ok"], state)
        self.assertFalse(state["enabled"])
        self.assertIsNone(state["binary_package_id"])
        self.assertIsNone(state["setup_package_id"])
        self.assertFalse((self.game / "d3d11.dll").exists())
        self.assertFalse((self.game / "enbseries.ini").exists())
        self.assertTrue(enb_manager._package_path("binaries", binary_id).is_dir())
        self.assertTrue(enb_manager._package_path("setups", setup_id).is_dir())

    def test_binary_and_preset_selection_are_saved_together_without_game_writes(self):
        binary_id = self._import("binaries", "ENB Wrapper")
        setup_id = self._import("setups", "NVT Preset")
        physical_before = {
            path.relative_to(self.game).as_posix(): path.read_bytes()
            for path in self.game.rglob("*") if path.is_file()
        }

        set_enb_launch_package(self.game, "binaries", binary_id)
        set_enb_launch_package(self.game, "setups", setup_id)
        state = load_enb_launch_selection(self.game)

        self.assertTrue(state["enabled"])
        self.assertEqual(state["binary_package_id"], binary_id)
        self.assertEqual(state["setup_package_id"], setup_id)
        physical_after = {
            path.relative_to(self.game).as_posix(): path.read_bytes()
            for path in self.game.rglob("*") if path.is_file()
        }
        self.assertEqual(physical_after, physical_before)
        record_path = Path(state["state_record_path"])
        self.assertEqual(record_path.name, "selection.json")
        self.assertTrue(record_path.is_file())

    def test_selecting_a_new_preset_preserves_the_selected_wrapper(self):
        binary_id = self._import("binaries", "Wrapper")
        first_setup = self._import("setups", "Preset One")
        second_setup = self._import("setups", "Preset Two")
        set_enb_launch_package(self.game, "binaries", binary_id)
        set_enb_launch_package(self.game, "setups", first_setup)

        set_enb_launch_package(self.game, "setups", second_setup)

        state = load_enb_launch_selection(self.game)
        self.assertEqual(state["binary_package_id"], binary_id)
        self.assertEqual(state["setup_package_id"], second_setup)

    def test_clearing_one_launch_slot_preserves_the_other(self):
        binary_id = self._import("binaries", "Wrapper")
        setup_id = self._import("setups", "Preset")
        set_enb_launch_package(self.game, "binaries", binary_id)
        set_enb_launch_package(self.game, "setups", setup_id)

        cleared = set_enb_launch_package(self.game, "binaries", None)

        self.assertTrue(cleared["ok"])
        state = load_enb_launch_selection(self.game)
        self.assertTrue(state["enabled"])
        self.assertIsNone(state["binary_package_id"])
        self.assertEqual(state["setup_package_id"], setup_id)

    def test_disabling_enb_clears_both_launch_selections_but_keeps_library(self):
        binary_id = self._import("binaries", "Wrapper")
        setup_id = self._import("setups", "Preset")
        set_enb_launch_package(self.game, "binaries", binary_id)
        set_enb_launch_package(self.game, "setups", setup_id)

        disabled = disable_enb_for_launch(self.game)

        self.assertTrue(disabled["ok"])
        state = load_enb_launch_selection(self.game)
        self.assertFalse(state["enabled"])
        self.assertIsNone(state["binary_package_id"])
        self.assertIsNone(state["setup_package_id"])
        self.assertTrue(enb_manager._package_path("binaries", binary_id).is_dir())
        self.assertTrue(enb_manager._package_path("setups", setup_id).is_dir())

    def test_disable_remains_available_when_selected_package_is_tampered(self):
        package_id = self._import("setups", "Preset")
        set_enb_launch_package(self.game, "setups", package_id)
        payload = enb_manager._package_path("setups", package_id) / "payload/enbseries.ini"
        payload.write_bytes(b"tampered")

        inspection = inspect_enb_launch_selection(self.game)

        self.assertFalse(inspection["ok"])
        self.assertTrue(inspection["can_disable"])
        disabled = disable_enb_for_launch(self.game)
        self.assertTrue(disabled["ok"])
        state = load_enb_launch_selection(self.game)
        self.assertFalse(state["enabled"])
        self.assertTrue(enb_manager._package_path("setups", package_id).is_dir())

    def test_selection_rejects_missing_or_tampered_package(self):
        package_id = self._import("setups", "Preset")
        payload = enb_manager._package_path("setups", package_id) / "payload/enbseries.ini"
        payload.write_bytes(b"tampered")
        with self.assertRaisesRegex(EnbSelectionError, "could not be verified"):
            set_enb_launch_package(self.game, "setups", package_id)

    def test_all_missing_legacy_physical_state_is_ignored_and_preserved(self):
        package_id = self._import("setups", "Legacy Preset")
        apply_enb_package(self.game, "setups", package_id)
        legacy_path = enb_manager._active_path(self.game, "setups")
        active_record = enb_manager._read_active_record(self.game, "setups")
        for relative in active_record["files"]:
            (self.game / relative).unlink()

        state = inspect_enb_launch_selection(self.game)

        self.assertTrue(state["ok"], state)
        self.assertFalse(state["enabled"])
        self.assertEqual(state["legacy"]["setups"]["status"], "stale_missing")
        self.assertTrue(legacy_path.is_file())
        self.assertTrue(enb_manager._package_path("setups", package_id).is_dir())

    def test_base_only_direct_launch_guard_accepts_absent_legacy_files(self):
        package_id = self._import("setups", "Legacy Preset")
        apply_enb_package(self.game, "setups", package_id)
        legacy = enb_manager._read_active_record(self.game, "setups")
        for relative in legacy["files"]:
            (self.game / relative).unlink()

        result = assert_no_legacy_physical_enb(self.game)

        self.assertTrue(result["ok"])
        self.assertTrue(enb_manager._active_path(self.game, "setups").is_file())

    def test_base_only_direct_launch_guard_refuses_manual_physical_enb(self):
        (self.game / "d3d11.dll").write_bytes(b"manual wrapper")

        with self.assertRaisesRegex(EnbSelectionError, "already present in the physical Skyrim folder"):
            assert_no_legacy_physical_enb(self.game)

    def test_empty_legacy_enbseries_directory_does_not_block_virtual_selection(self):
        package_id = self._import("setups", "Preset")
        (self.game / "enbseries").mkdir()

        selected = set_enb_launch_package(self.game, "setups", package_id)

        self.assertTrue(selected["ok"])
        self.assertEqual(
            load_enb_launch_selection(self.game)["setup_package_id"],
            package_id,
        )

    def test_manual_enb_files_block_even_when_virtual_enb_is_disabled(self):
        existing = self.game / "enblocal.ini"
        existing.write_bytes(b"[PROXY]\n")
        inspection = inspect_enb_launch_selection(self.game)

        self.assertFalse(inspection["ok"])
        self.assertFalse(inspection["enabled"])
        self.assertIn("enblocal.ini", inspection["message"])
        with self.assertRaisesRegex(EnbSelectionError, "already present in the physical Skyrim folder"):
            load_enb_launch_selection(self.game)

    def test_manually_present_physical_wrapper_blocks_virtual_selection(self):
        package_id = self._import("binaries", "Wrapper")
        existing = self.game / "d3d11.dll"
        existing.write_bytes(b"manually installed wrapper")

        with self.assertRaisesRegex(EnbSelectionError, "already present in the physical Skyrim folder"):
            set_enb_launch_package(self.game, "binaries", package_id)

        self.assertEqual(existing.read_bytes(), b"manually installed wrapper")
        self.assertFalse((self.data / "enb" / "games").exists())

    def test_physical_collision_appearing_after_selection_blocks_launch_until_disabled(self):
        package_id = self._import("setups", "Preset")
        set_enb_launch_package(self.game, "setups", package_id)
        existing = self.game / "enbseries" / "effect.fx"
        existing.parent.mkdir()
        existing.write_bytes(b"manually installed preset file")

        inspection = inspect_enb_launch_selection(self.game)

        self.assertFalse(inspection["ok"])
        self.assertTrue(inspection["can_disable"])
        self.assertIn("already present in the physical Skyrim folder", inspection["message"])
        with self.assertRaisesRegex(EnbSelectionError, "already present in the physical Skyrim folder"):
            load_enb_launch_selection(self.game)
        disabled = disable_enb_for_launch(self.game)
        self.assertTrue(disabled["ok"])
        self.assertEqual(existing.read_bytes(), b"manually installed preset file")

    def test_package_library_remains_visible_independent_of_legacy_active_record(self):
        package_id = self._import("setups", "Legacy Preset")
        apply_enb_package(self.game, "setups", package_id)
        active = enb_manager._read_active_record(self.game, "setups")
        for relative in active["files"]:
            (self.game / relative).unlink()

        inventory = enb_manager.inspect_enb_library(self.game, "setups")

        self.assertTrue(inventory["ok"], inventory)
        self.assertEqual(
            [item["package_id"] for item in inventory["packages"] if item["state"] == "verified"],
            [package_id],
        )

    def test_legacy_physical_files_still_present_block_new_virtual_selection(self):
        package_id = self._import("setups", "Legacy Preset")
        apply_enb_package(self.game, "setups", package_id)

        with self.assertRaisesRegex(EnbSelectionError, "previous physical ENB deployment"):
            set_enb_launch_package(self.game, "setups", package_id)
        self.assertTrue((self.game / "enbseries/effect.fx").is_file())

    def test_partially_missing_legacy_deployment_blocks_launch_selection(self):
        package_id = self._import("setups", "Legacy Preset")
        apply_enb_package(self.game, "setups", package_id)
        (self.game / "enbseries.ini").unlink()

        state = inspect_enb_launch_selection(self.game)

        self.assertFalse(state["ok"])
        self.assertIn("previous physical ENB deployment", state["message"])
        with self.assertRaises(EnbSelectionError):
            load_enb_launch_selection(self.game)
        self.assertTrue((self.game / "enbseries/effect.fx").is_file())

    def test_cannot_remove_a_package_selected_for_launch(self):
        package_id = self._import("setups", "Preset")
        set_enb_launch_package(self.game, "setups", package_id)

        with self.assertRaisesRegex(EnbSelectionError, "selected for Wyrd-managed"):
            remove_enb_launch_package(self.game, "setups", package_id)
        self.assertTrue(enb_manager._package_path("setups", package_id).is_dir())

    def test_removal_only_deletes_verified_inactive_library_package(self):
        package_id = self._import("setups", "Preset")

        result = remove_enb_launch_package(self.game, "setups", package_id)

        self.assertTrue(result["ok"])
        self.assertFalse(enb_manager._package_path("setups", package_id).exists())
        self.assertFalse((self.game / "enbseries.ini").exists())


if __name__ == "__main__":
    unittest.main()
