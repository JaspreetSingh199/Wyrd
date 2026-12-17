"""Regression checks for the central Troubleshooting backup UI wiring."""
from __future__ import annotations

import inspect
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backup_workflow import BackupManagerWorkflowMixin, _BackupInventoryWorker


class BackupWorkflowTests(unittest.TestCase):
    def test_manifest_restore_clears_protection_for_entire_live_manifest_path(self):
        source = inspect.getsource(BackupManagerWorkflowMixin._restore_manifest_backup_item)
        self.assertIn("restored_manifest", source)
        self.assertIn("recorded_manifest.resolve(strict=False) == restored_manifest.resolve(strict=False)", source)
        self.assertIn('protection["active"] = False', source)
        self.assertIn('protection["restored_from_backup"] = str(backup)', source)

    def test_backup_manager_exposes_inventory_and_delegates_game_restore_to_verified_workflow(self):
        source = inspect.getsource(BackupManagerWorkflowMixin)
        worker_source = inspect.getsource(_BackupInventoryWorker.run)
        self.assertIn("discover_wyrd_backups", worker_source)
        self.assertIn("self._restore_skyrim_backup()", source)
        self.assertIn("self._delete_selected_skyrim_backup()", source)
        self.assertIn("delete_restored_catalog_backup", source)
        self.assertIn("delete_displaced_catalog_backup", source)
        self.assertIn("delete_manifest_backup", source)
        self.assertIn("delete_enb_revision", source)
        self.assertIn("_restore_registry_backup_item", source)
        self.assertIn("restore_registry_backup", source)
        self.assertIn("create_registry_backup", source)

    def test_mo2_profile_backups_have_their_own_tab_and_guarded_actions(self):
        self.assertEqual(
            BackupManagerWorkflowMixin._BACKUP_TAB_KINDS["mo2_profile"],
            {"mo2_profile", "mo2_profile_settings"},
        )
        source = inspect.getsource(BackupManagerWorkflowMixin)
        self.assertIn("_restore_mo2_profile_backup_item", source)
        self.assertIn("_delete_mo2_profile_backup_item", source)
        self.assertIn("_restore_mo2_profile_settings_backup_item", source)
        self.assertIn("_delete_mo2_profile_settings_backup_item", source)
        self.assertIn("restore_mo2_profile_settings_backup", source)
        self.assertIn("delete_mo2_profile_settings_backup", source)
        self.assertIn("Close Steam, MO2 and Skyrim", source)

    def test_file_backups_open_their_containing_managed_folder(self):
        source = inspect.getsource(BackupManagerWorkflowMixin.open_selected_backup_folder)
        self.assertIn('item.get("folder_path") or item["path"]', source)


if __name__ == "__main__":
    unittest.main()
