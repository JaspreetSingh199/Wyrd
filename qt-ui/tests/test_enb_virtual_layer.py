"""Tests for importing existing ENB packages into the common virtual-layer contract."""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import enb_manager
from enb_manager import create_enb_profile, import_enb_archive
from enb_virtual_layer import EnbVirtualLayerError, prepare_enb_virtual_layers
from virtual_deployment_session import create_virtual_session_config
from virtual_layer_contract import (
    VirtualLayerContractError,
    verify_virtual_layer,
    verify_virtual_layer_stack,
)


class EnbVirtualLayerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = self.root / "wyrd-data"
        self.game = self.root / "Skyrim Special Edition"
        self.game.mkdir()
        (self.game / "SkyrimSE.exe").write_bytes(b"fixture Skyrim executable")
        self.prefix = self.root / "compatdata-489830"
        self.prefix.mkdir()
        self.mo2_install = self.root / "MO2"
        self.mo2_install.mkdir()
        self.paths_patch = patch.object(
            enb_manager, "managed_paths", return_value={"root": self.data},
        )
        self.paths_patch.start()
        self.addCleanup(self.paths_patch.stop)

    def _archive(self, name: str, entries: dict[str, bytes]) -> Path:
        archive = self.root / name
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as package:
            for member, content in entries.items():
                package.writestr(member, content)
        return archive

    def _import_setup(self, name: str, entries: dict[str, bytes]) -> str:
        archive = self._archive(name + ".zip", {
            f"{name}/{relative}": content for relative, content in entries.items()
        })
        result = import_enb_archive(self.game, archive, "setups")
        self.assertTrue(result["ok"], result)
        return result["package_id"]

    def _make_skse_layer(self) -> Path:
        layer_root = self.root / "staged-skse" / "skse-fixture"
        payload = layer_root / "payload"
        files = {
            "skse64_loader.exe": b"fixture SKSE loader",
            "skse64_1_6_1170.dll": b"fixture SKSE runtime",
            "Data/Scripts/actor.pex": b"fixture SKSE script",
        }
        records = {}
        for relative, content in files.items():
            destination = payload.joinpath(*relative.split("/"))
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(content)
            records[relative] = {
                "sha256": hashlib.sha256(content).hexdigest(),
                "size": len(content),
            }
        fingerprint = {
            "game_path": str(self.game.resolve()),
            "game_runtime": "1.6.1170.0",
            "distribution": "steam",
            "skse_version": "2.2.6",
            "source_manifest_sha256": "b" * 64,
            "files": records,
        }
        layer_id = hashlib.sha256(
            json.dumps(fingerprint, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        (layer_root / "layer.json").write_text(json.dumps({
            "schema": 1,
            "managed_by": "Wyrd-SKSE-VirtualLayer",
            "layer_id": layer_id,
            "source_game_path": fingerprint["game_path"],
            "source_manifest_sha256": fingerprint["source_manifest_sha256"],
            "game_runtime": fingerprint["game_runtime"],
            "distribution": fingerprint["distribution"],
            "skse_version": fingerprint["skse_version"],
            "files": records,
        }), encoding="utf-8")
        return payload

    def test_existing_enb_importer_prepares_layers_that_share_one_session_with_skse(self):
        original_game_files = {
            item.relative_to(self.game).as_posix(): item.read_bytes()
            for item in self.game.rglob("*") if item.is_file()
        }
        binaries_archive = self._archive("ENB-Wrappers.zip", {
            "WrapperVersion/d3d11.dll": b"ENB wrapper bytes",
            "WrapperVersion/d3dcompiler_46e.dll": b"ENB compiler bytes",
            "WrapperVersion/dxgi.dll": b"ReShade proxy must stay excluded",
        })
        binaries = import_enb_archive(self.game, binaries_archive, "binaries")
        self.assertTrue(binaries["ok"], binaries)
        self.assertEqual(binaries["ignored_dlls"], ["WrapperVersion/dxgi.dll"])

        base = self._import_setup("Full Quality", {
            "enbseries.ini": b"[FULL QUALITY]\n",
            "enbseries/effect.fx": b"base effect",
        })
        dof = self._import_setup("Stronger DOF", {
            "enbseries.ini": b"[STRONGER DOF]\n",
            "enbseries/effect.fx": b"stronger effect",
            "enbseries/dof.fx": b"dof effect",
        })
        profile = create_enb_profile(
            self.game, "NVT Full Quality + Stronger DOF", base, [dof],
        )
        setup_record = enb_manager._load_package("setups", profile["package_id"])
        self.assertEqual(setup_record["package_type"], "profile")
        self.assertEqual(set(setup_record["files"]), {
            "enbseries.ini", "enbseries/effect.fx", "enbseries/dof.fx",
        })

        enb_layers = prepare_enb_virtual_layers(
            self.game,
            binary_package_id=binaries["package_id"],
            setup_package_id=profile["package_id"],
        )
        self.assertTrue(enb_layers["ok"])
        self.assertEqual(
            [item["layer_type"] for item in enb_layers["layers"]],
            ["enb-binaries", "enb-setups"],
        )
        self.assertEqual(enb_layers["file_count"], 5)
        self.assertFalse((self.game / "d3d11.dll").exists())
        self.assertFalse((self.game / "enbseries.ini").exists())

        skse_payload = self._make_skse_layer()
        stack = verify_virtual_layer_stack(
            [skse_payload, *enb_layers["payload_paths"]],
            expected_game_path=self.game,
        )
        self.assertEqual(stack["layer_types"], ["skse", "enb-binaries", "enb-setups"])
        self.assertEqual(stack["file_count"], 8)
        self.assertIn("d3d11.dll", stack["required_overlay_files"])
        self.assertIn("skse64_loader.exe", stack["required_overlay_files"])

        backend = {
            "available": True,
            "fuse_overlayfs": sys.executable,
            "fusermount": sys.executable,
            "unshare": sys.executable,
            "mount": sys.executable,
            "umount": sys.executable,
        }
        session = create_virtual_session_config(
            self.data / "virtual-deployment",
            self.game,
            stack["payload_paths"],
            [sys.executable, "-c", "pass"],
            self.game,
            self.prefix,
            backend=backend,
            required_overlay_files=stack["required_overlay_files"],
        )
        config = session["config"]
        self.assertEqual(config["layers_low_to_high"], stack["payload_paths"])
        lower_dir = config["overlay_command"][3].split("lowerdir=", 1)[1].split(",upperdir=", 1)[0]
        self.assertEqual(
            lower_dir.split(":"),
            [*reversed(stack["payload_paths"]), str(self.game.resolve())],
        )
        self.assertEqual(
            {
                item.relative_to(self.game).as_posix(): item.read_bytes()
                for item in self.game.rglob("*") if item.is_file()
            },
            original_game_files,
        )

    def test_enb_layer_is_reused_only_when_its_manifest_and_payload_still_verify(self):
        setup_id = self._import_setup("Preset", {
            "enbseries.ini": b"[GLOBAL]\n",
            "enbseries/effect.fx": b"effect",
        })
        first = prepare_enb_virtual_layers(self.game, setup_package_id=setup_id)
        second = prepare_enb_virtual_layers(self.game, setup_package_id=setup_id)
        self.assertEqual(first["payload_paths"], second["payload_paths"])
        self.assertEqual(first["layers"][0]["layer_id"], second["layers"][0]["layer_id"])

        changed = Path(first["payload_paths"][0]) / "enbseries.ini"
        changed.write_bytes(b"tampered")
        with self.assertRaisesRegex(EnbVirtualLayerError, "cannot be trusted"):
            prepare_enb_virtual_layers(self.game, setup_package_id=setup_id)

    def test_enb_layer_rejects_a_different_game_root(self):
        setup_id = self._import_setup("Preset", {"enbseries.ini": b"[GLOBAL]\n"})
        prepared = prepare_enb_virtual_layers(self.game, setup_package_id=setup_id)
        other_game = self.root / "Other Skyrim"
        other_game.mkdir()
        (other_game / "SkyrimSE.exe").write_bytes(b"other game")
        with self.assertRaisesRegex(VirtualLayerContractError, "different Skyrim"):
            verify_virtual_layer(
                prepared["payload_paths"][0], expected_game_path=other_game,
            )

    def test_enb_layer_refuses_extra_untracked_files(self):
        setup_id = self._import_setup("Preset", {"enbseries.ini": b"[GLOBAL]\n"})
        prepared = prepare_enb_virtual_layers(self.game, setup_package_id=setup_id)
        (Path(prepared["payload_paths"][0]) / "injected.txt").write_text("not recorded", encoding="utf-8")
        with self.assertRaisesRegex(VirtualLayerContractError, "unrecorded files"):
            verify_virtual_layer(prepared["payload_paths"][0], expected_game_path=self.game)

    def test_enb_preparation_refuses_a_modified_imported_package(self):
        setup_id = self._import_setup("Preset", {"enbseries.ini": b"[GLOBAL]\n"})
        package_payload = enb_manager._package_path("setups", setup_id) / "payload"
        (package_payload / "enbseries.ini").write_text("[TAMPERED]\n", encoding="utf-8")
        with self.assertRaisesRegex(EnbVirtualLayerError, "not verified"):
            prepare_enb_virtual_layers(self.game, setup_package_id=setup_id)

    def test_layer_stack_rejects_unreviewed_cross_layer_destination_collisions(self):
        skse_payload = self._make_skse_layer()
        setup_id = self._import_setup("Preset", {"Data/Scripts/actor.pex": b"replacement"})
        prepared = prepare_enb_virtual_layers(self.game, setup_package_id=setup_id)
        with self.assertRaisesRegex(VirtualLayerContractError, "destination collision"):
            verify_virtual_layer_stack(
                [skse_payload, *prepared["payload_paths"]],
                expected_game_path=self.game,
            )


if __name__ == "__main__":
    unittest.main()
