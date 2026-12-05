"""Safe repair of imported ReShade presets with missing or changed package files."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import reshade_presets
from reshade_presets import MANIFEST, _manifest, _verify, import_preset_package


class ReShadePresetImportRepairTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.library = root / "preset-library"
        self.library.mkdir()
        self.source = root / "ReShadeTrueLight2.ini"
        self.source.write_text(
            "[GENERAL]\nTechniques=Sharpen\nTechniqueSorting=Sharpen\n",
            encoding="utf-8",
        )
        self.metadata = {
            "name": "ReShadeTrueLight II",
            "source_url": "https://example.invalid/preset",
            "notes": "fixture",
        }
        patcher = patch.object(
            reshade_presets, "preset_library_path", return_value=self.library,
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _import(self):
        result = import_preset_package(self.source, self.metadata)
        self.assertTrue(result["ok"], result.get("message"))
        return result

    def test_reimport_repairs_missing_preset_ini_and_preserves_damaged_package(self):
        first = self._import()
        original_package = Path(first["package_path"])
        original_manifest = _manifest(original_package)
        self.assertIsNotNone(original_manifest)
        old_preset = original_package / original_manifest["preset_file"]
        old_preset.unlink()

        repaired = self._import()

        self.assertTrue(repaired.get("repaired_existing"))
        self.assertEqual(repaired["package_id"], first["package_id"])
        new_package = Path(repaired["package_path"])
        new_preset = new_package / original_manifest["preset_file"]
        self.assertTrue(new_preset.is_file())
        self.assertEqual(new_preset.read_bytes(), self.source.read_bytes())
        verified, message = _verify(new_package, _manifest(new_package))
        self.assertTrue(verified, message)

        recovery = Path(repaired["recovery_path"])
        self.assertTrue(recovery.is_dir())
        self.assertTrue((recovery / MANIFEST).is_file())
        self.assertFalse((recovery / original_manifest["preset_file"]).exists())
        self.assertTrue(recovery.name.startswith("."))

    def test_reimport_finds_damaged_package_when_display_name_differs_from_filename(self):
        first = self._import()
        package = Path(first["package_path"])
        manifest = _manifest(package)
        (package / manifest["preset_file"]).unlink()

        # The import dialog defaults to the filename stem, not the previous
        # friendly package name. Repair should still find the single matching
        # damaged package by its recorded INI hash and asset-name set.
        new_metadata = {
            "name": "ReShadeTrueLight2",
            "source_url": "https://example.invalid/preset",
            "notes": "fixture",
        }
        repaired = import_preset_package(self.source, new_metadata)

        self.assertTrue(repaired["ok"], repaired.get("message"))
        self.assertTrue(repaired.get("repaired_existing"))
        self.assertEqual(repaired["package_id"], first["package_id"])
        self.assertEqual(_manifest(Path(repaired["package_path"]))["name"], "ReShadeTrueLight II")
        self.assertTrue((Path(repaired["package_path"]) / manifest["preset_file"]).is_file())

    def test_reimport_repairs_modified_preset_and_keeps_previous_copy(self):
        first = self._import()
        package = Path(first["package_path"])
        manifest = _manifest(package)
        preset = package / manifest["preset_file"]
        preset.write_text("user changed the preset", encoding="utf-8")

        repaired = self._import()

        self.assertTrue(repaired.get("repaired_existing"))
        self.assertEqual((Path(repaired["package_path"]) / manifest["preset_file"]).read_bytes(),
                         self.source.read_bytes())
        recovery = Path(repaired["recovery_path"])
        self.assertEqual(
            (recovery / manifest["preset_file"]).read_text(encoding="utf-8"),
            "user changed the preset",
        )

    def test_unchanged_verified_package_is_not_duplicated(self):
        first = self._import()
        second = self._import()

        self.assertTrue(second.get("already_imported"))
        self.assertEqual(second["package_id"], first["package_id"])
        self.assertFalse(second.get("repaired_existing", False))
        self.assertEqual(
            len([p for p in (self.library / "packages").iterdir() if p.is_dir()]),
            1,
        )

    def test_reimport_updates_changed_zip_assets_even_when_ini_is_unchanged(self):
        source_zip = Path(self.temp.name) / "preset-bundle.zip"

        def make_bundle(effect_source: str):
            with zipfile.ZipFile(source_zip, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(
                    "ReShadeTrueLight2.ini",
                    self.source.read_text(encoding="utf-8"),
                )
                archive.writestr("Shaders/Sharpen.fx", effect_source)

        make_bundle("technique Sharpen {}")
        first = import_preset_package(source_zip, self.metadata)
        self.assertTrue(first["ok"], first.get("message"))
        first_package = Path(first["package_path"])

        make_bundle("technique Sharpen { // updated source }")
        second = import_preset_package(source_zip, self.metadata)

        self.assertTrue(second["ok"], second.get("message"))
        self.assertTrue(second.get("repaired_existing"))
        self.assertEqual(second["package_id"], first["package_id"])
        new_package = Path(second["package_path"])
        self.assertIn("updated source", (new_package / "Shaders" / "Sharpen.fx").read_text())
        recovery = Path(second["recovery_path"])
        self.assertNotIn("updated source", (recovery / "Shaders" / "Sharpen.fx").read_text())
        verified, message = _verify(new_package, _manifest(new_package))
        self.assertTrue(verified, message)

    def test_invalid_existing_ownership_manifest_is_never_replaced(self):
        first = self._import()
        package = Path(first["package_path"])
        manifest_path = package / MANIFEST
        manifest_path.write_text(
            json.dumps({"schema_version": 999, "package_id": first["package_id"]}),
            encoding="utf-8",
        )
        before = manifest_path.read_bytes()

        result = import_preset_package(self.source, self.metadata)

        self.assertFalse(result["ok"])
        self.assertIn("ownership record is invalid", result["message"])
        self.assertEqual(manifest_path.read_bytes(), before)
        self.assertEqual(
            len([p for p in (self.library / "packages").iterdir() if p.is_dir()]),
            1,
        )


if __name__ == "__main__":
    unittest.main()
