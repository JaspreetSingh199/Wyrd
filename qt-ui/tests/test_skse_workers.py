"""Focused tests for the SKSE archive preparation worker."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import skse_workers
from skse_workers import SksePrepareWorker


class SksePrepareWorkerTests(unittest.TestCase):
    def test_worker_forwards_progress_and_emits_result(self):
        progress_messages = []
        results = []

        def prepare(_game_path, _archive_path, *, progress_callback, explicit):
            self.assertTrue(explicit)
            progress_callback("Downloading official SKSE archive…")
            progress_callback("Extracting SKSE files…")
            return {"ok": True, "message": "Prepared."}

        worker = SksePrepareWorker(Path("/tmp/Skyrim Special Edition"))
        worker.progress.connect(progress_messages.append)
        worker.completed.connect(results.append)

        with patch.object(skse_workers, "prepare_skse_virtual_layer", side_effect=prepare):
            worker.run()

        self.assertEqual(
            progress_messages,
            ["Downloading official SKSE archive…", "Extracting SKSE files…"],
        )
        self.assertEqual(results, [{"ok": True, "message": "Prepared."}])

    def test_worker_converts_unexpected_errors_into_safe_result(self):
        results = []
        worker = SksePrepareWorker(Path("/tmp/Skyrim Special Edition"))
        worker.completed.connect(results.append)

        with patch.object(
            skse_workers, "prepare_skse_virtual_layer",
            side_effect=RuntimeError("worker failure fixture"),
        ):
            worker.run()

        self.assertEqual(len(results), 1)
        self.assertFalse(results[0]["ok"])
        self.assertIn("worker failure fixture", results[0]["message"])


if __name__ == "__main__":
    unittest.main()
