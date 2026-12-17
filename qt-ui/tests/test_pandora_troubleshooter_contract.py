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
        self.assertIn("Pandora Output mod", source)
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
        self.assertNotIn("TROUBLESHOOTING & RECOVERY", dialog)
        self.assertNotIn("Repair Skyrim path", dialog)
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
        self.assertIn("repair_skyrim_registry(", route)
        self.assertIn("on_success=self.troubleshoot_pandora_from_page", route)
        self.assertIn("if not health.get(\"ok\"):", dialog)
        self.assertNotIn("def refresh_main_tool_health", workflow)

    def test_skyrim_registry_repair_continues_into_pandora_troubleshooting(self):
        environment = (ROOT / "environment_workflow.py").read_text(encoding="utf-8")
        workflow = (ROOT / "mo2_tool_workflow.py").read_text(encoding="utf-8")
        already_correct = environment.split("if existing_registry.get(\"ok\"):", 1)[1]
        already_correct = already_correct.split("if not confirmed:", 1)[0]
        self.assertIn("if continuation is not None:", already_correct)
        self.assertIn("continuation()", already_correct)
        completion = environment.split("def _on_skyrim_registry_repair_completed", 1)[1]
        completion = completion.split("def _update_active_instance_from_scan", 1)[0]
        self.assertIn("if callable(continuation):", completion)
        self.assertIn("continuation()", completion)
        self.assertIn("on_success=self.troubleshoot_pandora_from_page", workflow)

    def test_missing_pandora_package_hands_off_to_standard_installer(self):
        source = (ROOT / "mo2_tool_workflow.py").read_text(encoding="utf-8")
        troubleshoot = source.split("def troubleshoot_pandora_from_page", 1)[1]
        troubleshoot = troubleshoot.split("def repair_pandora_registration_from_page", 1)[0]
        self.assertIn("if mod_path.is_symlink():", troubleshoot)
        self.assertIn("if not mod_path.exists():", troubleshoot)
        self.assertIn("self.install_pandora_from_page()", troubleshoot)
        self.assertIn("starting the standard install flow", troubleshoot)

    def test_installer_reconciles_existing_reserved_pandora_registration(self):
        source = (ROOT / "mo2_tool_workflow.py").read_text(encoding="utf-8")
        installer = source.split("def install_pandora_from_page", 1)[1]
        installer = installer.split("def _on_pandora_install_progress", 1)[0]
        self.assertIn("existing_pandora", installer)
        self.assertIn('title="Pandora Behaviour Engine", binary=""', installer)
        self.assertIn("remove_mo2_executable(", installer)
        self.assertNotIn("A Pandora executable is already registered", installer)

    def test_registration_repair_requires_full_package_verification(self):
        source = (ROOT / "mo2_tool_workflow.py").read_text(encoding="utf-8")
        repair = source.split("def repair_pandora_registration_from_page", 1)[1]
        repair = repair.split("def remove_pandora_from_page", 1)[0]
        self.assertIn("verify_pandora_package(mod_path)", repair)
        self.assertNotIn("arguments=f'-o", repair)
        self.assertNotIn("marker_path.read_text", repair)


if __name__ == "__main__":
    unittest.main()
