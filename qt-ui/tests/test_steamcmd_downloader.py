import io
import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from steamcmd_downloader import (
    _extract_tar_safely,
    ensure_steamcmd,
    inspect_depot_download,
    start_depot_download_terminal,
    steamcmd_arguments,
)


def make_steamcmd_archive() -> bytes:
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        for name, content, mode in (
            ("steamcmd.sh", b"#!/bin/bash\n", 0o755),
            ("linux32/steamcmd", b"steamcmd-test-binary", 0o755),
        ):
            payload = io.BytesIO(content)
            member = tarfile.TarInfo(name)
            member.size = len(content)
            member.mode = mode
            archive.addfile(member, payload)
    return output.getvalue()


class SteamCmdDownloaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_steamcmd_archive_extracts_regular_files_to_private_directory(self):
        install_dir = self.root / "tools" / "steamcmd"
        archive = make_steamcmd_archive()
        with patch("steamcmd_downloader.urllib.request.urlopen", return_value=io.BytesIO(archive)):
            result = ensure_steamcmd(install_dir)

        self.assertTrue(result["installed"])
        self.assertTrue((install_dir / "steamcmd.sh").is_file())
        self.assertTrue((install_dir / "linux32" / "steamcmd").is_file())
        self.assertTrue((install_dir / "steamcmd.sh").stat().st_mode & 0o111)
        marker = json.loads((install_dir / ".wyrd-managed.json").read_text())
        self.assertEqual(marker["managed_by"], "Wyrd")
        self.assertEqual(list((self.root / "tools").glob(".steamcmd-*.tar.gz")), [])

    def test_existing_unowned_steamcmd_directory_is_never_overwritten(self):
        install_dir = self.root / "steamcmd"
        install_dir.mkdir()
        sentinel = install_dir / "keep.txt"
        sentinel.write_text("user data")
        with patch("steamcmd_downloader.urllib.request.urlopen") as download:
            with self.assertRaisesRegex(RuntimeError, "not marked as Wyrd-managed"):
                ensure_steamcmd(install_dir)
        download.assert_not_called()
        self.assertEqual(sentinel.read_text(), "user data")

    def test_tar_extraction_rejects_parent_traversal(self):
        archive_path = self.root / "unsafe.tar.gz"
        with tarfile.open(archive_path, "w:gz") as archive:
            payload = io.BytesIO(b"outside")
            member = tarfile.TarInfo("../outside.txt")
            member.size = 7
            archive.addfile(member, payload)
        destination = self.root / "stage"
        destination.mkdir()
        with self.assertRaisesRegex(RuntimeError, "unsafe path"):
            _extract_tar_safely(archive_path, destination)
        self.assertFalse((self.root / "outside.txt").exists())

    def test_tar_extraction_rejects_symlinks(self):
        archive_path = self.root / "symlink.tar.gz"
        with tarfile.open(archive_path, "w:gz") as archive:
            member = tarfile.TarInfo("steamcmd.sh")
            member.type = tarfile.SYMTYPE
            member.linkname = "/tmp/evil"
            archive.addfile(member)
        destination = self.root / "stage"
        destination.mkdir()
        with self.assertRaisesRegex(RuntimeError, "unsupported entry"):
            _extract_tar_safely(archive_path, destination)

    def _steamcmd_install(self):
        steamcmd = self.root / "steamcmd"
        steamcmd.mkdir()
        executable = steamcmd / "steamcmd.sh"
        executable.write_text("#!/bin/bash\n")
        executable.chmod(0o755)
        return steamcmd

    def test_arguments_use_the_complete_manifest_set_and_no_password(self):
        steamcmd = self._steamcmd_install()
        args = steamcmd_arguments(steamcmd, "steam-user", "1.6.640")
        self.assertEqual(args[1:3], ["+login", "steam-user"])
        self.assertEqual(args.count("+download_depot"), 3)
        self.assertEqual(args[-1], "+quit")
        self.assertNotIn("password", " ".join(args).lower())
        with self.assertRaisesRegex(ValueError, "valid Steam account username"):
            steamcmd_arguments(steamcmd, "bad\nuser", "1.6.640")

    def test_terminal_handoff_quotes_username_and_writes_only_script_status(self):
        steamcmd = self._steamcmd_install()
        session_dir = self.root / "sessions"
        username = "user'; touch /tmp/wyrd-injected; #"
        content_root = steamcmd / "linux32" / "steamapps" / "content" / "app_489830"
        stale_depot = content_root / "depot_489831"
        stale_depot.mkdir(parents=True)
        (stale_depot / "stale.bin").write_text("old target payload")
        fake_process = type("Process", (), {"pid": 12345})()
        with patch(
            "steamcmd_downloader._terminal_invocation",
            return_value=("test-terminal", ["/bin/true"]),
        ), patch(
            "steamcmd_downloader.subprocess.Popen",
            return_value=fake_process,
        ) as popen:
            result = start_depot_download_terminal(
                steamcmd, session_dir, username, "1.6.1170"
            )

        script = Path(result["script_path"]).read_text()
        command_line = script.splitlines()[2]
        import shlex
        parsed = shlex.split(command_line)
        self.assertEqual(parsed, steamcmd_arguments(steamcmd, username, "1.6.1170"))
        self.assertEqual(result["terminal"], "test-terminal")
        self.assertEqual(result["terminal_pid"], 12345)
        self.assertTrue(Path(result["status_path"]).parent == session_dir)
        self.assertTrue(Path(result["lock_path"]).is_file())
        self.assertFalse(stale_depot.exists())
        self.assertIn("rm -f --", script)
        self.assertNotIn("password", script.lower())
        self.assertNotIn("steam guard code", script.lower())
        popen.assert_called_once()

    def test_depot_inspection_requires_success_status_and_all_three_depots(self):
        steamcmd = self._steamcmd_install()
        content_root = steamcmd / "linux32" / "steamapps" / "content" / "app_489830"
        for depot_id in ("489831", "489832", "489833"):
            depot = content_root / f"depot_{depot_id}"
            depot.mkdir(parents=True)
            (depot / "payload.bin").write_bytes(b"data")

        status = self.root / "session.status"
        lock = steamcmd / ".wyrd-skyrim-depot-download.lock"
        lock.write_text("{\"session\":\"test\"}")
        self.assertEqual(
            inspect_depot_download(steamcmd, "1.6.1170", status)["state"],
            "running",
        )
        status.write_text("1")
        self.assertEqual(
            inspect_depot_download(steamcmd, "1.6.1170", status)["state"],
            "failed",
        )
        status.write_text("0")
        self.assertEqual(
            inspect_depot_download(steamcmd, "1.6.1170", status)["state"],
            "running",
        )
        lock.unlink()
        result = inspect_depot_download(steamcmd, "1.6.1170", status)
        self.assertTrue(result["ok"])
        self.assertEqual(result["state"], "complete")
        self.assertEqual(set(result["depot_directories"]), {"489831", "489832", "489833"})

    def test_second_download_is_refused_while_the_first_session_holds_the_lock(self):
        steamcmd = self._steamcmd_install()
        session_dir = self.root / "sessions"
        fake_process = type("Process", (), {"pid": 12345})()
        with patch(
            "steamcmd_downloader._terminal_invocation",
            return_value=("test-terminal", ["/bin/true"]),
        ), patch("steamcmd_downloader.subprocess.Popen", return_value=fake_process):
            start_depot_download_terminal(steamcmd, session_dir, "user", "1.6.1170")
            with self.assertRaisesRegex(RuntimeError, "already active or was interrupted"):
                start_depot_download_terminal(steamcmd, session_dir, "user", "1.5.97")

    def test_terminal_launch_failure_cleans_up_the_session_lock(self):
        steamcmd = self._steamcmd_install()
        with patch(
            "steamcmd_downloader._terminal_invocation",
            return_value=("test-terminal", ["/bin/true"]),
        ), patch(
            "steamcmd_downloader.subprocess.Popen",
            side_effect=OSError("simulated terminal failure"),
        ):
            with self.assertRaisesRegex(RuntimeError, "Could not open"):
                start_depot_download_terminal(
                    steamcmd, self.root / "sessions", "user", "1.6.1170"
                )
        self.assertFalse((steamcmd / ".wyrd-skyrim-depot-download.lock").exists())

    def test_depot_inspection_reports_missing_depots_after_successful_download(self):
        steamcmd = self._steamcmd_install()
        status = self.root / "session.status"
        status.write_text("0")
        result = inspect_depot_download(steamcmd, "1.6.1170", status)
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "incomplete")
        self.assertCountEqual(result["missing_depots"], ["489831", "489832", "489833"])


if __name__ == "__main__":
    unittest.main()
