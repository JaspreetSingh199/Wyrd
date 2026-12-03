import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pe_test_support import make_versioned_pe
from skyrim_downgrade_transaction import (
    apply_staged_downgrade,
    create_verified_game_backup,
    prepare_staging_directory,
    restore_game_backup,
)


class SkyrimDowngradeTransactionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.game = self.root / "Skyrim Special Edition"
        self.game.mkdir()
        (self.game / "SkyrimSE.exe").write_bytes(make_versioned_pe((1, 7, 104, 0)))
        (self.game / "manual_root_plugin.dll").write_text("keep in backup")

        self.depot_root = self.root / "depots"
        self.depot_directories = {}
        for depot_id in ("489831", "489832", "489833"):
            depot = self.depot_root / f"depot_{depot_id}"
            depot.mkdir(parents=True)
            self.depot_directories[depot_id] = depot

        (self.depot_directories["489831"] / "SkyrimSE.exe").write_bytes(
            make_versioned_pe((1, 6, 1170, 0))
        )
        (self.depot_directories["489831"] / "Data").mkdir()
        (self.depot_directories["489831"] / "Data" / "shared.bin").write_bytes(b"shared")
        (self.depot_directories["489832"] / "Data").mkdir()
        (self.depot_directories["489832"] / "Data" / "shared.bin").write_bytes(b"shared")
        (self.depot_directories["489832"] / "Data" / "Skyrim.esm").write_bytes(b"plugin")
        (self.depot_directories["489833"] / "Data").mkdir()
        (self.depot_directories["489833"] / "Data" / "voice.bsa").write_bytes(b"voice")

    def tearDown(self):
        self.temp.cleanup()

    def _prepare(self, target="1.6.1170"):
        return prepare_staging_directory(
            self.game, self.depot_directories, target
        )

    def test_verified_backup_preserves_dangling_wyrd_symlink_without_following_target(self):
        link = self.game / "Data.wyrd-broken-link"
        missing_target = self.root / "SSE MO2 Sample" / "wyrd_build" / "Data"
        link.symlink_to(missing_target, target_is_directory=True)

        with patch("skyrim_downgrade_transaction.shutil.disk_usage") as disk_usage:
            disk_usage.return_value.free = 5 * 1024 ** 3
            result = create_verified_game_backup(self.game)

        backup = Path(result["backup_directory"])
        backup_link = backup / "Data.wyrd-broken-link"
        self.assertTrue(result["ok"])
        self.assertEqual(result["symlink_count"], 1)
        self.assertTrue(backup_link.is_symlink())
        self.assertFalse(backup_link.exists())
        self.assertEqual(os.readlink(backup_link), str(missing_target))
        self.assertTrue((backup / "SkyrimSE.exe").is_file())
        self.assertTrue((self.game / "Data.wyrd-broken-link").is_symlink())
        self.assertFalse(missing_target.exists())

    def test_stage_merges_complete_depots_and_allows_identical_overlaps(self):
        result = self._prepare()
        stage = Path(result["stage_directory"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["target_version"], "1.6.1170.0")
        self.assertEqual(result["file_count"], 4)
        self.assertEqual((stage / "Data" / "shared.bin").read_bytes(), b"shared")
        self.assertEqual((stage / "Data" / "voice.bsa").read_bytes(), b"voice")
        self.assertEqual((self.game / "SkyrimSE.exe").exists(), True)

    def test_prepare_requires_every_known_depot(self):
        incomplete = dict(self.depot_directories)
        incomplete.pop("489833")
        with self.assertRaisesRegex(RuntimeError, "complete Skyrim downgrade"):
            prepare_staging_directory(self.game, incomplete, "1.6.1170")
        self.assertEqual(
            (self.game / "SkyrimSE.exe").read_bytes(),
            make_versioned_pe((1, 7, 104, 0)),
        )

    def test_prepare_refuses_conflicting_files_and_removes_its_stage(self):
        (self.depot_directories["489832"] / "Data" / "shared.bin").write_bytes(b"different")
        with self.assertRaisesRegex(RuntimeError, "conflicting files"):
            self._prepare()
        self.assertEqual(
            list(self.game.parent.glob(".Skyrim Special Edition.wyrd-stage-*")),
            [],
        )
        self.assertEqual(
            (self.game / "SkyrimSE.exe").read_bytes(),
            make_versioned_pe((1, 7, 104, 0)),
        )

    def test_prepare_refuses_symlinked_depot_files(self):
        outside = self.root / "outside.bin"
        outside.write_bytes(b"outside")
        link = self.depot_directories["489832"] / "Data" / "linked.bin"
        link.symlink_to(outside)
        with self.assertRaisesRegex(RuntimeError, "symlink"):
            self._prepare()
        self.assertEqual(
            list(self.game.parent.glob(".Skyrim Special Edition.wyrd-stage-*")),
            [],
        )

    def test_prepare_rejects_a_staged_executable_version_mismatch(self):
        (self.depot_directories["489831"] / "SkyrimSE.exe").write_bytes(
            make_versioned_pe((1, 6, 640, 0))
        )
        with self.assertRaisesRegex(RuntimeError, "not the requested"):
            self._prepare("1.6.1170")
        self.assertEqual(
            list(self.game.parent.glob(".Skyrim Special Edition.wyrd-stage-*")),
            [],
        )

    def test_apply_requires_confirmation_and_preserves_full_original_backup(self):
        result = self._prepare()
        stage = Path(result["stage_directory"])
        with self.assertRaisesRegex(RuntimeError, "explicit user confirmation"):
            apply_staged_downgrade(self.game, stage, "1.6.1170")
        self.assertEqual((self.game / "manual_root_plugin.dll").read_text(), "keep in backup")

        applied = apply_staged_downgrade(
            self.game, stage, "1.6.1170", confirmed=True
        )
        backup = Path(applied["backup_directory"])
        self.assertTrue(backup.is_dir())
        self.assertEqual(applied["prior_version"], "1.7.104.0")
        self.assertEqual(applied["installed_version"], "1.6.1170.0")
        self.assertEqual((backup / "manual_root_plugin.dll").read_text(), "keep in backup")
        self.assertFalse((self.game / "manual_root_plugin.dll").exists())
        self.assertFalse(stage.exists())

    def test_restore_requires_confirmation_and_restores_original_game(self):
        stage = Path(self._prepare()["stage_directory"])
        applied = apply_staged_downgrade(
            self.game, stage, "1.6.1170", confirmed=True
        )
        backup = Path(applied["backup_directory"])

        with self.assertRaisesRegex(RuntimeError, "explicit user confirmation"):
            restore_game_backup(self.game, backup)

        restored = restore_game_backup(
            self.game, backup, expected_version="1.7.104.0", confirmed=True
        )
        self.assertEqual(restored["restored_version"], "1.7.104.0")
        self.assertEqual((self.game / "manual_root_plugin.dll").read_text(), "keep in backup")
        retained = Path(restored["retained_current_directory"])
        self.assertEqual(
            read_version(retained),
            "1.6.1170.0",
        )
        self.assertFalse(backup.exists())

    def test_failed_stage_swap_rolls_back_the_original_game(self):
        result = self._prepare()
        stage = Path(result["stage_directory"])
        original_rename = Path.rename

        def fail_only_stage_rename(path, target):
            if path == stage:
                raise OSError("simulated stage rename failure")
            return original_rename(path, target)

        with patch.object(Path, "rename", fail_only_stage_rename):
            with self.assertRaisesRegex(RuntimeError, "original game was restored"):
                apply_staged_downgrade(
                    self.game, stage, "1.6.1170", confirmed=True
                )

        self.assertEqual(read_version(self.game), "1.7.104.0")
        self.assertTrue(stage.is_dir())
        self.assertFalse(list(self.game.parent.glob("Skyrim Special Edition (Wyrd backup *")))

    def test_restore_rejects_backup_with_wrong_expected_version(self):
        stage = Path(self._prepare()["stage_directory"])
        applied = apply_staged_downgrade(
            self.game, stage, "1.6.1170", confirmed=True
        )
        with self.assertRaisesRegex(RuntimeError, "Backup version mismatch"):
            restore_game_backup(
                self.game,
                Path(applied["backup_directory"]),
                expected_version="1.6.640.0",
                confirmed=True,
            )
        self.assertEqual(read_version(self.game), "1.6.1170.0")


def read_version(directory):
    from skyrim_version import read_skyrim_runtime_version
    return read_skyrim_runtime_version(directory)


if __name__ == "__main__":
    unittest.main()
