"""Regression tests for the session-owned virtual-deployment supervisor."""
from __future__ import annotations

import hashlib
import json
import os
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import virtual_deployment_session
from virtual_deployment_session import (
    VirtualDeploymentSessionError,
    _acquire_session_lock,
    _cleanup_completed_session_directory,
    _verify_required_overlay_files,
    recover_stale_virtual_deployment_sessions,
    build_session_supervisor_command,
    create_virtual_session_config,
    start_virtual_deployment_session,
    validate_launch_environment,
)


class VirtualDeploymentSessionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.game = self._directory("Skyrim")
        (self.game / "SkyrimSE.exe").write_bytes(b"fixture")
        self.layer = self._directory("skse-layer")
        self.prefix = self._directory("compatdata-489830")
        self.install = self._directory("mo2-install")
        self.storage = self.root / "wyrd-data"
        self.backend = {
            "available": True,
            "fuse_overlayfs": sys.executable,
            "fusermount": sys.executable,
            "unshare": sys.executable,
            "mount": sys.executable,
            "umount": sys.executable,
        }
        self.environment = {
            "SteamAppId": "489830",
            "SteamGameId": "489830",
            "STEAM_COMPAT_APP_ID": "489830",
            "STEAM_COMPAT_DATA_PATH": str(self.prefix),
            "WYRD_LAUNCHED": "1",
            "WYRD_LAUNCH_ID": "test-launch-token",
        }

    def _directory(self, name: str) -> Path:
        path = self.root / name
        path.mkdir()
        return path

    def _create_config(self):
        return create_virtual_session_config(
            self.storage, self.game, [self.layer],
            [sys.executable, "-c", "pass"],
            self.install, self.prefix, backend=self.backend,
        )

    def test_validates_exact_skyrim_steamcompat_context(self):
        validate_launch_environment(self.environment, self.prefix)

    def test_rejects_non_489830_steam_app_id(self):
        invalid = dict(self.environment, SteamAppId=" Skyrim ")
        with self.assertRaisesRegex(VirtualDeploymentSessionError, "SteamAppId=489830"):
            validate_launch_environment(invalid, self.prefix)

    def test_rejects_missing_wyrd_launch_token(self):
        invalid = dict(self.environment, WYRD_LAUNCH_ID="")
        with self.assertRaisesRegex(VirtualDeploymentSessionError, "unique launch marker"):
            validate_launch_environment(invalid, self.prefix)

    def test_rejects_mismatched_compatdata_prefix(self):
        wrong_prefix = self._directory("other-prefix")
        invalid = dict(self.environment, STEAM_COMPAT_DATA_PATH=str(wrong_prefix))
        with self.assertRaisesRegex(VirtualDeploymentSessionError, "verified AppID 489830 prefix"):
            validate_launch_environment(invalid, self.prefix)

    def test_each_launch_gets_a_fresh_disposable_upper_work_and_mount(self):
        first = self._create_config()
        first_root = Path(first["session_root"])
        first_upper = Path(first["config"]["upper_dir"])
        first_work = Path(first["config"]["work_dir"])
        first_mount = Path(first["config"]["mount_point"])
        self.assertTrue(first_upper.is_dir())
        self.assertTrue(first_work.is_dir())
        self.assertTrue(first_mount.is_dir())

        # A later launch reaps a configured-but-never-started session before
        # making a fresh set of writable/mount paths.
        second = self._create_config()

        self.assertNotEqual(first["config"]["upper_dir"], second["config"]["upper_dir"])
        self.assertNotEqual(first["config"]["work_dir"], second["config"]["work_dir"])
        self.assertNotEqual(first["config"]["mount_point"], second["config"]["mount_point"])
        self.assertFalse(first_root.exists())
        session_root = Path(second["session_root"])
        self.assertTrue(Path(second["config"]["upper_dir"]).is_dir())
        self.assertTrue(Path(second["config"]["work_dir"]).is_dir())
        self.assertTrue(Path(second["config"]["mount_point"]).is_dir())
        self.assertEqual(Path(second["config"]["upper_dir"]).parent, session_root)
        self.assertEqual(Path(second["config"]["work_dir"]).parent, session_root)
        self.assertEqual(Path(second["config"]["mount_point"]).parent, session_root)
        self.assertTrue(Path(second["config_path"]).is_file())
        self.assertEqual(second["config"]["game_path"], str(self.game.resolve()))
        self.assertEqual(second["config"]["expected_prefix"], str(self.prefix.resolve()))
        self.assertEqual(second["config"]["managed_by"], "Wyrd-VirtualDeploymentSession")

    def test_base_only_launch_still_gets_a_fresh_overlay_without_skse_layers(self):
        session = create_virtual_session_config(
            self.storage, self.game, [],
            [sys.executable, "-c", "pass"],
            self.install, self.prefix, backend=self.backend,
        )

        self.assertEqual(session["config"]["layers_low_to_high"], [])
        self.assertEqual(session["config"]["required_overlay_files"], {})
        self.assertIn(f"lowerdir={self.game}", session["config"]["overlay_command"][3])
        self.assertTrue(Path(session["config"]["upper_dir"]).is_dir())

    def test_completed_session_cleanup_removes_its_entire_transient_overlay_tree(self):
        session = self._create_config()
        session_root = Path(session["session_root"])
        self.assertTrue(session_root.is_dir())

        removed = _cleanup_completed_session_directory(
            session["config"],
            namespace_identity=None,
            mount_still_present=False,
            child_process=None,
        )

        self.assertTrue(removed)
        self.assertFalse(session_root.exists())

    def test_completed_session_cleanup_retains_mount_when_namespace_is_live(self):
        session = self._create_config()
        session_root = Path(session["session_root"])

        with patch(
            "virtual_deployment_session._live_pids_in_mount_namespace",
            return_value=[6543],
        ):
            removed = _cleanup_completed_session_directory(
                session["config"],
                namespace_identity=(1, 2),
                mount_still_present=False,
                child_process=None,
            )

        self.assertFalse(removed)
        self.assertTrue(session_root.is_dir())

    def test_completed_session_cleanup_retains_a_mounted_session(self):
        session = self._create_config()
        session_root = Path(session["session_root"])

        removed = _cleanup_completed_session_directory(
            session["config"],
            namespace_identity=None,
            mount_still_present=True,
            child_process=None,
        )

        self.assertFalse(removed)
        self.assertTrue(session_root.is_dir())

    def test_session_config_pins_required_overlay_file_hashes(self):
        expected = {"skse64_loader.exe": "a" * 64, "skse64_1_6_640.dll": "b" * 64}
        session = create_virtual_session_config(
            self.storage, self.game, [self.layer],
            [sys.executable, "-c", "pass"],
            self.install, self.prefix,
            backend=self.backend,
            required_overlay_files=expected,
        )

        self.assertEqual(session["config"]["required_overlay_files"], expected)

    def test_session_config_rejects_unsafe_required_overlay_paths(self):
        with self.assertRaisesRegex(VirtualDeploymentSessionError, "Unsafe required virtual-overlay path"):
            create_virtual_session_config(
                self.storage, self.game, [self.layer],
                [sys.executable, "-c", "pass"],
                self.install, self.prefix,
                backend=self.backend,
                required_overlay_files={"../outside.exe": "a" * 64},
            )

    def test_private_game_view_must_expose_every_required_skse_file(self):
        loader = self.game / "skse64_loader.exe"
        loader.write_bytes(b"verified loader")
        runtime = self.game / "skse64_1_6_640.dll"
        runtime.write_bytes(b"verified runtime")
        expected = {
            "skse64_loader.exe": hashlib.sha256(loader.read_bytes()).hexdigest(),
            "skse64_1_6_640.dll": hashlib.sha256(runtime.read_bytes()).hexdigest(),
        }

        verified = _verify_required_overlay_files(self.game, expected)

        self.assertEqual(verified, expected)

    def test_private_game_view_refuses_a_missing_skse_loader(self):
        with self.assertRaisesRegex(VirtualDeploymentSessionError, "does not expose the required file"):
            _verify_required_overlay_files(
                self.game,
                {"skse64_loader.exe": "a" * 64},
            )

    def test_private_game_view_refuses_skse_hash_mismatch(self):
        loader = self.game / "skse64_loader.exe"
        loader.write_bytes(b"unexpected loader")
        with self.assertRaisesRegex(VirtualDeploymentSessionError, "unexpected contents"):
            _verify_required_overlay_files(
                self.game,
                {"skse64_loader.exe": "a" * 64},
            )

    def test_private_game_view_refuses_symlinked_skse_file(self):
        outside = self.root / "outside-loader.exe"
        outside.write_bytes(b"verified loader")
        (self.game / "skse64_loader.exe").symlink_to(outside)
        expected = hashlib.sha256(outside.read_bytes()).hexdigest()
        with self.assertRaisesRegex(VirtualDeploymentSessionError, "does not expose the required file"):
            _verify_required_overlay_files(
                self.game,
                {"skse64_loader.exe": expected},
            )


    def test_recovery_stops_the_exact_recorded_orphan_fuse_worker(self):
        session = self._create_config()
        config = session["config"]
        fuse_argv = [str(item) for item in config["overlay_command"]]
        worker_argv = [
            sys.executable,
            str(Path(virtual_deployment_session.__file__).resolve()),
            "--fuse-worker",
            str(Path(session["config_path"]).resolve()),
        ]
        Path(config["fuse_process_path"]).write_text(json.dumps({
            "schema": 1,
            "session_id": config["session_id"],
            "pid": 7890,
            "start_time": 12345,
            "worker_argv": worker_argv,
            "fuse_argv": fuse_argv,
        }), encoding="utf-8")

        pidfd = os.open(os.devnull, os.O_RDONLY)
        with (
            patch.object(virtual_deployment_session, "_proc_snapshot", return_value={
                "pid": 7890, "state": "S", "start_time": 12345, "argv": fuse_argv,
            }),
            patch.object(virtual_deployment_session, "_wait_for_recorded_process_exit", return_value=True),
            patch.object(virtual_deployment_session.os, "pidfd_open", return_value=pidfd) as pidfd_open,
            patch.object(virtual_deployment_session.signal, "pidfd_send_signal", create=True) as send_signal,
        ):
            result = recover_stale_virtual_deployment_sessions(self.storage, self.game)

        self.assertTrue(result["ok"], result)
        self.assertFalse(Path(session["session_root"]).exists())
        pidfd_open.assert_called_once_with(7890, 0)
        send_signal.assert_called_once_with(pidfd, signal.SIGTERM)


    def test_recovery_never_signals_a_reused_fuse_pid(self):
        session = self._create_config()
        config = session["config"]
        fuse_argv = [str(item) for item in config["overlay_command"]]
        worker_argv = [
            sys.executable,
            str(Path(virtual_deployment_session.__file__).resolve()),
            "--fuse-worker",
            str(Path(session["config_path"]).resolve()),
        ]
        Path(config["fuse_process_path"]).write_text(json.dumps({
            "schema": 1,
            "session_id": config["session_id"],
            "pid": 7891,
            "start_time": 12345,
            "worker_argv": worker_argv,
            "fuse_argv": fuse_argv,
        }), encoding="utf-8")

        with (
            patch.object(virtual_deployment_session, "_proc_snapshot", return_value={
                "pid": 7891, "state": "S", "start_time": 99999, "argv": fuse_argv,
            }),
            patch.object(virtual_deployment_session.os, "pidfd_open") as pidfd_open,
            patch.object(virtual_deployment_session.signal, "pidfd_send_signal", create=True) as send_signal,
        ):
            result = recover_stale_virtual_deployment_sessions(self.storage, self.game)

        self.assertTrue(result["ok"], result)
        self.assertFalse(Path(session["session_root"]).exists())
        pidfd_open.assert_not_called()
        send_signal.assert_not_called()

    def test_recovery_refuses_while_a_game_process_owns_the_old_namespace(self):
        session = self._create_config()
        Path(session["config"]["ready_path"]).write_text(json.dumps({
            "namespace_device": 1,
            "namespace_inode": 2,
        }), encoding="utf-8")

        with (
            patch.object(
                virtual_deployment_session,
                "_live_pids_in_mount_namespace",
                return_value=[4567],
            ),
            patch.object(virtual_deployment_session.os, "kill") as kill,
        ):
            result = recover_stale_virtual_deployment_sessions(self.storage, self.game)

        self.assertFalse(result["ok"])
        self.assertIn("live MO2/game processes", result["message"])
        self.assertIn("4567", result["message"])
        self.assertTrue(Path(session["session_root"]).is_dir())
        kill.assert_not_called()



if __name__ == "__main__":
    unittest.main()
