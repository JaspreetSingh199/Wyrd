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


if __name__ == "__main__":
    unittest.main()
