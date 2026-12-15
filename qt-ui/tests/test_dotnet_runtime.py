from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dotnet_runtime import (
    DOTNET_DESKTOP_VERSION,
    _installed_desktop_runtime,
    _version_tuple,
    ensure_dotnet_desktop_runtime,
)


class DotnetRuntimeTests(unittest.TestCase):
    def test_version_parser(self):
        self.assertEqual(_version_tuple("10.0.12"), (10, 0, 12))
        self.assertIsNone(_version_tuple("10.0"))
        self.assertIsNone(_version_tuple("preview"))

    def test_detects_required_or_newer_desktop_runtime(self):
        with tempfile.TemporaryDirectory() as temporary:
            prefix = Path(temporary)
            runtime_root = (
                prefix / "pfx/drive_c/Program Files/dotnet/shared/"
                "Microsoft.WindowsDesktop.App"
            )
            (runtime_root / "10.0.12").mkdir(parents=True)
            self.assertEqual(_installed_desktop_runtime(prefix), "10.0.12")
            (runtime_root / "10.0.13").mkdir()
            self.assertEqual(_installed_desktop_runtime(prefix), "10.0.13")

    def test_does_not_run_installer_when_runtime_is_already_present(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prefix = root / "prefix"
            proton = root / "proton"
            steam = root / "steam"
            (prefix / "pfx/drive_c/windows").mkdir(parents=True)
            (prefix / "pfx/drive_c/Program Files/dotnet/shared/"
             "Microsoft.WindowsDesktop.App" / DOTNET_DESKTOP_VERSION).mkdir(parents=True)
            proton.mkdir()
            (proton / "proton").write_text("#!/bin/sh\n", encoding="utf-8")
            steam.mkdir()
            with patch("dotnet_runtime.subprocess.run") as run:
                result = ensure_dotnet_desktop_runtime(prefix, proton, steam)
            self.assertTrue(result["ok"])
            self.assertFalse(result["installed"])
            self.assertEqual(result["version"], DOTNET_DESKTOP_VERSION)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
