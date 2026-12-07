"""Tests for the ENB archive/deployment background worker."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import enb_workers
import enb_workflow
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

    def test_inventory_refresh_waits_until_operation_worker_stops(self):
        class FakeWorker:
            running = True

            def isRunning(self):
                return self.running

        class FakeWindow(enb_workflow.EnbWorkflowMixin):
            _enb_operation_worker = FakeWorker()

            def __init__(self):
                self.refreshes = 0
                self.logs = []

            def refresh_enb_manager_state(self):
                self.refreshes += 1

            def _log(self, message):
                self.logs.append(message)

        window = FakeWindow()
        scheduled = []
        with patch.object(
            enb_workflow.QTimer,
            "singleShot",
            side_effect=lambda delay, callback: scheduled.append((delay, callback)),
        ):
            enb_workflow.EnbWorkflowMixin._refresh_enb_manager_state_after_operation(window)
            self.assertEqual(window.refreshes, 0)
            self.assertEqual(scheduled[0][0], 25)

            window._enb_operation_worker.running = False
            scheduled.pop(0)[1]()

        self.assertEqual(window.refreshes, 1)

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
