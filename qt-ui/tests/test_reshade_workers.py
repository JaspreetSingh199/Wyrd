"""Tests for background ReShade operation progress and safe failures."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from reshade_workers import ReShadeOperationWorker


class ReShadeOperationWorkerTests(unittest.TestCase):
    def test_worker_forwards_stage_updates_and_result(self):
        messages = []
        results = []

        def operation(progress):
            progress("Downloading shader archive… 55%")
            progress("Extracting effects…")
            return {"ok": True, "message": "Done."}

        worker = ReShadeOperationWorker(operation)
        worker.progress.connect(messages.append)
        worker.completed.connect(results.append)
        worker.run()

        self.assertEqual(messages, ["Downloading shader archive… 55%", "Extracting effects…"])
        self.assertEqual(results, [{"ok": True, "message": "Done."}])

    def test_worker_converts_unexpected_error_into_safe_result(self):
        results = []
        worker = ReShadeOperationWorker(
            lambda _progress: (_ for _ in ()).throw(RuntimeError("test failure"))
        )
        worker.completed.connect(results.append)
        worker.run()

        self.assertEqual(len(results), 1)
        self.assertFalse(results[0]["ok"])
        self.assertIn("test failure", results[0]["message"])


if __name__ == "__main__":
    unittest.main()
