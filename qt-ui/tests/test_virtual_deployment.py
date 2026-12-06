"""Regression tests for the isolated FUSE virtual-deployment prototype."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import virtual_deployment
from virtual_deployment import (
    VirtualDeploymentError,
    build_fuse_overlay_command,
    run_virtual_deployment_smoke_test,
    _ensure_runtime_directory,
    _live_pids_in_mount_namespace,
    _mount_namespace_identity,
)


class VirtualDeploymentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.base = self._directory("base")
        self.skse = self._directory("skse")
        self.enb = self._directory("enb")
        self.upper = self._directory("upper")
        self.work = self._directory("work")
        self.mount = self._directory("mount")

    def _directory(self, name: str) -> Path:
        path = self.root / name
        path.mkdir()
        return path

    def _command(self, layers=None):
        return build_fuse_overlay_command(
            self.base,
            layers if layers is not None else [self.skse, self.enb],
            self.upper,
            self.work,
            self.mount,
            fuse_overlayfs="/usr/bin/fuse-overlayfs",
        )

    def test_overlay_order_places_highest_priority_layer_first(self):
        command = self._command()
        self.assertEqual(command[:3], ["/usr/bin/fuse-overlayfs", "-f", "-o"])
        options = command[3]
        self.assertLess(options.index(str(self.enb)), options.index(str(self.skse)))
        self.assertLess(options.index(str(self.skse)), options.index(str(self.base)))
        self.assertIn(f"upperdir={self.upper}", options)
        self.assertIn(f"workdir={self.work}", options)
        self.assertEqual(command[4], str(self.mount))

    def test_requires_at_least_one_mod_layer(self):
        with self.assertRaisesRegex(VirtualDeploymentError, "At least one"):
            self._command([])

    def test_rejects_duplicate_layers(self):
        with self.assertRaisesRegex(VirtualDeploymentError, "more than once"):
            self._command([self.skse, self.skse])

    def test_rejects_symlinked_layer(self):
        link = self.root / "linked-layer"
        link.symlink_to(self.skse, target_is_directory=True)
        with self.assertRaisesRegex(VirtualDeploymentError, "symlink"):
            self._command([link])

    def test_rejects_symlinked_parent_component(self):
        real_parent = self._directory("real-parent")
        real_layer = real_parent / "layer"
        real_layer.mkdir()
        linked_parent = self.root / "linked-parent"
        linked_parent.symlink_to(real_parent, target_is_directory=True)
        with self.assertRaisesRegex(VirtualDeploymentError, "symlinked path component"):
            self._command([linked_parent / "layer"])

    def test_rejects_option_separator_in_source_path(self):
        unsafe = self._directory("layer,with-comma")
        with self.assertRaisesRegex(VirtualDeploymentError, "':' or ','"):
            self._command([unsafe])

    def test_rejects_nonempty_mountpoint(self):
        (self.mount / "existing").write_text("do not hide", encoding="utf-8")
        with self.assertRaisesRegex(VirtualDeploymentError, "must be empty"):
            self._command()

    def test_rejects_nonempty_work_directory(self):
        (self.work / "stale").write_text("stale", encoding="utf-8")
        with self.assertRaisesRegex(VirtualDeploymentError, "work directory must be empty"):
            self._command()

    def test_rejects_writable_directory_nested_inside_game_base(self):
        nested_upper = self.base / "upper"
        nested_upper.mkdir()
        with self.assertRaisesRegex(VirtualDeploymentError, "must not overlap"):
            build_fuse_overlay_command(
                self.base, [self.skse], nested_upper, self.work, self.mount,
            )

    def test_nested_runtime_directory_accepts_existing_outer_overlay_directory(self):
        game_view = self.root / "game-view"
        (game_view / "runtime").mkdir(parents=True)
        existing_file = game_view / "runtime" / "generated.ini"
        existing_file.write_text(
            "[runtime]\nouter_test=true\n", encoding="utf-8",
        )

        runtime_dir = _ensure_runtime_directory(game_view)
        again = _ensure_runtime_directory(game_view)

        self.assertEqual(runtime_dir, game_view / "runtime")
        self.assertEqual(again, runtime_dir)
        self.assertEqual(
            existing_file.read_text(encoding="utf-8"),
            "[runtime]\nouter_test=true\n",
        )

    def test_mount_namespace_scanner_matches_namespace_and_ignores_zombies(self):
        proc_root = self.root / "proc"
        proc_root.mkdir()
        namespace_a = self.root / "mnt-namespace-a"
        namespace_b = self.root / "mnt-namespace-b"
        namespace_a.write_text("a", encoding="utf-8")
        namespace_b.write_text("b", encoding="utf-8")

        for pid, namespace, state in (
            (101, namespace_a, "S"),
            (102, namespace_a, "Z"),
            (103, namespace_b, "S"),
        ):
            process = proc_root / str(pid)
            (process / "ns").mkdir(parents=True)
            (process / "ns/mnt").symlink_to(namespace)
            (process / "stat").write_text(
                f"{pid} (python3) {state} 1 0 0 0 0 0", encoding="utf-8",
            )

        identity = _mount_namespace_identity(101, proc_root)
        self.assertIsNotNone(identity)
        self.assertEqual(_live_pids_in_mount_namespace(identity, proc_root), [101])

    def test_mount_namespace_identity_returns_none_for_missing_process(self):
        proc_root = self.root / "empty-proc"
        proc_root.mkdir()
        self.assertIsNone(_mount_namespace_identity(99999, proc_root))

    def test_smoke_test_reports_missing_backend_without_touching_game_files(self):
        with patch.object(
            virtual_deployment,
            "inspect_virtual_deployment_backend",
            return_value={
                "ok": False,
                "available": False,
                "message": "Missing FUSE test tools.",
            },
        ):
            result = run_virtual_deployment_smoke_test()
        self.assertFalse(result["ok"])
        self.assertFalse(result["game_files_changed"])
        self.assertEqual(result["message"], "Missing FUSE test tools.")


if __name__ == "__main__":
    unittest.main()
