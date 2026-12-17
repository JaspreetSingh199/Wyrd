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

    def test_repair_spanner_is_inline_on_unhealthy_mo2_instance(self):
        dialog = (ROOT / "mo2_library_dialog.py").read_text(encoding="utf-8")
        workflow = (ROOT / "mo2_tool_workflow.py").read_text(encoding="utf-8")
        ui = (ROOT / "ui_pages.py").read_text(encoding="utf-8")
        environment = (ROOT / "environment_workflow.py").read_text(encoding="utf-8")
        self.assertNotIn('QLabel("TOOL HEALTH")', ui)
        self.assertNotIn("main_tool_health_panel", ui)
        self.assertIn('repair_pandora.setText("🔧")', dialog)
        self.assertIn("identity_row.addWidget(pandora_health)", dialog)
        self.assertIn("identity_row.addWidget(repair_pandora)", dialog)
        self.assertIn('meta = QLabel(f"◈  {mode}")', dialog)
        self.assertIn("self._open_pandora_troubleshooter(record)", dialog)
        self.assertIn("def open_pandora_troubleshooter_for_instance", workflow)
        self.assertIn("TROUBLESHOOTING & RECOVERY", dialog)
        self.assertIn("Repair Skyrim path", dialog)
        self.assertNotIn("refresh_main_tool_health", environment)

    def test_instance_repair_targets_the_exact_selected_mo2_instance(self):
        workflow = (ROOT / "mo2_tool_workflow.py").read_text(encoding="utf-8")
        dialog = (ROOT / "mo2_library_dialog.py").read_text(encoding="utf-8")
        route = workflow.split("def open_pandora_troubleshooter_for_instance", 1)[1]
        route = route.split("@staticmethod", 1)[0]
        self.assertIn('instance.get("path")', route)
        self.assertIn("findData(instance_path)", route)
        self.assertNotIn("_select_page(5)", route)
        self.assertIn("setCurrentIndex(index)", route)
        self.assertIn("troubleshoot_pandora_from_page()", route)
        self.assertIn("if not health.get(\"ok\"):", dialog)
        self.assertNotIn("def refresh_main_tool_health", workflow)

    def test_registration_repair_requires_full_package_verification(self):
        source = (ROOT / "mo2_tool_workflow.py").read_text(encoding="utf-8")
        repair = source.split("def repair_pandora_registration_from_page", 1)[1]
        repair = repair.split("def remove_pandora_from_page", 1)[0]
        self.assertIn("verify_pandora_package(mod_path)", repair)
        self.assertNotIn("marker_path.read_text", repair)


if __name__ == "__main__":
    unittest.main()
