from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class PandoraTroubleshooterContractTests(unittest.TestCase):
    def test_mo2_tools_exposes_troubleshooter_action(self):
        source = (ROOT / "ui_pages.py").read_text(encoding="utf-8")
        self.assertIn('QPushButton("Troubleshoot / Repair")', source)
        self.assertIn("self.troubleshoot_pandora_from_page", source)

    def test_troubleshooter_is_guarded_and_uses_shared_health_check(self):
        source = (ROOT / "mo2_tool_workflow.py").read_text(encoding="utf-8")
        self.assertIn("def troubleshoot_pandora_from_page", source)
        self.assertIn("self._require_mo2_closed_for_pandora(prefix)", source)
        self.assertIn("verify_pandora_package(mod_path)", source)
        self.assertIn("inspect_pandora_instance(instance, prefix, install, game)", source)
        self.assertIn("enable_pandora_in_selected_profile(instance, prefix)", source)
        self.assertIn("self.repair_pandora_registration_from_page()", source)

    def test_launch_page_has_tool_health_panel_and_repair_shortcuts(self):
        ui = (ROOT / "ui_pages.py").read_text(encoding="utf-8")
        workflow = (ROOT / "mo2_tool_workflow.py").read_text(encoding="utf-8")
        environment = (ROOT / "environment_workflow.py").read_text(encoding="utf-8")
        self.assertIn('QLabel("TOOL HEALTH")', ui)
        self.assertIn("self.main_tool_health_rows", ui)
        self.assertIn('repair.setText("🔧")', workflow)
        self.assertIn("repair.setVisible(bool(show_repair and not healthy))", workflow)
        self.assertIn("def refresh_main_tool_health", workflow)
        self.assertIn("def open_main_tool_repair", workflow)
        self.assertIn("self.troubleshoot_pandora_from_page()", workflow)
        self.assertIn("self.refresh_main_tool_health()", environment)

    def test_main_tool_health_is_read_only_and_repairs_are_routed(self):
        workflow = (ROOT / "mo2_tool_workflow.py").read_text(encoding="utf-8")
        health = workflow.split("def refresh_main_tool_health", 1)[1]
        health = health.split("def _add_main_tool_health_row", 1)[0]
        self.assertIn("inspect_mo2_tool_entries(instance, prefix, install, game)", health)
        self.assertIn("inspect_pandora_instance(instance, prefix, install, game)", health)
        self.assertNotIn("register_mo2_executable(", health)
        self.assertNotIn("remove_mo2_executable(", health)

    def test_registration_repair_requires_full_package_verification(self):
        source = (ROOT / "mo2_tool_workflow.py").read_text(encoding="utf-8")
        repair = source.split("def repair_pandora_registration_from_page", 1)[1]
        repair = repair.split("def remove_pandora_from_page", 1)[0]
        self.assertIn("verify_pandora_package(mod_path)", repair)
        self.assertNotIn("marker_path.read_text", repair)


if __name__ == "__main__":
    unittest.main()
