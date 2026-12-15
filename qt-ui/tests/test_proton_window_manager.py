from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QObject

import proton_window_manager as manager


class ProtonWindowManagerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.prefix = Path(self.temporary.name) / "compatdata"
        self.prefix.mkdir()
        manager._KWIN_APPLIED_WINDOWS.clear()

    def tearDown(self):
        manager._KWIN_APPLIED_WINDOWS.clear()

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

    def test_kde_uses_native_kwin_no_border_for_verified_pandora_only(self):
        with patch.dict(manager.os.environ, {"DISPLAY": ":0", "XDG_CURRENT_DESKTOP": "KDE"}, clear=True), \\
             patch.object(manager.shutil, "which", return_value="/usr/bin/xprop"), \\
             patch.object(manager, "_xprop", return_value="_NET_CLIENT_LIST(WINDOW): window id # 0x10"), \\
             patch.object(manager, "_window_diagnostics", return_value={
                 "window": "0x10", "properties": '_NET_WM_NAME = "Pandora Behaviour Engine"'
             }), \\
             patch.object(manager, "_window_pid", return_value=101), \\
             patch.object(manager, "_process_belongs_to_prefix", return_value=(True, "Pandora")), \\
             patch.object(manager, "_apply_kwin_no_border", return_value={"ok": True, "method": "kwin-no-border"}) as apply:
            result = manager.apply_proton_tool_window_decorations(self.prefix)

        self.assertTrue(result["ok"])
        self.assertEqual(result["changed"], 1)
        self.assertEqual(result["windows"][0]["method"], "kwin-no-border")
        apply.assert_called_once_with(101, "Pandora Behaviour Engine")

    def test_kde_does_not_repeat_successful_request_for_same_window(self):
        manager._KWIN_APPLIED_WINDOWS.add((":0", "0x10", 101))
        with patch.dict(manager.os.environ, {"DISPLAY": ":0", "XDG_CURRENT_DESKTOP": "KDE"}, clear=True), \\
             patch.object(manager.shutil, "which", return_value="/usr/bin/xprop"), \\
             patch.object(manager, "_xprop", return_value="_NET_CLIENT_LIST(WINDOW): window id # 0x10"), \\
             patch.object(manager, "_window_diagnostics", return_value={"window": "0x10", "properties": "Pandora"}), \\
             patch.object(manager, "_window_pid", return_value=101), \\
             patch.object(manager, "_process_belongs_to_prefix", return_value=(True, "Pandora")), \\
             patch.object(manager, "_apply_kwin_no_border") as apply:
            result = manager.apply_proton_tool_window_decorations(self.prefix)
        self.assertEqual(result["changed"], 0)
        apply.assert_not_called()

    def test_non_kde_falls_back_to_motif_hint(self):
        with patch.dict(manager.os.environ, {"DISPLAY": ":0", "XDG_CURRENT_DESKTOP": "XFCE"}, clear=True), \\
             patch.object(manager.shutil, "which", return_value="/usr/bin/xprop"), \\
             patch.object(manager, "_xprop", return_value="_NET_CLIENT_LIST(WINDOW): window id # 0x10"), \\
             patch.object(manager, "_window_diagnostics", return_value={"window": "0x10", "properties": "Pandora"}), \\
             patch.object(manager, "_window_pid", return_value=101), \\
             patch.object(manager, "_process_belongs_to_prefix", return_value=(True, "Pandora")), \\
             patch.object(manager.subprocess, "run") as run:
            run.return_value.returncode = 0
            result = manager.apply_proton_tool_window_decorations(self.prefix)
        self.assertEqual(result["changed"], 1)
        self.assertEqual(result["windows"][0]["method"], "motif-hint")
        self.assertIn("_MOTIF_WM_HINTS", run.call_args.args[0])

    def test_kwin_script_matches_pid_and_caption_then_sets_no_border(self):
        def fake_run(args, **kwargs):
            if "loadScript" in args:
                script_path = Path(args[4])
                source = script_path.read_text(encoding="utf-8")
                self.assertIn("win.pid === targetPid", source)
                self.assertIn("win.caption.indexOf(targetCaption)", source)
                self.assertIn("matches[0].noBorder = true", source)
                return SimpleNamespace(returncode=0, stdout="17\\n", stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with patch.object(manager, "_kwin_qdbus_command", return_value="/usr/bin/qdbus6"), \\
             patch.object(manager.subprocess, "run", side_effect=fake_run) as run:
            result = manager._apply_kwin_no_border(350044, "Pandora Behaviour Engine")

        self.assertTrue(result["ok"])
        self.assertEqual(result["method"], "kwin-no-border")
        self.assertEqual(run.call_count, 4)
        self.assertIn("Script17", run.call_args_list[1].args[0])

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
        records = {303: ("pandora behaviour engine+.exe", str(other_prefix), 1)}
        with patch.object(manager, "_read_process", side_effect=lambda pid: records.get(pid, ("", "", None))):
            self.assertEqual(manager._process_belongs_to_prefix(303, self.prefix), (False, ""))

    def test_only_pandora_is_a_decoration_target(self):
        self.assertEqual(manager._TARGETS, {"pandora behaviour engine+.exe": "Pandora"})

    def test_watcher_is_reused_for_same_prefix(self):
        owner = QObject()
        with patch.object(manager.ProtonToolWindowDecorationWatcher, "_tick"):
            first = manager.start_proton_tool_window_decoration_watch(owner, self.prefix)
            second = manager.start_proton_tool_window_decoration_watch(owner, self.prefix)
        self.assertIs(first, second)
        first.stop()


if __name__ == "__main__":
    unittest.main()
