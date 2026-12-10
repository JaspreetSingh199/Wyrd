"""Production MO2 launch composition tests for SKSE and ENB OverlayFS layers."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import steam_mo2_launch
from steam_mo2_launch import create_skse_virtual_session


class SteamMo2LaunchEnbTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.game = self.root / "Skyrim"
        self.game.mkdir()
        (self.game / "SkyrimSE.exe").write_bytes(b"fixture executable")
        self.prefix = self.root / "compatdata-489830"
        self.prefix.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()
        self.install = self.root / "MO2"
        self.install.mkdir()
        self.command = [sys.executable, "-c", "pass"]

    def _skse_fixture(self):
        layer_root = self.root / "skse-layer"
        payload = layer_root / "payload"
        payload.mkdir(parents=True, exist_ok=True)
        (payload / "skse64_loader.exe").write_bytes(b"loader")
        (payload / "skse64_1_6_1170.dll").write_bytes(b"runtime")
        manifest = {"source_game_path": str(self.game)}
        (layer_root / "layer.json").write_text(json.dumps(manifest), encoding="utf-8")
        staged = {
            "ok": True,
            "layer_path": str(payload),
            "layer_id": "a" * 64,
            "file_count": 2,
            "runtime": "1.6.1170.0",
            "skse_version": "2.2.6",
        }
        info = {
            "layer_id": "a" * 64,
            "file_count": 2,
            "runtime": "1.6.1170.0",
            "skse_version": "2.2.6",
            "loader_sha256": "b" * 64,
            "files": {
                "skse64_loader.exe": {"sha256": "b" * 64, "size": 6},
                "skse64_1_6_1170.dll": {"sha256": "c" * 64, "size": 7},
            },
        }
        return staged, payload, info

    def _enb_fixture(self):
        wrapper = self.root / "enb-wrapper"
        preset = self.root / "enb-preset"
        wrapper.mkdir()
        preset.mkdir()
        (wrapper / "d3d11.dll").write_bytes(b"wrapper")
        (preset / "enbseries.ini").write_bytes(b"preset")
        return {
            "layers": [
                {
                    "layer_type": "enb-wrapper",
                    "package_id": "d" * 32,
                    "package_name": "Wrapper",
                    "payload_path": wrapper,
                    "files": {"d3d11.dll": {"sha256": "d" * 64, "size": 7}},
                },
                {
                    "layer_type": "enb-profile",
                    "package_id": "e" * 32,
                    "package_name": "Preset",
                    "payload_path": preset,
                    "files": {"enbseries.ini": {"sha256": "e" * 64, "size": 6}},
                },
            ],
            "payload_paths": [wrapper, preset],
            "required_overlay_files": {
                "d3d11.dll": "d" * 64,
                "enbseries.ini": "e" * 64,
            },
            "layer_types": ["enb-wrapper", "enb-profile"],
        }

    def _create(self, staged, enb, *, require_skse=False):
        _unused_staged, _unused_payload, info = self._skse_fixture()
        with (
            patch.object(steam_mo2_launch, "prepare_skse_virtual_layer", return_value=staged),
            patch.object(steam_mo2_launch, "_load_verified_skse_virtual_layer", return_value=info),
            patch.object(
                steam_mo2_launch, "inspect_virtual_deployment_backend",
                return_value={"available": True, "message": "ready"},
            ),
            patch.object(
                steam_mo2_launch, "prepare_enb_virtual_layers", return_value=enb,
            ),
            patch.object(
                steam_mo2_launch, "create_virtual_session_config",
                return_value={"config_path": self.root / "session.json"},
            ) as create_session,
        ):
            result = create_skse_virtual_session(
                self.game, self.home, self.command, self.install, self.prefix,
                require_skse=require_skse,
            )
        return result, create_session

    def test_skse_wrapper_preset_compose_one_session_in_expected_order(self):
        staged, skse_payload, _info = self._skse_fixture()
        enb = self._enb_fixture()
        result, create_session = self._create(staged, enb)

        self.assertIn("session", result)
        self.assertFalse(result["disabled"])
        self.assertEqual(
            result["layer_order"],
            ["skse", "enb-wrapper", "enb-profile"],
        )
        args = create_session.call_args.args
        self.assertEqual(args[2], [skse_payload, *enb["payload_paths"]])
        kwargs = create_session.call_args.kwargs
        self.assertEqual(
            kwargs["required_overlay_files"],
            {
                "skse64_loader.exe": "b" * 64,
                "skse64_1_6_1170.dll": "c" * 64,
                "d3d11.dll": "d" * 64,
                "enbseries.ini": "e" * 64,
            },
        )
        self.assertEqual(
            [item["package_id"] for item in result["enb_layers"]],
            ["d" * 32, "e" * 32],
        )

    def test_skse_only_launch_keeps_the_existing_layer_order(self):
        staged, skse_payload, _info = self._skse_fixture()
        enb = {"layers": [], "payload_paths": [], "required_overlay_files": {}, "layer_types": []}
        result, create_session = self._create(staged, enb)

        self.assertEqual(result["layer_order"], ["skse"])
        self.assertEqual(create_session.call_args.args[2], [skse_payload])
        self.assertEqual(
            set(create_session.call_args.kwargs["required_overlay_files"]),
            {"skse64_loader.exe", "skse64_1_6_1170.dll"},
        )

    def test_enb_only_launch_uses_overlay_when_skse_is_explicitly_disabled(self):
        staged = {"ok": False, "state": "disabled", "disabled_by_user": True}
        enb = self._enb_fixture()
        result, create_session = self._create(staged, enb)

        self.assertTrue(result["disabled"])
        self.assertTrue(result["skse_disabled"])
        self.assertIn("session", result)
        self.assertEqual(result["layer_order"], ["enb-wrapper", "enb-profile"])
        self.assertEqual(create_session.call_args.args[2], enb["payload_paths"])

    def test_no_selected_enb_and_explicit_skse_removal_returns_base_only_fallback(self):
        staged = {"ok": False, "state": "disabled", "disabled_by_user": True}
        enb = {"layers": [], "payload_paths": [], "required_overlay_files": {}, "layer_types": []}
        result, create_session = self._create(staged, enb)

        self.assertTrue(result["disabled"])
        self.assertNotIn("session", result)
        create_session.assert_not_called()

    def test_explicit_skse_loader_target_is_refused_when_skse_is_disabled(self):
        staged = {"ok": False, "state": "disabled", "disabled_by_user": True}
        enb = self._enb_fixture()
        with patch.object(
            steam_mo2_launch, "prepare_skse_virtual_layer", return_value=staged,
        ), patch.object(
            steam_mo2_launch, "prepare_enb_virtual_layers", return_value=enb,
        ) as prepare_enb:
            with self.assertRaisesRegex(RuntimeError, "explicitly removed"):
                create_skse_virtual_session(
                    self.game, self.home, self.command, self.install, self.prefix,
                    require_skse=True,
                )
        prepare_enb.assert_not_called()

    def test_active_reshade_dxgi_proxy_blocks_unverified_enb_chaining(self):
        staged, _skse_payload, _info = self._skse_fixture()
        enb = self._enb_fixture()
        with patch.object(
            steam_mo2_launch, "prepare_skse_virtual_layer", return_value=staged,
        ), patch.object(
            steam_mo2_launch, "_load_verified_skse_virtual_layer",
            return_value=self._skse_fixture()[2],
        ), patch.object(
            steam_mo2_launch, "prepare_enb_virtual_layers", return_value=enb,
        ), patch.object(
            steam_mo2_launch, "reshade_launch_override", return_value="dxgi=n,b",
        ), patch.object(
            steam_mo2_launch, "inspect_virtual_deployment_backend",
            return_value={"available": True},
        ), patch.object(
            steam_mo2_launch, "create_virtual_session_config",
        ) as create_session:
            with self.assertRaisesRegex(RuntimeError, "existing DXGI proxy/ReShade"):
                create_skse_virtual_session(
                    self.game, self.home, self.command, self.install, self.prefix,
                )
        create_session.assert_not_called()

    def test_unmanaged_physical_dxgi_proxy_blocks_enb_without_overwriting_it(self):
        staged, _skse_payload, _info = self._skse_fixture()
        enb = self._enb_fixture()
        dxgi = self.game / "dxgi.dll"
        dxgi.write_bytes(b"user-owned DXGI proxy")

        with patch.object(
            steam_mo2_launch, "prepare_skse_virtual_layer", return_value=staged,
        ), patch.object(
            steam_mo2_launch, "_load_verified_skse_virtual_layer",
            return_value=self._skse_fixture()[2],
        ), patch.object(
            steam_mo2_launch, "prepare_enb_virtual_layers", return_value=enb,
        ), patch.object(
            steam_mo2_launch, "reshade_launch_override", return_value=None,
        ), patch.object(
            steam_mo2_launch, "create_virtual_session_config",
        ) as create_session:
            with self.assertRaisesRegex(RuntimeError, "existing DXGI proxy/ReShade"):
                create_skse_virtual_session(
                    self.game, self.home, self.command, self.install, self.prefix,
                )
        create_session.assert_not_called()
        self.assertEqual(dxgi.read_bytes(), b"user-owned DXGI proxy")

    def test_unknown_or_failed_skse_preparation_fails_closed_before_enb_session(self):
        staged = {"ok": False, "state": "error", "message": "No exact runtime match."}
        enb = self._enb_fixture()
        with patch.object(
            steam_mo2_launch, "prepare_skse_virtual_layer", return_value=staged,
        ), patch.object(
            steam_mo2_launch, "prepare_enb_virtual_layers", return_value=enb,
        ) as prepare_enb:
            with self.assertRaisesRegex(RuntimeError, "No exact runtime match"):
                create_skse_virtual_session(
                    self.game, self.home, self.command, self.install, self.prefix,
                )
        prepare_enb.assert_not_called()


if __name__ == "__main__":
    unittest.main()
