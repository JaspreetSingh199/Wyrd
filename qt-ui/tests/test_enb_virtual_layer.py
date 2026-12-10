"""Regressions for verified ENB wrapper/preset layers in the private game view."""
from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import enb_manager
from enb_manager import import_enb_package, inspect_enb_import_archive, set_active_enb_package, create_enb_profile, set_active_enb_profile
from enb_virtual_layer import EnbVirtualLayerError, prepare_enb_virtual_layers


class EnbVirtualLayerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.data = self.root / "wyrd-data"
        self.game = self.root / "Skyrim"
        self.game.mkdir()
        (self.game / "SkyrimSE.exe").write_bytes(b"fixture executable")
        self.managed_paths_patch = patch.object(
            enb_manager, "managed_paths", return_value={"root": self.data},
        )
        self.managed_paths_patch.start()
        self.addCleanup(self.managed_paths_patch.stop)

    def _archive(self, name: str, entries: dict[str, bytes]) -> Path:
        path = self.root / name
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for member, data in entries.items():
                archive.writestr(member, data)
        return path

    def _import(self, archive: Path, package_type: str) -> str:
        preview = inspect_enb_import_archive(archive, package_type)
        self.assertEqual(len(preview["candidates"]), 1)
        result = import_enb_package(
            self.game, archive, package_type,
            selected_root=preview["candidates"][0]["root"],
            expected_archive_sha256=preview["archive_sha256"],
        )
        return result["package_id"]

    def _activate_stack(self) -> tuple[str, str]:
        wrapper = self._import(self._archive("wrapper.zip", {
            "WrapperVersion/d3d11.dll": b"ENB wrapper",
            "WrapperVersion/d3dcompiler_46e.dll": b"ENB compiler",
        }), "wrapper")
        preset = self._import(self._archive("preset.zip", {
            "Preset/enbseries.ini": b"[GLOBAL]\nUseEffect=true\n",
            "Preset/enbseries/effect.fx": b"effect shader",
        }), "preset")
        set_active_enb_package(self.game, "wrapper", wrapper)
        set_active_enb_package(self.game, "preset", preset)
        return wrapper, preset

    def test_active_stack_returns_wrapper_then_preset_and_all_file_hashes(self):
        wrapper_id, preset_id = self._activate_stack()
        before = {
            path.relative_to(self.game).as_posix(): path.read_bytes()
            for path in self.game.rglob("*") if path.is_file()
        }

        result = prepare_enb_virtual_layers(self.game)

        self.assertEqual(result["layer_types"], ["enb-wrapper", "enb-preset"])
        self.assertEqual(len(result["payload_paths"]), 2)
        self.assertEqual(
            [item["package_id"] for item in result["layers"]],
            [wrapper_id, preset_id],
        )
        self.assertEqual(
            set(result["required_overlay_files"]),
            {"d3d11.dll", "d3dcompiler_46e.dll", "enbseries.ini", "enbseries/effect.fx"},
        )
        for layer in result["layers"]:
            self.assertTrue(Path(layer["payload_path"]).is_relative_to(self.data))
            self.assertFalse(Path(layer["payload_path"]).is_relative_to(self.game))
        after = {
            path.relative_to(self.game).as_posix(): path.read_bytes()
            for path in self.game.rglob("*") if path.is_file()
        }
        self.assertEqual(after, before)

    def test_no_selection_returns_empty_stack_without_touching_game(self):
        before = (self.game / "SkyrimSE.exe").read_bytes()
        result = prepare_enb_virtual_layers(self.game)
        self.assertEqual(result["layers"], [])
        self.assertEqual(result["payload_paths"], [])
        self.assertEqual(result["required_overlay_files"], {})
        self.assertEqual((self.game / "SkyrimSE.exe").read_bytes(), before)

    def test_active_payload_tampering_blocks_virtual_layer_preparation(self):
        wrapper_id, _preset_id = self._activate_stack()
        package = enb_manager._load_package(self.game, wrapper_id)
        (package["payload_path"] / "d3d11.dll").write_bytes(b"tampered")
        with self.assertRaisesRegex(EnbVirtualLayerError, "active ENB wrapper package failed verification"):
            prepare_enb_virtual_layers(self.game)

    def test_enb_layer_destination_collision_with_skse_is_refused(self):
        self._activate_stack()
        with self.assertRaisesRegex(EnbVirtualLayerError, "collides with an existing virtual layer"):
            prepare_enb_virtual_layers(
                self.game,
                reserved_destinations={"ENBSERIES.INI", "Data/Scripts/actor.pex"},
            )

    def test_existing_physical_game_root_dll_is_never_shadowed(self):
        self._activate_stack()
        (self.game / "d3d11.dll").write_bytes(b"user-owned physical wrapper")
        with self.assertRaisesRegex(EnbVirtualLayerError, "existing physical Skyrim file"):
            prepare_enb_virtual_layers(self.game)
        self.assertEqual((self.game / "d3d11.dll").read_bytes(), b"user-owned physical wrapper")

    def test_existing_physical_preset_asset_is_never_shadowed(self):
        self._activate_stack()
        (self.game / "enbseries").mkdir()
        (self.game / "enbseries/effect.fx").write_bytes(b"user-owned shader")
        with self.assertRaisesRegex(EnbVirtualLayerError, "existing physical Skyrim file"):
            prepare_enb_virtual_layers(self.game)
        self.assertEqual((self.game / "enbseries/effect.fx").read_bytes(), b"user-owned shader")

    def test_existing_case_variant_destination_is_refused(self):
        self._activate_stack()
        (self.game / "ENBSERIES.INI").write_bytes(b"user-owned preset")
        with self.assertRaisesRegex(EnbVirtualLayerError, "case-insensitive collision"):
            prepare_enb_virtual_layers(self.game)

    def test_destination_parent_symlink_is_refused(self):
        self._activate_stack()
        outside = self.root / "outside"
        outside.mkdir()
        (self.game / "enbseries").symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(EnbVirtualLayerError, "symlink"):
            prepare_enb_virtual_layers(self.game)


    def test_selected_profile_is_mounted_as_opaque_folder_after_wrapper(self):
        wrapper = self._import(self._archive("wrapper.zip", {
            "WrapperVersion/d3d11.dll": b"ENB wrapper",
            "WrapperVersion/d3dcompiler_46e.dll": b"ENB compiler",
        }), "wrapper")
        set_active_enb_package(self.game, "wrapper", wrapper)
        profile = create_enb_profile(self.game, "Custom")
        profile_path = Path(profile["path"])
        (profile_path / "arbitrary.folder").mkdir()
        (profile_path / "arbitrary.folder" / "custom.anything").write_bytes(b"not classified")
        (profile_path / "enblocal.ini").write_text("user supplied")
        set_active_enb_profile(self.game, profile["profile_id"])
        result = prepare_enb_virtual_layers(self.game)
        self.assertEqual(result["layer_types"], ["enb-wrapper", "enb-profile"])
        self.assertEqual(result["layers"][-1]["profile_id"], profile["profile_id"])
        self.assertEqual(set(result["layers"][-1]["files"]), {"arbitrary.folder/custom.anything", "enblocal.ini"})
        self.assertEqual((profile_path / "enblocal.ini").read_text(), "user supplied")

    def test_profile_symlinks_and_case_collisions_fail_closed(self):
        wrapper = self._import(self._archive("wrapper.zip", {
            "WrapperVersion/d3d11.dll": b"ENB wrapper",
            "WrapperVersion/d3dcompiler_46e.dll": b"ENB compiler",
        }), "wrapper")
        set_active_enb_package(self.game, "wrapper", wrapper)
        profile = create_enb_profile(self.game, "Unsafe")
        profile_path = Path(profile["path"])
        (profile_path / "effect.fx").write_bytes(b"one")
        (profile_path / "EFFECT.FX").write_bytes(b"two")
        set_active_enb_profile(self.game, profile["profile_id"])
        with self.assertRaisesRegex(EnbVirtualLayerError, "case-insensitive"):
            prepare_enb_virtual_layers(self.game)
        (profile_path / "EFFECT.FX").unlink()
        outside = self.root / "outside.fx"
        outside.write_bytes(b"outside")
        (profile_path / "linked.fx").symlink_to(outside)
        with self.assertRaisesRegex(EnbVirtualLayerError, "symlink"):
            prepare_enb_virtual_layers(self.game)


    def test_profile_case_colliding_directories_are_refused(self):
        wrapper = self._import(self._archive("wrapper.zip", {
            "WrapperVersion/d3d11.dll": b"ENB wrapper",
            "WrapperVersion/d3dcompiler_46e.dll": b"ENB compiler",
        }), "wrapper")
        set_active_enb_package(self.game, "wrapper", wrapper)
        profile = create_enb_profile(self.game, "Directory collision")
        profile_path = Path(profile["path"])
        (profile_path / "Textures").mkdir()
        (profile_path / "textures").mkdir()
        (profile_path / "Textures" / "a.bin").write_bytes(b"a")
        (profile_path / "textures" / "b.bin").write_bytes(b"b")
        set_active_enb_profile(self.game, profile["profile_id"])
        with self.assertRaisesRegex(EnbVirtualLayerError, "case-insensitive path/type collisions"):
            prepare_enb_virtual_layers(self.game)


    def test_profile_linux_filename_with_backslash_is_refused(self):
        wrapper = self._import(self._archive("wrapper.zip", {
            "WrapperVersion/d3d11.dll": b"ENB wrapper",
            "WrapperVersion/d3dcompiler_46e.dll": b"ENB compiler",
        }), "wrapper")
        set_active_enb_package(self.game, "wrapper", wrapper)
        profile = create_enb_profile(self.game, "Backslash")
        profile_path = Path(profile["path"])
        (profile_path / "bad\\name.ini").write_bytes(b"unsafe path")
        set_active_enb_profile(self.game, profile["profile_id"])
        with self.assertRaisesRegex(EnbVirtualLayerError, "POSIX separators"):
            prepare_enb_virtual_layers(self.game)


if __name__ == "__main__":
    unittest.main()
