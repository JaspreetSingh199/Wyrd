"""Regression tests for the Downgrader's explicit Steam manifest action."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QMessageBox

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import depotdownloader_workflow


class ProtectManifestBackupPrerequisiteTests(unittest.TestCase):
    def test_manifest_protection_does_not_require_a_separate_game_backup(self):
        """The manifest operation creates its own restorable ACF backup."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job_directory = root / "job"
            job_directory.mkdir()
            game_directory = root / "steamapps" / "common" / "Skyrim Special Edition"
            game_directory.mkdir(parents=True)
            stage_directory = root / "job" / "stage"

            record = {
                "status": "staged",
                "stage_directory": str(stage_directory),
                # Intentionally no pre_apply_backup: protecting appmanifest
                # must not require a separate copy of the entire game folder.
            }
            patch_result = {
                "ok": True,
                "backup_directory": str(root / "manifest-backups" / "new-backup"),
                "manifest_path": str(root / "steamapps" / "appmanifest_489830.acf"),
                "build_id": "24914197",
                "build_checked": "2026-12-03",
                "read_only": True,
                "protected_sha256": "a" * 64,
                "message": "Manifest protected and original ACF backed up.",
            }
            window = SimpleNamespace(
                _downgrade_job_record=record,
                _downgrade_job_directory=job_directory,
                game_state={"found": True, "game_dir": str(game_directory)},
                _downgrader_progress=Mock(),
                _downgrader_status_label=Mock(),
                _update_downgrader_controls=Mock(),
                _log=Mock(),
            )

            with (
                patch.object(
                    depotdownloader_workflow,
                    "inspect_downgrade_quiescence",
                    return_value={"ok": True},
                ),
                patch.object(
                    depotdownloader_workflow,
                    "protect_skyrim_manifest",
                    return_value=patch_result,
                ) as protect_manifest,
                patch.object(
                    depotdownloader_workflow,
                    "write_job_record",
                ) as write_record,
                patch.object(
                    depotdownloader_workflow.QMessageBox,
                    "warning",
                    return_value=QMessageBox.StandardButton.Yes,
                ),
                patch.object(
                    depotdownloader_workflow.QMessageBox,
                    "information",
                ),
            ):
                depotdownloader_workflow.DepotDownloaderWorkflowMixin._protect_skyrim_manifest(
                    window
                )

            protect_manifest.assert_called_once_with(game_directory)
            write_record.assert_called_once_with(job_directory, record)
            self.assertEqual(
                record["steam_manifest_protection"]["backup_directory"],
                patch_result["backup_directory"],
            )
            self.assertNotIn("pre_apply_backup", record)


    def test_active_protection_is_verified_before_reporting_already_protected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job_directory = root / "job"
            job_directory.mkdir()
            game_directory = root / "steamapps" / "common" / "Skyrim Special Edition"
            game_directory.mkdir(parents=True)
            protection = {
                "active": True,
                "backup_directory": str(root / "manifest-backups" / "existing"),
                "manifest_path": str(root / "steamapps" / "appmanifest_489830.acf"),
                "protected_sha256": "a" * 64,
            }
            record = {
                "status": "staged",
                "stage_directory": str(job_directory / "stage"),
                "steam_manifest_protection": protection,
            }
            window = SimpleNamespace(
                _downgrade_job_record=record,
                _downgrade_job_directory=job_directory,
                game_state={"found": True, "game_dir": str(game_directory)},
                _downgrader_progress=Mock(),
                _downgrader_status_label=Mock(),
                _update_downgrader_controls=Mock(),
                _log=Mock(),
            )

            with (
                patch.object(
                    depotdownloader_workflow, "inspect_downgrade_quiescence",
                    return_value={"ok": True},
                ),
                patch.object(
                    depotdownloader_workflow, "verify_skyrim_manifest_protection",
                    return_value={"ok": True, "message": "Protection is intact."},
                ) as verify,
                patch.object(depotdownloader_workflow, "protect_skyrim_manifest") as protect,
                patch.object(depotdownloader_workflow.QMessageBox, "information") as information,
            ):
                depotdownloader_workflow.DepotDownloaderWorkflowMixin._protect_skyrim_manifest(window)

            verify.assert_called_once_with(game_directory, protection)
            protect.assert_not_called()
            information.assert_called_once()
            self.assertEqual(record["steam_manifest_protection"], protection)

    def test_stale_active_protection_can_be_restored_and_reprotected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job_directory = root / "job"
            job_directory.mkdir()
            game_directory = root / "steamapps" / "common" / "Skyrim Special Edition"
            game_directory.mkdir(parents=True)
            backup_directory = root / "manifest-backups" / "existing"
            backup_directory.mkdir(parents=True)
            protection = {
                "active": True,
                "backup_directory": str(backup_directory),
                "manifest_path": str(root / "steamapps" / "appmanifest_489830.acf"),
                "protected_sha256": "a" * 64,
            }
            record = {
                "status": "staged",
                "stage_directory": str(job_directory / "stage"),
                "steam_manifest_protection": dict(protection),
            }
            patch_result = {
                "ok": True,
                "backup_directory": str(root / "manifest-backups" / "fresh"),
                "manifest_path": str(root / "steamapps" / "appmanifest_489830.acf"),
                "build_id": "24914197",
                "build_checked": "2026-12-03",
                "read_only": True,
                "protected_sha256": "b" * 64,
                "message": "Fresh protection is active.",
            }
            window = SimpleNamespace(
                _downgrade_job_record=record,
                _downgrade_job_directory=job_directory,
                game_state={"found": True, "game_dir": str(game_directory)},
                _downgrader_progress=Mock(),
                _downgrader_status_label=Mock(),
                _update_downgrader_controls=Mock(),
                _log=Mock(),
            )

            with (
                patch.object(
                    depotdownloader_workflow, "inspect_downgrade_quiescence",
                    return_value={"ok": True},
                ),
                patch.object(
                    depotdownloader_workflow, "verify_skyrim_manifest_protection",
                    side_effect=RuntimeError("Steam's appmanifest is writable again."),
                ),
                patch.object(
                    depotdownloader_workflow.QMessageBox, "question",
                    return_value=QMessageBox.StandardButton.Yes,
                ) as repair_question,
                patch.object(
                    depotdownloader_workflow.QMessageBox, "warning",
                    return_value=QMessageBox.StandardButton.Yes,
                ) as protect_confirmation,
                patch.object(
                    depotdownloader_workflow, "restore_original_skyrim_manifest",
                    return_value={"ok": True, "message": "Original manifest restored."},
                ) as restore,
                patch.object(
                    depotdownloader_workflow, "protect_skyrim_manifest",
                    return_value=patch_result,
                ) as protect,
                patch.object(
                    depotdownloader_workflow, "write_job_record",
                ) as write_record,
                patch.object(depotdownloader_workflow.QMessageBox, "information"),
            ):
                depotdownloader_workflow.DepotDownloaderWorkflowMixin._protect_skyrim_manifest(window)

            repair_question.assert_called_once()
            self.assertIn("writable again", repair_question.call_args.args[2])
            restore.assert_called_once_with(game_directory, backup_directory)
            protect.assert_called_once_with(game_directory)
            self.assertGreaterEqual(write_record.call_count, 2)
            self.assertTrue(record["steam_manifest_protection"]["active"])
            self.assertEqual(
                record["steam_manifest_protection"]["protected_sha256"],
                patch_result["protected_sha256"],
            )
            self.assertEqual(window._downgrade_job_record, record)

    def test_stale_protection_is_not_rewritten_when_original_backup_cannot_be_restored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job_directory = root / "job"
            job_directory.mkdir()
            game_directory = root / "steamapps" / "common" / "Skyrim Special Edition"
            game_directory.mkdir(parents=True)
            backup_directory = root / "manifest-backups" / "missing"
            protection = {
                "active": True,
                "backup_directory": str(backup_directory),
                "manifest_path": str(root / "steamapps" / "appmanifest_489830.acf"),
                "protected_sha256": "a" * 64,
            }
            record = {
                "status": "staged",
                "stage_directory": str(job_directory / "stage"),
                "steam_manifest_protection": dict(protection),
            }
            window = SimpleNamespace(
                _downgrade_job_record=record,
                _downgrade_job_directory=job_directory,
                game_state={"found": True, "game_dir": str(game_directory)},
                _downgrader_progress=Mock(),
                _downgrader_status_label=Mock(),
                _update_downgrader_controls=Mock(),
                _log=Mock(),
            )

            with (
                patch.object(
                    depotdownloader_workflow, "inspect_downgrade_quiescence",
                    return_value={"ok": True},
                ),
                patch.object(
                    depotdownloader_workflow, "verify_skyrim_manifest_protection",
                    side_effect=RuntimeError("The original appmanifest backup is missing."),
                ),
                patch.object(
                    depotdownloader_workflow.QMessageBox, "question",
                    return_value=QMessageBox.StandardButton.Yes,
                ),
                patch.object(
                    depotdownloader_workflow, "restore_original_skyrim_manifest",
                    side_effect=RuntimeError("The selected manifest backup is missing."),
                ) as restore,
                patch.object(
                    depotdownloader_workflow, "protect_skyrim_manifest",
                ) as protect,
                patch.object(depotdownloader_workflow.QMessageBox, "warning") as warning,
            ):
                depotdownloader_workflow.DepotDownloaderWorkflowMixin._protect_skyrim_manifest(window)

            restore.assert_called_once()
            protect.assert_not_called()
            warning.assert_called_once()
            self.assertTrue(record["steam_manifest_protection"]["active"])



    def test_pending_steam_update_state_does_not_trigger_manifest_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job_directory = root / "job"
            job_directory.mkdir()
            game_directory = root / "steamapps" / "common" / "Skyrim Special Edition"
            game_directory.mkdir(parents=True)
            backup_directory = root / "manifest-backups" / "existing"
            backup_directory.mkdir(parents=True)
            record = {
                "status": "staged",
                "stage_directory": str(job_directory / "stage"),
                "steam_manifest_protection": {
                    "active": True,
                    "backup_directory": str(backup_directory),
                    "manifest_path": str(root / "steamapps" / "appmanifest_489830.acf"),
                    "protected_sha256": "a" * 64,
                },
            }
            window = SimpleNamespace(
                _downgrade_job_record=record,
                _downgrade_job_directory=job_directory,
                game_state={"found": True, "game_dir": str(game_directory)},
                _downgrader_progress=Mock(),
                _downgrader_status_label=Mock(),
                _update_downgrader_controls=Mock(),
                _log=Mock(),
            )

            with (
                patch.object(
                    depotdownloader_workflow, "inspect_downgrade_quiescence",
                    return_value={"ok": True},
                ),
                patch.object(
                    depotdownloader_workflow, "verify_skyrim_manifest_protection",
                    side_effect=RuntimeError("Steam has an existing update/download workspace."),
                ),
                patch.object(depotdownloader_workflow.QMessageBox, "question") as question,
                patch.object(depotdownloader_workflow, "restore_original_skyrim_manifest") as restore,
                patch.object(depotdownloader_workflow, "protect_skyrim_manifest") as protect,
                patch.object(depotdownloader_workflow.QMessageBox, "warning") as warning,
            ):
                depotdownloader_workflow.DepotDownloaderWorkflowMixin._protect_skyrim_manifest(window)

            warning.assert_called_once()
            question.assert_not_called()
            restore.assert_not_called()
            protect.assert_not_called()



if __name__ == "__main__":
    unittest.main()
