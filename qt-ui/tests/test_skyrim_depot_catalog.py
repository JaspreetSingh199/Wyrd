import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from skyrim_depot_catalog import (
    ESTIMATED_DOWNLOAD_GB,
    STEAM_APP_ID,
    STEAM_DEPOT_IDS,
    get_downgrade_target,
    supported_downgrade_targets,
)


class SkyrimDepotCatalogTests(unittest.TestCase):
    def test_catalog_contains_supported_full_downgrade_targets_newest_first(self):
        targets = supported_downgrade_targets()
        self.assertEqual(
            [target.key for target in targets],
            ["1.6.1170", "1.6.640", "1.5.97"],
        )
        self.assertEqual(STEAM_APP_ID, "489830")
        self.assertEqual(ESTIMATED_DOWNLOAD_GB, 20)

    def test_each_target_has_a_complete_numeric_three_depot_manifest_set(self):
        for target in supported_downgrade_targets():
            manifests = target.manifest_map()
            self.assertEqual(tuple(manifests), STEAM_DEPOT_IDS)
            self.assertEqual(len(manifests), 3)
            self.assertTrue(all(value.isdigit() for value in manifests.values()))
            self.assertEqual(
                target.executable_version,
                target.key + ".0",
            )

    def test_unknown_target_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "Unsupported Skyrim SE downgrade target"):
            get_downgrade_target("1.7.104")

    def test_target_manifest_lookup_is_not_shared_mutable_state(self):
        target = get_downgrade_target("1.6.640")
        manifests = target.manifest_map()
        manifests["489831"] = "0"
        self.assertNotEqual(target.manifest_map()["489831"], "0")


if __name__ == "__main__":
    unittest.main()
