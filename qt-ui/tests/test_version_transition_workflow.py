"""Regression coverage for Skyrim version transitions and the SKSE menu handoff."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import depotdownloader_workflow
from depotdownloader_workflow import DepotDownloaderWorkflowMixin
from skse_catalog import SKSE_BUILDS


class SteamSkse1170CatalogTests(unittest.TestCase):
    def test_steam_1170_uses_steam_226_archive_not_gog_package(self):
        build = SKSE_BUILDS[("steam", "1.6.1170.0")]
        gog_build = SKSE_BUILDS[("gog", "1.6.1179.0")]

        self.assertEqual(build["skse_version"], "2.2.6")
        self.assertEqual(build["archive_name"], "skse64_2_02_06.7z")
        self.assertEqual(
            build["archive_url"],
            "https://skse.silverlock.org/download/archive/skse64_2_02_06.7z",
        )
        self.assertEqual(build["runtime_dll"], "skse64_1_6_1170.dll")
        self.assertNotEqual(build["archive_name"], gog_build["archive_name"])
        self.assertNotEqual(build["runtime_dll"], gog_build["runtime_dll"])


class SkyrimVersionTransitionWorkflowTests(unittest.TestCase):
    @staticmethod
    def _progress_widget():
        return SimpleNamespace(
            setRange=Mock(),
            setValue=Mock(),
            setFormat=Mock(),
        )

    def test_successful_apply_refreshes_environment_before_skse_offer(self):
        events = []
        window = SimpleNamespace(
            _downgrader_progress=self._progress_widget(),
            _downgrader_status_label=SimpleNamespace(setText=Mock()),
            _downgrader_readiness_label=SimpleNamespace(setText=Mock()),
            _downgrade_job_directory=None,
            _downgrade_job_record=None,
            _pending_skse_removal_snapshot="removed-skse",
            _refresh_downgrader_targets=Mock(),
            _refresh_downgrader_backups=Mock(),
            _update_downgrader_controls=Mock(),
            _log=Mock(),
            refresh_all=Mock(side_effect=lambda: events.append("refresh")),
            offer_skse_for_current_runtime=Mock(side_effect=lambda: events.append("skse-offer")),
        )
        result = {
            "ok": True,
            "message": "Installed Skyrim 1.6.1170.0.",
            "installed_version": "1.6.1170.0",
            "job_record": {"status": "applied", "target_key": "1.6.1170"},
        }

        with patch.object(depotdownloader_workflow.QMessageBox, "information"):
            DepotDownloaderWorkflowMixin._apply_skyrim_downgrade_completed(window, result)

        self.assertEqual(events, ["refresh", "skse-offer"])
        window.refresh_all.assert_called_once_with()
        window._refresh_downgrader_targets.assert_called_once_with()
        window._refresh_downgrader_backups.assert_called_once_with()
        self.assertIsNone(window._pending_skse_removal_snapshot)

    def test_successful_restore_refreshes_environment_before_skse_offer(self):
        events = []
        window = SimpleNamespace(
            game_state={"found": True, "game_dir": "/tmp/Skyrim Special Edition"},
            _pending_skse_removal_snapshot="removed-skse",
            _downgrader_status_label=SimpleNamespace(setText=Mock()),
            _refresh_downgrader_backups=Mock(),
            _refresh_downgrader_targets=Mock(),
            _update_downgrader_controls=Mock(),
            _log=Mock(),
            refresh_all=Mock(side_effect=lambda: events.append("refresh")),
            offer_skse_for_current_runtime=Mock(side_effect=lambda: events.append("skse-offer")),
        )
        result = {"ok": True, "message": "Restored Skyrim 1.6.1170.0."}

        with patch.object(depotdownloader_workflow.QMessageBox, "information"):
            DepotDownloaderWorkflowMixin._restore_skyrim_backup_completed(window, result)

        self.assertEqual(events, ["refresh", "skse-offer"])
        window.refresh_all.assert_called_once_with()
        self.assertIsNone(window._pending_skse_removal_snapshot)
        self.assertEqual(window._refresh_downgrader_backups.call_count, 2)
        self.assertEqual(window._refresh_downgrader_targets.call_count, 2)

    def test_successful_depot_download_offers_menu_for_selected_target(self):
        window = SimpleNamespace(
            _hide_downgrader_qr=Mock(),
            _downgrader_progress=self._progress_widget(),
            _downgrader_status_label=SimpleNamespace(setText=Mock()),
            _downgrader_readiness_label=SimpleNamespace(setText=Mock()),
            _downgrade_job_directory=Path("/tmp/wyrd-test-job"),
            _downgrade_job_record={"target_key": "1.6.1170"},
            _downgrader_auto_prepare=False,
            _update_downgrader_controls=Mock(),
            _append_downgrader_output=Mock(),
            _refresh_downgrader_backups=Mock(),
            offer_skse_for_current_runtime=Mock(),
        )

        with (
            patch.object(depotdownloader_workflow, "inspect_saved_download", return_value={"message": "All depot files validated."}),
            patch.object(depotdownloader_workflow.QMessageBox, "information"),
        ):
            DepotDownloaderWorkflowMixin._depot_download_completed(
                window,
                {"ok": True, "message": "Depot download complete."},
            )

        window.offer_skse_for_current_runtime.assert_called_once_with("1.6.1170.0")

    def test_yes_opens_existing_skse_tab_without_installing(self):
        window = SimpleNamespace(
            game_state={"found": True, "game_dir": "/tmp/Skyrim Special Edition"},
            modding_tools_tabs=SimpleNamespace(setCurrentIndex=Mock()),
            _select_page=Mock(),
            refresh_skse_detection=Mock(),
            _log=Mock(),
        )
        with (
            patch.object(
                depotdownloader_workflow.QMessageBox,
                "question",
                return_value=depotdownloader_workflow.QMessageBox.StandardButton.Yes,
            ) as question,
        ):
            DepotDownloaderWorkflowMixin.offer_skse_for_current_runtime(window, "1.6.1170.0")

        self.assertIn("1.6.1170.0", question.call_args.args[2])
        self.assertIn("2.2.6", question.call_args.args[2])

        window.modding_tools_tabs.setCurrentIndex.assert_called_once_with(0)
        window._select_page.assert_called_once_with(4)
        window.refresh_skse_detection.assert_called_once_with()


    def test_skse_offer_is_shown_even_when_restored_runtime_has_no_catalogue_match(self):
        window = SimpleNamespace(
            game_state={"found": True, "game_dir": "/tmp/Skyrim Special Edition"},
            modding_tools_tabs=SimpleNamespace(setCurrentIndex=Mock()),
            _select_page=Mock(),
            refresh_skse_detection=Mock(),
            _log=Mock(),
        )
        inspection = {
            "ok": False,
            "state": "unsupported_runtime",
            "runtime": "1.6.9999.0",
            "distribution": "steam",
            "message": "No verified SKSE build is catalogued for STEAM Skyrim 1.6.9999.0.",
        }

        with (
            patch.object(
                depotdownloader_workflow, "inspect_skse_installation",
                return_value=inspection,
            ),
            patch.object(
                depotdownloader_workflow.QMessageBox,
                "question",
                return_value=depotdownloader_workflow.QMessageBox.StandardButton.Yes,
            ) as question,
        ):
            DepotDownloaderWorkflowMixin.offer_skse_for_current_runtime(window)

        question.assert_called_once()
        self.assertIn("1.6.9999.0", question.call_args.args[2])
        self.assertIn(inspection["message"], question.call_args.args[2])
        window.modding_tools_tabs.setCurrentIndex.assert_called_once_with(0)
        window._select_page.assert_called_once_with(4)
        window.refresh_skse_detection.assert_called_once_with()

    def test_skse_offer_is_shown_when_game_detection_is_unavailable(self):
        window = SimpleNamespace(
            game_state={"found": False, "game_dir": None},
            modding_tools_tabs=SimpleNamespace(setCurrentIndex=Mock()),
            _select_page=Mock(),
            refresh_skse_detection=Mock(),
            _log=Mock(),
        )

        with patch.object(
            depotdownloader_workflow.QMessageBox,
            "question",
            return_value=depotdownloader_workflow.QMessageBox.StandardButton.No,
        ) as question:
            DepotDownloaderWorkflowMixin.offer_skse_for_current_runtime(window)

        question.assert_called_once()
        self.assertIn("could not inspect", question.call_args.args[2].lower())
        window.modding_tools_tabs.setCurrentIndex.assert_not_called()
        window._select_page.assert_not_called()
        window.refresh_skse_detection.assert_not_called()

    def test_skse_offer_is_shown_even_when_restored_runtime_has_no_catalogue_match(self):
        window = SimpleNamespace(
            game_state={"found": True, "game_dir": "/tmp/Skyrim Special Edition"},
            modding_tools_tabs=SimpleNamespace(setCurrentIndex=Mock()),
            _select_page=Mock(),
            refresh_skse_detection=Mock(),
            _log=Mock(),
        )
        inspection = {
            "ok": False,
            "state": "unsupported_runtime",
            "runtime": "1.6.9999.0",
            "distribution": "steam",
            "message": "No verified SKSE build is catalogued for STEAM Skyrim 1.6.9999.0.",
        }

        with (
            patch.object(
                depotdownloader_workflow, "inspect_skse_installation",
                return_value=inspection,
            ),
            patch.object(
                depotdownloader_workflow.QMessageBox,
                "question",
                return_value=depotdownloader_workflow.QMessageBox.StandardButton.Yes,
            ) as question,
        ):
            DepotDownloaderWorkflowMixin.offer_skse_for_current_runtime(window)

        question.assert_called_once()
        self.assertIn("1.6.9999.0", question.call_args.args[2])
        self.assertIn(inspection["message"], question.call_args.args[2])
        window.modding_tools_tabs.setCurrentIndex.assert_called_once_with(0)
        window._select_page.assert_called_once_with(4)
        window.refresh_skse_detection.assert_called_once_with()

    def test_skse_offer_is_shown_when_game_detection_is_unavailable(self):
        window = SimpleNamespace(
            game_state={"found": False, "game_dir": None},
            modding_tools_tabs=SimpleNamespace(setCurrentIndex=Mock()),
            _select_page=Mock(),
            refresh_skse_detection=Mock(),
            _log=Mock(),
        )

        with patch.object(
            depotdownloader_workflow.QMessageBox,
            "question",
            return_value=depotdownloader_workflow.QMessageBox.StandardButton.No,
        ) as question:
            DepotDownloaderWorkflowMixin.offer_skse_for_current_runtime(window)

        question.assert_called_once()
        self.assertIn("could not inspect", question.call_args.args[2].lower())
        window.modding_tools_tabs.setCurrentIndex.assert_not_called()
        window._select_page.assert_not_called()
        window.refresh_skse_detection.assert_not_called()

    def test_no_keeps_current_page_and_does_not_install_skse(self):
        window = SimpleNamespace(
            game_state={"found": True, "game_dir": "/tmp/Skyrim Special Edition"},
            modding_tools_tabs=SimpleNamespace(setCurrentIndex=Mock()),
            _select_page=Mock(),
            _log=Mock(),
        )
        with (
            patch.object(
                depotdownloader_workflow.QMessageBox,
                "question",
                return_value=depotdownloader_workflow.QMessageBox.StandardButton.No,
            ),
        ):
            DepotDownloaderWorkflowMixin.offer_skse_for_current_runtime(window, "1.6.1170.0")

        window.modding_tools_tabs.setCurrentIndex.assert_not_called()
        window._select_page.assert_not_called()


if __name__ == "__main__":
    unittest.main()
