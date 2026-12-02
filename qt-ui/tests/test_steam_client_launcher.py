import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from steam_client_launcher import (
    STEAM_CEF_DEBUGGING_FLAG,
    launch_steam_client,
    steam_client_running,
)


class SteamClientLauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.proc = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def _process(self, pid, comm, command=b""):
        process = self.proc / str(pid)
        process.mkdir()
        (process / "stat").write_text(f"{pid} ({comm}) S 1 0 0 0 0 0")
        (process / "comm").write_text(comm + "\n")
        (process / "cmdline").write_bytes(command or comm.encode())
        return process

    def test_steam_client_detection_finds_desktop_client(self):
        self._process(100, "steam", b"/usr/bin/steam\0")
        self.assertTrue(steam_client_running(self.proc))

    def test_steam_web_helper_alone_does_not_count_as_client(self):
        self._process(101, "steamwebhelper", b"./steamwebhelper\0")
        self.assertFalse(steam_client_running(self.proc))

    def test_zombie_steam_process_does_not_count_as_running(self):
        zombie = self._process(102, "steam", b"/usr/bin/steam\0")
        (zombie / "stat").write_text("102 (steam) Z 1 0 0 0 0 0")
        self.assertFalse(steam_client_running(self.proc))

    def test_launches_steam_with_cef_debugging_when_client_is_not_running(self):
        fake_process = type("Process", (), {"pid": 4321})()
        with patch("steam_client_launcher.shutil.which", return_value="/usr/bin/steam") as which, patch(
            "steam_client_launcher.subprocess.Popen", return_value=fake_process
        ) as popen:
            result = launch_steam_client(self.proc)

        which.assert_called_once_with("steam")
        args, kwargs = popen.call_args
        self.assertEqual(args[0], ["/usr/bin/steam", STEAM_CEF_DEBUGGING_FLAG])
        self.assertTrue(kwargs["start_new_session"])
        self.assertIsNotNone(kwargs["stdin"])
        self.assertIsNotNone(kwargs["stdout"])
        self.assertIsNotNone(kwargs["stderr"])
        self.assertEqual(result["action"], "launch")
        self.assertEqual(result["pid"], 4321)
        self.assertTrue(result["cef_debugging_requested"])
        self.assertIn(STEAM_CEF_DEBUGGING_FLAG, result["message"])
        self.assertTrue(result["ok"])
        self.assertNotIn("password", str(result).lower())
        self.assertNotIn("guard", str(result).lower())

    def test_opens_console_without_restarting_an_already_running_steam_client(self):
        self._process(200, "steam", b"/usr/bin/steam\0")
        fake_process = type("Process", (), {"pid": 4322})()
        with patch("steam_client_launcher.shutil.which", return_value="/usr/bin/steam"), patch(
            "steam_client_launcher.subprocess.Popen", return_value=fake_process
        ) as popen:
            result = launch_steam_client(self.proc)

        args, kwargs = popen.call_args
        self.assertEqual(args[0], ["/usr/bin/steam", "steam://open/console"])
        self.assertTrue(kwargs["start_new_session"])
        self.assertEqual(result["action"], "open-console")
        self.assertFalse(result["cef_debugging_requested"])
        self.assertIn("Steam Console", result["message"])
        self.assertIn("startup-only", result["message"])
        self.assertNotIn(STEAM_CEF_DEBUGGING_FLAG, args[0])

    def test_missing_steam_launcher_fails_with_descriptive_message(self):
        with patch("steam_client_launcher.shutil.which", return_value=None), patch(
            "steam_client_launcher.subprocess.Popen"
        ) as popen:
            with self.assertRaisesRegex(RuntimeError, "not found on PATH"):
                launch_steam_client(self.proc)
        popen.assert_not_called()

    def test_launch_failure_is_reported_without_credentials(self):
        with patch("steam_client_launcher.shutil.which", return_value="/usr/bin/steam"), patch(
            "steam_client_launcher.subprocess.Popen", side_effect=OSError("permission denied")
        ):
            with self.assertRaisesRegex(RuntimeError, "Could not start Steam"):
                launch_steam_client(self.proc)

    def test_console_forward_failure_is_reported_without_credentials(self):
        self._process(300, "steam", b"/usr/bin/steam\0")
        with patch("steam_client_launcher.shutil.which", return_value="/usr/bin/steam"), patch(
            "steam_client_launcher.subprocess.Popen", side_effect=OSError("permission denied")
        ):
            with self.assertRaisesRegex(RuntimeError, "Could not open the Steam Console"):
                launch_steam_client(self.proc)


if __name__ == "__main__":
    unittest.main()
