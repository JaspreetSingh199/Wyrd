from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QObject

import proton_window_manager as manager


class ProtonWindowManagerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.prefix = Path(self.temporary.name) / "compatdata"
        self.prefix.mkdir()

    def test_refuses_missing_or_symlink_prefix(self):
        missing = self.prefix / "missing"
        result = manager.apply_proton_tool_window_decorations(missing)
        self.assertFalse(result["ok"])
        link = self.prefix.parent / "prefix-link"
        link.symlink_to(self.prefix, target_is_directory=True)
        result = manager.apply_proton_tool_window_decorations(link)
        self.assertFalse(result["ok"])

    def test_does_not_attempt_x11_operations_without_display(self):
        with patch.dict(manager.os.environ, {}, clear=True):
            result = manager.apply_proton_tool_window_decorations(self.prefix)
        self.assertFalse(result["ok"])
        self.assertEqual(result["changed"], 0)

    def test_only_verified_prefix_windows_receive_borderless_hint(self):
        with patch.dict(manager.os.environ, {"DISPLAY": ":0"}), \
             patch.object(manager.shutil, "which", return_value="/usr/bin/xprop"), \
             patch.object(manager, "_xprop", return_value="_NET_CLIENT_LIST(WINDOW): window id # 0x10, 0x20"), \
             patch.object(manager, "_window_pid", side_effect=lambda wid, env: {"0x10": 101, "0x20": 202}[wid]), \
             patch.object(manager, "_process_belongs_to_prefix", side_effect=lambda pid, prefix: (pid == 101, "Pandora")), \
             patch.object(manager.subprocess, "run") as run:
            run.return_value.returncode = 0
            result = manager.apply_proton_tool_window_decorations(self.prefix)

        self.assertTrue(result["ok"])
        self.assertEqual(result["changed"], 1)
        self.assertEqual(result["windows"][0]["window"], "0x10")
        args = run.call_args.args[0]
        self.assertEqual(args[:3], ["xprop", "-id", "0x10"])
        self.assertIn("_MOTIF_WM_HINTS", args)
        self.assertEqual(run.call_count, 1)


    def test_matches_pandora_window_through_same_prefix_parent_chain(self):
        expected = str(self.prefix.resolve())
        records = {
            303: ("wine64 pandora behaviour engine+.exe", expected, 202),
            202: ("wineserver", expected, 101),
            101: ("steam-launch-wrapper", expected, 1),
        }
        with patch.object(manager, "_read_process", side_effect=lambda pid: records.get(pid, ("", "", None))):
            self.assertEqual(
                manager._process_belongs_to_prefix(303, self.prefix),
                (True, "Pandora"),
            )

    def test_does_not_match_pandora_from_another_prefix(self):
        other_prefix = self.prefix.parent / "other-prefix"
        other_prefix.mkdir()
        records = {
            303: ("pandora behaviour engine+.exe", str(other_prefix), 1),
        }
        with patch.object(manager, "_read_process", side_effect=lambda pid: records.get(pid, ("", "", None))):
            self.assertEqual(manager._process_belongs_to_prefix(303, self.prefix), (False, ""))

    def test_only_pandora_is_a_decoration_target(self):
        self.assertEqual(manager._TARGETS, {
            "pandora behaviour engine+.exe": "Pandora",
        })

    def test_watcher_is_reused_for_same_prefix(self):
        owner = QObject()
        with patch.object(manager.ProtonToolWindowDecorationWatcher, "_tick"):
            first = manager.start_proton_tool_window_decoration_watch(owner, self.prefix)
            second = manager.start_proton_tool_window_decoration_watch(owner, self.prefix)
        self.assertIs(first, second)
        first.stop()


if __name__ == "__main__":
    unittest.main()
