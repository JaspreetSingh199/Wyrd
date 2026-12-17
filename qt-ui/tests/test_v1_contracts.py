"""Fast, UI-independent contract tests for Wyrd V1.

These tests cover the safety and launch boundaries that must remain stable.
Interactive Qt behaviour and real Skyrim audio are verified manually on the
target Steam/Proton installation, not simulated in headless CI.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import steam_mo2_launch
import steam_game_registry
import steam_client
import mo2_management_workflow
from mo2_library_dialog import Mo2LibraryDialog
import launch_workflow
import process_workflow
import process_monitor
from launch_models import LaunchSession
from steam_prefix import steam_compat_prefix
from wyrd_mo2 import managed_paths, read_settings, reset_wyrd_settings
from environment_workflow import EnvironmentWorkflowMixin


class Mo2LaunchStatusTooltipTests(unittest.TestCase):
    def test_ready_tooltip_omits_non_blocking_advisories(self):
        advisory = "Skyrim's Bethesda Installed Path registry value is missing."
        window = SimpleNamespace(
            _last_mo2_launch_preflight={"ok": True, "warnings": [advisory]}
        )

        detail = EnvironmentWorkflowMixin.mo2_launch_status_detail(window, {})

        self.assertEqual(detail, "All required MO2 launch preflight checks pass.")
        self.assertNotIn("Bethesda", detail)
        self.assertEqual(window._last_mo2_launch_preflight["warnings"], [advisory])

    def test_blocked_tooltip_keeps_the_required_failure_reason(self):
        window = SimpleNamespace(
            _last_mo2_launch_preflight={
                "ok": False,
                "reason": "SKSE executable could not be verified.",
            }
        )

        detail = EnvironmentWorkflowMixin.mo2_launch_status_detail(window, {})

        self.assertEqual(detail, "SKSE executable could not be verified.")


class Mo2ProcessDetectionTests(unittest.TestCase):
    def test_proton_wrapper_argument_is_not_mistaken_for_mo2_gui(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefix = root / "compatdata" / "489830"
            prefix.mkdir(parents=True)
            proc = root / "proc"
            proc.mkdir()
            wrapper = proc / "146755"
            wrapper.mkdir()
            (wrapper / "cmdline").write_bytes(
                b"/steam/Proton - Experimental/proton\0run\0"
                b"Z:\\ModOrganizer.exe\0--instance\0Skyrim\0"
            )
            (wrapper / "comm").write_text("python3\\n")
            (wrapper / "environ").write_bytes(
                f"STEAM_COMPAT_DATA_PATH={prefix}".encode() + bytes([0])
            )
            (wrapper / "stat").write_text("146755 (python3) S 1 0 0 0 0 0")

            result = process_monitor.detect_mo2_processes(prefix, proc)

        self.assertTrue(result["ok"], result)
        self.assertEqual(result["processes"], [])

    def test_zombie_mo2_process_is_not_reported_as_running(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefix = root / "compatdata" / "489830"
            prefix.mkdir(parents=True)
            proc = root / "proc"
            proc.mkdir()
            zombie = proc / "4321"
            zombie.mkdir()
            (zombie / "cmdline").write_bytes(
                b"Z:\\ModOrganizer.exe\0--instance\0Skyrim\0"
            )
            (zombie / "environ").write_bytes(
                f"STEAM_COMPAT_DATA_PATH={prefix}".encode() + bytes([0])
            )
            (zombie / "stat").write_text("4321 (ModOrganizer.exe) Z 1 0 0 0 0 0")

            result = process_monitor.detect_mo2_processes(prefix, proc)

        self.assertTrue(result["ok"], result)
        self.assertEqual(result["processes"], [])

    def test_closed_mo2_session_stops_timer_and_refreshes_inventory(self):
        class Timer:
            def __init__(self):
                self.stopped = False
            def stop(self):
                self.stopped = True

        window = SimpleNamespace(
            _mo2_session_prefix=Path("/steam/steamapps/compatdata/489830"),
            _mo2_session_timer=Timer(),
            _mo2_session_polls=4,
            _mo2_session_launch_token=None,
            _mo2_session_seen=True,
            _log=Mock(),
            progress_label=SimpleNamespace(setText=Mock()),
            refresh_all=Mock(),
        )
        with patch.object(
            mo2_management_workflow,
            "detect_mo2_processes",
            return_value={"ok": True, "processes": []},
        ):
            mo2_management_workflow.Mo2ManagementWorkflowMixin._poll_mo2_session(window)

        self.assertTrue(window._mo2_session_timer.stopped)
        self.assertIsNone(window._mo2_session_prefix)
        self.assertFalse(window._mo2_session_seen)
        window.refresh_all.assert_called_once_with()

    def test_reopen_clears_undetected_session_immediately_on_empty_scan(self):
        class Timer:
            def __init__(self):
                self.active = True
                self.stopped = False
            def isActive(self):
                return self.active
            def stop(self):
                self.active = False
                self.stopped = True

        timer = Timer()
        visible_loader = SimpleNamespace(isVisible=lambda: True)
        window = SimpleNamespace(
            _mo2_session_timer=timer,
            _mo2_session_prefix=Path("/steam/steamapps/compatdata/489830"),
            _mo2_session_seen=False,
            _mo2_session_polls=1,
            _mo2_session_loader_active=True,
            _mo2_session_launch_token="old-token",
            _mo2_session_wrapper_pid=1234,
            _launch_progress_dialog=visible_loader,
            _log=Mock(),
        )
        with (
            patch.object(mo2_management_workflow, "detect_mo2_processes",
                         return_value={"ok": True, "processes": []}),
            patch.object(mo2_management_workflow.QMessageBox, "information") as info,
        ):
            mo2_management_workflow.Mo2ManagementWorkflowMixin.launch_mo2_gui(
                window, instance_name="Skyrim SE",
            )

        self.assertTrue(timer.stopped)
        self.assertIsNone(window._mo2_session_prefix)
        self.assertFalse(window._mo2_session_seen)
        self.assertIsNone(window._mo2_session_launch_token)
        info.assert_called_once()
        self.assertEqual(info.call_args.args[1], "Another launch is in progress")

    def test_live_mo2_process_is_still_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefix = root / "compatdata" / "489830"
            prefix.mkdir(parents=True)
            proc = root / "proc"
            proc.mkdir()
            live = proc / "4322"
            live.mkdir()
            (live / "cmdline").write_bytes(
                b"Z:\\ModOrganizer.exe\0--instance\0Skyrim\0"
            )
            (live / "environ").write_bytes(
                f"STEAM_COMPAT_DATA_PATH={prefix}".encode() + bytes([0])
            )
            (live / "stat").write_text("4322 (ModOrganizer.exe) S 1 0 0 0 0 0")

            result = process_monitor.detect_mo2_processes(prefix, proc)

        self.assertTrue(result["ok"], result)
        self.assertEqual([item["pid"] for item in result["processes"]], [4322])


class OpenMo2ActionTests(unittest.TestCase):
    class FakeTimer:
        def __init__(self, _parent=None):
            self.timeout = SimpleNamespace(connect=Mock())
            self.interval = None
            self.started = False
            self.stopped = False

        def setInterval(self, value):
            self.interval = value

        def start(self):
            self.started = True

        def stop(self):
            self.stopped = True

        @staticmethod
        def singleShot(_delay, callback):
            callback()

    def _open_mo2_window(self, instances):
        window = SimpleNamespace(
            game_state={"game_dir": "/fixture/Skyrim Special Edition"},
            proton_combo=SimpleNamespace(currentData=Mock(return_value="/fixture/Proton")),
            instance_state={"skyrim_instances": instances},
            mo2_library_widget=SimpleNamespace(preferred_instance_id=""),
            launch_mo2_gui=Mock(),
            _log=Mock(),
            _show_launch_loader=Mock(),
            _update_launch_loader=Mock(),
            _close_launch_loader=Mock(),
            ensure_skyrim_registry=Mock(side_effect=lambda on_success: on_success()),
            progress_label=SimpleNamespace(setText=Mock()),
        )
        # The real MainWindow inherits this method from the workflow mixin;
        # bind it onto the lightweight test double for QTimer.connect().
        window._poll_steam_before_mo2_open = (
            lambda: mo2_management_workflow.Mo2ManagementWorkflowMixin
            ._poll_steam_before_mo2_open(window)
        )
        return window

    def test_open_mo2_waits_for_steam_then_opens_native_instance_manager(self):
        window = self._open_mo2_window([{"name": "Skyrim SE"}])
        with (
            patch.object(mo2_management_workflow, "QTimer", self.FakeTimer),
            patch.object(
                mo2_management_workflow,
                "activate_steam_client",
                return_value={"ok": True, "pid": 1234},
            ) as activate,
        ):
            mo2_management_workflow.Mo2ManagementWorkflowMixin.open_mo2_instance(window)

        activate.assert_called_once_with()
        self.assertIsNone(window._mo2_steam_launch_pending["instance_name"])
        self.assertIsNone(window._mo2_steam_launch_pending["profile_name"])
        self.assertEqual(window._mo2_steam_wait_timer.interval, 1000)
        self.assertTrue(window._mo2_steam_wait_timer.started)
        window._show_launch_loader.assert_called_once()

    def test_open_mo2_uses_native_manager_when_multiple_instances_exist(self):
        window = self._open_mo2_window([
            {"name": "Skyrim SE"},
            {"name": "Skyrim Test"},
        ])
        with (
            patch.object(mo2_management_workflow, "QTimer", self.FakeTimer),
            patch.object(
                mo2_management_workflow,
                "activate_steam_client",
                return_value={"ok": True, "pid": 1234},
            ),
            patch.object(mo2_management_workflow, "_steam_prefix_for_game_path",
                         return_value=Path("/fixture/compatdata/489830")),
            patch.object(mo2_management_workflow, "verify_mo2_game_mapping",
                         return_value=({"ok": True}, [])),
            patch.object(
                mo2_management_workflow,
                "steam_client_status",
                return_value={"ok": True, "ready": True, "message": "Steam client and UI helper are running."},
            ),
        ):
            mo2_management_workflow.Mo2ManagementWorkflowMixin.open_mo2_instance(window)
            mo2_management_workflow.Mo2ManagementWorkflowMixin._poll_steam_before_mo2_open(window)
            mo2_management_workflow.Mo2ManagementWorkflowMixin._poll_steam_before_mo2_open(window)

        self.assertTrue(window._mo2_steam_wait_timer.stopped)
        window.ensure_skyrim_registry.assert_called_once()
        window.launch_mo2_gui.assert_called_once_with(instance_name=None, profile_name=None)

    def test_open_mo2_loader_closes_when_mo2_process_is_detected(self):
        class Timer:
            def __init__(self):
                self.stopped = False
            def stop(self):
                self.stopped = True

        window = SimpleNamespace(
            _mo2_session_prefix=Path("/existing/skyrim-prefix"),
            _mo2_session_timer=Timer(),
            _mo2_session_polls=0,
            _mo2_session_launch_token=None,
            _mo2_session_seen=False,
            _mo2_session_loader_active=True,
            _log=Mock(),
            progress_label=SimpleNamespace(setText=Mock()),
            _close_launch_loader=Mock(),
        )
        with patch.object(
            mo2_management_workflow,
            "detect_mo2_processes",
            return_value={"ok": True, "processes": [{"pid": 4321}]},
        ):
            mo2_management_workflow.Mo2ManagementWorkflowMixin._poll_mo2_session(window)

        self.assertTrue(window._mo2_session_seen)
        self.assertFalse(window._mo2_session_loader_active)
        window._close_launch_loader.assert_called_once()
        self.assertEqual(window._close_launch_loader.call_args.args[0], "MO2 opened")


class OpenMo2HeaderActionTests(unittest.TestCase):
    def test_header_action_delegates_to_established_main_window_workflow(self):
        owner = SimpleNamespace(_log=Mock(), open_mo2_instance=Mock())
        widget = SimpleNamespace(
            _owner_window=owner,
            mo2_installed=True,
            setup_status=SimpleNamespace(setText=Mock(), show=Mock()),
        )

        Mo2LibraryDialog._open_selected_mo2(widget)

        owner._log.assert_called_once_with("Open MO2 header action clicked.")
        owner.open_mo2_instance.assert_called_once_with()

    def test_header_action_reports_missing_main_window_handler(self):
        owner = SimpleNamespace(_log=Mock())
        widget = SimpleNamespace(
            _owner_window=owner,
            mo2_installed=True,
            setup_status=SimpleNamespace(setText=Mock(), show=Mock()),
        )

        Mo2LibraryDialog._open_selected_mo2(widget)

        widget.setup_status.setText.assert_called_once()
        widget.setup_status.show.assert_called_once()
        owner._log.assert_called_once()


class SteamClientActivationTests(unittest.TestCase):
    def test_explicit_activation_opens_steam_without_launching_a_game(self):
        with (
            patch.object(steam_client.shutil, "which", return_value="/usr/bin/steam"),
            patch.object(steam_client, "steam_client_status", return_value={"ok": True, "ready": False}),
            patch.object(steam_client.subprocess, "Popen") as popen,
        ):
            popen.return_value.pid = 1234
            result = steam_client.activate_steam_client()

        self.assertTrue(result["ok"], result)
        self.assertEqual(popen.call_args.args[0], ["/usr/bin/steam"])
        self.assertNotIn("-applaunch", popen.call_args.args[0])
        self.assertEqual(result["pid"], 1234)

    def test_missing_steam_command_fails_without_starting_a_process(self):
        with (
            patch.object(steam_client.shutil, "which", return_value=None),
            patch.object(steam_client, "steam_client_status", return_value={"ok": True, "ready": False}),
            patch.object(steam_client.subprocess, "Popen") as popen,
        ):
            result = steam_client.activate_steam_client()

        self.assertFalse(result["ok"])
        popen.assert_not_called()


    def test_steam_client_waits_for_a_webhelper_bound_to_the_main_pid(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proc = root / "proc"
            bin_dir = root / "bin"
            proc.mkdir()
            bin_dir.mkdir()
            steam_exe = bin_dir / "steam"
            webhelper_exe = bin_dir / "steamwebhelper"
            steam_exe.write_text("#!/bin/sh\n", encoding="utf-8")
            webhelper_exe.write_text("#!/bin/sh\n", encoding="utf-8")

            main = proc / "100"
            main.mkdir()
            (main / "comm").write_text("steam\n", encoding="utf-8")
            (main / "cmdline").write_bytes(b"/usr/bin/steam\0")
            (main / "exe").symlink_to(steam_exe)

            status = steam_client.steam_client_status(proc)
            self.assertFalse(status["ready"])

            helper = proc / "101"
            helper.mkdir()
            (helper / "comm").write_text("steamwebhelper\n", encoding="utf-8")
            (helper / "cmdline").write_bytes(b"./steamwebhelper\0-steampid=100\0")
            (helper / "exe").symlink_to(webhelper_exe)

            status = steam_client.steam_client_status(proc)
            self.assertTrue(status["ready"], status)
            self.assertEqual(status["steam_pids"], [100])

    def test_steam_webhelper_for_another_pid_does_not_mark_client_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proc = root / "proc"
            bin_dir = root / "bin"
            proc.mkdir()
            bin_dir.mkdir()
            steam_exe = bin_dir / "steam"
            helper_exe = bin_dir / "steamwebhelper"
            steam_exe.write_text("#!/bin/sh\n", encoding="utf-8")
            helper_exe.write_text("#!/bin/sh\n", encoding="utf-8")
            for pid, comm, argv, exe in (
                (100, "steam", b"/usr/bin/steam\0", steam_exe),
                (101, "steamwebhelper", b"./steamwebhelper\0-steampid=999\0", helper_exe),
            ):
                entry = proc / str(pid)
                entry.mkdir()
                (entry / "comm").write_text(comm + "\n", encoding="utf-8")
                (entry / "cmdline").write_bytes(argv)
                (entry / "exe").symlink_to(exe)

            status = steam_client.steam_client_status(proc)
            self.assertFalse(status["ready"])

    def test_post_steam_skyrim_check_verifies_app_manifest_and_existing_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            steam_root = Path(tmp) / ".local/share/Steam"
            game = steam_root / "steamapps/common/Skyrim Special Edition"
            game.mkdir(parents=True)
            (game / "SkyrimSE.exe").write_bytes(b"fixture")
            (game.parent.parent / "appmanifest_489830.acf").write_text(
                '"AppState"\n{\n'
                '    "appid" "489830"\n'
                '    "installdir" "Skyrim Special Edition"\n'
                '}\n',
                encoding="utf-8",
            )
            prefix = steam_root / "steamapps/compatdata/489830"
            (prefix / "pfx/drive_c/users/steamuser").mkdir(parents=True)

            result = steam_client.verify_skyrim_launch_context(game, steam_root, prefix)

            self.assertTrue(result["ok"], result)
            self.assertEqual(result["prefix"], str(prefix.resolve()))

    def test_post_steam_skyrim_check_refuses_missing_or_wrong_app_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            steam_root = Path(tmp) / ".local/share/Steam"
            game = steam_root / "steamapps/common/Skyrim Special Edition"
            game.mkdir(parents=True)
            (game / "SkyrimSE.exe").write_bytes(b"fixture")
            prefix = steam_root / "steamapps/compatdata/489830"
            (prefix / "pfx/drive_c/users/steamuser").mkdir(parents=True)

            result = steam_client.verify_skyrim_launch_context(game, steam_root, prefix)

            self.assertFalse(result["ok"])
            self.assertIn("app manifest", result["message"].casefold())


class LaunchLoaderWorkflowTests(unittest.TestCase):
    def test_loader_stays_open_after_mo2_appears_until_game_detection(self):
        window = SimpleNamespace(
            _mo2_launch_wait_pending={
                "prefix": Path("/steam/steamapps/compatdata/489830"),
                "selected_title": "SKSE",
            },
            _mo2_launch_wait_attempts=0,
            _mo2_launch_wait_seen=False,
            _mo2_launch_visibility_logged=False,
            progress_label=SimpleNamespace(setText=Mock()),
            _log=Mock(),
            _update_launch_loader=Mock(),
            _close_launch_loader=Mock(),
        )
        with patch.object(
            launch_workflow,
            "detect_mo2_processes",
            return_value={"ok": True, "processes": [{"pid": 456}]},
        ):
            launch_workflow.LaunchWorkflowMixin._poll_mo2_launch_visibility(window)

        self.assertTrue(window._mo2_launch_wait_seen)
        self.assertIsNotNone(window._mo2_launch_wait_pending)
        window._close_launch_loader.assert_not_called()
        window._update_launch_loader.assert_called_once()
        self.assertIn("waiting for skyrim", window._update_launch_loader.call_args.args[0].casefold())


    def test_active_virtual_supervisor_waits_while_mo2_is_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            window = SimpleNamespace(
                launch_session=LaunchSession(
                    wrapper_pid=321, wrapper_start_time=100,
                    app_id="489830", prefix_root=tmp,
                    target_binary="skse64_loader.exe", launch_token="launch-token",
                    virtual_deployment=True, poll_count=19,
                ),
                _launch_poll_limit=150,
                _launch_monitor=SimpleNamespace(isActive=Mock(return_value=True), stop=Mock()),
                game_state={"game_dir": str(Path(tmp) / "Skyrim")},
                progress_label=SimpleNamespace(setText=Mock()),
                _log=Mock(),
                _update_launch_loader=Mock(),
                _close_launch_loader=Mock(),
                _start_game_process_watch=Mock(),
            )
            with (
                patch.object(process_workflow, "_proc_identity", return_value={"start_time": 100}),
                patch.object(process_workflow, "launch_process_status",
                             return_value={"state": "running", "message": "Supervisor is alive"}),
                patch.object(process_workflow, "detect_skyrim_processes",
                             return_value={"ok": True, "processes": [], "wyrd_processes": []}),
                patch.object(process_workflow, "detect_mo2_processes",
                             return_value={"ok": True, "processes": [{"pid": 654}]}),
            ):
                process_workflow.ProcessMonitorWorkflowMixin._poll_launch_status(window)

            self.assertEqual(window.launch_session.state, "waiting")
            self.assertEqual(window.launch_session.poll_count, 0)
            window._close_launch_loader.assert_not_called()
            window._update_launch_loader.assert_called_once()
            self.assertIn("MO2 is running", window.progress_label.setText.call_args.args[0])

    def test_exited_proton_wrapper_is_not_failure_while_mo2_gui_is_running(self):
        with tempfile.TemporaryDirectory() as tmp:
            window = SimpleNamespace(
                launch_session=LaunchSession(
                    wrapper_pid=321, wrapper_start_time=100,
                    app_id="489830", prefix_root=tmp,
                    target_binary="skse64_loader.exe", launch_token="launch-token",
                ),
                _launch_poll_limit=150,
                _launch_monitor=SimpleNamespace(isActive=Mock(return_value=True), stop=Mock()),
                game_state={"game_dir": str(Path(tmp) / "Skyrim")},
                progress_label=SimpleNamespace(setText=Mock()),
                _log=Mock(),
                _update_launch_loader=Mock(),
                _close_launch_loader=Mock(),
                _start_game_process_watch=Mock(),
            )
            with (
                patch.object(process_workflow, "_proc_identity", return_value={"start_time": 99}),
                patch.object(
                    process_workflow, "launch_process_status",
                    return_value={"state": "exited", "message": "Proton wrapper exited"},
                ),
                patch.object(
                    process_workflow, "detect_skyrim_processes",
                    return_value={"ok": True, "processes": [], "wyrd_processes": []},
                ),
                patch.object(
                    process_workflow, "detect_mo2_processes",
                    return_value={"ok": True, "processes": [{"pid": 654}]},
                ),
            ):
                process_workflow.ProcessMonitorWorkflowMixin._poll_launch_status(window)

            self.assertEqual(window.launch_session.state, "waiting")
            window._close_launch_loader.assert_not_called()
            window._update_launch_loader.assert_called_once()
            self.assertIn("MO2 is running", window.progress_label.setText.call_args.args[0])



class WyrdV1ContractTests(unittest.TestCase):
    def test_unmodded_wyrd_button_uses_fresh_base_only_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_root = home / ".local/share/Steam"
            game = steam_root / "steamapps/common/Skyrim Special Edition"
            game.mkdir(parents=True)
            (game / "SkyrimSE.exe").write_bytes(b"Skyrim fixture")
            prefix = steam_compat_prefix(steam_root)
            prefix.mkdir(parents=True)
            proton = home / "Proton Experimental"
            proton.mkdir()
            config = home / "session.json"
            data_root = home / "wyrd-data"

            session = {
                "session": {"config_path": config},
                "backend": {"available": True},
                "layer": None,
            }
            with (
                patch.object(steam_mo2_launch, "inspect_proton_build", return_value={"ok": True}),
                patch.object(steam_mo2_launch, "_steam_root_for_game", return_value=steam_root),
                patch.object(steam_mo2_launch, "_runtime_environment", return_value={"PATH": "/usr/bin"}),
                patch.object(steam_mo2_launch, "managed_paths", return_value={"root": data_root}),
                patch.object(steam_mo2_launch, "detect_mo2_processes", return_value={"ok": True, "processes": []}),
                patch.object(steam_mo2_launch, "detect_skyrim_processes", return_value={"ok": True, "processes": []}),
                patch.object(steam_mo2_launch, "create_base_only_virtual_session", return_value=session) as create_base,
                patch.object(steam_mo2_launch, "start_virtual_deployment_session") as start_session,
                patch.object(steam_mo2_launch.subprocess, "Popen") as popen,
            ):
                start_session.return_value.pid = 27182
                result = steam_mo2_launch.launch_skyrim_direct_in_skyrim_prefix(
                    proton, game, home=home,
                )

            self.assertTrue(result["ok"], result)
            self.assertTrue(result["virtual_deployment"])
            self.assertEqual(result["pid"], 27182)
            create_base.assert_called_once()
            base_args = create_base.call_args.args
            self.assertEqual(base_args[0], game.resolve())
            self.assertEqual(base_args[1], home)
            self.assertEqual(base_args[2], [
                str(proton / "proton"), "run", str(game / "SkyrimSE.exe"),
            ])
            self.assertEqual(base_args[3], game.resolve())
            self.assertEqual(base_args[4], prefix)
            start_args = start_session.call_args
            self.assertEqual(start_args.args[0], config)
            self.assertEqual(start_args.args[1]["SteamAppId"], "489830")
            self.assertEqual(start_args.args[1]["SteamGameId"], "489830")
            self.assertEqual(start_args.args[1]["STEAM_COMPAT_APP_ID"], "489830")
            self.assertEqual(start_args.args[1]["STEAM_COMPAT_DATA_PATH"], str(prefix.resolve()))
            self.assertEqual(start_args.kwargs["working_directory"], game.resolve())
            popen.assert_not_called()

    def test_unmodded_wyrd_button_refuses_to_overlap_open_mo2(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_root = home / ".local/share/Steam"
            game = steam_root / "steamapps/common/Skyrim Special Edition"
            game.mkdir(parents=True)
            (game / "SkyrimSE.exe").write_bytes(b"Skyrim fixture")
            prefix = steam_compat_prefix(steam_root)
            prefix.mkdir(parents=True)
            proton = home / "Proton Experimental"
            proton.mkdir()

            with (
                patch.object(steam_mo2_launch, "inspect_proton_build", return_value={"ok": True}),
                patch.object(steam_mo2_launch, "_steam_root_for_game", return_value=steam_root),
                patch.object(steam_mo2_launch, "detect_mo2_processes", return_value={"ok": True, "processes": [{"pid": 1234}]}),
                patch.object(steam_mo2_launch, "create_base_only_virtual_session") as create_base,
                patch.object(steam_mo2_launch, "start_virtual_deployment_session") as start_session,
            ):
                result = steam_mo2_launch.launch_skyrim_direct_in_skyrim_prefix(
                    proton, game, home=home,
                )

            self.assertFalse(result["ok"])
            self.assertIn("Close MO2 normally", result["message"])
            create_base.assert_not_called()
            start_session.assert_not_called()

    def _launch_fixture(self, home: Path):
        steam_root = home / ".local/share/Steam"
        game = steam_root / "steamapps/common/Skyrim Special Edition"
        game.mkdir(parents=True)
        expected_binary = game / "skse64_loader.exe"
        expected_binary.write_bytes(b"SKSE fixture")
        (game / "SkyrimSE.exe").write_bytes(b"Skyrim fixture")

        prefix = steam_compat_prefix(steam_root)
        (prefix / "pfx/drive_c/users/steamuser").mkdir(parents=True)
        install = prefix / "pfx/drive_c/Modding/Skyrim SE"
        install.mkdir(parents=True)
        (install / "ModOrganizer.exe").write_bytes(b"MO2 fixture")

        # Model a real portable MO2 instance. The launch adapter deliberately
        # re-discovers the selected instance immediately before starting it.
        dosdevices = prefix / "pfx/dosdevices"
        dosdevices.mkdir(parents=True, exist_ok=True)
        (dosdevices / "s:").symlink_to(steam_root, target_is_directory=True)
        (install / "ModOrganizer.ini").write_text(
            "[General]\n"
            "gameName=Skyrim Special Edition\n"
            r"gamePath=S:\\steamapps\\common\\Skyrim Special Edition" + "\n",
            encoding="utf-8",
        )

        proton = home / "Proton"
        proton.mkdir()
        wrapper = proton / "proton"
        wrapper.write_text("#!/bin/sh\n")
        wrapper.chmod(0o755)
        return steam_root, game, prefix, install, proton, expected_binary

    def test_skyrim_compat_prefix_is_appid_489830(self):
        self.assertEqual(
            steam_compat_prefix(Path("/steam")),
            Path("/steam/steamapps/compatdata/489830"),
        )

    def test_skyrim_launch_uses_mo2_and_existing_steamcompat_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_root, game, prefix, install, proton, binary = self._launch_fixture(home)
            targets = {"ok": True, "targets": [{
                "title": "SKSE", "binary": str(binary),
            }]}
            virtual_result = {
                "session": {"config_path": home / "session.json"},
                "backend": {"available": True},
                "layer": {
                    "path": home / "layer" / "payload",
                    "layer_id": "c" * 64,
                    "file_count": 64,
                    "runtime": "1.6.640.0",
                    "skse_version": "2.2.3",
                    "loader_sha256": "d" * 64,
                    "required_file_count": 64,
                },
            }
            with (
                patch.object(steam_mo2_launch, "inspect_proton_build", return_value={"ok": True}),
                patch.object(steam_mo2_launch, "inspect_skyrim_launch_targets", return_value=targets),
                patch.object(steam_mo2_launch, "_runtime_environment", return_value={"PATH": "/usr/bin"}),
                patch.object(steam_mo2_launch, "detect_mo2_processes", return_value={"ok": True, "processes": []}),
                patch.object(steam_mo2_launch, "create_skse_virtual_session", return_value=virtual_result),
                patch.object(steam_mo2_launch, "start_virtual_deployment_session") as start_session,
                patch.object(steam_mo2_launch.subprocess, "Popen") as popen,
            ):
                start_session.return_value.pid = 4321
                result = steam_mo2_launch.launch_skyrim_via_mo2_in_skyrim_prefix(
                    proton, game, "Portable", "SKSE", binary,
                    prefix_path=prefix, install_root=install,
                    steam_root_path=steam_root, home=home,
                )

            self.assertTrue(result["ok"], result)
            self.assertTrue(result["virtual_deployment"])
            command = [
                str(proton / "proton"), "run", str(install / "ModOrganizer.exe"),
                "--logs", "run", "--executable", "SKSE",
            ]
            self.assertEqual(start_session.call_args.args[1]["STEAM_COMPAT_APP_ID"], "489830")
            env = start_session.call_args.args[1]
            self.assertEqual(env["SteamAppId"], "489830")
            self.assertEqual(env["SteamGameId"], "489830")
            self.assertEqual(env["STEAM_COMPAT_APP_ID"], "489830")
            self.assertEqual(env["STEAM_COMPAT_DATA_PATH"], str(prefix.resolve()))
            self.assertNotIn("xaudio2_7=", env.get("WINEDLLOVERRIDES", ""))
            self.assertEqual(result["prefix"], str(prefix.resolve()))
            popen.assert_not_called()


    def test_modded_launch_automatically_mounts_skse_for_mo2_run_button(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_root, game, prefix, install, proton, binary = self._launch_fixture(home)
            staged_payload = home / "staged-skse" / "payload"
            staged_payload.mkdir(parents=True)
            binary.unlink()
            targets = {"ok": True, "targets": [{
                "title": "SKSE", "binary": str(binary),
                "requires_virtual_skse": True, "verified": False,
            }]}
            backend = {"available": True, "message": "available"}
            session_config = {"config_path": home / "virtual-session" / "session.json"}
            virtual_layer = {
                "path": staged_payload,
                "layer_id": "c" * 64,
                "file_count": 64,
                "runtime": "1.6.640.0",
                "skse_version": "2.2.3",
                "loader_sha256": "d" * 64,
                "required_file_count": 64,
            }
            virtual_result = {
                "session": session_config,
                "backend": backend,
                "layer": virtual_layer,
            }
            with (
                patch.object(steam_mo2_launch, "inspect_proton_build", return_value={"ok": True}),
                patch.object(steam_mo2_launch, "inspect_skyrim_launch_targets", return_value=targets),
                patch.object(steam_mo2_launch, "_runtime_environment",
                             return_value={"PATH": "/usr/bin", "WINEDLLOVERRIDES": "d3dcompiler_47=n,b"}),
                patch.object(steam_mo2_launch, "native_compiler_verified", return_value=False),
                patch.object(steam_mo2_launch, "reshade_launch_override", return_value=None),
                patch.object(steam_mo2_launch, "detect_mo2_processes", return_value={
                    "ok": True, "processes": [],
                }),
                patch.object(steam_mo2_launch, "create_skse_virtual_session", return_value=virtual_result) as create_virtual,
                patch.object(steam_mo2_launch, "start_virtual_deployment_session") as start_session,
                patch.object(steam_mo2_launch.subprocess, "Popen") as popen,
            ):
                start_session.return_value.pid = 9876
                result = steam_mo2_launch.launch_skyrim_via_mo2_in_skyrim_prefix(
                    proton, game, "Portable", "SKSE", binary,
                    prefix_path=prefix, install_root=install,
                    steam_root_path=steam_root, home=home,
                    xaudio2_compat=True,
                )

            self.assertTrue(result["ok"], result)
            self.assertTrue(result["virtual_deployment"])
            self.assertEqual(result["pid"], 9876)
            self.assertEqual(result["virtual_layer_id"], "c" * 64)
            create_virtual.assert_called_once()
            create_args = create_virtual.call_args.args
            self.assertEqual(create_args[0], game)
            command = create_args[2]
            self.assertEqual(command, [
                str(proton / "proton"), "run", str(install / "ModOrganizer.exe"),
                "--logs", "run", "--executable", "SKSE",
            ])
            self.assertEqual(create_args[3], install)
            self.assertEqual(create_args[4], prefix)
            start_args = start_session.call_args
            self.assertEqual(start_args.args[0], session_config["config_path"])
            self.assertEqual(start_args.args[1]["SteamAppId"], "489830")
            self.assertEqual(start_args.args[1]["SteamGameId"], "489830")
            self.assertEqual(start_args.args[1]["STEAM_COMPAT_APP_ID"], "489830")
            self.assertEqual(start_args.args[1]["STEAM_COMPAT_DATA_PATH"], str(prefix.resolve()))
            self.assertIn("xaudio2_7=n,b", start_args.args[1]["WINEDLLOVERRIDES"])
            self.assertEqual(start_args.kwargs["working_directory"], install)
            self.assertIs(start_args.kwargs["stderr"], steam_mo2_launch.subprocess.STDOUT)
            popen.assert_not_called()

    def test_skse_overlay_is_automatic_even_when_wyrd_starts_skyrim_executable(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_root, game, prefix, install, proton, _binary = self._launch_fixture(home)
            skyrim_binary = game / "SkyrimSE.exe"
            skyrim_binary.write_bytes(b"Skyrim fixture")
            targets = {"ok": True, "targets": [{
                "title": "Skyrim", "binary": str(skyrim_binary),
            }]}
            virtual_layer = {
                "path": home / "layer" / "payload",
                "layer_id": "a" * 64,
                "file_count": 64,
                "runtime": "1.6.640.0",
                "skse_version": "2.2.3",
                "loader_sha256": "b" * 64,
                "required_file_count": 64,
            }
            virtual_result = {
                "session": {"config_path": home / "session.json"},
                "backend": {"available": True},
                "layer": virtual_layer,
            }
            with (
                patch.object(steam_mo2_launch, "inspect_proton_build", return_value={"ok": True}),
                patch.object(steam_mo2_launch, "inspect_skyrim_launch_targets", return_value=targets),
                patch.object(steam_mo2_launch, "_runtime_environment", return_value={"PATH": "/usr/bin"}),
                patch.object(steam_mo2_launch, "native_compiler_verified", return_value=False),
                patch.object(steam_mo2_launch, "reshade_launch_override", return_value=None),
                patch.object(steam_mo2_launch, "detect_mo2_processes", return_value={"ok": True, "processes": []}),
                patch.object(steam_mo2_launch, "create_skse_virtual_session", return_value=virtual_result) as create_virtual,
                patch.object(steam_mo2_launch, "start_virtual_deployment_session") as start_session,
            ):
                start_session.return_value.pid = 4321
                result = steam_mo2_launch.launch_skyrim_via_mo2_in_skyrim_prefix(
                    proton, game, "Portable", "Skyrim", skyrim_binary,
                    prefix_path=prefix, install_root=install,
                    steam_root_path=steam_root, home=home,
                )

            self.assertTrue(result["ok"], result)
            self.assertTrue(result["virtual_deployment"])
            create_virtual.assert_called_once()
            self.assertEqual(create_virtual.call_args.args[2][-2:], ["--executable", "Skyrim"])
            start_session.assert_called_once()

    def test_explicitly_removed_skse_allows_a_normal_skyrim_launch_without_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_root, game, prefix, install, proton, _loader = self._launch_fixture(home)
            binary = game / "SkyrimSE.exe"
            targets = {"ok": True, "targets": [{
                "title": "Skyrim", "binary": str(binary),
            }]}
            with (
                patch.object(steam_mo2_launch, "inspect_proton_build", return_value={"ok": True}),
                patch.object(steam_mo2_launch, "inspect_skyrim_launch_targets", return_value=targets),
                patch.object(steam_mo2_launch, "_runtime_environment", return_value={"PATH": "/usr/bin"}),
                patch.object(steam_mo2_launch, "native_compiler_verified", return_value=False),
                patch.object(steam_mo2_launch, "reshade_launch_override", return_value=None),
                patch.object(steam_mo2_launch, "detect_mo2_processes", return_value={"ok": True, "processes": []}),
                patch.object(steam_mo2_launch, "create_skse_virtual_session", return_value={
                    "disabled": True,
                    "message": "SKSE was explicitly removed.",
                }) as create_virtual,
                patch.object(steam_mo2_launch, "create_base_only_virtual_session", return_value={
                    "session": {"config_path": home / "session.json"},
                    "backend": {"available": True},
                    "layer": None,
                }) as create_base,
                patch.object(steam_mo2_launch, "start_virtual_deployment_session") as start_session,
                patch.object(steam_mo2_launch.subprocess, "Popen") as popen,
            ):
                start_session.return_value.pid = 31415
                result = steam_mo2_launch.launch_skyrim_via_mo2_in_skyrim_prefix(
                    proton, game, "Portable", "Skyrim", binary,
                    prefix_path=prefix, install_root=install,
                    steam_root_path=steam_root, home=home,
                )

            self.assertTrue(result["ok"], result)
            self.assertTrue(result["virtual_deployment"])
            self.assertTrue(result["skse_disabled"])
            self.assertEqual(result["pid"], 31415)
            self.assertEqual(start_session.call_args.args[0], home / "session.json")
            self.assertEqual(start_session.call_args.args[1]["STEAM_COMPAT_APP_ID"], "489830")
            self.assertIn("base-only OverlayFS session", result["message"])
            create_virtual.assert_called_once()
            create_base.assert_called_once()
            start_session.assert_called_once()
            popen.assert_not_called()

    def test_explicitly_removed_skse_refuses_the_skse_executable_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_root, game, prefix, install, proton, binary = self._launch_fixture(home)
            binary.unlink()
            targets = {"ok": True, "targets": [{
                "title": "SKSE", "binary": str(binary),
                "requires_virtual_skse": True, "verified": False,
            }]}
            with (
                patch.object(steam_mo2_launch, "inspect_proton_build", return_value={"ok": True}),
                patch.object(steam_mo2_launch, "inspect_skyrim_launch_targets", return_value=targets),
                patch.object(steam_mo2_launch, "_runtime_environment", return_value={"PATH": "/usr/bin"}),
                patch.object(steam_mo2_launch, "detect_mo2_processes", return_value={"ok": True, "processes": []}),
                patch.object(steam_mo2_launch, "create_skse_virtual_session", return_value={
                    "disabled": True, "message": "SKSE was explicitly removed.",
                }) as create_virtual,
                patch.object(steam_mo2_launch, "create_base_only_virtual_session", return_value={
                    "session": {"config_path": home / "session.json"},
                    "backend": {"available": True},
                    "layer": None,
                }) as create_base,
                patch.object(steam_mo2_launch, "start_virtual_deployment_session") as start_session,
                patch.object(steam_mo2_launch.subprocess, "Popen") as popen,
            ):
                result = steam_mo2_launch.launch_skyrim_via_mo2_in_skyrim_prefix(
                    proton, game, "Portable", "SKSE", binary,
                    prefix_path=prefix, install_root=install,
                    steam_root_path=steam_root, home=home,
                )

            self.assertFalse(result["ok"])
            self.assertIn("explicitly removed", result["message"])
            self.assertIn("select SkyrimSE.exe", result["message"])
            create_virtual.assert_called_once()
            start_session.assert_not_called()
            popen.assert_not_called()

    def test_virtual_skse_launch_refuses_existing_mo2_process_outside_private_namespace(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_root, game, prefix, install, proton, binary = self._launch_fixture(home)
            targets = {"ok": True, "targets": [{"title": "SKSE", "binary": str(binary)}]}
            with (
                patch.object(steam_mo2_launch, "inspect_proton_build", return_value={"ok": True}),
                patch.object(steam_mo2_launch, "inspect_skyrim_launch_targets", return_value=targets),
                patch.object(steam_mo2_launch, "_runtime_environment", return_value={"PATH": "/usr/bin"}),
                patch.object(steam_mo2_launch, "detect_mo2_processes", return_value={
                    "ok": True, "processes": [{"pid": 4242}],
                }),
                patch.object(steam_mo2_launch, "prepare_skse_virtual_layer") as stage,
                patch.object(steam_mo2_launch, "start_virtual_deployment_session") as start_session,
                patch.object(steam_mo2_launch.subprocess, "Popen") as popen,
            ):
                result = steam_mo2_launch.launch_skyrim_via_mo2_in_skyrim_prefix(
                    proton, game, "Portable", "SKSE", binary,
                    prefix_path=prefix, install_root=install,
                    steam_root_path=steam_root, home=home,
                )
            self.assertFalse(result["ok"])
            self.assertIn("Close the existing MO2 window", result["message"])
            stage.assert_not_called()
            start_session.assert_not_called()
            popen.assert_not_called()

    def test_virtual_skse_launch_refuses_when_mo2_process_scan_is_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_root, game, prefix, install, proton, binary = self._launch_fixture(home)
            targets = {"ok": True, "targets": [{"title": "SKSE", "binary": str(binary)}]}
            with (
                patch.object(steam_mo2_launch, "inspect_proton_build", return_value={"ok": True}),
                patch.object(steam_mo2_launch, "inspect_skyrim_launch_targets", return_value=targets),
                patch.object(steam_mo2_launch, "_runtime_environment", return_value={"PATH": "/usr/bin"}),
                patch.object(steam_mo2_launch, "detect_mo2_processes", return_value={
                    "ok": False, "processes": [], "message": "MO2 process scan is unavailable.",
                }),
                patch.object(steam_mo2_launch, "prepare_skse_virtual_layer") as stage,
                patch.object(steam_mo2_launch, "start_virtual_deployment_session") as start_session,
                patch.object(steam_mo2_launch.subprocess, "Popen") as popen,
            ):
                result = steam_mo2_launch.launch_skyrim_via_mo2_in_skyrim_prefix(
                    proton, game, "Portable", "SKSE", binary,
                    prefix_path=prefix, install_root=install,
                    steam_root_path=steam_root, home=home,
                )
            self.assertFalse(result["ok"])
            self.assertIn("MO2 process scan is unavailable", result["message"])
            stage.assert_not_called()
            start_session.assert_not_called()
            popen.assert_not_called()

    def test_virtual_skse_launch_fails_closed_when_virtual_preparation_is_not_verified(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_root, game, prefix, install, proton, binary = self._launch_fixture(home)
            targets = {"ok": True, "targets": [{"title": "SKSE", "binary": str(binary)}]}
            with (
                patch.object(steam_mo2_launch, "inspect_proton_build", return_value={"ok": True}),
                patch.object(steam_mo2_launch, "inspect_skyrim_launch_targets", return_value=targets),
                patch.object(steam_mo2_launch, "_runtime_environment", return_value={"PATH": "/usr/bin"}),
                patch.object(
                    steam_mo2_launch,
                    "create_skse_virtual_session",
                    side_effect=RuntimeError("SKSE is not a verified Wyrd-managed installation."),
                ) as create_virtual,
                patch.object(steam_mo2_launch, "start_virtual_deployment_session") as start_session,
                patch.object(steam_mo2_launch.subprocess, "Popen") as popen,
            ):
                result = steam_mo2_launch.launch_skyrim_via_mo2_in_skyrim_prefix(
                    proton, game, "Portable", "SKSE", binary,
                    prefix_path=prefix, install_root=install,
                    steam_root_path=steam_root, home=home,
                )
            self.assertFalse(result["ok"])
            self.assertIn("Wyrd-managed", result["message"])
            create_virtual.assert_called_once()
            start_session.assert_not_called()
            popen.assert_not_called()

    def test_virtual_skse_launch_fails_closed_when_fuse_backend_is_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_root, game, prefix, install, proton, binary = self._launch_fixture(home)
            targets = {"ok": True, "targets": [{"title": "SKSE", "binary": str(binary)}]}
            with (
                patch.object(steam_mo2_launch, "inspect_proton_build", return_value={"ok": True}),
                patch.object(steam_mo2_launch, "inspect_skyrim_launch_targets", return_value=targets),
                patch.object(steam_mo2_launch, "_runtime_environment", return_value={"PATH": "/usr/bin"}),
                patch.object(
                    steam_mo2_launch,
                    "create_skse_virtual_session",
                    side_effect=RuntimeError("FUSE is unavailable."),
                ) as create_virtual,
                patch.object(steam_mo2_launch, "start_virtual_deployment_session") as start_session,
                patch.object(steam_mo2_launch.subprocess, "Popen") as popen,
            ):
                result = steam_mo2_launch.launch_skyrim_via_mo2_in_skyrim_prefix(
                    proton, game, "Portable", "SKSE", binary,
                    prefix_path=prefix, install_root=install,
                    steam_root_path=steam_root, home=home,
                )
            self.assertFalse(result["ok"])
            self.assertIn("FUSE is unavailable", result["message"])
            create_virtual.assert_called_once()
            start_session.assert_not_called()
            popen.assert_not_called()

    def test_skyrim_launch_refuses_to_create_a_missing_steam_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_root = home / ".local/share/Steam"
            game = steam_root / "steamapps/common/Skyrim Special Edition"
            game.mkdir(parents=True)
            proton = home / "Proton"
            proton.mkdir()
            (proton / "proton").write_text("#!/bin/sh\n")
            prefix = steam_compat_prefix(steam_root)

            with (
                patch.object(steam_mo2_launch, "inspect_proton_build", return_value={"ok": True}),
                patch.object(steam_mo2_launch.subprocess, "Popen") as popen,
            ):
                result = steam_mo2_launch.launch_skyrim_via_mo2_in_skyrim_prefix(
                    proton, game, "Skyrim SE", "SKSE", game / "skse64_loader.exe",
                    prefix_path=prefix, steam_root_path=steam_root, home=home,
                )

            self.assertFalse(result["ok"])
            self.assertFalse(prefix.exists())
            popen.assert_not_called()

    def test_skyrim_launch_rejects_a_stale_or_mismatched_binary(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_root, game, prefix, install, proton, binary = self._launch_fixture(home)
            other_binary = game / "SkyrimSE.exe"
            other_binary.write_bytes(b"Skyrim fixture")
            targets = {"ok": True, "targets": [{
                "title": "SKSE", "binary": str(other_binary),
            }]}
            with (
                patch.object(steam_mo2_launch, "inspect_proton_build", return_value={"ok": True}),
                patch.object(steam_mo2_launch, "inspect_skyrim_launch_targets", return_value=targets),
                patch.object(steam_mo2_launch.subprocess, "Popen") as popen,
            ):
                result = steam_mo2_launch.launch_skyrim_via_mo2_in_skyrim_prefix(
                    proton, game, "Skyrim SE", "SKSE", binary,
                    prefix_path=prefix, install_root=install,
                    steam_root_path=steam_root, home=home,
                )

            self.assertFalse(result["ok"])
            popen.assert_not_called()

    def test_reset_wyrd_settings_preserves_mo2_registry(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config_home = home / ".config"
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config_home)}):
                paths = managed_paths(home)
                paths["config"].mkdir(parents=True)
                paths["settings"].write_text(json.dumps({
                    "proton": "/old/proton", "first_run_completed": True,
                }), encoding="utf-8")
                registry = paths["config"] / "mo2-registry.json"
                registry.write_text(
                    '{"kind":"wyrd-mo2-registry","version":1}', encoding="utf-8"
                )

                result = reset_wyrd_settings(home)

                self.assertTrue(result["ok"], result)
                self.assertFalse(paths["settings"].exists())
                self.assertTrue(registry.is_file())
                self.assertEqual(
                    read_settings(home),
                    {
                        "xaudio2_compat": False,
                        "first_run_completed": False,
                        "depotdownloader_remember_login": False,
                        "depotdownloader_remembered_session_ready": False,
                    },
                )

    def test_reset_wyrd_settings_refuses_symlinked_preferences(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config_home = home / ".config"
            external = home / "important.json"
            external.write_text('{"keep":true}', encoding="utf-8")
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config_home)}):
                paths = managed_paths(home)
                paths["config"].mkdir(parents=True)
                paths["settings"].symlink_to(external)

                result = reset_wyrd_settings(home)

                self.assertFalse(result["ok"])
                self.assertEqual(external.read_text(encoding="utf-8"), '{"keep":true}')
                self.assertTrue(paths["settings"].is_symlink())


class SteamGameRegistryRefreshTests(unittest.TestCase):
    def test_registry_path_parser_decodes_wine_escaped_backslashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = Path(tmp) / "system.reg"
            registry.write_text(
                '[Software\\\\WOW6432Node\\\\Bethesda Softworks\\\\Skyrim Special Edition]\n'
                '"Installed Path"="S:\\\\steamapps\\\\common\\\\Skyrim Special Edition\\\\"\n',
                encoding="utf-8",
            )

            self.assertEqual(
                steam_game_registry._read_installed_path(registry),
                "S:\\steamapps\\common\\Skyrim Special Edition\\",
            )

    def test_matching_registry_path_does_not_start_proton_on_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_root = home / ".local/share/Steam"
            game = steam_root / "steamapps/common/Skyrim Special Edition"
            game.mkdir(parents=True)
            (game / "SkyrimSE.exe").write_bytes(b"fixture")
            prefix = steam_game_registry.steam_compat_prefix(steam_root)
            (prefix / "pfx").mkdir(parents=True)
            proton = home / "Proton"
            proton.mkdir()
            (proton / "proton").write_text("#!/bin/sh\n", encoding="utf-8")
            windows_path = r"S:\steamapps\common\Skyrim Special Edition"

            with (
                patch.object(steam_game_registry, "_resolve_windows_path", return_value=game),
                patch.object(steam_game_registry, "_read_installed_path", return_value=windows_path + "\\"),
            ):
                result = steam_game_registry.configure_skyrim_se_registry(
                    prefix, game, steam_root, proton, windows_path,
                )

            self.assertTrue(result["ok"], result)
            self.assertTrue(result["already_configured"])

    def test_repair_uses_live_proton_export_when_system_reg_is_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_root = home / ".local/share/Steam"
            game = steam_root / "steamapps/common/Skyrim Special Edition"
            game.mkdir(parents=True)
            (game / "SkyrimSE.exe").write_bytes(b"fixture")
            prefix = steam_game_registry.steam_compat_prefix(steam_root)
            pfx = prefix / "pfx"
            pfx.mkdir(parents=True)
            # The backing file is deliberately stale. This must not override
            # the live registry export after a successful Proton import.
            (pfx / "system.reg").write_text(
                '[Software\\\\WOW6432Node\\\\Bethesda Softworks\\\\Skyrim Special Edition]\n'
                '"Installed Path"="C:\\\\old\\\\Skyrim Special Edition\\\\"\n',
                encoding="utf-8",
            )
            proton = home / "Proton"
            proton.mkdir()
            launcher = proton / "proton"
            launcher.write_text("#!/bin/sh\n", encoding="utf-8")
            windows_path = r"S:\steamapps\common\Skyrim Special Edition"
            expected = windows_path + "\\"

            def proton_call(command, **_kwargs):
                if "/E" in command:
                    export_path = Path(command[4])
                    export_path.write_text(
                        "Windows Registry Editor Version 5.00\n\n"
                        "[HKEY_LOCAL_MACHINE\\SOFTWARE\\WOW6432Node\\Bethesda Softworks\\Skyrim Special Edition]\n"
                        f'"Install path"="{expected.rstrip(chr(92)).replace(chr(92), chr(92) * 2)}"\n'
                        f'"installed path"="{expected.replace(chr(92), chr(92) * 2)}"\n',
                        encoding="utf-8",
                    )
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            with (
                patch.object(steam_game_registry, "_resolve_windows_path", return_value=game),
                patch.object(steam_game_registry, "_runtime_environment", return_value={}),
                patch.object(steam_game_registry.subprocess, "run", side_effect=proton_call) as run,
            ):
                result = steam_game_registry.repair_skyrim_se_registry(
                    prefix, game, steam_root, proton, windows_path,
                )

            self.assertTrue(result["ok"], result)
            self.assertEqual(run.call_count, 2)
            self.assertIn("/E", run.call_args.args[0])
            self.assertEqual(result["windows_path"], expected)

    def test_registry_export_parser_matches_lowercase_value_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = Path(tmp) / "export.reg"
            expected = r"S:\steamapps\common\Skyrim Special Edition" + "\\"
            escaped = expected.replace("\\", "\\\\")
            install_path = expected.rstrip("\\")
            escaped_install_path = install_path.replace("\\", "\\\\")
            registry.write_text(
                "Windows Registry Editor Version 5.00\n\n"
                "[HKEY_LOCAL_MACHINE\\SOFTWARE\\WOW6432Node\\Bethesda Softworks\\Skyrim Special Edition]\n"
                f'"Install path"="{escaped_install_path}"\n'
                f'"installed path"="{escaped}"\n',
                encoding="utf-8",
            )

            self.assertEqual(
                steam_game_registry._read_installed_path(registry),
                expected,
            )

    def test_registry_export_parser_accepts_utf16_bom(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = Path(tmp) / "export.reg"
            registry.write_bytes(
                (
                    "Windows Registry Editor Version 5.00\r\n\r\n"
                    "[HKEY_LOCAL_MACHINE\\SOFTWARE\\WOW6432Node\\Bethesda Softworks\\Skyrim Special Edition]\r\n"
                    '"Installed Path"="S:\\\\steamapps\\\\common\\\\Skyrim Special Edition\\\\"\r\n'
                ).encode("utf-16")
            )

            self.assertEqual(
                steam_game_registry._read_installed_path(registry),
                "S:\\steamapps\\common\\Skyrim Special Edition\\",
            )

    def test_missing_registry_value_fails_read_only_without_proton_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_root = home / ".local/share/Steam"
            game = steam_root / "steamapps/common/Skyrim Special Edition"
            game.mkdir(parents=True)
            (game / "SkyrimSE.exe").write_bytes(b"fixture")
            prefix = steam_game_registry.steam_compat_prefix(steam_root)
            (prefix / "pfx").mkdir(parents=True)
            proton = home / "Proton"
            proton.mkdir()
            (proton / "proton").write_text("#!/bin/sh\\n", encoding="utf-8")
            windows_path = r"S:\\steamapps\\common\\Skyrim Special Edition"

            with (
                patch.object(steam_game_registry, "_resolve_windows_path", return_value=game),
                patch.object(steam_game_registry, "_read_installed_path", return_value=None),
            ):
                result = steam_game_registry.configure_skyrim_se_registry(
                    prefix, game, steam_root, proton, windows_path,
                )

            self.assertFalse(result["ok"])
            self.assertIn("did not start Proton", result["message"])


if __name__ == "__main__":
    unittest.main()
