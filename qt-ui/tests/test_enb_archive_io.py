"""Regression tests for safe, user-supplied archive handling."""
from __future__ import annotations

import os
import stat
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import enb_archive_io

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from enb_archive_io import ArchiveSafetyError, extract_selected_archive, inspect_user_archive


class EnbArchiveTests(unittest.TestCase):
    def _zip(self, root: Path, name: str, entries: dict[str, bytes]) -> Path:
        path = root / name
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for member, data in entries.items():
                archive.writestr(member, data)
        return path

    def test_inspects_zip_and_reports_regular_file_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = self._zip(root, "enb.zip", {
                "WrapperVersion/d3d11.dll": b"binary",
                "enbseries.ini": b"[GLOBAL]\n",
                "enbseries/effect.fx": b"opaque shader bytes",
            })

            result = inspect_user_archive(archive)

        self.assertTrue(result["ok"])
        self.assertEqual(result["archive_format"], "ZIP")
        self.assertEqual(result["file_count"], 3)
        self.assertEqual(
            {entry["path"] for entry in result["entries"] if not entry["directory"]},
            {"WrapperVersion/d3d11.dll", "enbseries.ini", "enbseries/effect.fx"},
        )

    def test_extracts_only_selected_entries_into_new_staging_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = self._zip(root, "enb.zip", {
                "d3d11.dll": b"d3d11",
                "enbseries.ini": b"config",
            })
            destination = root / "staging"
            result = extract_selected_archive(
                archive, destination, ["d3d11.dll"],
            )

            self.assertTrue(result["ok"])
            self.assertEqual((destination / "d3d11.dll").read_bytes(), b"d3d11")
            self.assertFalse((destination / "enbseries.ini").exists())
            self.assertEqual(result["file_count"], 1)

    def test_rejects_zip_slip_absolute_and_drive_qualified_paths(self):
        for member in ("../outside.txt", "/absolute.txt", "C:/outside.txt", "folder/../../outside.txt"):
            with self.subTest(member=member), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                archive = self._zip(root, "bad.zip", {member: b"unsafe"})
                with self.assertRaises(ArchiveSafetyError):
                    inspect_user_archive(archive)
                self.assertFalse((root.parent / "outside.txt").exists())

    def test_rejects_duplicate_and_case_colliding_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "duplicate.zip"
            with zipfile.ZipFile(archive, "w") as package:
                package.writestr("enbseries.ini", b"one")
                package.writestr("ENBSERIES.INI", b"two")
            with self.assertRaisesRegex(ArchiveSafetyError, "Duplicate or case-colliding"):
                inspect_user_archive(archive)

    def test_rejects_symbolic_links_and_special_unix_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "symlink.zip"
            info = zipfile.ZipInfo("link-to-outside")
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            with zipfile.ZipFile(archive, "w") as package:
                package.writestr(info, "target")
            with self.assertRaises(ArchiveSafetyError):
                inspect_user_archive(archive)

    def test_rejects_encrypted_zip_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = self._zip(root, "plain.zip", {"file.bin": b"bytes"})
            data = bytearray(archive.read_bytes())
            # The general-purpose bit flag is at local-header bytes 6-7
            # and central-directory bytes 8-9.
            local = data.find(b"PK\x03\x04")
            central = data.find(b"PK\x01\x02")
            self.assertGreaterEqual(local, 0)
            self.assertGreaterEqual(central, 0)
            data[local + 6] |= 0x01
            data[central + 8] |= 0x01
            archive.write_bytes(data)
            with self.assertRaisesRegex(ArchiveSafetyError, "encrypted"):
                inspect_user_archive(archive)

    def test_warns_on_high_compression_ratio_but_extracts_within_absolute_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = b"A" * (2 * 1024 * 1024)
            archive = self._zip(root, "compressible.ini.zip", {"repeated.ini": payload})
            inspection = inspect_user_archive(archive)
            entry = next(item for item in inspection["entries"] if item["path"] == "repeated.ini")

            self.assertTrue(entry["compression_warning"])
            self.assertGreater(entry["compression_ratio"], enb_archive_io.COMPRESSION_RATIO_WARNING_THRESHOLD)
            self.assertEqual(entry["size"], len(payload))

            destination = root / "staging"
            result = extract_selected_archive(archive, destination, ["repeated.ini"])
            self.assertTrue(result["ok"])
            self.assertEqual((destination / "repeated.ini").read_bytes(), payload)

    def test_high_compression_ratio_remains_subject_to_per_file_and_total_size_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = self._zip(root, "compressible.ini.zip", {"repeated.ini": b"A" * (2 * 1024 * 1024)})
            with patch.object(enb_archive_io, "MAX_FILE_BYTES", 1024):
                with self.assertRaisesRegex(ArchiveSafetyError, "excessive size"):
                    inspect_user_archive(archive)

    def test_rejects_existing_or_symlink_staging_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = self._zip(root, "valid.zip", {"file.txt": b"ok"})
            existing = root / "existing"
            existing.mkdir()
            with self.assertRaisesRegex(ArchiveSafetyError, "already exists"):
                extract_selected_archive(archive, existing)
            target = root / "target"
            target.mkdir()
            link = root / "link"
            link.symlink_to(target, target_is_directory=True)
            with self.assertRaises(ArchiveSafetyError):
                extract_selected_archive(archive, link / "stage")
            self.assertEqual(list(target.iterdir()), [])

    def test_crc_or_extraction_failure_cleans_only_its_staging_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = self._zip(root, "damaged.zip", {"file.txt": b"original contents"})
            data = bytearray(archive.read_bytes())
            central = data.find(b"PK\x01\x02")
            self.assertGreaterEqual(central, 0)
            data[central + 16] ^= 0x01
            archive.write_bytes(data)
            destination = root / "stage"
            outside = root / "keep.txt"
            outside.write_text("keep", encoding="utf-8")
            with self.assertRaisesRegex(ArchiveSafetyError, "integrity verification"):
                extract_selected_archive(archive, destination)
            self.assertFalse(destination.exists())
            self.assertEqual(outside.read_text(encoding="utf-8"), "keep")

    def test_rejects_reserved_windows_device_names(self):
        for member in (
            "CON.txt", "folder/LPT1", "AUX.log", "COM9.ini", "name. ",
            "invalid?.ini", "bad|name", "folder/<shader>.fx",
        ):
            with self.subTest(member=member), tempfile.TemporaryDirectory() as tmp:
                archive = self._zip(Path(tmp), "bad.zip", {member: b"unsafe"})
                with self.assertRaises(ArchiveSafetyError):
                    inspect_user_archive(archive)

    def test_seven_zip_dash_flags_are_not_misread_as_links_or_special_files(self):
        listing = """\
Listing archive: package.7z
--
Path = package.7z
Type = 7z
Physical Size = 100
----------
Path = Wrapper
Folder = +
Size = 0
Packed Size = 0
Attributes = D

Path = Wrapper/d3d11.dll
Folder = -
Size = 12
Packed Size = 12
Encrypted = -
Symbolic Link = -
Hard Link = -
Reparse Point = -
Alternate Stream = -
Mode = -rw-r--r--
"""
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "package.7z"
            archive.write_bytes(b"fixture")
            with patch.object(enb_archive_io, "_seven_zip", return_value="/usr/bin/7z"), patch.object(
                enb_archive_io, "_run_listing", return_value=listing,
            ):
                result = inspect_user_archive(archive)
        self.assertEqual(result["file_count"], 1)
        self.assertEqual(result["entries"][-1]["path"], "Wrapper/d3d11.dll")

    def test_native_7z_attributes_d_identify_nested_directories_without_folder_field(self):
        # Native .7z -slt output identifies directories with Attributes = D;
        # unlike ZIP/RAR output, it may not provide a Folder property.
        listing = """\\
Listing archive: package.7z
--
Path = package.7z
Type = 7z
Physical Size = 100
----------
Path = NVT
Size = 0
Packed Size = 0
Attributes = D

Path = NVT/1. Main File (Install)
Size = 0
Packed Size = 0
Attributes = D

Path = NVT/1. Main File (Install)/1. Full Quality
Size = 0
Packed Size = 0
Attributes = D

Path = NVT/1. Main File (Install)/1. Full Quality/enbseries
Size = 0
Packed Size = 0
Attributes = D

Path = NVT/1. Main File (Install)/1. Full Quality/enbseries.ini
Size = 1024
Packed Size = 48
Attributes = A -rw-r--r--
Encrypted = -
"""
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "package.7z"
            archive.write_bytes(b"fixture")
            with patch.object(enb_archive_io, "_seven_zip", return_value="/usr/bin/7z"), patch.object(
                enb_archive_io, "_run_listing", return_value=listing,
            ):
                result = inspect_user_archive(archive)

        directories = {
            entry["path"] for entry in result["entries"] if entry["directory"]
        }
        self.assertEqual(
            directories,
            {
                "NVT", "NVT/1. Main File (Install)",
                "NVT/1. Main File (Install)/1. Full Quality",
                "NVT/1. Main File (Install)/1. Full Quality/enbseries",
            },
        )
        self.assertEqual(result["file_count"], 1)
        self.assertFalse(result["entries"][-1]["directory"])

    def test_seven_zip_positive_symbolic_link_flag_is_rejected(self):
        listing = """\
Listing archive: package.7z
--
Path = package.7z
Type = 7z
Physical Size = 100
----------
Path = link
Folder = -
Size = 4
Packed Size = 4
Symbolic Link = target.txt
"""
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "package.7z"
            archive.write_bytes(b"fixture")
            with patch.object(enb_archive_io, "_seven_zip", return_value="/usr/bin/7z"), patch.object(
                enb_archive_io, "_run_listing", return_value=listing,
            ):
                with self.assertRaisesRegex(ArchiveSafetyError, "Links"):
                    inspect_user_archive(archive)

    def test_seven_zip_and_rar_require_a_locally_installed_7zip_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("package.7z", "package.rar"):
                archive = root / name
                archive.write_bytes(b"placeholder archive bytes")
                with patch.object(enb_archive_io.shutil, "which", return_value=None):
                    with self.subTest(name=name), self.assertRaisesRegex(
                        ArchiveSafetyError, "Install 7zz, 7z or 7za"
                    ):
                        inspect_user_archive(archive)

    def test_rejects_archive_symlink_and_unsupported_extension(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            actual = self._zip(root, "archive.zip", {"file.txt": b"ok"})
            link = root / "linked.zip"
            link.symlink_to(actual)
            with self.assertRaises(ArchiveSafetyError):
                inspect_user_archive(link)
            renamed = root / "archive.tar"
            renamed.write_bytes(actual.read_bytes())
            with self.assertRaisesRegex(ArchiveSafetyError, "Supported archives"):
                inspect_user_archive(renamed)


if __name__ == "__main__":
    unittest.main()
