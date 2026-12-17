"""Failure-injection coverage for Pandora install transaction compensation."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import mo2_tool_workflow


class _Progress:
    def __init__(self):
        self.closed = False

    def setLabelText(self, _message):
        pass

    def setValue(self, _value):
        pass

    def close(self):
        self.closed = True


class _Host(mo2_tool_workflow.Mo2ToolWorkflowMixin):
    def __init__(self, root: Path, *, output_created: bool):
        self.logs = []
        self.refreshed = False
        self.progress = _Progress()
        self.mods = root / "mods"
        self.mods.mkdir()
        self.output = self.mods / "Pandora Output"
        self.output.mkdir()
        self.pandora_mod = self.mods / "Pandora Behaviour Engine"
        self.pandora_mod.mkdir()
        executable = self.pandora_mod / "Pandora Behaviour Engine.exe"
        executable.write_bytes(b"fixture")
        self.prefix = root / "prefix"
        self.prefix.mkdir()
        self.game = root / "Skyrim"
        self.game.mkdir()
        self.instance = {
            "name": "Portable",
            "selected_profile": "Default",
            "selected_profile_status": "verified",
        }
        self._pandora_install_context = {
            "instance": self.instance,
            "prefix": self.prefix,
            "game": self.game,
            "mods_path": self.mods,
            "output_path": self.output,
            "output_created": output_created,
        }
        self._pandora_install_progress = self.progress

    def _mo2_host_path_to_windows(self, path, _prefix):
        return "Z:\\" + Path(path).name

    def _log(self, message):
        self.logs.append(message)

    def refresh_mo2_tool_inventory(self):
        self.refreshed = True


class PandoraInstallTransactionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def _installed(self, host):
        executable = host.pandora_mod / "Pandora Behaviour Engine.exe"
        return {
            "executable": str(executable),
            "mod_path": str(host.pandora_mod),
            "version": "fixture-release",
            "archive": "fixture.zip",
            "archive_reused": True,
        }

    def test_profile_activation_failure_compensates_output_registration_and_package(self):
        host = _Host(self.root, output_created=True)
        with (
            patch(
                "mo2_tool_workflow.register_mo2_executable",
                return_value={"ok": True, "backup": "registration-backup"},
            ) as register,
            patch(
                "mo2_tool_workflow.configure_executable_output_mod",
                return_value={
                    "ok": True, "changed": True,
                    "expected_bytes": b"written settings",
                    "original_bytes": b"original settings",
                },
            ),
            patch(
                "mo2_tool_workflow.enable_pandora_in_selected_profile",
                side_effect=RuntimeError("injected profile activation failure"),
            ),
            patch(
                "mo2_tool_workflow.rollback_executable_output_mod",
                return_value={"ok": True, "message": "output mapping restored"},
            ) as rollback_output,
            patch(
                "mo2_tool_workflow.remove_mo2_executable",
                return_value={"ok": True, "backup": "registration-recovery"},
            ) as remove_registration,
            patch("mo2_tool_workflow.remove_pandora") as remove_package,
            patch("mo2_tool_workflow.QMessageBox.warning") as warning,
        ):
            host._on_pandora_package_installed({
                "ok": True,
                "installed": self._installed(host),
                "dotnet": {"version": "verified"},
            })

        register.assert_called_once()
        rollback_output.assert_called_once_with(
            host.instance, host.prefix,
            expected_bytes=b"written settings",
            original_bytes=b"original settings",
        )
        remove_registration.assert_called_once_with(
            host.instance, host.prefix,
            title="Pandora Behaviour Engine",
            binary="Z:\\Pandora Behaviour Engine.exe",
        )
        remove_package.assert_called_once_with(self.root / "mods")
        warning.assert_called_once()
        self.assertFalse(host.output.exists(), "only the empty transaction-created output folder may be removed")
        self.assertTrue(host.progress.closed)
        self.assertTrue(host.refreshed)

    def test_failed_output_rollback_retains_package_and_existing_output(self):
        host = _Host(self.root, output_created=False)
        marker = host.output / "user-generated-file.txt"
        marker.write_text("preserve", encoding="utf-8")
        with (
            patch(
                "mo2_tool_workflow.register_mo2_executable",
                return_value={"ok": True, "backup": "registration-backup"},
            ),
            patch(
                "mo2_tool_workflow.configure_executable_output_mod",
                return_value={
                    "ok": True, "changed": True,
                    "expected_bytes": b"written settings",
                    "original_bytes": b"original settings",
                },
            ),
            patch(
                "mo2_tool_workflow.enable_pandora_in_selected_profile",
                side_effect=RuntimeError("injected profile activation failure"),
            ),
            patch(
                "mo2_tool_workflow.rollback_executable_output_mod",
                side_effect=RuntimeError("injected output rollback exception"),
            ) as rollback_output,
            patch(
                "mo2_tool_workflow.remove_mo2_executable",
                side_effect=RuntimeError("injected registration rollback exception"),
            ) as remove_registration,
            patch("mo2_tool_workflow.remove_pandora") as remove_package,
            patch("mo2_tool_workflow.QMessageBox.warning") as warning,
        ):
            host._on_pandora_package_installed({
                "ok": True,
                "installed": self._installed(host),
                "dotnet": {"version": "verified"},
            })

        rollback_output.assert_called_once()
        remove_registration.assert_called_once()
        remove_package.assert_not_called()
        warning.assert_called_once()
        self.assertTrue(host.output.is_dir())
        self.assertEqual(marker.read_text(encoding="utf-8"), "preserve")
        self.assertTrue(host.pandora_mod.is_dir(), "package remains while a rollback step needs attention")
        self.assertTrue(any("retained the managed package" in line for line in host.logs))
        self.assertTrue(any("injected output rollback exception" in line for line in host.logs))
        self.assertTrue(any("injected registration rollback exception" in line for line in host.logs))
        self.assertTrue(host.progress.closed)


if __name__ == "__main__":
    unittest.main()
