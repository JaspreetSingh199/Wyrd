"""Tests for the ENB archive/deployment background worker."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import enb_workers
from enb_workers import EnbOperationWorker, run_with_progress


class EnbOperationWorkerTests(unittest.TestCase):
    def test_worker_forwards_progress_and_result(self):
        progress = []
        results = []

        def operation(report):
            report("Inspecting archive…")
            report("Staging selected files…")
            return {"ok": True, "message": "Imported."}

        worker = EnbOperationWorker(operation)
        worker.progress.connect(progress.append)
        worker.completed.connect(results.append)
        worker.run()

        self.assertEqual(progress, ["Inspecting archive…", "Staging selected files…"])
        self.assertEqual(results, [{"ok": True, "message": "Imported."}])

    def test_progress_reporter_return_value_does_not_short_circuit_operation(self):
        result = run_with_progress(
            lambda _message: True,
            "Applying verified ENB files…",
            lambda: {"ok": True, "message": "Applied."},
        )
        self.assertEqual(result, {"ok": True, "message": "Applied."})

    def test_worker_turns_exceptions_into_safe_result(self):
        results = []
        worker = EnbOperationWorker(
            lambda _report: (_ for _ in ()).throw(RuntimeError("ENB fixture failure"))
        )
        worker.completed.connect(results.append)
        worker.run()

        self.assertEqual(len(results), 1)
        self.assertFalse(results[0]["ok"])
        self.assertIn("ENB fixture failure", results[0]["message"])

    def test_worker_rejects_non_mapping_operation_result(self):
        results = []
        worker = EnbOperationWorker(lambda _report: None)
        worker.completed.connect(results.append)
        worker.run()
        self.assertEqual(results, [{
            "ok": False,
            "message": "The ENB operation returned an invalid result.",
        }])


if __name__ == "__main__":
    unittest.main()
