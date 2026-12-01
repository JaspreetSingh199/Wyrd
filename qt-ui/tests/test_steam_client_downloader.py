import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from steam_client_downloader import (
    initial_steam_depot_progress,
    inspect_steam_client_depots,
    steam_client_content_root_candidates,
    steam_console_commands,
    validate_steam_depot_progress,
)
from skyrim_depot_catalog import STEAM_DEPOT_IDS, get_downgrade_target


class SteamClientDownloaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.library = self.home / ".local" / "share" / "Steam"
        self.game = self.library / "steamapps" / "common" / "Skyrim Special Edition"
        self.game.mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def test_commands_match_the_pinned_target_manifests_in_depot_order(self):
        target = get_downgrade_target("1.6.1170")
        commands = steam_console_commands("1.6.1170")
        self.assertEqual([item["depot_id"] for item in commands], list(STEAM_DEPOT_IDS))
        self.assertEqual(
            [item["manifest_id"] for item in commands],
            [manifest for _, manifest in target.manifests],
        )
        self.assertEqual(
            commands[0]["command"],
            f"download_depot 489830 489831 {target.manifests[0][1]}",
        )
        self.assertEqual(len(commands), 3)

    def test_finds_standard_linux_steam_content_root(self):
        expected = self.library / "steamapps" / "content" / "app_489830"
        candidates = steam_client_content_root_candidates(self.game, self.home)
        self.assertIn(expected, candidates)

    def test_finds_ubuntu32_nested_steam_content_root(self):
        expected = self.library / "ubuntu12_32" / "steamapps" / "content" / "app_489830"
        candidates = steam_client_content_root_candidates(self.game, self.home)
        self.assertIn(expected, candidates)

    def _make_depots(self, root, depot_ids=STEAM_DEPOT_IDS):
        for depot_id in depot_ids:
            depot = root / f"depot_{depot_id}"
            depot.mkdir(parents=True, exist_ok=True)
            (depot / "payload.bin").write_bytes(depot_id.encode())

    def test_inspection_requires_all_three_nonempty_depots(self):
        content = self.library / "steamapps" / "content" / "app_489830"
        self._make_depots(content, STEAM_DEPOT_IDS[:2])
        result = inspect_steam_client_depots(self.game, "1.6.1170", self.home / "unused")
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "missing")

        result = inspect_steam_client_depots(self.game, "1.6.1170", content)
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "incomplete")
        self.assertEqual(result["missing_depots"], ["489833"])

    def test_inspection_accepts_complete_depots_without_writing_to_them(self):
        content = self.library / "ubuntu12_32" / "steamapps" / "content" / "app_489830"
        self._make_depots(content)
        before = {
            path: path.read_bytes()
            for path in content.rglob("payload.bin")
        }
        result = inspect_steam_client_depots(self.game, "1.6.640", content)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["state"], "complete")
        self.assertEqual(set(result["depot_directories"]), set(STEAM_DEPOT_IDS))
        self.assertEqual(before, {path: path.read_bytes() for path in before})

    def test_inspection_rejects_symlinked_depot_directory(self):
        content = self.library / "steamapps" / "content" / "app_489830"
        content.mkdir(parents=True)
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "payload.bin").write_bytes(b"unsafe")
        (content / "depot_489831").symlink_to(outside, target_is_directory=True)
        result = inspect_steam_client_depots(self.game, "1.6.1170", content)
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "failed")


    def test_initial_progress_marks_only_the_first_command_as_copied(self):
        progress = initial_steam_depot_progress(
            "1.6.1170", first_command_copied=True
        )
        self.assertEqual(
            progress,
            {
                "489831": {"copied": True, "complete": False},
                "489832": {"copied": False, "complete": False},
                "489833": {"copied": False, "complete": False},
            },
        )

    def test_legacy_command_counter_migrates_to_confirmed_per_depot_state(self):
        progress = validate_steam_depot_progress(
            "1.6.1170", legacy_commands_copied=2
        )
        self.assertEqual(progress["489831"], {"copied": True, "complete": True})
        self.assertEqual(progress["489832"], {"copied": True, "complete": False})
        self.assertEqual(progress["489833"], {"copied": False, "complete": False})

    def test_progress_rejects_copying_later_depot_before_previous_is_complete(self):
        progress = initial_steam_depot_progress(
            "1.6.1170", first_command_copied=True
        )
        progress["489832"]["copied"] = True
        with self.assertRaisesRegex(ValueError, "previous depot is confirmed complete"):
            validate_steam_depot_progress("1.6.1170", progress)

    def test_progress_accepts_ordered_copy_and_completion_of_all_three_depots(self):
        progress = initial_steam_depot_progress(
            "1.6.1170", first_command_copied=True
        )
        for depot_id in STEAM_DEPOT_IDS:
            progress[depot_id]["complete"] = True
            next_index = STEAM_DEPOT_IDS.index(depot_id) + 1
            if next_index < len(STEAM_DEPOT_IDS):
                progress[STEAM_DEPOT_IDS[next_index]]["copied"] = True

        validated = validate_steam_depot_progress("1.6.1170", progress)
        self.assertEqual(tuple(validated), STEAM_DEPOT_IDS)
        self.assertTrue(all(item["copied"] and item["complete"] for item in validated.values()))

    def test_progress_rejects_completion_without_copying(self):
        progress = initial_steam_depot_progress("1.6.1170")
        progress["489831"]["complete"] = True
        with self.assertRaisesRegex(ValueError, "before its command is copied"):
            validate_steam_depot_progress("1.6.1170", progress)

    def test_progress_requires_exact_depot_ids_and_boolean_state(self):
        with self.assertRaisesRegex(ValueError, "does not match the selected target"):
            validate_steam_depot_progress("1.6.1170", {"489831": {}})
        progress = initial_steam_depot_progress("1.6.1170")
        progress["489831"]["copied"] = 1
        with self.assertRaisesRegex(ValueError, "is invalid"):
            validate_steam_depot_progress("1.6.1170", progress)

    def test_inspection_rejects_multiple_candidate_roots(self):
        standard = self.library / "steamapps" / "content" / "app_489830"
        nested = self.library / "ubuntu12_32" / "steamapps" / "content" / "app_489830"
        self._make_depots(standard)
        self._make_depots(nested)
        result = inspect_steam_client_depots(self.game, "1.6.1170")
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "ambiguous")


if __name__ == "__main__":
    unittest.main()
