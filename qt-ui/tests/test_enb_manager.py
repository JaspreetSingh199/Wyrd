"""Regression tests for ENB package ownership, Apply, replacement and Delete."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import enb_manager
from enb_manager import (
    EnbManagerError, apply_enb_package, deactivate_enb_package,
    clear_stale_enb_active_state, delete_enb_package, import_enb_archive,
    inspect_enb_manager,
    inspect_enb_archive_for_manager, preview_enb_apply_plan,
    preview_enb_profile, create_enb_profile,
)


class EnbManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = self.root / "wyrd-data"
        self.game = self.root / "Skyrim Special Edition"
        self.game.mkdir()
        (self.game / "SkyrimSE.exe").write_bytes(b"fixture executable")
        self.paths = patch.object(enb_manager, "managed_paths", return_value={"root": self.data})
        self.paths.start()
        self.addCleanup(self.paths.stop)

    def _archive(self, name: str, entries: dict[str, bytes]) -> Path:
        archive = self.root / name
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as package:
            for path, payload in entries.items():
                package.writestr(path, payload)
        return archive

    def _import_setup(self, name: str = "Preset", payload: bytes = b"[GLOBAL]\n") -> str:
        archive = self._archive(name + ".zip", {
            f"{name}/enbseries.ini": payload,
            f"{name}/enblocal.ini": b"[PROXY]\n",
            f"{name}/enbseries/effect.fx": b"opaque shader",
            f"{name}/d3d11.dll": b"wrapper dll",
            f"{name}/nested/texture.dds": b"opaque texture",
        })
        result = import_enb_archive(self.game, archive, "setups")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["ignored_dlls"], [f"{name}/d3d11.dll"])
        return result["package_id"]

    def test_archive_change_after_preview_blocks_import(self):
        archive = self._archive("Preset.zip", {
            "Preset/enbseries.ini": b"approved content",
            "Preset/enbseries/effect.fx": b"approved shader",
        })
        preview = inspect_enb_archive_for_manager(archive, "setups")
        archive.unlink()
        archive = self._archive("Preset.zip", {
            "Preset/enbseries.ini": b"replaced after preview",
            "Preset/enbseries/effect.fx": b"replacement shader",
        })

        with self.assertRaisesRegex(EnbManagerError, "changed after preview"):
            import_enb_archive(
                self.game, archive, "setups",
                selected_paths=preview["selected_files"],
                expected_archive_sha256=preview["archive_sha256"],
            )

        package_root = self.data / "enb" / "setups" / "packages"
        self.assertFalse(package_root.exists() and any(package_root.iterdir()))

    def test_complete_setup_imports_opaque_files_and_excludes_dlls(self):
        package_id = self._import_setup()
        record = enb_manager._load_package("setups", package_id)
        self.assertEqual(
            set(record["files"]),
            {"enbseries.ini", "enblocal.ini", "enbseries/effect.fx", "nested/texture.dds"},
        )
        self.assertFalse(any(path.casefold().endswith(".dll") for path in record["files"]))
        self.assertEqual(
            (enb_manager._package_path("setups", package_id) / "payload" / "enbseries.ini").read_bytes(),
            b"[GLOBAL]\n",
        )

    def _import_component(self, name: str, entries: dict[str, bytes]) -> str:
        archive = self._archive(name + ".zip", {
            f"{name}/{relative}": payload for relative, payload in entries.items()
        })
        result = import_enb_archive(self.game, archive, "setups")
        self.assertTrue(result["ok"], result)
        return result["package_id"]

    def test_profile_composes_base_and_ordered_overlays_with_later_overlay_winning(self):
        base = self._import_component("NVT Full Quality", {
            "enbseries.ini": b"base settings",
            "enbseries/effect.fx": b"base effect",
            "enbseries/weather.ini": b"base weather",
        })
        dof = self._import_component("NVT DOF Extreme", {
            "enbseries.ini": b"dof settings",
            "enbseries/effect.fx": b"dof effect",
            "enbseries/dof.fx": b"dof effect file",
        })
        rain = self._import_component("NVT Rain", {
            "enbseries/weather.ini": b"rain weather",
            "enbseries/rain.fx": b"rain effect",
        })
        base_ini = enb_manager._package_path("setups", base) / "payload/enbseries.ini"
        base_hash = enb_manager._sha256(base_ini)

        plan = preview_enb_profile(self.game, "NVT Full Quality + DOF + Rain", base, [dof, rain])
        self.assertEqual([item["role"] for item in plan["components"]], ["base", "overlay", "overlay"])
        self.assertEqual(
            {item["path"] for item in plan["conflicts"]},
            {"enbseries.ini", "enbseries/effect.fx", "enbseries/weather.ini"},
        )
        winners = {item["path"]: item["winner_component_name"] for item in plan["conflicts"]}
        self.assertEqual(winners["enbseries.ini"], "NVT DOF Extreme")
        self.assertEqual(winners["enbseries/weather.ini"], "NVT Rain")

        created = create_enb_profile(
            self.game, "NVT Full Quality + DOF + Rain", base, [dof, rain],
        )
        profile = enb_manager._load_package("setups", created["package_id"])
        payload = enb_manager._package_path("setups", created["package_id"]) / "payload"
        self.assertEqual(profile["package_type"], "profile")
        self.assertEqual((payload / "enbseries.ini").read_bytes(), b"dof settings")
        self.assertEqual((payload / "enbseries/effect.fx").read_bytes(), b"dof effect")
        self.assertEqual((payload / "enbseries/weather.ini").read_bytes(), b"rain weather")
        self.assertEqual((payload / "enbseries/dof.fx").read_bytes(), b"dof effect file")
        self.assertEqual((payload / "enbseries/rain.fx").read_bytes(), b"rain effect")
        self.assertEqual(
            profile["profile"]["file_origins"]["enbseries.ini"]["package_id"], dof,
        )
        self.assertEqual(enb_manager._sha256(base_ini), base_hash)
        inventory = inspect_enb_manager(self.game, "setups")
        item = next(row for row in inventory["packages"] if row["package_id"] == created["package_id"])
        self.assertEqual(item["package_type"], "profile")
        self.assertEqual(len(item["components"]), 3)

    def test_profile_order_changes_winner_and_every_collision_is_reported(self):
        base = self._import_component("Base", {"enbseries.ini": b"base"})
        first = self._import_component("First Overlay", {"enbseries.ini": b"first"})
        second = self._import_component("Second Overlay", {"enbseries.ini": b"second"})
        first_last = preview_enb_profile(self.game, "First wins", base, [second, first])
        second_last = preview_enb_profile(self.game, "Second wins", base, [first, second])
        self.assertEqual(first_last["conflicts"][0]["winner_component_name"], "First Overlay")
        self.assertEqual(second_last["conflicts"][0]["winner_component_name"], "Second Overlay")

    def test_profile_rejects_duplicate_components_and_profile_as_source(self):
        base = self._import_component("Base", {"enbseries.ini": b"base"})
        with self.assertRaisesRegex(EnbManagerError, "same component twice"):
            preview_enb_profile(self.game, "Duplicate", base, [base])
        profile = create_enb_profile(self.game, "Base Profile", base)["package_id"]
        with self.assertRaisesRegex(EnbManagerError, "Saved profiles cannot be used"):
            preview_enb_profile(self.game, "Nested Profile", profile)

    def test_profile_prevents_deleting_a_component_while_a_saved_profile_references_it(self):
        base = self._import_component("Base", {"enbseries.ini": b"base"})
        overlay = self._import_component("Overlay", {"enbseries/dof.fx": b"dof"})
        profile = create_enb_profile(self.game, "Composed", base, [overlay])["package_id"]
        with self.assertRaisesRegex(EnbManagerError, "used by profile Composed"):
            delete_enb_package(self.game, "setups", overlay)
        delete_enb_package(self.game, "setups", profile)
        self.assertTrue(delete_enb_package(self.game, "setups", overlay)["ok"])

    def test_composed_profile_can_use_the_existing_apply_and_deactivate_transactions(self):
        base = self._import_component("Base", {
            "enblocal.ini": b"local",
            "enbseries.ini": b"base",
            "enbseries/effect.fx": b"base effect",
        })
        overlay = self._import_component("DOF", {
            "enbseries.ini": b"overlay",
            "enbseries/dof.fx": b"dof",
        })
        profile = create_enb_profile(self.game, "Base + DOF", base, [overlay])
        applied = apply_enb_package(self.game, "setups", profile["package_id"])
        self.assertTrue(applied["ok"], applied)
        self.assertEqual((self.game / "enbseries.ini").read_bytes(), b"overlay")
        self.assertEqual((self.game / "enbseries/dof.fx").read_bytes(), b"dof")
        deactivated = deactivate_enb_package(self.game, "setups")
        self.assertTrue(deactivated["ok"], deactivated)
        self.assertFalse((self.game / "enbseries.ini").exists())

    def test_profile_rejects_case_mismatched_destinations_across_components(self):
        base = self._import_component("Base", {"enbseries.ini": b"base"})
        overlay = self._import_component("Overlay", {"ENBSERIES.INI": b"overlay"})
        with self.assertRaisesRegex(EnbManagerError, "different path casing"):
            preview_enb_profile(self.game, "Bad casing", base, [overlay])

    def test_binary_manager_only_imports_supported_enb_dlls_and_leaves_dxgi_out(self):
        archive = self._archive("WrapperVersion.zip", {
            "WrapperVersion/d3d11.dll": b"ENB wrapper",
            "WrapperVersion/d3dcompiler_46e.dll": b"ENB compiler",
            "WrapperVersion/dxgi.dll": b"ReShade proxy",
        })
        result = import_enb_archive(self.game, archive, "binaries")
        record = enb_manager._load_package("binaries", result["package_id"])
        self.assertEqual(set(record["files"]), {"d3d11.dll", "d3dcompiler_46e.dll"})
        self.assertEqual(result["ignored_dlls"], ["WrapperVersion/dxgi.dll"])

    def test_multi_root_archive_requires_an_explicit_setup_folder_choice(self):
        archive = self._archive("Multi.zip", {
            "PresetA/enbseries.ini": b"first",
            "PresetA/enbseries/effect.fx": b"fx-a",
            "PresetB/enbseries.ini": b"second",
            "PresetB/enbseries/effect.fx": b"fx-b",
        })

        unselected = inspect_enb_archive_for_manager(archive, "setups")
        self.assertTrue(unselected["requires_root_selection"])
        self.assertEqual(unselected["root_options"], ["PresetA", "PresetB"])

        selected = inspect_enb_archive_for_manager(
            archive, "setups", root_prefix="PresetB",
        )
        self.assertFalse(selected["requires_root_selection"])
        self.assertEqual(selected["selected_root"], "PresetB")
        self.assertEqual(
            selected["selected_files"],
            ["PresetB/enbseries.ini", "PresetB/enbseries/effect.fx"],
        )
        self.assertEqual(
            selected["destinations"],
            ["enbseries.ini", "enbseries/effect.fx"],
        )

        package = import_enb_archive(
            self.game, archive, "setups", selected_paths=selected["selected_files"],
        )
        record = enb_manager._load_package("setups", package["package_id"])
        self.assertEqual(set(record["files"]), {"enbseries.ini", "enbseries/effect.fx"})
        self.assertEqual(
            (enb_manager._package_path("setups", package["package_id"]) / "payload" / "enbseries.ini").read_bytes(),
            b"second",
        )

    def test_whole_archive_selection_preserves_sibling_folders_and_root_ini_files(self):
        archive = self._archive("CompleteENB.zip", {
            "enbseries.ini": b"[GLOBAL]",
            "enblocal.ini": b"[PROXY]",
            "enbseries/effect.fx": b"effect",
            "textures/weather.dds": b"texture",
        })
        preview = inspect_enb_archive_for_manager(archive, "setups")
        self.assertTrue(preview["requires_root_selection"])
        whole = inspect_enb_archive_for_manager(
            archive, "setups", include_archive_root=True,
        )
        self.assertEqual(whole["selected_count"], 4)
        self.assertEqual(
            set(whole["destinations"]),
            {"enbseries.ini", "enblocal.ini", "enbseries/effect.fx", "textures/weather.dds"},
        )
        imported = import_enb_archive(
            self.game, archive, "setups",
            selected_paths=whole["selected_files"],
            expected_archive_sha256=whole["archive_sha256"],
        )
        record = enb_manager._load_package("setups", imported["package_id"])
        self.assertEqual(
            set(record["files"]),
            {"enbseries.ini", "enblocal.ini", "enbseries/effect.fx", "textures/weather.dds"},
        )

    def test_archive_tree_selection_strips_the_selected_setup_root(self):
        archive = self._archive("NVT.zip", {
            "NVT/1. Main File (Install)/1. Full Quality/enbseries.ini": b"quality",
            "NVT/1. Main File (Install)/1. Full Quality/enbseries/effect.fx": b"quality shader",
            "NVT/1. Main File (Install)/2. Performance/enbseries.ini": b"performance",
            "NVT/1. Main File (Install)/2. Performance/enbseries/effect.fx": b"performance shader",
            "NVT/WrapperVersion/d3d11.dll": b"ENB binary",
        })
        selected = [
            "NVT/1. Main File (Install)/1. Full Quality/enbseries.ini",
            "NVT/1. Main File (Install)/1. Full Quality/enbseries/effect.fx",
        ]
        destination_root = "NVT/1. Main File (Install)/1. Full Quality"
        preview = inspect_enb_archive_for_manager(
            archive, "setups",
            selected_paths=selected,
            destination_root=destination_root,
        )
        self.assertEqual(
            preview["destinations"],
            ["enbseries.ini", "enbseries/effect.fx"],
        )
        self.assertEqual(preview["ignored_files"], ["NVT/WrapperVersion/d3d11.dll"])
        imported = import_enb_archive(
            self.game, archive, "setups",
            selected_paths=selected,
            destination_root=destination_root,
            expected_archive_sha256=preview["archive_sha256"],
        )
        record = enb_manager._load_package("setups", imported["package_id"])
        self.assertEqual(
            set(record["files"]),
            {"enbseries.ini", "enbseries/effect.fx"},
        )
        self.assertEqual(
            (enb_manager._package_path("setups", imported["package_id"])
             / "payload/enbseries.ini").read_bytes(),
            b"quality",
        )

    def test_archive_tree_selection_rejects_a_non_parent_destination_root(self):
        archive = self._archive("NVT.zip", {
            "NVT/Quality/enbseries.ini": b"quality",
            "NVT/Performance/enbseries.ini": b"performance",
        })
        with self.assertRaisesRegex(EnbManagerError, "not a common parent"):
            inspect_enb_archive_for_manager(
                archive, "setups",
                selected_paths=["NVT/Quality/enbseries.ini"],
                destination_root="NVT/Performance",
            )

    def test_preview_reports_compression_warnings_for_selected_setup_files(self):
        archive = self.root / "Compressible.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as package:
            package.writestr("Preset/enbseries.ini", b"A" * (2 * 1024 * 1024))
        preview = inspect_enb_archive_for_manager(archive, "setups")
        self.assertEqual(len(preview["compression_warnings"]), 1)
        self.assertEqual(preview["compression_warnings"][0]["path"], "Preset/enbseries.ini")
        self.assertGreater(preview["compression_warnings"][0]["ratio"], 300)

    def test_invalid_setup_root_selection_is_refused(self):
        archive = self._archive("Multi.zip", {
            "PresetA/enbseries.ini": b"first",
            "PresetB/enbseries.ini": b"second",
        })
        with self.assertRaisesRegex(EnbManagerError, "Unsafe ENB package path|not a folder"):
            inspect_enb_archive_for_manager(archive, "setups", root_prefix="../outside")

    def test_apply_and_deactivate_touch_only_the_selected_managed_setup_files(self):
        package_id = self._import_setup()
        unrelated = self.game / "user-owned.ini"
        unrelated.write_text("keep", encoding="utf-8")

        result = apply_enb_package(self.game, "setups", package_id)

        self.assertTrue(result["ok"], result)
        self.assertEqual((self.game / "enbseries.ini").read_bytes(), b"[GLOBAL]\n")
        self.assertEqual((self.game / "enblocal.ini").read_bytes(), b"[PROXY]\n")
        self.assertEqual((self.game / "enbseries/effect.fx").read_bytes(), b"opaque shader")
        self.assertEqual(unrelated.read_text(encoding="utf-8"), "keep")
        inventory = inspect_enb_manager(self.game, "setups")
        self.assertEqual(inventory["active_package_id"], package_id)
        self.assertEqual(inventory["active_file_count"], 4)

        removed = deactivate_enb_package(self.game, "setups")
        self.assertTrue(removed["ok"], removed)
        self.assertFalse((self.game / "enbseries.ini").exists())
        self.assertEqual(unrelated.read_text(encoding="utf-8"), "keep")
        self.assertIsNone(inspect_enb_manager(self.game, "setups")["active_package_id"])

    def test_update_replaces_only_verified_active_files_and_retains_snapshot(self):
        first = self._import_setup("Preset", b"first revision")
        apply_enb_package(self.game, "setups", first)
        updated_archive = self._archive("Preset-new.zip", {
            "Preset/enbseries.ini": b"second revision",
            "Preset/enbseries/effect.fx": b"updated shader",
        })
        second = import_enb_archive(
            self.game, updated_archive, "setups", display_name="Preset"
        )["package_id"]

        result = apply_enb_package(self.game, "setups", second)

        self.assertTrue(result["ok"], result)
        self.assertEqual((self.game / "enbseries.ini").read_bytes(), b"second revision")
        self.assertFalse((self.game / "enblocal.ini").exists())
        self.assertEqual((self.game / "enbseries/effect.fx").read_bytes(), b"updated shader")
        backup = (
            self.data / "enb" / "games" / enb_manager._game_key(self.game)
            / "backups" / "setups" / result["snapshot_id"] / "previous.json"
        )
        self.assertTrue(backup.is_file())
        previous = json.loads(backup.read_text(encoding="utf-8"))
        self.assertEqual(previous["previous_active"]["package_id"], first)
        self.assertEqual(
            (backup.parent / "enbseries.ini").read_bytes(), b"first revision"
        )

    def test_unmanaged_destination_conflict_blocks_apply_without_overwrite(self):
        archive = self._archive("Custom.zip", {
            "Custom/custom.ini": b"preset config",
            "Custom/effect.fx": b"shader",
        })
        package_id = import_enb_archive(self.game, archive, "setups")["package_id"]
        user_file = self.game / "custom.ini"
        user_file.write_text("user-owned config", encoding="utf-8")

        plan = preview_enb_apply_plan(self.game, "setups", package_id)
        with self.assertRaisesRegex(EnbManagerError, "unmanaged file"):
            apply_enb_package(self.game, "setups", package_id)

        self.assertFalse(plan["ok"])
        self.assertEqual(user_file.read_text(encoding="utf-8"), "user-owned config")

    def test_known_enbseries_configs_are_backed_up_adopted_and_restored(self):
        originals = {
            "enblocal.ini": b"generated local config",
            "enbseries.ini": b"generated series config",
            "enbseries/_locationweather.ini": b"generated location config",
            "enbseries/_weatherlist.ini": b"generated weather config",
        }
        for relative, content in originals.items():
            target = self.game / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        archive = self._archive("Preset.zip", {
            "Preset/enblocal.ini": b"preset local config",
            "Preset/enbseries.ini": b"preset series config",
            "Preset/enbseries/_locationweather.ini": b"preset location config",
            "Preset/enbseries/_weatherlist.ini": b"preset weather config",
            "Preset/enbseries/effect.fx": b"preset shader",
        })
        package_id = import_enb_archive(self.game, archive, "setups")["package_id"]

        plan = preview_enb_apply_plan(self.game, "setups", package_id)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(set(plan["adoption_candidates"]), set(originals))
        result = apply_enb_package(
            self.game, "setups", package_id, adopt_generated_files=True,
        )
        self.assertTrue(result["ok"], result)
        self.assertEqual((self.game / "enbseries.ini").read_bytes(), b"preset series config")

        active = enb_manager._load_active(self.game, "setups")
        self.assertEqual(set(active["adopted_files"]), set(originals))
        backup_root = enb_manager._adoption_path(
            self.game, "setups", active["adoption_id"],
        )
        for relative, content in originals.items():
            self.assertEqual(
                backup_root.joinpath(*Path(relative).parts).read_bytes(), content,
            )

        deactivated = deactivate_enb_package(self.game, "setups")
        self.assertTrue(deactivated["ok"], deactivated)
        for relative, content in originals.items():
            self.assertEqual(
                (self.game / relative).read_bytes(), content,
                f"Original ENBSeries config was not restored: {relative}",
            )
        self.assertIsNone(inspect_enb_manager(self.game, "setups")["active_package_id"])

    def test_known_enbseries_config_adoption_requires_explicit_confirmation(self):
        original = self.game / "enbseries.ini"
        original.write_bytes(b"generated by ENBSeries")
        package_id = self._import_setup()
        plan = preview_enb_apply_plan(self.game, "setups", package_id)
        self.assertEqual(plan["adoption_candidates"], ["enbseries.ini"])

        with self.assertRaisesRegex(EnbManagerError, "explicit adoption"):
            apply_enb_package(self.game, "setups", package_id)

        self.assertEqual(original.read_bytes(), b"generated by ENBSeries")
        self.assertIsNone(inspect_enb_manager(self.game, "setups")["active_package_id"])

    def test_original_enbseries_backup_survives_preset_switches(self):
        original = self.game / "enbseries.ini"
        original.write_bytes(b"first ENBSeries generated version")
        first_archive = self._archive("First.zip", {
            "First/enbseries.ini": b"first preset",
            "First/enbseries/effect.fx": b"first shader",
        })
        first = import_enb_archive(self.game, first_archive, "setups")["package_id"]
        apply_enb_package(self.game, "setups", first, adopt_generated_files=True)
        active = enb_manager._load_active(self.game, "setups")
        adoption_id = active["adoption_id"]
        backup = enb_manager._adoption_path(self.game, "setups", adoption_id) / "enbseries.ini"
        original_backup_hash = enb_manager._sha256(backup)

        second_archive = self._archive("Second.zip", {
            "Second/enbseries.ini": b"second preset",
            "Second/enbseries/effect.fx": b"second shader",
        })
        second = import_enb_archive(self.game, second_archive, "setups")["package_id"]
        apply_enb_package(self.game, "setups", second)

        active_after_switch = enb_manager._load_active(self.game, "setups")
        self.assertEqual(active_after_switch["adoption_id"], adoption_id)
        self.assertEqual(enb_manager._sha256(backup), original_backup_hash)
        self.assertEqual(backup.read_bytes(), b"first ENBSeries generated version")

        deactivate_enb_package(self.game, "setups")
        self.assertEqual(original.read_bytes(), b"first ENBSeries generated version")

    def test_new_generated_config_can_join_existing_adoption_backup(self):
        original_series = self.game / "enbseries.ini"
        original_series.write_bytes(b"original series")
        first_archive = self._archive("First.zip", {
            "First/enbseries.ini": b"first preset",
            "First/enbseries/effect.fx": b"first shader",
        })
        first = import_enb_archive(self.game, first_archive, "setups")["package_id"]
        apply_enb_package(self.game, "setups", first, adopt_generated_files=True)
        first_active = enb_manager._load_active(self.game, "setups")
        adoption_id = first_active["adoption_id"]

        generated_weather = self.game / "enbseries/_weatherlist.ini"
        generated_weather.parent.mkdir(parents=True, exist_ok=True)
        generated_weather.write_bytes(b"generated later by ENBSeries")
        second_archive = self._archive("Second.zip", {
            "Second/enbseries.ini": b"second preset",
            "Second/enbseries/_weatherlist.ini": b"preset weather list",
            "Second/enbseries/effect.fx": b"second shader",
        })
        second = import_enb_archive(self.game, second_archive, "setups")["package_id"]
        plan = preview_enb_apply_plan(self.game, "setups", second)
        self.assertEqual(plan["adoption_candidates"], ["enbseries/_weatherlist.ini"])
        apply_enb_package(
            self.game, "setups", second, adopt_generated_files=True,
        )

        active = enb_manager._load_active(self.game, "setups")
        self.assertEqual(active["adoption_id"], adoption_id)
        self.assertEqual(
            set(active["adopted_files"]),
            {"enbseries.ini", "enbseries/_weatherlist.ini"},
        )
        self.assertEqual(
            (enb_manager._adoption_path(self.game, "setups", adoption_id)
             / "enbseries/_weatherlist.ini").read_bytes(),
            b"generated later by ENBSeries",
        )

        deactivate_enb_package(self.game, "setups")
        self.assertEqual(original_series.read_bytes(), b"original series")
        self.assertEqual(generated_weather.read_bytes(), b"generated later by ENBSeries")

    def test_failed_first_adoption_rolls_back_and_restores_original_configs(self):
        originals = {
            "enblocal.ini": b"original local",
            "enbseries.ini": b"original series",
        }
        for relative, content in originals.items():
            (self.game / relative).write_bytes(content)
        package_id = self._import_setup()
        original_copy = enb_manager._copy_to_target

        def fail_on_shader(source, target, **kwargs):
            if target.name == "effect.fx":
                raise OSError("injected shader write failure")
            return original_copy(source, target, **kwargs)

        with patch.object(enb_manager, "_copy_to_target", side_effect=fail_on_shader):
            with self.assertRaisesRegex(EnbManagerError, "rollback was attempted"):
                apply_enb_package(
                    self.game, "setups", package_id, adopt_generated_files=True,
                )

        for relative, content in originals.items():
            self.assertEqual((self.game / relative).read_bytes(), content)
        self.assertFalse((self.game / "enbseries/effect.fx").exists())
        self.assertIsNone(inspect_enb_manager(self.game, "setups")["active_package_id"])

    def test_case_only_windows_target_collision_blocks_apply_on_linux(self):
        package_id = self._import_setup()
        existing = self.game / "ENBSERIES.INI"
        existing.write_text("user-owned case variant", encoding="utf-8")

        plan = preview_enb_apply_plan(self.game, "setups", package_id)
        with self.assertRaisesRegex(EnbManagerError, "Case-insensitive Windows path collision"):
            apply_enb_package(self.game, "setups", package_id)

        self.assertFalse(plan["ok"])
        self.assertEqual(existing.read_text(encoding="utf-8"), "user-owned case variant")
        self.assertFalse((self.game / "enbseries.ini").exists())

    def test_binary_archive_casing_is_normalised_to_windows_canonical_names(self):
        archive = self._archive("WrapperVersion.zip", {
            "WrapperVersion/D3D11.DLL": b"ENB wrapper",
            "WrapperVersion/D3DCOMPILER_46E.DLL": b"ENB compiler",
        })
        imported = import_enb_archive(self.game, archive, "binaries")
        record = enb_manager._load_package("binaries", imported["package_id"])
        self.assertEqual(set(record["files"]), {"d3d11.dll", "d3dcompiler_46e.dll"})
        apply_enb_package(self.game, "binaries", imported["package_id"])
        self.assertTrue((self.game / "d3d11.dll").is_file())
        self.assertTrue((self.game / "d3dcompiler_46e.dll").is_file())
        self.assertFalse((self.game / "D3D11.DLL").exists())

    def test_modified_non_config_active_file_blocks_switch_and_deactivation(self):
        first = self._import_setup()
        apply_enb_package(self.game, "setups", first)
        active_file = self.game / "enbseries/effect.fx"
        active_file.write_text("changed outside Wyrd", encoding="utf-8")
        second = self._import_setup("Other", b"new")
        before = active_file.read_bytes()

        with self.assertRaisesRegex(EnbManagerError, "changed outside Wyrd"):
            apply_enb_package(self.game, "setups", second)
        with self.assertRaisesRegex(EnbManagerError, "changed outside Wyrd"):
            deactivate_enb_package(self.game, "setups")

        self.assertEqual(active_file.read_bytes(), before)
        self.assertTrue((self.game / "enblocal.ini").is_file())

    def test_enbseries_runtime_config_changes_remain_managed_and_restore_originals(self):
        original_configs = {
            "enblocal.ini": b"original local config",
            "enbseries.ini": b"original series config",
        }
        for relative, content in original_configs.items():
            (self.game / relative).write_bytes(content)

        first_archive = self._archive("RuntimeFirst.zip", {
            "First/enblocal.ini": b"preset local config",
            "First/enbseries.ini": b"preset series config",
            "First/enbseries/effect.fx": b"first shader",
        })
        first = import_enb_archive(self.game, first_archive, "setups")["package_id"]
        apply_enb_package(self.game, "setups", first, adopt_generated_files=True)

        # Simulate ENBSeries writing its own INI state after initialisation.
        runtime_configs = {
            "enblocal.ini": b"ENBSeries runtime local values",
            "enbseries.ini": b"ENBSeries runtime series values",
        }
        for relative, content in runtime_configs.items():
            (self.game / relative).write_bytes(content)

        inventory = inspect_enb_manager(self.game, "setups")
        self.assertTrue(inventory["ok"], inventory)
        active = enb_manager._load_active(self.game, "setups")
        for relative, content in runtime_configs.items():
            self.assertEqual(
                active["files"][relative]["sha256"],
                enb_manager.hash_file(self.game / relative)
                if hasattr(enb_manager, "hash_file")
                else enb_manager._sha256(self.game / relative),
            )

        second_archive = self._archive("RuntimeSecond.zip", {
            "Second/enblocal.ini": b"second preset local",
            "Second/enbseries.ini": b"second preset series",
            "Second/enbseries/effect.fx": b"second shader",
        })
        second = import_enb_archive(self.game, second_archive, "setups")["package_id"]
        switched = apply_enb_package(self.game, "setups", second)
        self.assertTrue(switched["ok"], switched)
        snapshot = (
            self.data / "enb" / "games" / enb_manager._game_key(self.game)
            / "backups" / "setups" / switched["snapshot_id"]
        )
        for relative, content in runtime_configs.items():
            self.assertEqual(
                snapshot.joinpath(*Path(relative).parts).read_bytes(), content,
            )

        deactivate_enb_package(self.game, "setups")
        for relative, content in original_configs.items():
            self.assertEqual((self.game / relative).read_bytes(), content)

    def test_failed_update_restores_previous_managed_files_and_active_record(self):
        first = self._import_setup("Preset", b"previous ini")
        apply_enb_package(self.game, "setups", first)
        second_archive = self._archive("Preset-new.zip", {
            "Preset/enbseries.ini": b"new ini",
            "Preset/enblocal.ini": b"new local config",
            "Preset/enbseries/effect.fx": b"new shader",
        })
        second = import_enb_archive(
            self.game, second_archive, "setups", display_name="Preset",
        )["package_id"]
        original_copy = enb_manager._copy_to_target

        def fail_during_second_file(source, target, **kwargs):
            if target.name == "enblocal.ini":
                raise OSError("injected write failure")
            return original_copy(source, target, **kwargs)

        with patch.object(enb_manager, "_copy_to_target", side_effect=fail_during_second_file):
            with self.assertRaisesRegex(EnbManagerError, "rollback was attempted"):
                apply_enb_package(self.game, "setups", second)

        self.assertEqual((self.game / "enbseries.ini").read_bytes(), b"previous ini")
        self.assertEqual((self.game / "enblocal.ini").read_bytes(), b"[PROXY]\n")
        self.assertEqual((self.game / "enbseries/effect.fx").read_bytes(), b"opaque shader")
        current = inspect_enb_manager(self.game, "setups")
        self.assertEqual(current["active_package_id"], first)

    def test_active_package_cannot_be_deleted_until_deactivated(self):
        package_id = self._import_setup()
        apply_enb_package(self.game, "setups", package_id)
        with self.assertRaisesRegex(EnbManagerError, "Deactivate it"):
            delete_enb_package(self.game, "setups", package_id)
        deactivate_enb_package(self.game, "setups")
        result = delete_enb_package(self.game, "setups", package_id)
        self.assertTrue(result["ok"])
        self.assertFalse(enb_manager._package_path("setups", package_id).exists())


    def test_missing_active_files_keep_packages_visible_and_archive_stale_state(self):
        original_series = self.game / "enbseries.ini"
        original_local = self.game / "enblocal.ini"
        original_series.write_bytes(b"original user series")
        original_local.write_bytes(b"original user local")
        package_id = self._import_setup()
        applied = apply_enb_package(
            self.game, "setups", package_id, adopt_generated_files=True,
        )
        self.assertTrue(applied["ok"], applied)
        active = enb_manager._load_active(self.game, "setups")
        adoption_id = active["adoption_id"]
        snapshot_id = active["snapshot_id"]
        original_backup = enb_manager._adoption_path(
            self.game, "setups", adoption_id,
        ) / "enbseries.ini"
        snapshot_root = (
            enb_manager._game_state_root(self.game)
            / "backups" / "setups" / snapshot_id
        )
        self.assertEqual(original_backup.read_bytes(), b"original user series")
        self.assertTrue((snapshot_root / "previous.json").is_file())

        for relative in active["files"]:
            (self.game / relative).unlink()

        inventory = inspect_enb_manager(self.game, "setups")
        self.assertTrue(inventory["ok"], inventory)
        self.assertEqual(inventory["active_state"]["status"], "stale_missing")
        self.assertTrue(inventory["active_state"]["recoverable"])
        self.assertEqual(inventory["active_state"]["package_id"], package_id)
        self.assertEqual(
            [item["package_id"] for item in inventory["packages"] if item["state"] == "verified"],
            [package_id],
        )
        self.assertIsNone(inventory["active_package_id"])
        with self.assertRaisesRegex(EnbManagerError, "Clear Stale State"):
            deactivate_enb_package(self.game, "setups")

        recovered = clear_stale_enb_active_state(self.game, "setups")
        self.assertTrue(recovered["ok"], recovered)
        self.assertTrue(Path(recovered["archive_path"]).is_file())
        archived_record = json.loads(Path(recovered["archive_path"]).read_text(encoding="utf-8"))
        self.assertEqual(archived_record["package_id"], package_id)
        self.assertEqual(archived_record["adoption_id"], adoption_id)
        self.assertEqual(archived_record["snapshot_id"], snapshot_id)
        self.assertFalse(enb_manager._active_path(self.game, "setups").exists())

        # Recovery clears only the active pointer. Package payloads, the
        # pre-Apply snapshot and original-config adoption backups survive.
        self.assertTrue(enb_manager._package_path("setups", package_id).is_dir())
        self.assertEqual(original_backup.read_bytes(), b"original user series")
        self.assertTrue((snapshot_root / "previous.json").is_file())
        inactive = inspect_enb_manager(self.game, "setups")
        self.assertEqual(inactive["active_state"]["status"], "inactive")
        self.assertEqual(inactive["packages"][0]["package_id"], package_id)


    def test_stale_recovery_verifies_active_pointer_is_absent_after_clear(self):
        package_id = self._import_setup()
        apply_enb_package(self.game, "setups", package_id)
        active_path = enb_manager._active_path(self.game, "setups")
        for relative in enb_manager._load_active(self.game, "setups")["files"]:
            (self.game / relative).unlink()

        result = clear_stale_enb_active_state(self.game, "setups")

        self.assertEqual(result["post_recovery_state"], "inactive")
        self.assertEqual(Path(result["state_record_path"]), active_path)
        self.assertFalse(active_path.exists())
        self.assertEqual(
            inspect_enb_manager(self.game, "setups")["active_state"]["status"],
            "inactive",
        )

    def test_missing_binary_deployment_is_recoverable_without_deleting_package(self):
        archive = self._archive("ENB-wrapper.zip", {
            "WrapperVersion/d3d11.dll": b"ENB wrapper",
        })
        package_id = import_enb_archive(self.game, archive, "binaries")["package_id"]
        apply_enb_package(self.game, "binaries", package_id)
        (self.game / "d3d11.dll").unlink()

        inventory = inspect_enb_manager(self.game, "binaries")
        self.assertTrue(inventory["ok"], inventory)
        self.assertEqual(inventory["active_state"]["status"], "stale_missing")
        self.assertEqual(inventory["packages"][0]["package_id"], package_id)
        clear_stale_enb_active_state(self.game, "binaries")
        self.assertTrue(enb_manager._package_path("binaries", package_id).is_dir())
        self.assertFalse(enb_manager._active_path(self.game, "binaries").exists())

    def test_partial_missing_active_deployment_is_not_automatically_cleared(self):
        package_id = self._import_setup()
        apply_enb_package(self.game, "setups", package_id)
        active_path = enb_manager._active_path(self.game, "setups")
        active_path_bytes = active_path.read_bytes()
        (self.game / "enbseries.ini").unlink()

        inventory = inspect_enb_manager(self.game, "setups")
        self.assertTrue(inventory["ok"], inventory)
        self.assertEqual(inventory["active_state"]["status"], "attention")
        self.assertFalse(inventory["active_state"]["recoverable"])
        self.assertIn("enbseries.ini", inventory["active_state"]["missing_files"])
        self.assertTrue((self.game / "enbseries/effect.fx").is_file())
        with self.assertRaisesRegex(EnbManagerError, "Automatic clearing is disabled"):
            clear_stale_enb_active_state(self.game, "setups")
        self.assertEqual(active_path.read_bytes(), active_path_bytes)
        self.assertTrue((self.game / "enbseries/effect.fx").is_file())

    def test_modified_active_deployment_is_not_eligible_for_stale_clear(self):
        package_id = self._import_setup()
        apply_enb_package(self.game, "setups", package_id)
        effect = self.game / "enbseries/effect.fx"
        effect.write_bytes(b"changed outside Wyrd")

        inventory = inspect_enb_manager(self.game, "setups")
        self.assertTrue(inventory["ok"], inventory)
        self.assertEqual(inventory["active_state"]["status"], "attention")
        self.assertFalse(inventory["active_state"]["recoverable"])
        self.assertIn("enbseries/effect.fx", inventory["active_state"]["changed_files"])
        with self.assertRaisesRegex(EnbManagerError, "Automatic clearing is disabled"):
            clear_stale_enb_active_state(self.game, "setups")
        self.assertEqual(effect.read_bytes(), b"changed outside Wyrd")

    def test_unmanaged_dxgi_file_is_never_replaced_by_binary_manager(self):
        reshade = self.game / "dxgi.dll"
        reshade.write_bytes(b"existing ReShade proxy")
        archive = self._archive("WrapperVersion.zip", {
            "d3d11.dll": b"ENB wrapper",
            "d3dcompiler_46e.dll": b"ENB compiler",
            "dxgi.dll": b"should not be imported",
        })
        package_id = import_enb_archive(self.game, archive, "binaries")["package_id"]
        result = apply_enb_package(self.game, "binaries", package_id)

        self.assertTrue(result["ok"], result)
        self.assertEqual(reshade.read_bytes(), b"existing ReShade proxy")
        self.assertEqual((self.game / "d3d11.dll").read_bytes(), b"ENB wrapper")
        self.assertFalse((self.game / "dxgi.dll").read_bytes() == b"should not be imported")

    def test_modified_library_payload_blocks_package_deletion(self):
        package_id = self._import_setup()
        payload = enb_manager._package_path("setups", package_id) / "payload" / "enbseries.ini"
        payload.write_bytes(b"tampered")
        with self.assertRaisesRegex(EnbManagerError, "changed"):
            delete_enb_package(self.game, "setups", package_id)
        self.assertTrue(payload.exists())

    def test_extra_files_in_package_directory_block_owned_package_deletion(self):
        package_id = self._import_setup()
        package = enb_manager._package_path("setups", package_id)
        extra = package / "unexpected.txt"
        extra.write_text("do not delete", encoding="utf-8")
        with self.assertRaisesRegex(EnbManagerError, "Untracked or unsafe"):
            delete_enb_package(self.game, "setups", package_id)
        self.assertEqual(extra.read_text(encoding="utf-8"), "do not delete")


if __name__ == "__main__":
    unittest.main()
