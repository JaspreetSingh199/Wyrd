import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from steam_manifest_patcher import _validate_no_pending_update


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


if __name__ == "__main__":
    unittest.main()
