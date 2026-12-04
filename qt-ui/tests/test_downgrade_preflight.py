import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from downgrade_preflight import inspect_downgrade_quiescence


class DowngradePreflightTests(unittest.TestCase):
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

    def test_empty_process_table_is_safe_for_swap(self):
        result = inspect_downgrade_quiescence(self.proc)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["blockers"], [])

    def test_steam_and_steamwebhelper_block_the_swap(self):
        self._process(100, "steam", b"/usr/bin/steam\0")
        self._process(101, "steamwebhelper", b"./steamwebhelper\0")
        result = inspect_downgrade_quiescence(self.proc)
        self.assertFalse(result["ok"])
        self.assertCountEqual([item["name"] for item in result["blockers"]], [
            "steam", "steamwebhelper"
        ])

    def test_mo2_and_skyrim_block_the_swap(self):
        self._process(200, "ModOrganizer.exe", b"Z:\\ModOrganizer.exe\0")
        self._process(201, "SkyrimSE.exe", b"Z:\\SkyrimSE.exe\0")
        result = inspect_downgrade_quiescence(self.proc)
        self.assertFalse(result["ok"])
        self.assertCountEqual([item["name"] for item in result["blockers"]], [
            "modorganizer.exe", "skyrimse.exe"
        ])

    def test_unrelated_process_and_zombie_are_ignored(self):
        self._process(300, "python", b"/usr/bin/python\0")
        zombie = self._process(301, "steam", b"/usr/bin/steam\0")
        (zombie / "stat").write_text("301 (steam) Z 1 0 0 0 0 0")
        result = inspect_downgrade_quiescence(self.proc)
        self.assertTrue(result["ok"], result)

    def test_steam_is_required_for_client_downloads(self):
        self._process(400, "steam", b"/usr/bin/steam\0")
        result = inspect_downgrade_quiescence(self.proc, require_steam_running=True)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["blockers"], [])
        self.assertEqual(len(result["steam_processes"]), 1)

    def test_download_preflight_allows_steam_to_be_closed_or_running(self):
        result = inspect_downgrade_quiescence(self.proc, allow_steam=True)
        self.assertTrue(result["ok"], result)
        self._process(450, "steam", b"/usr/bin/steam\\0")
        result = inspect_downgrade_quiescence(self.proc, allow_steam=True)
        self.assertTrue(result["ok"], result)

    def test_download_preflight_still_blocks_mo2_when_steam_is_allowed(self):
        self._process(451, "steam", b"/usr/bin/steam\\0")
        self._process(452, "ModOrganizer.exe", b"Z:\\\\ModOrganizer.exe\\0")
        result = inspect_downgrade_quiescence(self.proc, allow_steam=True)
        self.assertFalse(result["ok"])
        self.assertEqual([item["name"] for item in result["blockers"]], ["modorganizer.exe"])

    def test_client_download_preflight_rejects_missing_steam(self):
        result = inspect_downgrade_quiescence(self.proc, require_steam_running=True)
        self.assertFalse(result["ok"])
        self.assertIn("Open the Steam desktop client", result["message"])

    def test_steamwebhelper_alone_is_not_a_running_steam_client(self):
        self._process(399, "steamwebhelper", b"./steamwebhelper\\0")
        result = inspect_downgrade_quiescence(self.proc, require_steam_running=True)
        self.assertFalse(result["ok"])
        self.assertIn("Open the Steam desktop client", result["message"])

    def test_client_download_preflight_still_blocks_mo2_and_skyrim(self):
        self._process(401, "steam", b"/usr/bin/steam\0")
        self._process(402, "ModOrganizer.exe", b"Z:\\ModOrganizer.exe\0")
        result = inspect_downgrade_quiescence(self.proc, require_steam_running=True)
        self.assertFalse(result["ok"])
        self.assertEqual([item["name"] for item in result["blockers"]], ["modorganizer.exe"])

    def test_missing_or_symlinked_proc_root_fails_closed(self):
        missing = self.proc / "missing"
        self.assertFalse(inspect_downgrade_quiescence(missing)["ok"])
        outside = self.proc / "outside"
        outside.mkdir()
        link = self.proc / "proc-link"
        link.symlink_to(outside, target_is_directory=True)
        self.assertFalse(inspect_downgrade_quiescence(link)["ok"])


if __name__ == "__main__":
    unittest.main()
