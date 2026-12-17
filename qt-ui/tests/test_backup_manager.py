"""Tests for the central persistent Wyrd backup inventory."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import backup_manager


class BackupManagerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.data = self.root / "data" / "wyrd"
        self.data.mkdir(parents=True)
        self.game = (
            self.root / "SteamLibrary" / "steamapps" / "common"
            / "Skyrim Special Edition"
        )
        self.game.mkdir(parents=True)
        (self.game / "SkyrimSE.exe").write_bytes(b"fixture")
        self.manifest = self.game.parent.parent / "appmanifest_489830.acf"
        self.manifest.write_text("live manifest", encoding="utf-8")
        os.chmod(self.manifest, 0o644)
        self.managed_patch = patch(
            "backup_manager.managed_paths",
            return_value={"root": self.data},
        )
        self.managed_patch.start()
        self.addCleanup(self.managed_patch.stop)
        # Ordinary unit tests must never inspect the developer's live /proc
        # table. Patch the exact backend guard called by mutation paths; the
        # dedicated guard tests below exercise the real helper with a mocked
        # process-inspection result.
        # Keep the real guard for the three direct blocker tests before
        # replacing it for ordinary mutation-path tests.
        self.real_quiescence_guard = backup_manager._require_mo2_backup_quiescence
        self.quiescence_patch = patch(
            "backup_manager._require_mo2_backup_quiescence",
            return_value=None,
        )
        self.quiescence_patch.start()
        self.addCleanup(self.quiescence_patch.stop)

    def _profile_prefix(self):
        prefix = self.root / "steam" / "steamapps" / "compatdata" / "489830" / "pfx"
        profile = prefix / "drive_c" / "Modding" / "MO2" / "profiles" / "Default"
        profile.mkdir(parents=True)
        return prefix, profile

    def test_mo2_profile_backup_is_inventoried_and_hash_verified(self):
        prefix, profile = self._profile_prefix()
        modlist = profile / "modlist.txt"
        original = b"+Example Mod\\n"
        modlist.write_bytes(original)
        backup = backup_manager.create_mo2_profile_modlist_backup(profile, prefix, modlist, original)
        with (
            patch("proton_runtime._steam_root_for_game", return_value=self.root / "steam"),
            patch("steam_prefix.steam_compat_prefix", return_value=prefix),
        ):
            entries = backup_manager.discover_wyrd_backups(self.game)
        item = next(item for item in entries if item["kind"] == "mo2_profile")
        self.assertEqual(Path(item["path"]), backup)
        self.assertTrue(item["can_restore"])
        self.assertTrue(item["can_delete"])
        self.assertIn("Verified", item["state"])

    def test_mo2_profile_settings_backup_is_inventoried_and_protected(self):
        prefix, profile = self._profile_prefix()
        (profile / "modlist.txt").write_bytes(b"+Pandora source\n")
        payload = b"[General]\n[custom_overwrites]\nPandora Behaviour Engine=Pandora Output\n"
        digest = hashlib.sha256(payload).hexdigest()[:10]
        backup = profile / (
            "settings.ini.wyrd-output-backup-20261217T100000123456Z-" + digest
        )
        backup.write_bytes(payload)
        with (
            patch("proton_runtime._steam_root_for_game", return_value=self.root / "steam"),
            patch("steam_prefix.steam_compat_prefix", return_value=prefix),
        ):
            entries = backup_manager.discover_wyrd_backups(self.game)
        item = next(item for item in entries if item["kind"] == "mo2_profile_settings")
        self.assertEqual(Path(item["path"]), backup)
        self.assertEqual(Path(item["profile_path"]), profile)
        self.assertIn("Verified profile settings backup", item["state"])
        self.assertFalse(item["can_restore"])
        self.assertFalse(item["can_delete"])

    def test_legacy_and_hash_mismatched_profile_settings_backups_stay_protected(self):
        prefix, profile = self._profile_prefix()
        (profile / "modlist.txt").write_bytes(b"+Pandora source\n")
        legacy = profile / "settings.ini.wyrd-output-backup-20261217T100000123456Z"
        legacy.write_bytes(b"legacy settings")
        mismatched = profile / (
            "settings.ini.wyrd-output-backup-20261217T100001123456Z-" + "0" * 10
        )
        mismatched.write_bytes(b"changed settings")
        with (
            patch("proton_runtime._steam_root_for_game", return_value=self.root / "steam"),
            patch("steam_prefix.steam_compat_prefix", return_value=prefix),
        ):
            entries = backup_manager.discover_wyrd_backups(self.game)
        items = [item for item in entries if item["kind"] == "mo2_profile_settings"]
        self.assertEqual(len(items), 2)
        states = {item["name"]: item["state"] for item in items}
        self.assertIn("timestamp only", states[legacy.name])
        self.assertIn("hash mismatch", states[mismatched.name])
        self.assertTrue(all(not item["can_restore"] and not item["can_delete"] for item in items))

    def test_mo2_profile_restore_preserves_current_modlist_and_delete_revalidates(self):
        prefix, profile = self._profile_prefix()
        modlist = profile / "modlist.txt"
        saved = b"+Saved Mod\\n"
        current = b"-Current Mod\\n"
        modlist.write_bytes(saved)
        backup = backup_manager.create_mo2_profile_modlist_backup(profile, prefix, modlist, saved)
        modlist.write_bytes(current)
        with (
            patch("proton_runtime._steam_root_for_game", return_value=self.root / "steam"),
            patch("steam_prefix.steam_compat_prefix", return_value=prefix),
        ):
            result = backup_manager.restore_mo2_profile_modlist_backup(self.game, backup)
            self.assertEqual(modlist.read_bytes(), saved)
            self.assertEqual(Path(result["safety_backup"]).read_bytes(), current)
            deletion = backup_manager.delete_mo2_profile_modlist_backup(self.game, backup)
        self.assertFalse(backup.exists())
        self.assertTrue(Path(deletion["removed_path"]).name.startswith("modlist.txt.wyrd-pandora-backup-"))

    def test_mo2_profile_restore_rolls_back_when_readback_verification_fails(self):
        prefix, profile = self._profile_prefix()
        modlist = profile / "modlist.txt"
        saved = b"+Saved Mod\\n"
        current = b"+Current Mod\\n"
        modlist.write_bytes(saved)
        backup = backup_manager.create_mo2_profile_modlist_backup(profile, prefix, modlist, saved)
        modlist.write_bytes(current)
        real_replace = os.replace
        replace_calls = 0

        def corrupt_first_restore(source, destination):
            nonlocal replace_calls
            real_replace(source, destination)
            replace_calls += 1
            if replace_calls == 1:
                modlist.write_bytes(b"+Corrupted Mod\\n")

        with (
            patch("proton_runtime._steam_root_for_game", return_value=self.root / "steam"),
            patch("steam_prefix.steam_compat_prefix", return_value=prefix),
            patch("backup_manager.os.replace", side_effect=corrupt_first_restore),
        ):
            with self.assertRaisesRegex(RuntimeError, "previous modlist was restored and verified"):
                backup_manager.restore_mo2_profile_modlist_backup(self.game, backup)

        self.assertEqual(modlist.read_bytes(), current)
        safety_copies = list(profile.glob("modlist.txt.wyrd-pandora-backup-*"))
        self.assertEqual(len(safety_copies), 2)
        self.assertTrue(any(path.read_bytes() == current for path in safety_copies))
        self.assertFalse(list(profile.glob(".wyrd-modlist-restore-*")))
        self.assertFalse(list(profile.glob(".wyrd-modlist-rollback-*")))

    def test_mo2_profile_backup_refuses_profile_outside_prefix_and_stale_bytes(self):
        prefix, profile = self._profile_prefix()
        modlist = profile / "modlist.txt"
        modlist.write_bytes(b"new")
        with self.assertRaisesRegex(RuntimeError, "changed"):
            backup_manager.create_mo2_profile_modlist_backup(profile, prefix, modlist, b"old")
        outside = self.root / "outside-profile"
        outside.mkdir()
        outside_modlist = outside / "modlist.txt"
        outside_modlist.write_bytes(b"safe")
        with self.assertRaisesRegex(RuntimeError, "outside"):
            backup_manager.create_mo2_profile_modlist_backup(outside, prefix, outside_modlist, b"safe")

    def test_legacy_mo2_profile_backup_is_protected_from_direct_restore_and_delete(self):
        prefix, profile = self._profile_prefix()
        modlist = profile / "modlist.txt"
        modlist.write_bytes(b"+Current Mod\\n")
        legacy = profile / "modlist.txt.wyrd-pandora-backup-20261217T100000123456Z"
        legacy.write_bytes(b"+Legacy Mod\\n")
        with (
            patch("proton_runtime._steam_root_for_game", return_value=self.root / "steam"),
            patch("steam_prefix.steam_compat_prefix", return_value=prefix),
        ):
            with self.assertRaisesRegex(RuntimeError, "no embedded SHA-256"):
                backup_manager.restore_mo2_profile_modlist_backup(self.game, legacy)
            with self.assertRaisesRegex(RuntimeError, "no embedded SHA-256"):
                backup_manager.delete_mo2_profile_modlist_backup(self.game, legacy)
        self.assertEqual(modlist.read_bytes(), b"+Current Mod\\n")
        self.assertTrue(legacy.exists())

    def _manifest_backup(self):
        root = self.data / "downgrader" / "manifest-backups"
        backup = root / "backup-one"
        backup.mkdir(parents=True)
        payload = b"original manifest bytes"
        backup_file = backup / self.manifest.name
        backup_file.write_bytes(payload)
        metadata = {
            "schema_version": 1,
            "app_id": "489830",
            "manifest_path": str(self.manifest),
            "original_mode": 0o644,
            "original_sha256": hashlib.sha256(payload).hexdigest(),
            "backup_file": str(backup_file),
            "created_at": "2026-12-14T10:00:00+00:00",
        }
        (backup / "backup.json").write_text(json.dumps(metadata), encoding="utf-8")
        return backup

    def _catalog_transaction(self, status="deactivated"):
        transaction = self.data / "downgrader" / "content-catalog-recovery" / "transaction-one"
        transaction.mkdir(parents=True)
        payload = b"original ContentCatalog"
        backup = transaction / "ContentCatalog.txt.original"
        backup.write_bytes(payload)
        journal = {
            "schema_version": 1,
            "original_path": str(self.game / "Data" / "ContentCatalog.txt"),
            "inactive_path": str(self.game / "Data" / "ContentCatalog.txt.wyrd-disabled"),
            "backup_path": str(backup),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "mode": 0o644,
            "size_bytes": len(payload),
            "created_at": "2026-12-14T10:00:00+00:00",
            "status": status,
        }
        (transaction / "transaction.json").write_text(json.dumps(journal), encoding="utf-8")
        return transaction

    def test_mo2_ini_backup_is_listed_and_protected(self):
        prefix = self.root / "steam" / "steamapps" / "compatdata" / "489830" / "pfx"
        config_dir = prefix / "drive_c" / "users" / "steamuser" / "AppData" / "Local" / "ModOrganizer" / "Skyrim"
        config_dir.mkdir(parents=True)
        (config_dir / "ModOrganizer.ini").write_bytes(b"current config")
        original = b"exact original config bytes"
        digest = hashlib.sha256(original).hexdigest()[:10]
        backup = config_dir / f"ModOrganizer.ini.wyrd-backup-20261215T120000123456Z-{digest}"
        backup.write_bytes(original)

        with (
            patch("proton_runtime._steam_root_for_game", return_value=self.root / "steam"),
            patch("steam_prefix.steam_compat_prefix", return_value=prefix),
        ):
            entries = backup_manager.discover_wyrd_backups(self.game)

        item = next(entry for entry in entries if entry["kind"] == "mo2_ini")
        self.assertEqual(Path(item["path"]), backup)
        self.assertIn("Verified byte-for-byte", item["state"])
        self.assertFalse(item["can_restore"])
        self.assertTrue(item["can_delete"])

    def test_legacy_mo2_ini_backup_is_listed_but_protected(self):
        prefix = self.root / "steam" / "steamapps" / "compatdata" / "489830" / "pfx"
        config_dir = prefix / "drive_c" / "MO2"
        config_dir.mkdir(parents=True)
        (config_dir / "ModOrganizer.ini").write_bytes(b"current config")
        legacy = config_dir / "ModOrganizer.ini.wyrd-backup-20261215T120000123456Z"
        legacy.write_bytes(b"legacy original config")

        with (
            patch("proton_runtime._steam_root_for_game", return_value=self.root / "steam"),
            patch("steam_prefix.steam_compat_prefix", return_value=prefix),
        ):
            entries = backup_manager.discover_wyrd_backups(self.game)

        item = next(entry for entry in entries if entry["kind"] == "mo2_ini")
        self.assertEqual(Path(item["path"]), legacy)
        self.assertIn("Legacy timestamp-only", item["state"])
        self.assertFalse(item["can_restore"])
        self.assertFalse(item["can_delete"])

    def test_mismatched_mo2_ini_backup_is_listed_but_protected(self):
        prefix = self.root / "steam" / "steamapps" / "compatdata" / "489830" / "pfx"
        config_dir = prefix / "drive_c" / "MO2"
        config_dir.mkdir(parents=True)
        (config_dir / "ModOrganizer.ini").write_bytes(b"current config")
        backup = config_dir / "ModOrganizer.ini.wyrd-backup-20261215T120000123456Z-0000000000"
        backup.write_bytes(b"not matching embedded digest")

        with (
            patch("proton_runtime._steam_root_for_game", return_value=self.root / "steam"),
            patch("steam_prefix.steam_compat_prefix", return_value=prefix),
        ):
            entries = backup_manager.discover_wyrd_backups(self.game)

        item = next(entry for entry in entries if entry["kind"] == "mo2_ini")
        self.assertEqual(Path(item["path"]), backup)
        self.assertIn("hash mismatch", item["state"])
        self.assertFalse(item["can_restore"])
        self.assertFalse(item["can_delete"])

    def test_registry_snapshots_are_included_in_central_inventory(self):
        prefix = self.root / "steam" / "steamapps" / "compatdata" / "489830"
        pfx = prefix / "pfx"
        pfx.mkdir(parents=True)
        (pfx / "user.reg").write_bytes(b"registry hive")
        with (
            patch("registry_backup._steam_root_for_game", return_value=self.root / "steam"),
            patch("registry_backup.steam_compat_prefix", return_value=prefix),
        ):
            from registry_backup import create_registry_backup
            created = create_registry_backup(self.game)
            entries = backup_manager.discover_wyrd_backups(self.game)
        item = next(entry for entry in entries if entry["kind"] == "registry")
        self.assertEqual(Path(item["path"]), Path(created["path"]))
        self.assertTrue(item["can_restore"])
        self.assertFalse(item["can_delete"])

    def test_wine_theme_registry_backups_are_inventoried(self):
        prefix = self.root / "steam" / "steamapps" / "compatdata" / "489830"
        pfx = prefix / "pfx"
        pfx.mkdir(parents=True)
        (pfx / "user.reg").write_bytes(b"WINE REGISTRY Version 2\n")
        theme = pfx / "user.reg.wyrd-theme-backup-20261216T100000123456Z"
        theme.write_bytes(b"WINE REGISTRY Version 2\n;; prior title colours\n")
        (pfx / "user.reg.wyrd-theme-backup-20261215T100000123456Z").write_bytes(
            b"not a registry"
        )
        restored = pfx / "user.reg.wyrd-theme-backup-20261214T100000123456Z"
        restored.write_bytes(b"WINE REGISTRY Version 2\n")
        Path(str(restored) + ".restored").write_text("restored", encoding="ascii")
        with (
            patch("proton_runtime._steam_root_for_game", return_value=self.root / "steam"),
            patch("steam_prefix.steam_compat_prefix", return_value=prefix),
        ):
            entries = backup_manager.discover_wyrd_backups(self.game)
        item = next(entry for entry in entries if entry["kind"] == "wine_theme_registry")
        self.assertEqual(Path(item["path"]), theme)
        self.assertTrue(item["can_restore"])
        self.assertTrue(item["can_delete"])

    def test_wine_theme_registry_backup_can_be_deleted_after_revalidation(self):
        prefix = self.root / "steam" / "steamapps" / "compatdata" / "489830"
        pfx = prefix / "pfx"
        pfx.mkdir(parents=True)
        (pfx / "user.reg").write_bytes(b"WINE REGISTRY Version 2\n")
        backup = pfx / "user.reg.wyrd-theme-backup-20261216T100000123456Z"
        backup.write_bytes(b"WINE REGISTRY Version 2\n;; prior title colours\n")
        with (
            patch("proton_runtime._steam_root_for_game", return_value=self.root / "steam"),
            patch("steam_prefix.steam_compat_prefix", return_value=prefix),
        ):
            result = backup_manager.delete_wine_theme_registry_backup(self.game, backup)
        self.assertTrue(result["ok"])
        self.assertFalse(backup.exists())
        self.assertTrue((pfx / "user.reg").is_file())

    def test_mo2_ini_backup_delete_requires_sibling_regular_config(self):
        prefix = self.root / "steam" / "steamapps" / "compatdata" / "489830"
        unrelated = prefix / "pfx" / "unrelated"
        unrelated.mkdir(parents=True)
        payload = b"otherwise valid backup"
        digest = hashlib.sha256(payload).hexdigest()[:10]
        backup = unrelated / f"ModOrganizer.ini.wyrd-backup-20261216T100000000000Z-{digest}"
        backup.write_bytes(payload)
        with (
            patch("proton_runtime._steam_root_for_game", return_value=self.root / "steam"),
            patch("steam_prefix.steam_compat_prefix", return_value=prefix),
        ):
            with self.assertRaisesRegex(RuntimeError, "beside a regular ModOrganizer.ini"):
                backup_manager.delete_mo2_ini_backup(self.game, backup)
        self.assertEqual(backup.read_bytes(), payload)

    def test_mo2_backup_guard_refuses_when_mo2_is_running(self):
        with patch(
            "downgrade_preflight.inspect_downgrade_quiescence",
            return_value={"ok": False, "message": "MO2 is running"},
        ):
            with self.assertRaisesRegex(RuntimeError, "MO2 is running"):
                self.real_quiescence_guard()

    def test_mo2_backup_guard_refuses_when_steam_is_running(self):
        with patch(
            "downgrade_preflight.inspect_downgrade_quiescence",
            return_value={"ok": False, "message": "Steam is running"},
        ):
            with self.assertRaisesRegex(RuntimeError, "Steam is running"):
                self.real_quiescence_guard()

    def test_mo2_backup_guard_refuses_when_skyrim_is_running(self):
        with patch(
            "downgrade_preflight.inspect_downgrade_quiescence",
            return_value={"ok": False, "message": "Skyrim is running"},
        ):
            with self.assertRaisesRegex(RuntimeError, "Skyrim is running"):
                self.real_quiescence_guard()

    def test_mo2_ini_backup_can_be_deleted_after_hash_revalidation(self):
        prefix = self.root / "steam" / "steamapps" / "compatdata" / "489830"
        pfx = prefix / "pfx" / "drive_c" / "MO2"
        pfx.mkdir(parents=True)
        live = pfx / "ModOrganizer.ini"
        live.write_text("live config", encoding="utf-8")
        payload = b"backup config"
        digest = hashlib.sha256(payload).hexdigest()[:10]
        backup = pfx / f"ModOrganizer.ini.wyrd-backup-20261216T100000000000Z-{digest}"
        backup.write_bytes(payload)
        with (
            patch("proton_runtime._steam_root_for_game", return_value=self.root / "steam"),
            patch("steam_prefix.steam_compat_prefix", return_value=prefix),
        ):
            result = backup_manager.delete_mo2_ini_backup(self.game, backup)
        self.assertTrue(result["ok"])
        self.assertFalse(backup.exists())
        self.assertEqual(live.read_text(encoding="utf-8"), "live config")

    def test_manifest_backup_is_listed_and_verified(self):
        backup = self._manifest_backup()
        with patch("depotdownloader.list_managed_jobs", return_value=[]):
            entries = backup_manager.discover_wyrd_backups(self.game)

        manifest_entries = [item for item in entries if item["kind"] == "manifest"]
        self.assertEqual(len(manifest_entries), 1)
        self.assertEqual(Path(manifest_entries[0]["path"]), backup)
        self.assertTrue(manifest_entries[0]["can_restore"])
        self.assertTrue(manifest_entries[0]["can_delete"])

    def test_active_manifest_backup_is_protected_from_deletion(self):
        backup = self._manifest_backup()
        jobs = [{
            "job_directory": str(self.root / "job"),
            "record": {
                "steam_manifest_protection": {
                    "active": True,
                    "backup_directory": str(backup),
                    "manifest_path": str(self.manifest),
                }
            },
        }]
        with patch("depotdownloader.list_managed_jobs", return_value=jobs):
            entries = backup_manager.discover_wyrd_backups(self.game)
            self.assertFalse(next(item for item in entries if item["kind"] == "manifest")["can_delete"])
            with self.assertRaisesRegex(RuntimeError, "active Steam update protection"):
                backup_manager.delete_manifest_backup(self.game, backup)

    def test_inactive_manifest_backup_can_be_deleted_after_revalidation(self):
        backup = self._manifest_backup()
        with patch("depotdownloader.list_managed_jobs", return_value=[]):
            result = backup_manager.delete_manifest_backup(self.game, backup)
        self.assertTrue(result["ok"])
        self.assertFalse(backup.exists())

    def test_unreferenced_compiler_backup_is_inventoried_and_deletable(self):
        backup_root = self.data / "reshade" / "maintenance" / "backups"
        backup_root.mkdir(parents=True)
        backup = backup_root / "d3dcompiler_47-123456abcdef.dll"
        backup.write_bytes(b"old compiler")
        entries = backup_manager.discover_wyrd_backups(self.game)
        item = next(entry for entry in entries if entry["kind"] == "compiler_orphan")
        self.assertTrue(item["can_delete"])
        result = backup_manager.delete_orphaned_compiler_backup(backup)
        self.assertTrue(result["ok"])
        self.assertFalse(backup.exists())

    def test_invalid_compiler_ownership_manifest_blocks_orphan_cleanup(self):
        backup_root = self.data / "reshade" / "maintenance"
        (backup_root / "backups").mkdir(parents=True)
        backup = backup_root / "backups" / "d3dcompiler_47-123456abcdef.dll"
        backup.write_bytes(b"old compiler")
        (backup_root / "skyrim-489830-d3dcompiler47.json").write_text(
            '{"schema_version":999,"app_id":"489830","managed_by":"unknown"}',
            encoding="utf-8",
        )
        with self.assertRaisesRegex(RuntimeError, "ownership manifest is invalid"):
            backup_manager.delete_orphaned_compiler_backup(backup)
        self.assertTrue(backup.is_file())

    def test_staged_job_pre_apply_backup_is_protected_from_deletion(self):
        backup = self.game.parent / "Skyrim Special Edition (Wyrd pre-Apply backup 20261214)"
        backup.mkdir()
        (backup / "SkyrimSE.exe").write_bytes(b"fixture backup")
        jobs = [{
            "job_directory": str(self.root / "job"),
            "record": {
                "status": "staged",
                "pre_apply_backup": {"directory": str(backup), "sha256": "a" * 64},
            },
        }]
        with (
            patch("depotdownloader.list_managed_jobs", return_value=jobs),
            patch(
                "depotdownloader.discover_game_backups",
                return_value=[{
                    "path": str(backup),
                    "kind": "Pre-Apply backup",
                    "version": "1.6.1170.0",
                }],
            ),
        ):
            entries = backup_manager.discover_wyrd_backups(self.game)
            item = next(entry for entry in entries if entry["kind"] == "game")
            self.assertFalse(item["can_delete"])
            self.assertIn("required by staged version switch", item["state"])
            self.assertIn(
                "required by a staged Skyrim version switch",
                backup_manager.game_backup_deletion_block_reason(backup),
            )

    def test_displaced_regenerated_catalog_copy_is_listed_and_can_be_deleted(self):
        root = self.data / "downgrader" / "content-catalog-recovery"
        root.mkdir(parents=True)
        backup = root / "regenerated-20261214T080102123456Z.txt"
        backup.write_bytes(b"regenerated catalog")
        entries = backup_manager.discover_wyrd_backups(self.game)
        item = next(entry for entry in entries if entry["kind"] == "catalog_displaced")
        self.assertEqual(Path(item["path"]), backup)
        self.assertFalse(item["can_restore"])
        self.assertTrue(item["can_delete"])
        result = backup_manager.delete_displaced_catalog_backup(backup)
        self.assertTrue(result["ok"])
        self.assertFalse(backup.exists())

    def test_deactivated_catalog_is_restorable_but_not_deletable(self):
        self._catalog_transaction("deactivated")
        entries = backup_manager.discover_wyrd_backups(self.game)
        item = next(entry for entry in entries if entry["kind"] == "catalog")
        self.assertTrue(item["can_restore"])
        self.assertFalse(item["can_delete"])

    def test_only_restored_catalog_recovery_can_be_deleted(self):
        transaction = self._catalog_transaction("deactivated")
        with self.assertRaisesRegex(RuntimeError, "Only a fully restored"):
            backup_manager.delete_restored_catalog_backup(transaction)

        journal_path = transaction / "transaction.json"
        journal = json.loads(journal_path.read_text(encoding="utf-8"))
        journal["status"] = "restored"
        journal_path.write_text(json.dumps(journal), encoding="utf-8")
        entries = backup_manager.discover_wyrd_backups(self.game)
        item = next(entry for entry in entries if entry["kind"] == "catalog")
        self.assertFalse(item["can_restore"])
        self.assertTrue(item["can_delete"])
        result = backup_manager.delete_restored_catalog_backup(transaction)
        self.assertTrue(result["ok"])
        self.assertFalse(transaction.exists())


if __name__ == "__main__":
    unittest.main()
