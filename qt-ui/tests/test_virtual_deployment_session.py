"""Regression tests for the session-owned virtual-deployment supervisor."""
from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from virtual_deployment_session import (
    VirtualDeploymentSessionError,
    _acquire_session_lock,
    _verify_required_overlay_files,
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

    def test_creates_persistent_upper_and_unique_session_runtime_directories(self):
        first = self._create_config()
        second = self._create_config()

        self.assertEqual(
            first["config"]["upper_dir"],
            second["config"]["upper_dir"],
        )
        self.assertNotEqual(first["config"]["work_dir"], second["config"]["work_dir"])
        self.assertNotEqual(first["config"]["mount_point"], second["config"]["mount_point"])
        self.assertTrue(Path(first["config"]["upper_dir"]).is_dir())
        self.assertTrue(Path(first["config_path"]).is_file())
        self.assertEqual(first["config"]["game_path"], str(self.game.resolve()))
        self.assertEqual(first["config"]["expected_prefix"], str(self.prefix.resolve()))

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

    def test_requires_a_verified_mod_layer(self):
        with self.assertRaisesRegex(VirtualDeploymentSessionError, "At least one"):
            create_virtual_session_config(
                self.storage, self.game, [],
                [sys.executable, "-c", "pass"],
                self.install, self.prefix, backend=self.backend,
            )

    def test_rejects_non_executable_command(self):
        with self.assertRaisesRegex(VirtualDeploymentSessionError, "not executable"):
            create_virtual_session_config(
                self.storage, self.game, [self.layer],
                [str(self.root / "missing-proton")],
                self.install, self.prefix, backend=self.backend,
            )

    def test_builds_outer_private_user_and_mount_namespace_command(self):
        session = self._create_config()
        command = build_session_supervisor_command(
            session["config_path"], unshare=sys.executable,
        )
        self.assertEqual(
            command[:7],
            [
                sys.executable, "--user", "--map-root-user", "--mount",
                "--propagation", "private", "--",
            ],
        )
        self.assertEqual(command[-2], "--session-worker")
        self.assertEqual(command[-1], str(session["config_path"].resolve()))

    def test_lock_prevents_overlapping_virtual_sessions_for_same_game(self):
        session = self._create_config()
        lock_path = Path(session["config"]["lock_path"])
        descriptor = _acquire_session_lock(lock_path)
        try:
            with self.assertRaisesRegex(VirtualDeploymentSessionError, "already active"):
                _acquire_session_lock(lock_path)
        finally:
            os.close(descriptor)

    def test_start_requires_context_and_uses_detached_supervisor_process(self):
        session = self._create_config()
        fake_backend = dict(self.backend)
        with (
            patch("virtual_deployment_session.inspect_virtual_deployment_backend",
                  return_value=fake_backend),
            patch("virtual_deployment_session.subprocess.Popen") as popen,
        ):
            popen.return_value.pid = 54321
            process = start_virtual_deployment_session(
                session["config_path"], self.environment,
                working_directory=self.install,
            )

        self.assertEqual(process.pid, 54321)
        self.assertTrue(popen.call_args.kwargs["start_new_session"])
        self.assertEqual(popen.call_args.kwargs["env"], self.environment)
        command = popen.call_args.args[0]
        self.assertIn("--session-worker", command)
        self.assertIn(str(session["config_path"].resolve()), command)

    def test_start_refuses_to_launch_if_steamcompat_context_is_wrong(self):
        session = self._create_config()
        invalid = dict(self.environment, STEAM_COMPAT_APP_ID="123")
        with (
            patch("virtual_deployment_session.inspect_virtual_deployment_backend",
                  return_value=self.backend),
            patch("virtual_deployment_session.subprocess.Popen") as popen,
        ):
            with self.assertRaisesRegex(VirtualDeploymentSessionError, "STEAM_COMPAT_APP_ID=489830"):
                start_virtual_deployment_session(
                    session["config_path"], invalid,
                    working_directory=self.install,
                )
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
