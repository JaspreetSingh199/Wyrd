"""Tests for archive-first SKSE preparation without physical game-folder writes."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import skse_virtual_layer
from skse_virtual_layer import (
    inspect_skse_virtual_layer,
    prepare_skse_virtual_layer,
    remove_skse_virtual_layer,
)
from virtual_deployment_session import _acquire_session_lock


class SkseVirtualLayerPreparationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.game = self.root / "steamapps" / "common" / "Skyrim Special Edition"
        self.game.mkdir(parents=True)
        (self.game / "SkyrimSE.exe").write_bytes(b"fixture Skyrim executable")
        manifest = self.root / "steamapps" / "appmanifest_489830.acf"
        manifest.write_text('"AppState" { "appid" "489830" }', encoding="utf-8")
        self.data_root = self.root / "wyrd-data"
        self.physical_before = {
            item.relative_to(self.game).as_posix(): item.read_bytes()
            for item in self.game.rglob("*") if item.is_file()
        }
        self.payload = {
            "skse64_loader.exe": b"fixture loader bytes",
            "skse64_1_6_1170.dll": b"fixture runtime dll bytes",
            "Data/Scripts/actor.pex": b"fixture SKSE script bytes",
        }
        self.download_calls = []
        self.patches = [
            patch.object(skse_virtual_layer, "managed_paths", return_value={"root": self.data_root}),
            patch.object(skse_virtual_layer, "read_skyrim_runtime_version", return_value="1.6.1170.0"),
            patch.object(skse_virtual_layer, "detect_skyrim_distribution", return_value="steam"),
            patch.object(skse_virtual_layer, "inspect_downgrade_quiescence", return_value={"ok": True}),
            patch.object(skse_virtual_layer, "_download_archive", side_effect=self._download),
            patch.object(skse_virtual_layer, "_extract_payload", side_effect=self._extract),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def _download(self, url, destination, maximum, progress_callback=None):
        self.download_calls.append((url, destination, maximum))
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"official archive fixture")
        return hashlib.sha256(destination.read_bytes()).hexdigest()

    def _extract(self, archive, build, work_root, progress_callback=None):
        extract_root = work_root / "extract-fixture"
        extract_root.mkdir(parents=True, exist_ok=True)
        output = {}
        for relative, content in self.payload.items():
            target = extract_root.joinpath(*relative.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            output[relative] = target
        return output, extract_root

    def _assert_physical_game_unchanged(self):
        after = {
            item.relative_to(self.game).as_posix(): item.read_bytes()
            for item in self.game.rglob("*") if item.is_file()
        }
        self.assertEqual(after, self.physical_before)
        self.assertFalse((self.game / "skse64_loader.exe").exists())
        self.assertFalse(list(self.game.glob("skse64_*.dll")))

    def test_downloads_extracts_and_verifies_payload_only_in_wyrd_storage(self):
        result = prepare_skse_virtual_layer(self.game)

        self.assertTrue(result["ok"], result)
        self.assertEqual(result["state"], "prepared")
        self.assertEqual(result["runtime"], "1.6.1170.0")
        self.assertEqual(result["skse_version"], "2.2.6")
        self.assertEqual(result["file_count"], 3)
        self.assertFalse(result["game_files_changed"])
        self.assertEqual(len(self.download_calls), 1)
        self.assertEqual(
            self.download_calls[0][0],
            "https://skse.silverlock.org/download/archive/skse64_2_02_06.7z",
        )
        layer = Path(result["layer_path"])
        for relative, expected in self.payload.items():
            self.assertEqual(layer.joinpath(*relative.split("/")).read_bytes(), expected)
        manifest = json.loads((layer.parent / "layer.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["managed_by"], "Wyrd-SKSE-VirtualLayer")
        self.assertEqual(manifest["game_runtime"], "1.6.1170.0")
        cache = Path(result["archive_cache_path"])
        self.assertEqual(cache.name, "skse-current.7z")
        self.assertTrue(cache.is_file())
        self.assertEqual(list(cache.parent.glob("*.7z")), [cache])
        cache_metadata = json.loads(cache.with_name("skse-current.json").read_text(encoding="utf-8"))
        self.assertEqual(cache_metadata["archive_name"], "skse64_2_02_06.7z")
        self.assertEqual(cache_metadata["archive_sha256"], hashlib.sha256(cache.read_bytes()).hexdigest())
        self._assert_physical_game_unchanged()

    def test_reuses_existing_verified_layer_without_downloading_again(self):
        first = prepare_skse_virtual_layer(self.game)
        second = prepare_skse_virtual_layer(self.game)

        self.assertTrue(first["ok"], first)
        self.assertTrue(second["ok"], second)
        self.assertTrue(second["already_prepared"])
        self.assertEqual(first["layer_id"], second["layer_id"])
        self.assertEqual(len(self.download_calls), 1)
        self._assert_physical_game_unchanged()

    def test_tampered_layer_fails_closed_and_is_not_replaced(self):
        first = prepare_skse_virtual_layer(self.game)
        self.assertTrue(first["ok"], first)
        loader = Path(first["layer_path"]) / "skse64_loader.exe"
        loader.write_bytes(b"tampered")

        status = inspect_skse_virtual_layer(self.game)
        second = prepare_skse_virtual_layer(self.game)

        self.assertFalse(status["ok"])
        self.assertEqual(status["state"], "modified")
        self.assertFalse(second["ok"])
        self.assertEqual(second["state"], "modified")
        self.assertEqual(len(self.download_calls), 1)
        self._assert_physical_game_unchanged()

    def test_legacy_staged_copy_without_archive_provenance_is_not_accepted(self):
        first = prepare_skse_virtual_layer(self.game)
        self.assertTrue(first["ok"], first)
        manifest_path = Path(first["layer_path"]).parent / "layer.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest.pop("archive_name")
        manifest.pop("archive_sha256")
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

        status = inspect_skse_virtual_layer(self.game)
        retry = prepare_skse_virtual_layer(self.game)

        self.assertFalse(status["ok"])
        self.assertEqual(status["state"], "not_prepared")
        self.assertFalse(retry["ok"])
        self.assertIn("does not match the verified source archive", retry["message"])
        self._assert_physical_game_unchanged()

    def test_remove_clears_all_verified_layers_and_skse_owned_upper_files(self):
        first = prepare_skse_virtual_layer(self.game)
        self.assertTrue(first["ok"], first)
        first_layer_dir = Path(first["layer_path"]).parent
        downloads = first_layer_dir.parent.parent / "downloads"

        # A second archive-backed payload for the same runtime can coexist
        # with an older verified layer. Removal must not delete just the first
        # item returned by inspect_skse_virtual_layer().
        self.payload["Data/Scripts/actor.pex"] = b"second archive's verified script"
        alternate_archive = self.root / "skse64_2_02_06.7z"
        alternate_archive.write_bytes(b"alternate archive fixture")
        second = prepare_skse_virtual_layer(
            self.game,
            archive_path=alternate_archive,
        )
        self.assertTrue(second["ok"], second)
        second_layer_dir = Path(second["layer_path"]).parent
        self.assertNotEqual(first_layer_dir, second_layer_dir)

        game_store = second_layer_dir.parent.parent
        upper = game_store / "upper"
        (upper / "Data/Scripts").mkdir(parents=True)
        (upper / "skse64_loader.exe").write_bytes(b"copied-up loader")
        (upper / "Data/Scripts/actor.pex").write_bytes(b"copied-up script")
        (upper / "user-owned-overlay.txt").write_text("preserve me", encoding="utf-8")
        (upper / "Data/Scripts/user-script.pex").write_text("preserve me", encoding="utf-8")

        removed = remove_skse_virtual_layer(self.game)

        self.assertTrue(removed["ok"], removed)
        self.assertFalse(removed["game_files_changed"])
        self.assertEqual(removed["removed_layer_count"], 2)
        self.assertEqual(removed["removed_upper_file_count"], 2)
        self.assertFalse(first_layer_dir.exists())
        self.assertFalse(second_layer_dir.exists())
        self.assertFalse((upper / "skse64_loader.exe").exists())
        self.assertFalse((upper / "Data/Scripts/actor.pex").exists())
        self.assertEqual((upper / "user-owned-overlay.txt").read_text(), "preserve me")
        self.assertEqual((upper / "Data/Scripts/user-script.pex").read_text(), "preserve me")
        self.assertTrue(downloads.is_dir())
        self.assertTrue((downloads / "skse-current.7z").is_file())
        self.assertEqual(
            sorted(path.name for path in downloads.glob("*.7z")),
            ["skse-current.7z"],
        )
        status = inspect_skse_virtual_layer(self.game)
        self.assertEqual(status["state"], "disabled")
        self.assertTrue(status["disabled_by_user"])

        # Launch-time preparation cannot silently recreate a deliberately
        # removed SKSE layer from the retained archive cache.
        download_count = len(self.download_calls)
        automatic = prepare_skse_virtual_layer(self.game)
        self.assertFalse(automatic["ok"])
        self.assertEqual(automatic["state"], "disabled")
        self.assertEqual(len(self.download_calls), download_count)

        # The Modding Tools Prepare action is explicit and clears the opt-out.
        reenabled = prepare_skse_virtual_layer(self.game, explicit=True)
        self.assertTrue(reenabled["ok"], reenabled)
        self.assertTrue(reenabled["archive_cache_reused"])
        self.assertEqual(len(self.download_calls), download_count)
        self.assertEqual(inspect_skse_virtual_layer(self.game)["state"], "prepared")
        self._assert_physical_game_unchanged()

    def test_user_selected_active_layer_still_collapses_old_official_archives_to_one_verified_slot(self):
        game_key = hashlib.sha256(str(self.game.resolve()).encode("utf-8")).hexdigest()[:24]
        downloads = (
            self.data_root / "virtual-deployment" / "games" / game_key / "downloads"
        )
        downloads.mkdir(parents=True)
        older = downloads / "skse64_2_02_03.7z"
        newer = downloads / "skse64_2_02_06.7z"
        older.write_bytes(b"older known archive")
        newer.write_bytes(b"newer known archive")
        os.utime(older, (100, 100))
        os.utime(newer, (200, 200))
        manual_build = {
            "distribution": "steam", "skse_version": "2.3.1",
            "archive_name": None, "archive_url": None,
            "runtime_dll": "skse64_1_6_1170.dll",
        }
        existing = {
            "archive_name": "user-selected-nexus-file.7z",
            "archive_sha256": "a" * 64,
        }

        with patch.object(
            skse_virtual_layer, "_extract_payload", side_effect=self._extract,
        ):
            consolidated = skse_virtual_layer._consolidate_existing_layer_archive_cache(
                downloads, existing, manual_build, "1.6.1170.0", "steam",
            )

        self.assertTrue(consolidated)
        cache = downloads / "skse-current.7z"
        self.assertEqual(cache.read_bytes(), b"newer known archive")
        self.assertFalse(older.exists())
        self.assertFalse(newer.exists())
        self.assertEqual(list(downloads.glob("*.7z")), [cache])
        metadata = json.loads((downloads / "skse-current.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["archive_name"], "skse64_2_02_06.7z")
        self.assertEqual(metadata["runtime"], "1.6.1170.0")

    def test_prepared_layer_migrates_its_matching_legacy_archive_without_reextracting(self):
        first = prepare_skse_virtual_layer(self.game)
        self.assertTrue(first["ok"], first)
        cache = Path(first["archive_cache_path"])
        downloads = cache.parent
        legacy_current = downloads / "skse64_2_02_06.7z"
        legacy_old = downloads / "skse64_2_02_03.7z"
        archive_bytes = cache.read_bytes()
        cache.rename(legacy_current)
        cache.with_name("skse-current.json").unlink()
        legacy_old.write_bytes(b"older version archive fixture")
        download_count = len(self.download_calls)

        second = prepare_skse_virtual_layer(self.game)

        self.assertTrue(second["ok"], second)
        self.assertTrue(second["already_prepared"])
        self.assertEqual(len(self.download_calls), download_count)
        self.assertEqual(cache.read_bytes(), archive_bytes)
        self.assertFalse(legacy_current.exists())
        self.assertFalse(legacy_old.exists())
        self.assertEqual(list(downloads.glob("*.7z")), [cache])
        metadata = json.loads(cache.with_name("skse-current.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["archive_sha256"], hashlib.sha256(archive_bytes).hexdigest())
        self._assert_physical_game_unchanged()

    def test_legacy_official_archive_is_migrated_into_the_single_cache_slot(self):
        game_key = hashlib.sha256(str(self.game.resolve()).encode("utf-8")).hexdigest()[:24]
        downloads = (
            self.data_root / "virtual-deployment" / "games" / game_key / "downloads"
        )
        downloads.mkdir(parents=True)
        legacy_archive = downloads / "skse64_2_02_06.7z"
        legacy_archive.write_bytes(b"legacy official archive fixture")

        result = prepare_skse_virtual_layer(self.game)

        self.assertTrue(result["ok"], result)
        self.assertTrue(result["archive_cache_reused"])
        cache = Path(result["archive_cache_path"])
        self.assertEqual(cache.read_bytes(), b"legacy official archive fixture")
        self.assertFalse(legacy_archive.exists())
        self.assertEqual(list(downloads.glob("*.7z")), [cache])
        self.assertEqual(len(self.download_calls), 0)
        self._assert_physical_game_unchanged()

    def test_corrupt_single_archive_cache_is_replaced_by_a_fresh_verified_download(self):
        first = prepare_skse_virtual_layer(self.game)
        self.assertTrue(first["ok"], first)
        removed = remove_skse_virtual_layer(self.game)
        self.assertTrue(removed["ok"], removed)
        cache = Path(first["archive_cache_path"])
        cache.write_bytes(b"corrupted cache archive")

        reenabled = prepare_skse_virtual_layer(self.game, explicit=True)

        self.assertTrue(reenabled["ok"], reenabled)
        self.assertFalse(reenabled["archive_cache_reused"])
        self.assertEqual(len(self.download_calls), 2)
        metadata = json.loads(cache.with_name("skse-current.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["archive_sha256"], hashlib.sha256(cache.read_bytes()).hexdigest())
        self.assertEqual(list(cache.parent.glob("*.7z")), [cache])
        self._assert_physical_game_unchanged()

    def test_failed_new_archive_does_not_replace_the_previous_single_cache_copy(self):
        first = prepare_skse_virtual_layer(self.game)
        self.assertTrue(first["ok"], first)
        removed = remove_skse_virtual_layer(self.game)
        self.assertTrue(removed["ok"], removed)
        cache = Path(first["archive_cache_path"])
        previous_archive = cache.read_bytes()
        selected = self.root / "new-selected-skse.7z"
        selected.write_bytes(b"new archive candidate")

        with patch.object(
            skse_virtual_layer,
            "_extract_payload",
            side_effect=ValueError("selected archive failed CRC"),
        ):
            result = prepare_skse_virtual_layer(
                self.game, archive_path=selected, explicit=True,
            )

        self.assertFalse(result["ok"])
        self.assertIn("failed CRC", result["message"])
        self.assertEqual(cache.read_bytes(), previous_archive)
        self.assertEqual(list(cache.parent.glob("*.7z")), [cache])
        self.assertFalse(list(cache.parent.glob(".skse-import-*.part")))
        self._assert_physical_game_unchanged()

    def test_cache_metadata_write_failure_restores_previous_archive_and_metadata(self):
        first = prepare_skse_virtual_layer(self.game)
        self.assertTrue(first["ok"], first)
        removed = remove_skse_virtual_layer(self.game)
        self.assertTrue(removed["ok"], removed)
        cache = Path(first["archive_cache_path"])
        metadata_path = cache.with_name("skse-current.json")
        previous_archive = cache.read_bytes()
        previous_metadata = metadata_path.read_bytes()
        selected = self.root / "replacement-skse.7z"
        selected.write_bytes(b"replacement archive fixture")
        original_write = skse_virtual_layer._write_json_atomic

        def fail_cache_metadata(path, payload):
            if Path(path).name == "skse-current.json":
                raise OSError("fixture metadata write failure")
            return original_write(path, payload)

        with patch.object(
            skse_virtual_layer,
            "_write_json_atomic",
            side_effect=fail_cache_metadata,
        ):
            result = prepare_skse_virtual_layer(
                self.game, archive_path=selected, explicit=True,
            )

        self.assertFalse(result["ok"])
        self.assertIn("metadata write failure", result["message"])
        self.assertEqual(cache.read_bytes(), previous_archive)
        self.assertEqual(metadata_path.read_bytes(), previous_metadata)
        self.assertEqual(list(cache.parent.glob("*.7z")), [cache])
        self.assertFalse(list(cache.parent.glob("*.previous")))
        self.assertFalse(list(cache.parent.glob(".skse-import-*.part")))
        self.assertEqual(inspect_skse_virtual_layer(self.game)["state"], "disabled")
        self._assert_physical_game_unchanged()

    def test_manually_supplied_build_archive_is_cached_and_reused_for_explicit_reprepare(self):
        manual_build = {
            "distribution": "steam",
            "skse_version": "2.3.1",
            "archive_name": None,
            "archive_url": None,
            "runtime_dll": "skse64_1_6_1170.dll",
            "source": "Fixture manual archive build",
            "installable": False,
            "download_url": "https://example.invalid/skse",
        }
        selected = self.root / "manual-skse-build.7z"
        selected.write_bytes(b"manual archive fixture")
        with patch.dict(
            skse_virtual_layer.SKSE_BUILDS,
            {("steam", "1.6.1170.0"): manual_build},
        ):
            missing = prepare_skse_virtual_layer(self.game)
            self.assertEqual(missing["state"], "archive_required")

            prepared = prepare_skse_virtual_layer(self.game, archive_path=selected)
            self.assertTrue(prepared["ok"], prepared)
            cache = Path(prepared["archive_cache_path"])
            self.assertEqual(cache.read_bytes(), selected.read_bytes())

            removed = remove_skse_virtual_layer(self.game)
            self.assertTrue(removed["ok"], removed)
            reenabled = prepare_skse_virtual_layer(self.game, explicit=True)

        self.assertTrue(reenabled["ok"], reenabled)
        self.assertTrue(reenabled["archive_cache_reused"])
        self.assertEqual(reenabled["skse_version"], "2.3.1")
        self._assert_physical_game_unchanged()

    def test_remove_refuses_while_virtual_session_lock_is_held(self):
        prepared = prepare_skse_virtual_layer(self.game)
        self.assertTrue(prepared["ok"], prepared)
        layer_dir = Path(prepared["layer_path"]).parent
        game_store = layer_dir.parent.parent
        lock_fd = _acquire_session_lock(game_store / "active-session.lock")
        try:
            removed = remove_skse_virtual_layer(self.game)
        finally:
            os.close(lock_fd)

        self.assertFalse(removed["ok"])
        self.assertIn("virtual game session is still active", removed["message"])
        self.assertTrue(layer_dir.is_dir())
        self.assertEqual(inspect_skse_virtual_layer(self.game)["state"], "prepared")
        self._assert_physical_game_unchanged()

    def test_archive_extraction_failure_does_not_change_game_directory(self):
        with patch.object(
            skse_virtual_layer,
            "_extract_payload",
            side_effect=ValueError("archive is missing the runtime DLL"),
        ):
            result = prepare_skse_virtual_layer(self.game)

        self.assertFalse(result["ok"])
        self.assertFalse(result["game_files_changed"])
        self.assertIn("runtime DLL", result["message"])
        self.assertFalse(list((self.data_root / "virtual-deployment").rglob("layer.json"))
                         if (self.data_root / "virtual-deployment").exists() else [])
        self._assert_physical_game_unchanged()

    def test_archive_changed_during_extraction_is_rejected(self):
        def extract_and_mutate(archive, build, work_root, progress_callback=None):
            payload, extract_root = self._extract(archive, build, work_root, progress_callback)
            archive.write_bytes(b"changed after download verification")
            return payload, extract_root

        with patch.object(
            skse_virtual_layer,
            "_extract_payload",
            side_effect=extract_and_mutate,
        ):
            result = prepare_skse_virtual_layer(self.game)

        self.assertFalse(result["ok"])
        self.assertFalse(result["game_files_changed"])
        self.assertIn("archive changed", result["message"])
        self.assertFalse(list((self.data_root / "virtual-deployment").rglob("layer.json"))
                         if (self.data_root / "virtual-deployment").exists() else [])
        self._assert_physical_game_unchanged()

    def test_unknown_runtime_is_not_guessed(self):
        with patch.object(
            skse_virtual_layer,
            "read_skyrim_runtime_version",
            return_value="9.9.9.9",
        ):
            result = prepare_skse_virtual_layer(self.game)

        self.assertFalse(result["ok"])
        self.assertFalse(result["game_files_changed"])
        self.assertIn("No catalogued SKSE build", result["message"])
        self.assertFalse(self.data_root.exists())
        self._assert_physical_game_unchanged()


if __name__ == "__main__":
    unittest.main()
