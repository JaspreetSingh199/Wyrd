import struct
import tempfile
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from skyrim_version import read_pe_file_version, read_skyrim_runtime_version


from pe_test_support import make_versioned_pe

class SkyrimVersionTests(unittest.TestCase):
    def test_reads_pe32_plus_file_version(self):
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "SkyrimSE.exe"
            executable.write_bytes(make_versioned_pe())
            self.assertEqual(read_pe_file_version(executable), "1.6.1170.0")

    def test_reads_version_from_skyrim_game_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            game = Path(directory)
            (game / "SkyrimSE.exe").write_bytes(make_versioned_pe((1, 5, 97, 0)))
            self.assertEqual(read_skyrim_runtime_version(game), "1.5.97.0")

    def test_non_pe_or_truncated_executable_returns_none(self):
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "SkyrimSE.exe"
            executable.write_bytes(b"not a Windows executable")
            self.assertIsNone(read_pe_file_version(executable))
            executable.write_bytes(b"MZ" + bytes(20))
            self.assertIsNone(read_pe_file_version(executable))

    def test_missing_and_symlinked_executables_are_not_read(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertIsNone(read_skyrim_runtime_version(root))
            target = root / "target.exe"
            target.write_bytes(make_versioned_pe())
            link = root / "linked.exe"
            link.symlink_to(target)
            self.assertIsNone(read_pe_file_version(link))


if __name__ == "__main__":
    unittest.main()
