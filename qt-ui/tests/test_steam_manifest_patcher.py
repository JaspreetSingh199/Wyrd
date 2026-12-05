import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from steam_manifest_patcher import (
    CURRENT_PUBLIC_BUILD_ID,
    CURRENT_PUBLIC_DEPOTS,
    _serialize_vdf,
    _sha256_bytes,
    _validate_no_pending_update,
    protect_skyrim_manifest,
    verify_skyrim_manifest_protection,
)


class SteamManifestPendingUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.steamapps = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def _state(self, **overrides):
        state = {
            "BytesToDownload": "12740520016",
            "BytesDownloaded": "12740520016",
            "BytesToStage": "16092533099",
            "BytesStaged": "16092533099",
            "StagingSize": "0",
            "ScheduledAutoUpdate": "0",
            "buildid": "24914197",
            "TargetBuildID": "24914197",
        }
        state.update(overrides)
        return state

    def test_completed_nonzero_download_and_staging_counters_are_allowed(self):
        _validate_no_pending_update(self.steamapps, self._state())

    def test_incomplete_download_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "incomplete download"):
            _validate_no_pending_update(
                self.steamapps, self._state(BytesDownloaded="100")
            )

    def test_incomplete_staging_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "incomplete staging"):
            _validate_no_pending_update(
                self.steamapps, self._state(BytesStaged="100")
            )

    def test_nonzero_scheduled_update_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "ScheduledAutoUpdate"):
            _validate_no_pending_update(
                self.steamapps, self._state(ScheduledAutoUpdate="12345")
            )

    def test_nonzero_staging_size_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "StagingSize"):
            _validate_no_pending_update(
                self.steamapps, self._state(StagingSize="4096")
            )

    def test_mismatched_target_build_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "differs from installed build"):
            _validate_no_pending_update(
                self.steamapps, self._state(TargetBuildID="24914198")
            )

    def test_malformed_counter_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "invalid BytesToDownload"):
            _validate_no_pending_update(
                self.steamapps, self._state(BytesToDownload="unknown")
            )

    def test_existing_app_download_workspace_is_refused(self):
        workspace = self.steamapps / "downloading" / "489830"
        workspace.mkdir(parents=True)
        with self.assertRaisesRegex(RuntimeError, "existing update/download workspace"):
            _validate_no_pending_update(self.steamapps, self._state())

    def test_existing_app_temp_workspace_is_refused(self):
        workspace = self.steamapps / "temp" / "489830"
        workspace.mkdir(parents=True)
        with self.assertRaisesRegex(RuntimeError, "existing update/download workspace"):
            _validate_no_pending_update(self.steamapps, self._state())



class SteamManifestProtectionVerificationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.steamapps = (
            self.root / ".local" / "share" / "Steam" / "steamapps"
        )
        self.game = self.steamapps / "common" / "Skyrim Special Edition"
        self.game.mkdir(parents=True)
        self.manifest = self.steamapps / "appmanifest_489830.acf"
        self.backup_root = self.root / "wyrd" / "manifest-backups"
        self.backup_root.mkdir(parents=True)
        self.backup = self.backup_root / "job"
        self.backup.mkdir()

        original = b'"AppState" { "appid" "489830" }\n'
        backup_file = self.backup / self.manifest.name
        backup_file.write_bytes(original)
        metadata = {
            "schema_version": 1,
            "app_id": "489830",
            "manifest_path": str(self.manifest),
            "original_mode": 0o644,
            "original_sha256": _sha256_bytes(original),
        }
        (self.backup / "backup.json").write_text(json.dumps(metadata), encoding="utf-8")

        state = {
            "appid": "489830",
            "installdir": "Skyrim Special Edition",
            "StateFlags": "4",
            "buildid": CURRENT_PUBLIC_BUILD_ID,
            "TargetBuildID": CURRENT_PUBLIC_BUILD_ID,
            "AutoUpdateBehavior": "1",
            "BytesToDownload": "0",
            "BytesDownloaded": "0",
            "BytesToStage": "0",
            "BytesStaged": "0",
            "StagingSize": "0",
            "ScheduledAutoUpdate": "0",
            "InstalledDepots": {
                depot_id: {
                    "manifest": values["manifest"],
                    "size": values["size"],
                }
                for depot_id, values in CURRENT_PUBLIC_DEPOTS.items()
            },
        }
        self.live_bytes = _serialize_vdf({"AppState": state}).encode("utf-8")
        self.manifest.write_bytes(self.live_bytes)
        self.manifest.chmod(0o444)
        self.protection = {
            "active": True,
            "manifest_path": str(self.manifest),
            "backup_directory": str(self.backup),
            "build_id": CURRENT_PUBLIC_BUILD_ID,
            "protected_sha256": _sha256_bytes(self.live_bytes),
        }

    def tearDown(self):
        self.temp.cleanup()

    def _verify(self):
        with (
            patch("steam_manifest_patcher._verify_all_closed"),
            patch("steam_manifest_patcher._backup_root", return_value=self.backup_root.resolve()),
        ):
            return verify_skyrim_manifest_protection(self.game, self.protection)

    def test_protection_creates_its_own_original_manifest_backup(self):
        original_bytes = self.manifest.read_bytes()
        with (
            patch("steam_manifest_patcher._verify_all_closed"),
            patch(
                "steam_manifest_patcher._backup_root",
                return_value=self.backup_root.resolve(),
            ),
        ):
            result = protect_skyrim_manifest(self.game)

        self.assertTrue(result["ok"], result)
        backup_directory = Path(result["backup_directory"])
        backup_file = backup_directory / self.manifest.name
        metadata_file = backup_directory / "backup.json"
        self.assertEqual(backup_file.read_bytes(), original_bytes)
        metadata = json.loads(metadata_file.read_text(encoding="utf-8"))
        self.assertEqual(metadata["original_sha256"], _sha256_bytes(original_bytes))
        self.assertEqual(
            metadata["backup_file"],
            str(backup_file),
        )
        self.assertEqual(
            (self.manifest.stat().st_mode & 0o222),
            0,
        )
        # Manifest protection must not create a full Skyrim game backup.
        self.assertEqual(
            list(self.game.parent.glob("Skyrim Special Edition (Wyrd*")),
            [],
        )

    def test_valid_live_manifest_and_original_backup_pass(self):
        result = self._verify()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["build_id"], CURRENT_PUBLIC_BUILD_ID)

    def test_changed_live_manifest_fingerprint_is_refused(self):
        self.protection["protected_sha256"] = "0" * 64
        with self.assertRaisesRegex(RuntimeError, "appmanifest changed"):
            self._verify()


    def test_missing_protected_manifest_fingerprint_is_refused(self):
        self.protection.pop("protected_sha256")
        with self.assertRaisesRegex(RuntimeError, "no protected-manifest fingerprint"):
            self._verify()

    def test_missing_original_manifest_backup_is_refused(self):
        (self.backup / self.manifest.name).unlink()
        with self.assertRaisesRegex(RuntimeError, "backup is incomplete"):
            self._verify()

    def test_new_steam_update_workspace_is_refused(self):
        (self.steamapps / "downloading" / "489830").mkdir(parents=True)
        with self.assertRaisesRegex(RuntimeError, "existing update/download workspace"):
            self._verify()


if __name__ == "__main__":
    unittest.main()
