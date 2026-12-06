"""Plain-language guidance tests for virtual SKSE layer inspection."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skse_workflow import _skse_user_guidance


class SkseUserGuidanceTests(unittest.TestCase):
    def test_every_virtual_inspection_state_has_a_clear_next_step(self):
        states = (
            "prepared",
            "not_prepared",
            "unsupported_distribution",
            "unsupported_runtime",
            "runtime_unknown",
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

    def test_unprepared_skse_is_explained_as_optional(self):
        headline, next_step = _skse_user_guidance({"state": "not_prepared"})
        self.assertIn("not been prepared", headline.lower())
        self.assertIn("only for the launch", next_step.lower())

    def test_modified_virtual_layer_is_never_used_automatically(self):
        _headline, next_step = _skse_user_guidance({"state": "modified"})
        self.assertIn("will not use or overwrite", next_step.lower())

    def test_unknown_state_fails_to_safe_explanation(self):
        headline, next_step = _skse_user_guidance({"state": "future-state"})
        self.assertIn("could not safely inspect", headline.lower())
        self.assertIn("no game-folder change", next_step.lower())


if __name__ == "__main__":
    unittest.main()
