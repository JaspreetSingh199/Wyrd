"""Plain-language SKSE guidance regression tests."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skse_workflow import _skse_user_guidance


class SkseUserGuidanceTests(unittest.TestCase):
    def test_every_inspection_state_has_a_clear_next_step(self):
        states = (
            "installed",
            "not_installed",
            "runtime_mismatch",
            "distribution_mismatch",
            "unsupported_distribution",
            "unsupported_runtime",
            "runtime_unknown",
            "unmanaged",
            "modified",
            "error",
        )
        for state in states:
            with self.subTest(state=state):
                headline, next_step = _skse_user_guidance({"state": state})
                self.assertTrue(headline.strip())
                self.assertTrue(next_step.strip())
                self.assertNotEqual(headline, next_step)

    def test_nexus_build_guidance_explains_archive_selection(self):
        headline, next_step = _skse_user_guidance({
            "state": "not_prepared",
            "requires_archive": True,
        })
        self.assertIn("not been prepared", headline.lower())
        self.assertIn("select && prepare", next_step.lower())
        self.assertIn("download the archive", next_step.lower())

    def test_missing_skse_is_explained_as_optional(self):
        headline, next_step = _skse_user_guidance({"state": "not_installed"})
        self.assertIn("optional", headline.lower())
        self.assertIn("only if", next_step.lower())

    def test_unmanaged_files_are_explicitly_left_untouched(self):
        _headline, next_step = _skse_user_guidance({"state": "unmanaged"})
        self.assertIn("left those files untouched", next_step.lower())

    def test_unsupported_runtime_explains_that_skyrim_can_still_be_used(self):
        _headline, next_step = _skse_user_guidance({"state": "unsupported_runtime"})
        self.assertIn("still use skyrim", next_step.lower())

    def test_unknown_state_fails_to_safe_explanation(self):
        headline, next_step = _skse_user_guidance({"state": "future-state"})
        self.assertIn("could not safely inspect", headline.lower())
        self.assertIn("no installation change", next_step.lower())


if __name__ == "__main__":
    unittest.main()
