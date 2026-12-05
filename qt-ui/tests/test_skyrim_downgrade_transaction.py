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
    find_verified_game_backup,
    find_verified_game_backup_for_version,
    inspect_skyrim_content_catalog,
    prepare_staging_directory,
    restore_game_backup,
    game_tree_sha256,
    verify_game_source_snapshot,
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

    def _apply_expected(self, result):
        return {
            "expected_source_game_sha256": result["source_game_sha256"],
            "expected_creation_club_manifest_sha256": result["creation_club_manifest_sha256"],
            "expected_source_version": result["source_game_version"],
            "creation_club_conflicts": result["creation_club_conflicts"],
        }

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

    def test_existing_backup_is_reused_only_for_exact_version_and_snapshot(self):
        created = create_verified_game_backup(self.game)
        self.assertTrue(created["ok"])

        found = find_verified_game_backup(
            self.game,
            expected_sha256=created["sha256"],
            expected_version=created["backup_version"],
            expected_creation_club_manifest_sha256=created["creation_club_manifest_sha256"],
        )

        self.assertIsNotNone(found)
        self.assertTrue(found["reused_existing"])
        self.assertEqual(found["backup_directory"], created["backup_directory"])
        self.assertEqual(found["sha256"], created["sha256"])

    def test_existing_backup_with_same_exe_version_but_different_files_is_not_reused(self):
        created = create_verified_game_backup(self.game)
        self.assertTrue(created["ok"])
        (self.game / "manual_root_plugin.dll").write_text("changed after backup")

        found = find_verified_game_backup(
            self.game,
            expected_sha256="0" * 64,
            expected_version=created["backup_version"],
            expected_creation_club_manifest_sha256=created["creation_club_manifest_sha256"],
        )

        self.assertIsNone(found)

    def test_existing_same_version_backup_is_available_for_manifest_protection(self):
        created = create_verified_game_backup(self.game)
        self.assertTrue(created["ok"])

        found = find_verified_game_backup_for_version(
            self.game,
            expected_version=created["backup_version"],
        )

        self.assertIsNotNone(found)
        self.assertTrue(found["reused_existing"])
        self.assertFalse(found["matches_stage_snapshot"])
        self.assertEqual(found["backup_version"], "1.7.104.0")

    def test_existing_backup_with_different_runtime_is_not_reused_for_manifest_protection(self):
        created = create_verified_game_backup(self.game)
        self.assertTrue(created["ok"])

        found = find_verified_game_backup_for_version(
            self.game,
            expected_version="1.6.1170.0",
        )

        self.assertIsNone(found)

    def test_stage_merges_complete_depots_and_allows_identical_overlaps(self):
        result = self._prepare()
        stage = Path(result["stage_directory"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["target_version"], "1.6.1170.0")
        self.assertEqual(result["file_count"], 4)
        self.assertEqual((stage / "Data" / "shared.bin").read_bytes(), b"shared")
        self.assertEqual((stage / "Data" / "voice.bsa").read_bytes(), b"voice")
        self.assertEqual((self.game / "SkyrimSE.exe").exists(), True)


    def test_stage_preserves_creation_club_files_and_registration_list(self):
        data = self.game / "Data"
        data.mkdir()
        plugin = data / "ccbgssse001-fish.esm"
        archive = data / "ccbgssse001-fish.bsa"
        plugin.write_bytes(b"creation plugin")
        archive.write_bytes(b"creation archive")
        (self.game / "Skyrim.ccc").write_text(
            "ccbgssse001-fish.esm\n",
            encoding="utf-8",
        )

        result = self._prepare()
        stage = Path(result["stage_directory"])

        self.assertEqual(result["creation_club_file_count"], 2)
        self.assertEqual(result["creation_club_plugin_count"], 1)
        self.assertEqual(result["creation_club_conflict_count"], 0)
        self.assertEqual((stage / "Data" / plugin.name).read_bytes(), b"creation plugin")
        self.assertEqual((stage / "Data" / archive.name).read_bytes(), b"creation archive")
        self.assertEqual((stage / "Skyrim.ccc").read_text(encoding="utf-8"), "ccbgssse001-fish.esm\n")


    def test_existing_creation_club_file_wins_over_conflicting_depot_path(self):
        data = self.game / "Data"
        data.mkdir()
        plugin = data / "ccbgssse001-fish.esm"
        archive = data / "ccbgssse001-fish.bsa"
        plugin.write_bytes(b"installed CC plugin")
        archive.write_bytes(b"installed CC archive")
        (self.game / "Skyrim.ccc").write_text(
            "ccbgssse001-fish.esm\n",
            encoding="utf-8",
        )
        depot_archive = self.depot_directories["489832"] / "Data" / archive.name
        depot_archive.parent.mkdir(parents=True, exist_ok=True)
        depot_archive.write_bytes(b"historical depot archive")

        result = self._prepare()
        stage = Path(result["stage_directory"])

        self.assertEqual(result["creation_club_conflict_count"], 1)
        self.assertEqual(result["creation_club_conflicts"], ["Data/ccbgssse001-fish.bsa"])
        self.assertEqual((stage / "Data" / archive.name).read_bytes(), b"installed CC archive")
        self.assertEqual((stage / "Data" / plugin.name).read_bytes(), b"installed CC plugin")


    def test_apply_requires_acknowledgement_for_conflicting_cc_depot_files(self):
        data = self.game / "Data"
        data.mkdir()
        plugin = data / "ccbgssse001-fish.esm"
        archive = data / "ccbgssse001-fish.bsa"
        plugin.write_bytes(b"installed CC plugin")
        archive.write_bytes(b"installed CC archive")
        (self.game / "Skyrim.ccc").write_text(
            "ccbgssse001-fish.esm\n",
            encoding="utf-8",
        )
        depot_archive = self.depot_directories["489832"] / "Data" / archive.name
        depot_archive.parent.mkdir(parents=True, exist_ok=True)
        depot_archive.write_bytes(b"historical depot archive")
        result = self._prepare()
        stage = Path(result["stage_directory"])
        expected = {
            "expected_source_game_sha256": result["source_game_sha256"],
            "expected_creation_club_manifest_sha256": result["creation_club_manifest_sha256"],
            "expected_source_version": result["source_game_version"],
            "creation_club_conflicts": result["creation_club_conflicts"],
        }

        with self.assertRaisesRegex(RuntimeError, "explicitly acknowledge"):
            apply_staged_downgrade(
                self.game, stage, "1.6.1170", confirmed=True, **expected
            )

        self.assertTrue(stage.is_dir())
        self.assertTrue((self.game / "SkyrimSE.exe").is_file())
        applied = apply_staged_downgrade(
            self.game,
            stage,
            "1.6.1170",
            confirmed=True,
            allow_creation_club_conflicts=True,
            **expected,
        )
        self.assertEqual(applied["installed_version"], "1.6.1170.0")
        self.assertEqual((self.game / "Data" / archive.name).read_bytes(), b"installed CC archive")

    def test_1640_stage_uses_target_depot_catalog_not_newer_installed_catalog(self):
        data = self.game / "Data"
        data.mkdir()
        (data / "ccbgssse001-fish.esm").write_bytes(b"installed fish plugin")
        (self.game / "Skyrim.ccc").write_text(
            "ccbgssse001-fish.esm\n_ResourcePack.esl\n",
            encoding="utf-8",
        )
        (self.depot_directories["489831"] / "SkyrimSE.exe").write_bytes(
            make_versioned_pe((1, 6, 640, 0))
        )
        target_catalog = self.depot_directories["489831"] / "Skyrim.ccc"
        target_catalog.write_text("ccbgssse001-fish.esm\n", encoding="utf-8")

        result = self._prepare("1.6.640")
        stage = Path(result["stage_directory"])

        self.assertEqual(
            (stage / "Skyrim.ccc").read_text(encoding="utf-8"),
            "ccbgssse001-fish.esm\n",
        )
        self.assertNotIn(
            "_ResourcePack.esl",
            (stage / "Skyrim.ccc").read_text(encoding="utf-8"),
        )
        self.assertTrue((stage / "Data" / "ccbgssse001-fish.esm").is_file())

    def test_stage_refuses_skyrim_ccc_entries_without_installed_plugins(self):
        (self.game / "Skyrim.ccc").write_text(
            "ccbgssse099-not-installed.esl\n",
            encoding="utf-8",
        )

        with self.assertRaisesRegex(RuntimeError, "registers 1 plugin"):
            self._prepare()

        self.assertEqual(
            list(self.game.parent.glob(".Skyrim Special Edition.wyrd-stage-*")),
            [],
        )

    def test_apply_refuses_if_creation_club_inventory_changed_after_staging(self):
        data = self.game / "Data"
        data.mkdir()
        (data / "ccbgssse001-fish.esm").write_bytes(b"original plugin")
        result = self._prepare()
        stage = Path(result["stage_directory"])
        (data / "ccbgssse001-fish.esm").write_bytes(b"new Steam copy")

        with self.assertRaisesRegex(RuntimeError, "Creation Club files or Skyrim.ccc changed"):
            apply_staged_downgrade(
                self.game,
                stage,
                "1.6.1170",
                confirmed=True,
                expected_source_game_sha256=result["source_game_sha256"],
                expected_creation_club_manifest_sha256=result["creation_club_manifest_sha256"],
                expected_source_version=result["source_game_version"],
                creation_club_conflicts=result["creation_club_conflicts"],
            )

        self.assertTrue(stage.is_dir())
        self.assertTrue((self.game / "SkyrimSE.exe").is_file())

    def test_apply_refuses_if_live_game_changed_after_stage_snapshot(self):
        result = self._prepare()
        stage = Path(result["stage_directory"])
        (self.game / "manual_root_plugin.dll").write_text("changed by Steam")

        with self.assertRaisesRegex(RuntimeError, "installed Skyrim files changed after staging"):
            apply_staged_downgrade(
                self.game,
                stage,
                "1.6.1170",
                confirmed=True,
                expected_source_game_sha256=result["source_game_sha256"],
                expected_creation_club_manifest_sha256=result["creation_club_manifest_sha256"],
                expected_source_version=result["source_game_version"],
                creation_club_conflicts=result["creation_club_conflicts"],
            )

        self.assertTrue(stage.is_dir())
        self.assertEqual(read_version(self.game), "1.7.104.0")

    def test_upgrade_from_1597_to_161170_is_supported(self):
        """Version Manager accepts an older source runtime and a newer selected target."""
        (self.game / "SkyrimSE.exe").write_bytes(make_versioned_pe((1, 5, 97, 0)))

        result = self._prepare("1.6.1170")
        stage = Path(result["stage_directory"])
        self.assertEqual(result["source_game_version"], "1.5.97.0")
        self.assertEqual(result["target_version"], "1.6.1170.0")

        applied = apply_staged_downgrade(
            self.game,
            stage,
            "1.6.1170",
            confirmed=True,
            **self._apply_expected(result),
        )

        self.assertEqual(applied["prior_version"], "1.5.97.0")
        self.assertEqual(applied["installed_version"], "1.6.1170.0")
        self.assertTrue(Path(applied["backup_directory"]).is_dir())

    def test_managed_skse_cleanup_is_allowed_only_after_original_source_snapshot_passes(self):
        """Wyrd-owned SKSE removal is an intentional post-verification change."""
        (self.game / "skse64_loader.exe").write_bytes(b"managed SKSE loader fixture")
        (self.game / "skse64_1_7_104.dll").write_bytes(b"managed SKSE runtime fixture")
        result = self._prepare("1.6.1170")
        stage = Path(result["stage_directory"])

        verified = verify_game_source_snapshot(
            self.game,
            result["source_game_sha256"],
            expected_version=result["source_game_version"],
            expected_creation_club_manifest_sha256=result["creation_club_manifest_sha256"],
        )
        self.assertTrue(verified["ok"])

        # Simulate the Wyrd-managed SKSE files being removed after the full
        # original source snapshot was verified by the apply worker.
        (self.game / "skse64_loader.exe").unlink()
        (self.game / "skse64_1_7_104.dll").unlink()
        post_cleanup_digest = game_tree_sha256(self.game)
        self.assertNotEqual(post_cleanup_digest, result["source_game_sha256"])

        applied = apply_staged_downgrade(
            self.game,
            stage,
            "1.6.1170",
            confirmed=True,
            expected_source_game_sha256=result["source_game_sha256"],
            expected_live_game_sha256=post_cleanup_digest,
            expected_creation_club_manifest_sha256=result["creation_club_manifest_sha256"],
            expected_source_version=result["source_game_version"],
            creation_club_conflicts=result["creation_club_conflicts"],
        )

        self.assertEqual(applied["installed_version"], "1.6.1170.0")
        self.assertTrue((self.game / "SkyrimSE.exe").is_file())

    def test_source_snapshot_verification_still_rejects_unexpected_changes(self):
        result = self._prepare("1.6.1170")
        (self.game / "manual_root_plugin.dll").write_text("changed before SKSE cleanup")

        with self.assertRaisesRegex(RuntimeError, "installed Skyrim files changed after staging"):
            verify_game_source_snapshot(
                self.game,
                result["source_game_sha256"],
                expected_version=result["source_game_version"],
                expected_creation_club_manifest_sha256=result["creation_club_manifest_sha256"],
            )

    def test_content_catalog_detection_is_read_only(self):
        game = self.root / "library" / "steamapps" / "common" / "Skyrim Special Edition"
        game.mkdir(parents=True)
        catalog = (
            self.root / "library" / "steamapps" / "compatdata" / "489830"
            / "pfx" / "drive_c" / "users" / "steamuser"
            / "AppData" / "Local" / "Skyrim Special Edition" / "ContentCatalog.txt"
        )
        catalog.parent.mkdir(parents=True)
        catalog.write_text("AchievementSafe\nnew-format-data", encoding="utf-8")
        original = catalog.read_bytes()

        result = inspect_skyrim_content_catalog(game)

        self.assertTrue(result["found"])
        self.assertTrue(result["new_format"])
        self.assertEqual(Path(result["path"]), catalog)
        self.assertEqual(catalog.read_bytes(), original)

    def test_prepare_requires_every_known_depot(self):
        incomplete = dict(self.depot_directories)
        incomplete.pop("489833")
        with self.assertRaisesRegex(RuntimeError, "complete Skyrim version switch"):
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
            self.game, stage, "1.6.1170", confirmed=True, **self._apply_expected(result)
        )
        backup = Path(applied["backup_directory"])
        self.assertTrue(backup.is_dir())
        self.assertEqual(applied["prior_version"], "1.7.104.0")
        self.assertEqual(applied["installed_version"], "1.6.1170.0")
        self.assertEqual((backup / "manual_root_plugin.dll").read_text(), "keep in backup")
        self.assertFalse((self.game / "manual_root_plugin.dll").exists())
        self.assertFalse(stage.exists())

    def test_restore_requires_confirmation_and_restores_original_game(self):
        result = self._prepare()
        stage = Path(result["stage_directory"])
        applied = apply_staged_downgrade(
            self.game, stage, "1.6.1170", confirmed=True, **self._apply_expected(result)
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
        # A successful restore retains the selected source backup as a
        # reusable recovery point; it is never consumed or deleted.
        self.assertTrue(backup.is_dir())
        self.assertEqual(read_version(backup), "1.7.104.0")
        self.assertEqual((backup / "manual_root_plugin.dll").read_text(), "keep in backup")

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
                    self.game, stage, "1.6.1170", confirmed=True, **self._apply_expected(result)
                )

        self.assertEqual(read_version(self.game), "1.7.104.0")
        self.assertTrue(stage.is_dir())
        self.assertFalse(list(self.game.parent.glob("Skyrim Special Edition (Wyrd backup *")))

    def test_restore_rejects_backup_with_wrong_expected_version(self):
        result = self._prepare()
        stage = Path(result["stage_directory"])
        applied = apply_staged_downgrade(
            self.game, stage, "1.6.1170", confirmed=True, **self._apply_expected(result)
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
