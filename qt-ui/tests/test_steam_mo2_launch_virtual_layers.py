"""Production MO2 launch-adapter regressions for optional SKSE and ENB layers."""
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
import enb_selection
import steam_mo2_launch
from enb_manager import apply_enb_package, import_enb_archive
from enb_selection import set_enb_launch_package
from enb_virtual_layer import (
    load_enb_runtime_config_overrides,
    persist_enb_runtime_config_snapshot,
)
from steam_mo2_launch import (
    create_skse_virtual_session,
    launch_skyrim_direct_in_skyrim_prefix,
)
import virtual_deployment_session
from virtual_deployment_session import (
    _cleanup_completed_session_directory,
    recover_stale_virtual_deployment_sessions,
)


class SteamMo2LaunchVirtualLayerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.game = self.root / "Skyrim Special Edition"
        self.game.mkdir()
        (self.game / "SkyrimSE.exe").write_bytes(b"fixture Skyrim executable")
        self.prefix = self.root / "compatdata-489830"
        self.prefix.mkdir()
        self.install = self.root / "MO2"
        self.install.mkdir()
        self.data = self.root / "wyrd-data"
        self.backend = {
            "available": True,
            "fuse_overlayfs": sys.executable,
            "fusermount": sys.executable,
            "unshare": sys.executable,
            "mount": sys.executable,
            "umount": sys.executable,
        }
        self.managed_patch = patch.object(
            enb_manager, "managed_paths", return_value={"root": self.data},
        )
        self.managed_patch.start()
        self.addCleanup(self.managed_patch.stop)
        self.launch_managed_patch = patch.object(
            steam_mo2_launch, "managed_paths", return_value={"root": self.data},
        )
        self.launch_managed_patch.start()
        self.addCleanup(self.launch_managed_patch.stop)
        self.backend_patch = patch.object(
            steam_mo2_launch, "inspect_virtual_deployment_backend",
            return_value=self.backend,
        )
        self.backend_patch.start()
        self.addCleanup(self.backend_patch.stop)

    def _archive(self, name: str, entries: dict[str, bytes]) -> Path:
        archive = self.root / name
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as handle:
            for path, content in entries.items():
                handle.writestr(path, content)
        return archive

    def _import_and_select_enb(self, *, binary=True, setup=True, setup_files=None):
        binary_id = None
        setup_id = None
        if binary:
            archive = self._archive("ENB-wrapper.zip", {
                "WrapperVersion/d3d11.dll": b"ENB d3d11 wrapper",
            })
            imported = import_enb_archive(self.game, archive, "binaries")
            self.assertTrue(imported["ok"], imported)
            binary_id = imported["package_id"]
            selected = set_enb_launch_package(self.game, "binaries", binary_id)
            self.assertTrue(selected["ok"], selected)
        if setup:
            entries = setup_files or {
                "Preset/enbseries.ini": b"[GLOBAL]\nUseEffect=true\n",
                "Preset/enbseries/effect.fx": b"fixture ENB effect",
            }
            archive = self._archive("ENB-preset.zip", entries)
            imported = import_enb_archive(self.game, archive, "setups")
            self.assertTrue(imported["ok"], imported)
            setup_id = imported["package_id"]
            selected = set_enb_launch_package(self.game, "setups", setup_id)
            self.assertTrue(selected["ok"], selected)
        return binary_id, setup_id

    def _make_skse_layer(self):
        layer_root = self.data / "virtual-deployment" / "games" / "test-skse" / "layers" / "skse-fixture"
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
            "source_manifest_sha256": "c" * 64,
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
        return {
            "ok": True,
            "state": "prepared",
            "layer_path": str(payload),
            "layer_id": layer_id,
            "file_count": len(records),
            "runtime": "1.6.1170.0",
            "skse_version": "2.2.6",
        }, payload

    def _create(self, staged):
        context = patch.object(
            steam_mo2_launch, "prepare_skse_virtual_layer",
            return_value=staged,
        )
        context.start()
        self.addCleanup(context.stop)
        return create_skse_virtual_session(
            self.game, self.root, [sys.executable, "-c", "pass"],
            self.install, self.prefix,
        )

    def test_production_session_composes_skse_and_selected_enb_and_preserves_runtime_ini(self):
        _binary_id, setup_id = self._import_and_select_enb()
        runtime_ini = self.root / "runtime-enbseries.ini"
        runtime_ini.write_text("[GLOBAL]\nUserChangedSetting=true\n", encoding="utf-8")
        persist_enb_runtime_config_snapshot(self.game, setup_id, "enbseries.ini", runtime_ini)
        physical_before = {
            item.relative_to(self.game).as_posix(): item.read_bytes()
            for item in self.game.rglob("*") if item.is_file()
        }
        staged, skse_payload = self._make_skse_layer()

        result = self._create(staged)

        self.assertFalse(result["skse_disabled"])
        self.assertEqual(
            result["layer_stack"]["layer_types"],
            ["skse", "enb-binaries", "enb-setups"],
        )
        config = result["session"]["config"]
        self.assertEqual(
            config["layers_low_to_high"],
            [str(skse_payload.resolve()), *[
                item["payload_path"] for item in result["enb_layers"]
            ]],
        )
        self.assertIn("d3d11.dll", config["required_overlay_files"])
        self.assertIn("skse64_loader.exe", config["required_overlay_files"])
        setup_layer = next(item for item in result["enb_layers"] if item["layer_type"] == "enb-setups")
        self.assertEqual(
            (Path(setup_layer["payload_path"]) / "enbseries.ini").read_bytes(),
            runtime_ini.read_bytes(),
        )
        physical_after = {
            item.relative_to(self.game).as_posix(): item.read_bytes()
            for item in self.game.rglob("*") if item.is_file()
        }
        self.assertEqual(physical_after, physical_before)

    def test_skse_only_produces_a_single_skse_lower_layer(self):
        staged, _payload = self._make_skse_layer()
        result = self._create(staged)
        self.assertEqual(result["layer_stack"]["layer_types"], ["skse"])
        self.assertEqual(result["enb_layers"], [])
        self.assertEqual(len(result["session"]["config"]["layers_low_to_high"]), 1)

    def test_enb_only_is_supported_when_skse_was_explicitly_disabled(self):
        self._import_and_select_enb(binary=True, setup=True)
        result = self._create({
            "ok": False,
            "state": "disabled",
            "disabled_by_user": True,
            "message": "SKSE was explicitly removed.",
        })
        self.assertTrue(result["skse_disabled"])
        self.assertEqual(
            result["layer_stack"]["layer_types"],
            ["enb-binaries", "enb-setups"],
        )
        self.assertEqual(len(result["session"]["config"]["layers_low_to_high"]), 2)

    def test_runtime_ini_changes_are_persisted_in_wyrd_storage_and_reused_next_launch(self):
        _binary_id, setup_id = self._import_and_select_enb(binary=False, setup=True)
        disabled_skse = {
            "ok": False,
            "state": "disabled",
            "disabled_by_user": True,
            "message": "SKSE was explicitly removed.",
        }
        first = self._create(disabled_skse)
        config = first["session"]["config"]
        self.assertEqual(
            config["enb_runtime_config_writeback"],
            {"package_id": setup_id, "paths": ["enbseries.ini"]},
        )

        changed_ini = "[GLOBAL]\\nUserChangedDuringPlay=true\\n".encode("utf-8")
        upper_file = Path(config["upper_dir"]) / "enbseries.ini"
        upper_file.write_bytes(changed_ini)
        removed = _cleanup_completed_session_directory(
            config,
            namespace_identity=None,
            mount_still_present=False,
            child_process=None,
        )
        self.assertTrue(removed)
        self.assertFalse(Path(config["session_root"]).exists())

        persisted = load_enb_runtime_config_overrides(self.game, setup_id)
        self.assertEqual(persisted["files"]["enbseries.ini"]["size"], len(changed_ini))
        self.assertEqual(Path(persisted["sources"]["enbseries.ini"]).read_bytes(), changed_ini)

        second = self._create(disabled_skse)
        setup_layer = next(
            item for item in second["enb_layers"] if item["layer_type"] == "enb-setups"
        )
        self.assertEqual(
            (Path(setup_layer["payload_path"]) / "enbseries.ini").read_bytes(),
            changed_ini,
        )
        self.assertNotEqual(
            first["layer_stack"]["layers"][-1]["layer_id"],
            second["layer_stack"]["layers"][-1]["layer_id"],
        )

    def test_crashed_session_configs_are_salvaged_before_stale_overlay_is_deleted(self):
        config_paths = {
            "enblocal.ini": b"[PROXY]\\nEnableProxyLibrary=true\\n",
            "enbseries.ini": b"[GLOBAL]\\nRecoveredAfterCrash=true\\n",
            "enbseries/_locationweather.ini": b"[LOCATION]\\nRecovered=true\\n",
            "enbseries/_weatherlist.ini": b"[WEATHER]\\nRecovered=true\\n",
        }
        _binary_id, setup_id = self._import_and_select_enb(
            binary=False,
            setup=True,
            setup_files={
                **config_paths,
                "enbseries/effect.fx": b"fixture ENB effect",
            },
        )
        disabled_skse = {
            "ok": False,
            "state": "disabled",
            "disabled_by_user": True,
            "message": "SKSE was explicitly removed.",
        }
        crashed = self._create(disabled_skse)
        config = crashed["session"]["config"]
        for relative, content in config_paths.items():
            upper_file = Path(config["upper_dir"]).joinpath(*relative.split("/"))
            upper_file.parent.mkdir(parents=True, exist_ok=True)
            upper_file.write_bytes(content)
        # An unrelated file in the upper must never be copied into ENB state.
        (Path(config["upper_dir"]) / "user-notes.txt").write_text(
            "not an ENB runtime config", encoding="utf-8",
        )

        recovery = recover_stale_virtual_deployment_sessions(
            self.data / "virtual-deployment", self.game,
        )

        self.assertTrue(recovery["ok"], recovery)
        self.assertEqual(len(recovery["recovered"]), 1)
        self.assertTrue(recovery["recovered"][0]["removed"])
        self.assertFalse(Path(config["session_root"]).exists())
        persisted = load_enb_runtime_config_overrides(self.game, setup_id)
        self.assertEqual(set(persisted["files"]), set(config_paths))
        for relative, content in config_paths.items():
            self.assertEqual(Path(persisted["sources"][relative]).read_bytes(), content)

        next_session = self._create(disabled_skse)
        setup_layer = next(
            item for item in next_session["enb_layers"]
            if item["layer_type"] == "enb-setups"
        )
        for relative, content in config_paths.items():
            self.assertEqual(
                setup_layer["payload_path"] and Path(setup_layer["payload_path"]).joinpath(*relative.split("/")).read_bytes(),
                content,
            )

    def test_crash_recovery_retains_overlay_if_enb_config_backup_fails(self):
        self._import_and_select_enb(binary=False, setup=True)
        disabled_skse = {
            "ok": False,
            "state": "disabled",
            "disabled_by_user": True,
            "message": "SKSE was explicitly removed.",
        }
        crashed = self._create(disabled_skse)
        config = crashed["session"]["config"]
        (Path(config["upper_dir"]) / "enbseries.ini").write_text(
            "[GLOBAL]\\nDoNotLoseMe=true\\n", encoding="utf-8",
        )

        with patch.object(
            virtual_deployment_session,
            "_persist_session_enb_runtime_configs",
            side_effect=virtual_deployment_session.VirtualDeploymentSessionError(
                "simulated ENB snapshot failure"
            ),
        ):
            recovery = recover_stale_virtual_deployment_sessions(
                self.data / "virtual-deployment", self.game,
            )

        self.assertFalse(recovery["ok"])
        self.assertTrue(Path(config["session_root"]).is_dir())
        self.assertIn("simulated ENB snapshot failure", recovery["message"])

    def test_neither_layer_enabled_keeps_existing_base_only_fallback(self):
        result = self._create({
            "ok": False,
            "state": "disabled",
            "disabled_by_user": True,
            "message": "SKSE was explicitly removed.",
        })
        self.assertTrue(result["disabled"])
        self.assertNotIn("session", result)
        self.assertEqual(result["enb_layers"], [])

    def test_invalid_enb_launch_selection_fails_closed_before_session_creation(self):
        staged, _payload = self._make_skse_layer()
        with patch.object(
            steam_mo2_launch, "load_enb_launch_selection",
            side_effect=RuntimeError("ENB launch selection could not be verified."),
        ):
            context = patch.object(
                steam_mo2_launch, "prepare_skse_virtual_layer",
                return_value=staged,
            )
            context.start()
            self.addCleanup(context.stop)
            with self.assertRaisesRegex(RuntimeError, "ENB launch selection could not be verified"):
                create_skse_virtual_session(
                    self.game, self.root, [sys.executable, "-c", "pass"],
                    self.install, self.prefix,
                )
        game_key = hashlib.sha256(str(self.game.resolve()).encode()).hexdigest()[:24]
        self.assertFalse(
            (self.data / "virtual-deployment" / "games" / game_key / "sessions").exists()
        )


    def test_all_missing_legacy_enb_record_is_ignored_by_new_disabled_selection(self):
        archive = self._archive("Legacy-ENB-preset.zip", {
            "Preset/enbseries.ini": b"[GLOBAL]\n",
            "Preset/enbseries/effect.fx": b"fixture effect",
        })
        imported = import_enb_archive(self.game, archive, "setups")
        package_id = imported["package_id"]
        apply_enb_package(self.game, "setups", package_id)
        legacy_path = enb_manager._active_path(self.game, "setups")
        legacy_record = enb_manager._read_active_record(self.game, "setups")
        for relative in legacy_record["files"]:
            (self.game / relative).unlink()

        staged, _payload = self._make_skse_layer()
        result = self._create(staged)

        self.assertEqual(result["layer_stack"]["layer_types"], ["skse"])
        self.assertEqual(result["enb_layers"], [])
        self.assertTrue(legacy_path.is_file())
        selection = enb_selection.inspect_enb_launch_selection(self.game)
        self.assertTrue(selection["ok"], selection)
        self.assertFalse(selection["enabled"])
        self.assertEqual(selection["legacy"]["setups"]["status"], "stale_missing")


    def test_physical_enb_signature_blocks_mo2_launch_with_default_disabled_selection(self):
        (self.game / "enblocal.ini").write_text("[PROXY]\n", encoding="utf-8")
        staged = {
            "ok": False,
            "state": "disabled",
            "disabled_by_user": True,
            "message": "SKSE was explicitly removed.",
        }
        with patch.object(
            steam_mo2_launch, "prepare_skse_virtual_layer",
            return_value=staged,
        ):
            with self.assertRaisesRegex(RuntimeError, "already present in the physical Skyrim folder"):
                create_skse_virtual_session(
                    self.game, self.root, [sys.executable, "-c", "pass"],
                    self.install, self.prefix,
                )

    def test_direct_unmodded_launch_refuses_physical_enb_signature(self):
        (self.game / "enblocal.ini").write_text("[PROXY]\n", encoding="utf-8")

        result = launch_skyrim_direct_in_skyrim_prefix(
            self.root / "missing-proton", self.game,
            home=self.root, steam_root_path=self.root,
        )

        self.assertFalse(result["ok"])
        self.assertIn("already present in the physical Skyrim folder", result["message"])

    def test_skse_and_enb_destination_collision_refuses_session(self):
        self._import_and_select_enb(
            binary=False,
            setup=True,
            setup_files={"Preset/Data/Scripts/actor.pex": b"colliding ENB setup payload"},
        )
        staged, _payload = self._make_skse_layer()
        with patch.object(
            steam_mo2_launch, "prepare_skse_virtual_layer",
            return_value=staged,
        ):
            with self.assertRaisesRegex(RuntimeError, "destination collision"):
                create_skse_virtual_session(
                    self.game, self.root, [sys.executable, "-c", "pass"],
                    self.install, self.prefix,
                )


if __name__ == "__main__":
    unittest.main()
