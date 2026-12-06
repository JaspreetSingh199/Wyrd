"""MO2 entry points must start inside the verified SKSE OverlayFS session."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import mo2_management_workflow
from mo2_management_workflow import Mo2ManagementWorkflowMixin


class _Timer:
    def __init__(self):
        self.started = False

    def isActive(self):
        return False

    def start(self):
        self.started = True


class Mo2OpenVirtualSkseTests(unittest.TestCase):
    def test_open_mo2_starts_gui_inside_virtual_skse_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            game = root / "steamapps/common/Skyrim Special Edition"
            game.mkdir(parents=True)
            (game / "SkyrimSE.exe").write_bytes(b"game")
            prefix = root / "steamapps/compatdata/489830"
            prefix.mkdir(parents=True)
            proton = root / "Proton"
            proton.mkdir()
            (proton / "proton").write_text("#!/bin/sh\n", encoding="utf-8")
            install = prefix / "pfx/drive_c/Modding/MO2"
            install.mkdir(parents=True)
            executable = install / "ModOrganizer.exe"
            executable.write_bytes(b"MO2")
            steam_root = root / "Steam"
            steam_root.mkdir()
            data_root = root / "wyrd-data"
            session_config = root / "sessions/session.json"
            layer_path = root / "layers/skse/payload"
            virtual = {
                "session": {"config_path": session_config},
                "backend": {"available": True},
                "layer": {
                    "path": layer_path,
                    "layer_id": "a" * 64,
                    "file_count": 64,
                    "required_file_count": 64,
                    "loader_sha256": "b" * 64,
                    "runtime": "1.6.640.0",
                    "skse_version": "2.2.3",
                },
            }

            class Window(Mo2ManagementWorkflowMixin):
                pass

            window = Window()
            window.instance_state = {
                "installation": {
                    "installed": True,
                    "executable": str(executable),
                    "install": str(install),
                },
                "skyrim_instances": [{"name": "Global", "is_portable": False}],
            }
            window.mo2_state = {"installed": True, "executable": str(executable)}
            window.game_state = {"found": True, "game_dir": str(game)}
            window.proton_combo = SimpleNamespace(currentData=lambda: str(proton))
            window._mo2_session_timer = _Timer()
            window._launch_progress_dialog = None
            window._show_launch_loader = Mock()
            window._update_launch_loader = Mock()
            window._log = Mock()
            window.progress_label = SimpleNamespace(setText=Mock())

            with (
                patch.object(mo2_management_workflow, "_steam_prefix_for_game_path", return_value=prefix),
                patch.object(mo2_management_workflow, "_steam_root_for_game", return_value=steam_root),
                patch.object(mo2_management_workflow, "_runtime_environment", return_value={
                    "PATH": "/usr/bin",
                }) as make_environment,
                patch.object(mo2_management_workflow, "detect_mo2_processes", return_value={
                    "ok": True, "processes": [],
                }) as scan,
                patch.object(mo2_management_workflow, "managed_paths", return_value={
                    "root": data_root,
                }),
                patch.object(mo2_management_workflow, "create_skse_virtual_session", return_value=virtual) as create_virtual,
                patch.object(mo2_management_workflow, "start_virtual_deployment_session") as start_session,
            ):
                start_session.return_value.pid = 24680
                window.launch_mo2_gui("Global")

            scan.assert_called_once_with(prefix)
            make_environment.assert_called_once_with(proton, steam_root, prefix)
            create_virtual.assert_called_once()
            args = create_virtual.call_args.args
            self.assertEqual(args[0], game)
            self.assertEqual(args[1], Path.home())
            command = args[2]
            self.assertEqual(command, [
                str(proton / "proton"), "run", str(executable), "--instance", "Global",
            ])
            self.assertEqual(args[3], executable.parent)
            self.assertEqual(args[4], prefix)
            start_args = start_session.call_args
            self.assertEqual(start_args.args[0], session_config)
            self.assertEqual(start_args.args[1]["STEAM_COMPAT_APP_ID"], "489830")
            self.assertEqual(start_args.args[1]["STEAM_COMPAT_DATA_PATH"], str(prefix.resolve()))
            self.assertEqual(start_args.kwargs["working_directory"], executable.parent)
            self.assertEqual(window._mo2_session_wrapper_pid, 24680)
            self.assertTrue(window._mo2_session_timer.started)
            self.assertTrue(window._mo2_session_loader_active)

            # MO2 is the supervisor's command, not a child opened afterwards.
            # Its own Run button and shortcuts therefore inherit the mounted
            # Skyrim view and can resolve the root-level SKSE loader.
            self.assertIn("virtual_skse_layer:", (data_root / "logs/skyrim-launch.log").read_text())

    def test_open_mo2_starts_normally_when_skse_was_explicitly_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            game = root / "steamapps/common/Skyrim Special Edition"
            game.mkdir(parents=True)
            (game / "SkyrimSE.exe").write_bytes(b"game")
            prefix = root / "steamapps/compatdata/489830"
            prefix.mkdir(parents=True)
            proton = root / "Proton"
            proton.mkdir()
            (proton / "proton").write_text("#!/bin/sh\\n", encoding="utf-8")
            install = prefix / "pfx/drive_c/Modding/MO2"
            install.mkdir(parents=True)
            executable = install / "ModOrganizer.exe"
            executable.write_bytes(b"MO2")
            steam_root = root / "Steam"
            steam_root.mkdir()
            data_root = root / "wyrd-data"

            class Window(Mo2ManagementWorkflowMixin):
                pass

            window = Window()
            window.instance_state = {
                "installation": {
                    "installed": True,
                    "executable": str(executable),
                    "install": str(install),
                },
                "skyrim_instances": [{"name": "Global", "is_portable": False}],
            }
            window.mo2_state = {"installed": True, "executable": str(executable)}
            window.game_state = {"found": True, "game_dir": str(game)}
            window.proton_combo = SimpleNamespace(currentData=lambda: str(proton))
            window._mo2_session_timer = _Timer()
            window._launch_progress_dialog = None
            window._show_launch_loader = Mock()
            window._update_launch_loader = Mock()
            window._log = Mock()
            window.progress_label = SimpleNamespace(setText=Mock())

            with (
                patch.object(mo2_management_workflow, "_steam_prefix_for_game_path", return_value=prefix),
                patch.object(mo2_management_workflow, "_steam_root_for_game", return_value=steam_root),
                patch.object(mo2_management_workflow, "_runtime_environment", return_value={"PATH": "/usr/bin"}),
                patch.object(mo2_management_workflow, "detect_mo2_processes", return_value={
                    "ok": True, "processes": [],
                }),
                patch.object(mo2_management_workflow, "managed_paths", return_value={"root": data_root}),
                patch.object(mo2_management_workflow, "create_skse_virtual_session", return_value={
                    "disabled": True,
                    "message": "SKSE was explicitly removed.",
                }) as create_virtual,
                patch.object(mo2_management_workflow, "create_base_only_virtual_session", return_value={
                    "session": {"config_path": root / "sessions/base-only/session.json"},
                    "backend": {"available": True},
                    "layer": None,
                }) as create_base,
                patch.object(mo2_management_workflow.subprocess, "Popen") as popen,
                patch.object(mo2_management_workflow, "start_virtual_deployment_session") as start_session,
            ):
                start_session.return_value.pid = 13579
                window.launch_mo2_gui("Global")

            create_virtual.assert_called_once()
            create_base.assert_called_once()
            self.assertEqual(
                start_session.call_args.args[0],
                root / "sessions/base-only/session.json",
            )
            self.assertEqual(start_session.call_args.args[1]["STEAM_COMPAT_APP_ID"], "489830")
            self.assertEqual(window._mo2_session_wrapper_pid, 13579)
            self.assertTrue(window._mo2_session_timer.started)
            popen.assert_not_called()
            start_session.assert_called_once()
            log_text = (data_root / "logs/skyrim-launch.log").read_text()
            self.assertIn("virtual_skse: disabled by user; creating base-only session overlay", log_text)
            self.assertIn("virtual-deployment supervisor", log_text)

    def test_open_mo2_refuses_existing_gui_outside_private_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            game = root / "steamapps/common/Skyrim Special Edition"
            game.mkdir(parents=True)
            (game / "SkyrimSE.exe").write_bytes(b"Skyrim")
            prefix = root / "steamapps/compatdata/489830"
            prefix.mkdir(parents=True)
            proton = root / "Proton"
            proton.mkdir()
            (proton / "proton").write_text("#!/bin/sh\\n", encoding="utf-8")
            install = prefix / "pfx/drive_c/Modding/MO2"
            install.mkdir(parents=True)
            executable = install / "ModOrganizer.exe"
            executable.write_bytes(b"MO2")
            steam_root = root / "Steam"
            steam_root.mkdir()

            class Window(Mo2ManagementWorkflowMixin):
                pass

            window = Window()
            window.instance_state = {
                "installation": {
                    "installed": True,
                    "executable": str(executable),
                    "install": str(install),
                },
                "skyrim_instances": [],
            }
            window.mo2_state = {"installed": True, "executable": str(executable)}
            window.game_state = {"found": True, "game_dir": str(game)}
            window.proton_combo = SimpleNamespace(currentData=lambda: str(proton))
            window._mo2_session_timer = _Timer()
            window._launch_progress_dialog = None
            window._log = Mock()

            with (
                patch.object(mo2_management_workflow, "_steam_prefix_for_game_path", return_value=prefix),
                patch.object(mo2_management_workflow, "_steam_root_for_game", return_value=steam_root),
                patch.object(mo2_management_workflow, "detect_mo2_processes", return_value={
                    "ok": True, "processes": [{"pid": 1234}],
                }) as scan,
                patch.object(mo2_management_workflow.QMessageBox, "warning") as warning,
            ):
                window.launch_mo2_gui("Global")

            scan.assert_called_once_with(prefix)
            warning.assert_called_once()
            self.assertIn("Close the existing MO2 window", warning.call_args.args[2])
            self.assertFalse(window._mo2_session_timer.started)



if __name__ == "__main__":
    unittest.main()
