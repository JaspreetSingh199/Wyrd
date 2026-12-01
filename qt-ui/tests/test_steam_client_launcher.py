import sys
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from steam_client_launcher import launch_steam_client


class SteamClientLauncherTests(unittest.TestCase):
    def test_launches_steam_detached_without_credentials(self):
        fake_process = type("Process", (), {"pid": 4321})()
        with patch("steam_client_launcher.shutil.which", return_value="/usr/bin/steam") as which, patch(
            "steam_client_launcher.subprocess.Popen", return_value=fake_process
        ) as popen:
            result = launch_steam_client()

        which.assert_called_once_with("steam")
        args, kwargs = popen.call_args
        self.assertEqual(args[0], ["/usr/bin/steam"])
        self.assertTrue(kwargs["start_new_session"])
        self.assertIsNotNone(kwargs["stdin"])
        self.assertIsNotNone(kwargs["stdout"])
        self.assertIsNotNone(kwargs["stderr"])
        self.assertEqual(result["pid"], 4321)
        self.assertTrue(result["ok"])
        self.assertNotIn("password", str(result).lower())
        self.assertNotIn("guard", str(result).lower())

    def test_missing_steam_launcher_fails_with_descriptive_message(self):
        with patch("steam_client_launcher.shutil.which", return_value=None), patch(
            "steam_client_launcher.subprocess.Popen"
        ) as popen:
            with self.assertRaisesRegex(RuntimeError, "not found on PATH"):
                launch_steam_client()
        popen.assert_not_called()

    def test_launch_failure_is_reported_without_credentials(self):
        with patch("steam_client_launcher.shutil.which", return_value="/usr/bin/steam"), patch(
            "steam_client_launcher.subprocess.Popen", side_effect=OSError("permission denied")
        ):
            with self.assertRaisesRegex(RuntimeError, "Could not start the Steam desktop client"):
                launch_steam_client()


if __name__ == "__main__":
    unittest.main()
