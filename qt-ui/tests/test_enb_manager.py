"""Regressions for the new immutable ENB library and per-game activation state."""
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
    EnbManagerError,
    import_enb_package,
    inspect_enb_import_archive,
    inspect_enb_manager,
    package_library_path,
    remove_enb_package,
    reset_enb_activation_selection,
    set_active_enb_package,
    update_enb_package,
    create_enb_profile, rename_enb_profile, set_active_enb_profile,
    delete_enb_profile, inspect_enb_profiles,
)


class EnbManagerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.data = self.root / "wyrd-data"
        self.game = self.root / "Skyrim Special Edition"
        self.game.mkdir()
        (self.game / "SkyrimSE.exe").write_bytes(b"fixture executable")
        self.original_game_files = self._game_file_inventory(self.game)
        self.managed_paths_patch = patch.object(
            enb_manager, "managed_paths", return_value={"root": self.data},
        )
        self.managed_paths_patch.start()
        self.addCleanup(self.managed_paths_patch.stop)

    @staticmethod
    def _game_file_inventory(game: Path) -> dict[str, bytes]:
        return {
            path.relative_to(game).as_posix(): path.read_bytes()
            for path in game.rglob("*") if path.is_file() and not path.is_symlink()
        }

    def _archive(self, name: str, entries: dict[str, bytes]) -> Path:
        path = self.root / name
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for member, content in entries.items():
                archive.writestr(member, content)
        return path

    def _wrapper_archive(self, name: str = "Wrapper.zip", version: bytes = b"wrapper-v1") -> Path:
        return self._archive(name, {
            "ENBSeries/WrapperVersion/d3d11.dll": version,
            "ENBSeries/WrapperVersion/d3dcompiler_46e.dll": b"compiler-" + version,
            "ENBSeries/WrapperVersion/readme.txt": b"not imported",
            "ENBSeries/enblocal.ini": b"not a wrapper file",
        })

    def _preset_archive(self, name: str = "Preset.zip", effect: bytes = b"effect-v1") -> Path:
        root = "NVT/Main File/Install/Full Quality"
        return self._archive(name, {
            f"{root}/enbseries.ini": b"[GLOBAL]\nUseEffect=true\n",
            f"{root}/enbseries/effect.fx": effect,
            f"{root}/enbseries/complexparticle.fx": b"shader",
            f"{root}/enblocal.ini": b"[PROXY]\nEnableProxyLibrary=true\n",
            f"{root}/d3d11.dll": b"must not enter preset package",
            f"{root}/readme.txt": b"not imported",
        })

    def _import(self, archive: Path, package_type: str, name: str | None = None) -> dict:
        preview = inspect_enb_import_archive(archive, package_type)
        self.assertEqual(len(preview["candidates"]), 1, preview)
        return import_enb_package(
            self.game,
            archive,
            package_type,
            selected_root=preview["candidates"][0]["root"],
            expected_archive_sha256=preview["archive_sha256"],
            display_name=name,
        )

    def test_wrapper_import_is_verified_and_never_writes_to_skyrim(self):
        archive = self._wrapper_archive()
        preview = inspect_enb_import_archive(archive, "wrapper")
        self.assertEqual(len(preview["candidates"]), 1)
        candidate = preview["candidates"][0]
        self.assertEqual(
            {item["target"] for item in candidate["files"]},
            {"d3d11.dll", "d3dcompiler_46e.dll"},
        )

        imported = import_enb_package(
            self.game, archive, "wrapper",
            selected_root=candidate["root"],
            expected_archive_sha256=preview["archive_sha256"],
            display_name="ENB Wrapper 1",
        )
        package = enb_manager._load_package(self.game, imported["package_id"])
        self.assertEqual(package["package_type"], "wrapper")
        self.assertEqual(package["name"], "ENB Wrapper 1")
        self.assertEqual(set(package["files"]), {"d3d11.dll", "d3dcompiler_46e.dll"})
        self.assertEqual(package["files"]["d3d11.dll"]["size"], len(b"wrapper-v1"))
        self.assertFalse(package["package_id"] in str(self.game))
        self.assertTrue(package["package_path"].is_relative_to(self.data))
        self.assertEqual(self._game_file_inventory(self.game), self.original_game_files)

        inventory = inspect_enb_manager(self.game)
        self.assertTrue(inventory["ok"], inventory)
        self.assertIsNone(inventory["activation"]["wrapper_package_id"])
        self.assertFalse(inventory["packages"][0]["active"])

    def test_preset_import_excludes_enblocal_and_all_dlls(self):
        archive = self._preset_archive()
        preview = inspect_enb_import_archive(archive, "preset")
        candidate = preview["candidates"][0]
        self.assertIn("NVT/Main File/Install/Full Quality/enblocal.ini", candidate["ignored_files"])
        targets = {item["target"] for item in candidate["files"]}
        self.assertEqual(targets, {"enbseries.ini", "enbseries/effect.fx", "enbseries/complexparticle.fx"})

        imported = import_enb_package(
            self.game, archive, "preset",
            selected_root=candidate["root"],
            expected_archive_sha256=preview["archive_sha256"],
            display_name="Full Quality",
        )
        package = enb_manager._load_package(self.game, imported["package_id"])
        self.assertEqual(package["package_type"], "preset")
        self.assertEqual(
            set(package["files"]),
            {"enbseries.ini", "enbseries/effect.fx", "enbseries/complexparticle.fx"},
        )
        self.assertFalse((package["payload_path"] / "enblocal.ini").exists())
        self.assertFalse((package["payload_path"] / "d3d11.dll").exists())
        self.assertEqual(self._game_file_inventory(self.game), self.original_game_files)

    def test_preset_requires_a_wrapper_and_wrapper_cannot_be_disabled_first(self):
        wrapper = self._import(self._wrapper_archive(), "wrapper")
        preset = self._import(self._preset_archive(), "preset")

        with self.assertRaisesRegex(EnbManagerError, "Select an ENB wrapper"):
            set_active_enb_package(self.game, "preset", preset["package_id"])

        set_active_enb_package(self.game, "wrapper", wrapper["package_id"])
        set_active_enb_package(self.game, "preset", preset["package_id"])
        inventory = inspect_enb_manager(self.game)
        self.assertEqual(inventory["activation"]["wrapper_package_id"], wrapper["package_id"])
        self.assertEqual(inventory["activation"]["preset_package_id"], preset["package_id"])
        self.assertTrue(next(p for p in inventory["packages"] if p["package_id"] == wrapper["package_id"])["active"])
        self.assertTrue(next(p for p in inventory["packages"] if p["package_id"] == preset["package_id"])["active"])

        with self.assertRaisesRegex(EnbManagerError, "Disable the active ENB preset"):
            set_active_enb_package(self.game, "wrapper", None)

        set_active_enb_package(self.game, "preset", None)
        set_active_enb_package(self.game, "wrapper", None)
        cleared = inspect_enb_manager(self.game)
        self.assertIsNone(cleared["activation"]["wrapper_package_id"])
        self.assertIsNone(cleared["activation"]["preset_package_id"])
        self.assertEqual(self._game_file_inventory(self.game), self.original_game_files)

    def test_activation_is_stored_under_wyrd_data_and_is_per_game(self):
        wrapper = self._import(self._wrapper_archive(), "wrapper")
        other_game = self.root / "Other Skyrim"
        other_game.mkdir()
        (other_game / "SkyrimSE.exe").write_bytes(b"other fixture executable")

        result = set_active_enb_package(self.game, "wrapper", wrapper["package_id"])
        self.assertTrue(result["ok"])
        state_path = enb_manager._activation_path(self.game)
        self.assertTrue(state_path.is_file())
        self.assertTrue(state_path.is_relative_to(self.data))
        self.assertFalse(state_path.is_relative_to(self.game))

        other = inspect_enb_manager(other_game)
        self.assertIsNone(other["activation"]["wrapper_package_id"])
        self.assertEqual(self._game_file_inventory(self.game), self.original_game_files)

    def test_active_package_cannot_be_removed_until_disabled(self):
        wrapper = self._import(self._wrapper_archive(), "wrapper")
        package_id = wrapper["package_id"]
        set_active_enb_package(self.game, "wrapper", package_id)
        with self.assertRaisesRegex(EnbManagerError, "Disable this ENB package"):
            remove_enb_package(self.game, package_id)

        set_active_enb_package(self.game, "wrapper", None)
        removed = remove_enb_package(self.game, package_id)
        self.assertTrue(removed["ok"])
        self.assertFalse(enb_manager._package_path(self.game, package_id).exists())
        self.assertEqual(inspect_enb_manager(self.game)["packages"], [])
        self.assertEqual(self._game_file_inventory(self.game), self.original_game_files)

    def test_update_imports_new_package_then_switches_active_pointer_and_keeps_previous(self):
        first_archive = self._wrapper_archive("Wrapper-v1.zip", b"wrapper-v1")
        first = self._import(first_archive, "wrapper", "My Wrapper")
        set_active_enb_package(self.game, "wrapper", first["package_id"])
        second_archive = self._wrapper_archive("Wrapper-v2.zip", b"wrapper-v2")
        preview = inspect_enb_import_archive(second_archive, "wrapper")

        updated = update_enb_package(
            self.game,
            first["package_id"],
            second_archive,
            selected_root=preview["candidates"][0]["root"],
            expected_archive_sha256=preview["archive_sha256"],
        )
        self.assertTrue(updated["ok"], updated)
        self.assertTrue(updated["previous_package_retained"])
        self.assertEqual(updated["replaced_package_id"], first["package_id"])
        self.assertNotEqual(updated["package_id"], first["package_id"])

        inventory = inspect_enb_manager(self.game)
        self.assertEqual(inventory["activation"]["wrapper_package_id"], updated["package_id"])
        self.assertTrue(enb_manager._package_path(self.game, first["package_id"]).is_dir())
        self.assertTrue(enb_manager._package_path(self.game, updated["package_id"]).is_dir())
        self.assertEqual(self._game_file_inventory(self.game), self.original_game_files)

    def test_modified_package_payload_fails_closed_for_activation(self):
        imported = self._import(self._wrapper_archive(), "wrapper")
        package = enb_manager._load_package(self.game, imported["package_id"])
        (package["payload_path"] / "d3d11.dll").write_bytes(b"tampered")
        with self.assertRaisesRegex(EnbManagerError, "failed hash verification"):
            set_active_enb_package(self.game, "wrapper", imported["package_id"])
        self.assertIsNone(inspect_enb_manager(self.game)["activation"]["wrapper_package_id"])
        self.assertEqual(self._game_file_inventory(self.game), self.original_game_files)


    def test_tampered_active_package_remains_visible_and_can_be_disabled(self):
        imported = self._import(self._wrapper_archive(), "wrapper")
        package = enb_manager._load_package(self.game, imported["package_id"])
        set_active_enb_package(self.game, "wrapper", imported["package_id"])
        (package["payload_path"] / "d3d11.dll").write_bytes(b"tampered")

        inventory = inspect_enb_manager(self.game)
        self.assertFalse(inventory["ok"])
        self.assertEqual(inventory["activation"]["wrapper_package_id"], imported["package_id"])
        row = next(item for item in inventory["packages"] if item["package_id"] == imported["package_id"])
        self.assertTrue(row["active"])
        self.assertEqual(row["package_type"], "wrapper")
        self.assertEqual(row["state"], "needs_attention")

        # Disabling is a Wyrd-state-only operation and must remain possible
        # even when a selected package payload no longer verifies.
        result = set_active_enb_package(self.game, "wrapper", None)
        self.assertTrue(result["ok"])
        cleared = inspect_enb_manager(self.game)
        self.assertTrue(cleared["ok"])
        self.assertIsNone(cleared["activation"]["wrapper_package_id"])
        self.assertEqual(self._game_file_inventory(self.game), self.original_game_files)

    def test_windows_reserved_and_ambiguous_paths_are_rejected(self):
        for value in ("CON.ini", "NUL", "folder/COM1.txt", "trailing./file.fx", "folder//effect.fx"):
            with self.subTest(value=value):
                with self.assertRaises(EnbManagerError):
                    enb_manager._safe_relative(value)

    def test_bad_wrapper_missing_required_dll_is_rejected_at_preview(self):
        archive = self._archive("Incomplete-wrapper.zip", {
            "WrapperVersion/d3d11.dll": b"only one binary",
        })
        with self.assertRaisesRegex(EnbManagerError, "does not contain a supported wrapper root"):
            inspect_enb_import_archive(archive, "wrapper")

    def test_preset_archive_with_executable_under_enbseries_is_rejected(self):
        archive = self._archive("Unsafe-preset.zip", {
            "Preset/enbseries.ini": b"[GLOBAL]",
            "Preset/enbseries/loader.exe": b"not accepted",
        })
        with self.assertRaisesRegex(EnbManagerError, "executable payload"):
            inspect_enb_import_archive(archive, "preset")

    def test_multiple_preset_roots_are_reported_for_explicit_selection(self):
        archive = self._archive("Variants.zip", {
            "Quality A/enbseries.ini": b"[GLOBAL]\nA=1",
            "Quality A/enbseries/effect.fx": b"A",
            "Quality B/enbseries.ini": b"[GLOBAL]\nB=1",
            "Quality B/enbseries/effect.fx": b"B",
        })
        preview = inspect_enb_import_archive(archive, "preset")
        self.assertEqual({item["root"] for item in preview["candidates"]}, {"Quality A", "Quality B"})

    def test_archive_changed_after_preview_is_not_imported(self):
        archive = self._wrapper_archive()
        preview = inspect_enb_import_archive(archive, "wrapper")
        changed_archive = self._wrapper_archive("Changed.zip", b"wrapper-v2")
        archive.write_bytes(changed_archive.read_bytes())
        with self.assertRaisesRegex(EnbManagerError, "archive changed after preview"):
            import_enb_package(
                self.game, archive, "wrapper",
                selected_root=preview["candidates"][0]["root"],
                expected_archive_sha256=preview["archive_sha256"],
            )
        self.assertEqual(inspect_enb_manager(self.game)["packages"], [])
        self.assertEqual(self._game_file_inventory(self.game), self.original_game_files)


    def test_reset_selection_archives_corrupt_manifest_and_keeps_packages(self):
        imported = self._import(self._wrapper_archive(), "wrapper")
        state_path = enb_manager._activation_path(self.game, create=True)
        malformed = b"{not valid json"
        state_path.write_bytes(malformed)

        inventory = inspect_enb_manager(self.game)
        self.assertFalse(inventory["ok"])
        self.assertIn("activation manifest", inventory["activation_error"])

        result = reset_enb_activation_selection(self.game)
        self.assertTrue(result["ok"], result)
        archive_path = Path(result["archive_path"])
        self.assertEqual(archive_path.read_bytes(), malformed)
        self.assertTrue(state_path.is_file())
        activation = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertIsNone(activation["wrapper_package_id"])
        self.assertIsNone(activation["preset_package_id"])
        self.assertIsNone(activation["profile_id"])
        self.assertTrue(enb_manager._package_path(self.game, imported["package_id"]).is_dir())
        self.assertTrue(inspect_enb_manager(self.game)["ok"])
        self.assertEqual(self._game_file_inventory(self.game), self.original_game_files)

    def test_invalid_activation_manifest_blocks_changes_and_is_not_overwritten(self):
        wrapper = self._import(self._wrapper_archive(), "wrapper")
        state_path = enb_manager._activation_path(self.game, create=True)
        original = {
            "managed_by": "unexpected",
            "schema": 999,
            "game_path": str(self.game),
            "wrapper_package_id": None,
            "preset_package_id": None,
        }
        state_path.write_text(json.dumps(original), encoding="utf-8")
        with self.assertRaisesRegex(EnbManagerError, "activation manifest"):
            set_active_enb_package(self.game, "wrapper", wrapper["package_id"])
        self.assertEqual(json.loads(state_path.read_text(encoding="utf-8")), original)
        self.assertEqual(self._game_file_inventory(self.game), self.original_game_files)


    def test_profile_crud_and_activation_preserve_user_files(self):
        wrapper = self._import(self._wrapper_archive(), "wrapper")
        set_active_enb_package(self.game, "wrapper", wrapper["package_id"])
        created = create_enb_profile(self.game, "Nolvus")
        profile_path = Path(created["path"])
        self.assertEqual(profile_path.name, "Nolvus")
        (profile_path / "enbseries").mkdir()
        (profile_path / "enbseries.ini").write_text("[GLOBAL]\\n")
        (profile_path / "enbseries" / "effect.fx").write_bytes(b"opaque user data")
        before = {p.relative_to(profile_path).as_posix(): p.read_bytes() for p in profile_path.rglob("*") if p.is_file()}
        renamed = rename_enb_profile(self.game, created["profile_id"], "Nolvus Ultra")
        renamed_path = Path(renamed["path"])
        self.assertEqual(renamed_path.name, "Nolvus Ultra")
        self.assertFalse(profile_path.exists())
        self.assertEqual(before, {p.relative_to(renamed_path).as_posix(): p.read_bytes() for p in renamed_path.rglob("*") if p.is_file()})
        set_active_enb_profile(self.game, created["profile_id"])
        with self.assertRaisesRegex(EnbManagerError, "Disable the active ENB preset/profile"):
            set_active_enb_package(self.game, "wrapper", None)
        listed = inspect_enb_profiles(self.game)
        self.assertEqual(listed["active_profile_id"], created["profile_id"])
        self.assertTrue(listed["profiles"][0]["active"])
        self.assertEqual(before, {p.relative_to(renamed_path).as_posix(): p.read_bytes() for p in renamed_path.rglob("*") if p.is_file()})
        with self.assertRaisesRegex(EnbManagerError, "Disable the active ENB profile"):
            delete_enb_profile(self.game, created["profile_id"])
        set_active_enb_profile(self.game, None)
        self.assertTrue(delete_enb_profile(self.game, created["profile_id"])["ok"])
        self.assertFalse(renamed_path.exists())
        self.assertEqual(self._game_file_inventory(self.game), self.original_game_files)

    def test_legacy_id_folder_migrates_to_entry_name_without_changing_contents(self):
        created = create_enb_profile(self.game, "Rudy - Default")
        named_path = Path(created["path"])
        payload = named_path / "enblocal.ini"
        payload.write_text("[PROXY]\\nEnableProxyLibrary=false\\n", encoding="utf-8")
        legacy_path = named_path.parent / created["profile_id"]
        named_path.rename(legacy_path)

        inventory = inspect_enb_profiles(self.game)

        self.assertEqual(inventory["profiles"][0]["name"], "Rudy - Default")
        self.assertEqual(Path(inventory["profiles"][0]["path"]), named_path)
        self.assertTrue(named_path.is_dir())
        self.assertFalse(legacy_path.exists())
        self.assertEqual((named_path / "enblocal.ini").read_text(encoding="utf-8"), "[PROXY]\\nEnableProxyLibrary=false\\n")

    def test_profile_names_must_be_safe_single_folder_names(self):
        for name in ("../escape", "nested/name", r"nested\\name", ".hidden", "CON"):
            with self.subTest(name=name):
                with self.assertRaises(EnbManagerError):
                    create_enb_profile(self.game, name)

    def test_profile_requires_wrapper_and_duplicate_names_are_rejected(self):
        profile = create_enb_profile(self.game, "My Profile")
        with self.assertRaisesRegex(EnbManagerError, "Select an ENB wrapper"):
            set_active_enb_profile(self.game, profile["profile_id"])
        with self.assertRaisesRegex(EnbManagerError, "already exists"):
            create_enb_profile(self.game, "my profile")


    def test_deleting_last_empty_profile_prunes_its_empty_wyrd_directories(self):
        profile = create_enb_profile(self.game, "Temporary")
        profile_path = Path(profile["path"])
        self.assertTrue(profile_path.is_dir())
        delete_enb_profile(self.game, profile["profile_id"])
        self.assertFalse(profile_path.exists())
        self.assertFalse(profile_path.parent.exists())
        self.assertFalse((self.data / "enb-v1").exists())


    def test_legacy_archive_preset_must_be_cleared_before_folder_profile(self):
        wrapper = self._import(self._wrapper_archive(), "wrapper")
        preset = self._import(self._preset_archive(), "preset")
        set_active_enb_package(self.game, "wrapper", wrapper["package_id"])
        set_active_enb_package(self.game, "preset", preset["package_id"])
        profile = create_enb_profile(self.game, "New folder profile")
        with self.assertRaisesRegex(EnbManagerError, "legacy archive preset"):
            set_active_enb_profile(self.game, profile["profile_id"])


if __name__ == "__main__":
    unittest.main()
