"""Environment discovery and readiness workflow methods for MainWindow."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QMessageBox

from skyrim_detection import detect_skyrim
from skyrim_version import read_skyrim_runtime_version
from proton_runtime import discover_proton_builds
from steam_mo2_discovery import (
    inspect_skyrim_prefix_mo2_installation,
    inspect_external_skyrim_prefix_mo2_installation,
    inspect_any_skyrim_prefix_mo2_instances,
)
from ui_path_helpers import _same_filesystem_path, _steam_prefix_for_game_path
from mo2_launch_preflight import inspect_instance_launch
from downgrade_preflight import inspect_downgrade_quiescence
from proton_runtime import _steam_root_for_game
from steam_prefix import steam_compat_prefix
from steam_drive_mapping import discover_wine_game_path, verify_wine_game_path
from steam_game_registry import configure_skyrim_se_registry, repair_skyrim_se_registry




class _SkyrimRegistryRepairWorker(QThread):
    completed = Signal(dict)

    def __init__(self, prefix: Path, game: Path, steam: Path,
                 proton: Path, windows_game_path: str) -> None:
        super().__init__()
        self.arguments = (prefix, game, steam, proton, windows_game_path)

    def run(self) -> None:
        try:
            result = repair_skyrim_se_registry(*self.arguments)
        except Exception as error:
            result = {"ok": False, "message": f"Registry repair worker failed safely: {error}"}
        self.completed.emit(result)


class EnvironmentWorkflowMixin:
    def refresh_all(self) -> None:
        self._environment_scan_active = True
        self._set_interaction_locked(True, "Environment checks are running.")
        self.startup_checks_complete = False
        self._set_scan_progress(2, "Starting environment scan…")
        self.active_launch_ready = False
        self._reset_precheck()
        selected = self.proton_combo.currentData()
        # Suppress currentIndexChanged while rebuilding the combo. Otherwise
        # clearing it can save an empty/default selection before we restore
        # the persisted runtime, overwriting the user's choice.
        self._restoring_selection = True
        self.proton_combo.blockSignals(True)
        scan_completed = False
        try:
            self._discover_game_installation()
            self._populate_proton_runtimes(selected)

            self._inspect_mo2_installation_and_mapping()
            self._discover_mo2_instance_inventory()
            self._present_mo2_installation()
            self._finalize_environment_readiness()
            scan_completed = True
        finally:
            # A failed stage must not leave the combo permanently signal-blocked
            # or allow a partial scan to persist a guessed runtime selection.
            self.proton_combo.blockSignals(False)
            if not scan_completed:
                self._restoring_selection = True
            # Keep the scan lock authoritative until every stage has exited.
            self._environment_scan_active = False
            # Then derive the final lock from the live MO2/game session state.
            self._refresh_session_ui_status()

    def _inspect_mo2_installation_and_mapping(self) -> None:
        """Inspect the active Skyrim prefix and verify MO2/Steam path integration."""
        self._set_scan_progress(43, "Locating MO2 in Skyrim’s Proton environment…")
        self.mo2_state = inspect_skyrim_prefix_mo2_installation(
            Path(self.game_state["game_dir"])
        ) if self.game_state.get("found") else {
            "installed": False, "managed": False,
            "message": "Skyrim Special Edition was not detected."
        }
        if not self.mo2_state.get("installed") and self.game_state.get("found"):
            self.mo2_state = inspect_external_skyrim_prefix_mo2_installation(
                Path(self.game_state["game_dir"])
            )
        self._set_scan_progress(58, "Verifying Proton drive mappings and synchronizing MO2 game paths…")
        self.mo2_discovery_state = (
            self._verify_mo2_game_mapping(
                Path(self.game_state["game_dir"]).expanduser(),
                self.proton_combo.currentData(),
            )
            if self.mo2_state.get("installed") and self.game_state.get("found")
            else None
        )
        self._update_precheck(
            2, "Skyrim prefix and MO2 installation",
            bool(self.mo2_state.get("installed")),
            self.mo2_state.get("message", "MO2 installation was not found."),
        )
        self.mo2_target_occupied = bool(
            self.mo2_state.get("installed") or self.mo2_state.get("install")
        )
        self.reset_mo2_button.setEnabled(bool(
            self.mo2_state.get("installed") and self.mo2_state.get("managed", True)
        ))

    def _discover_mo2_instance_inventory(self) -> None:
        """Discover MO2 instances independently of executable installation checks."""
        self._set_scan_progress(78, "Scanning MO2 installations and validating instance configurations…")
        if self.game_state.get("found"):
            # Instance inventory is independent of the conventional MO2
            # executable check. Existing instances remain discoverable even
            # when MO2 is installed elsewhere or its executable is unknown.
            self.instance_state = inspect_any_skyrim_prefix_mo2_instances(
                Path(self.game_state["game_dir"])
            )
        else:
            self.instance_state = {
                "ok": False, "instances": [], "skyrim_instances": [],
                "message": "Skyrim Special Edition was not detected; MO2 instance discovery was skipped."
            }
        skyrim_instances = self.instance_state.get("skyrim_instances", [])
        self._update_precheck(
            3, "MO2 instances",
            bool(self.instance_state.get("ok") and self.instance_state.get("instances")),
            f"{len(self.instance_state.get('instances', []))} MO2 instance(s), "
            f"{len(skyrim_instances)} Skyrim SE instance(s) found."
            if self.instance_state.get("ok") else self.instance_state.get("message", "Instance scan unavailable."),
        )

    def _present_mo2_installation(self) -> None:
        """Render the current MO2 installation and instance summary in the UI."""
        skyrim_instances = self.instance_state.get("skyrim_instances", [])
        if self.mo2_state.get("installed"):
            summary = self.instance_state.get("message", "MO2 instance inventory unavailable.")
            if self.mo2_discovery_state is not None:
                if self.mo2_discovery_state.get("ok"):
                    summary += (
                        "\\nSteam discovery: " + self.mo2_discovery_state["windows_game_path"]
                        + " → " + self.mo2_discovery_state["resolved_game_path"]
                    )
                else:
                    summary += (
                        "\\nSteam discovery NOT VERIFIED: "
                        + self.mo2_discovery_state.get("message", "unknown mapping error")
                    )
            if skyrim_instances:
                summary += "\nSkyrim SE instance(s): " + ", ".join(x["name"] for x in skyrim_instances)
                summary += "\nSelected MO2 profile: " + " | ".join(
                    f'{x["name"]}: {x.get("selected_profile") or "No profile selected"}'
                    for x in skyrim_instances
                )
            elif self.instance_state.get("ok"):
                summary += "\nCreate a Skyrim Special Edition instance in MO2 to continue."
            owner = "Wyrd-managed" if self.mo2_state.get("managed", True) else "External (read-only)"
            # Keep the main screen human-readable. Full filesystem paths belong
            # on Advanced → Paths, not in the primary setup/launch workflow.
            if skyrim_instances:
                instance_summary = (
                    f"{len(skyrim_instances)} Skyrim Special Edition instance(s) detected: "
                    + ", ".join(item["name"] for item in skyrim_instances)
                )
            elif self.instance_state.get("ok"):
                instance_summary = (
                    "MO2 is installed, but no Skyrim Special Edition instance is configured yet. "
                    "Open MO2 and create a Skyrim Special Edition instance, then return here."
                )
            else:
                instance_summary = self.instance_state.get(
                    "message", "MO2 instance discovery is unavailable."
                )
            self.mo2_panel.detail_label.setText(
                f"{owner} installation · {self.mo2_state.get('version', 'MO2')}\n"
                f"{instance_summary}"
            )
            self.mo2_library_widget.open_mo2_button.setText("Open MO2")
            self.mo2_library_widget.open_mo2_button.setEnabled(True)
            self._log("Skyrim-prefix MO2 inspection: " + owner + " installation.")
        else:
            self.mo2_panel.detail_label.setText(self.mo2_state.get("message", "MO2 is not installed."))
            self.mo2_library_widget.open_mo2_button.setText("Install MO2")
            self.mo2_library_widget.open_mo2_button.setEnabled(
                bool(self.game_state.get("found") and self.proton_builds)
            )

    def _finalize_environment_readiness(self) -> None:
        """Restore selection, refresh panels, and derive final launch readiness."""
        self._set_scan_progress(92, "Finalizing environment readiness…")
        ready = bool(self.game_state.get("found") and self.proton_builds)
        self.mo2_library_widget.open_mo2_button.setEnabled(
            bool(self.mo2_state.get("installed"))
            or (
                ready
                and not (self.worker and self.worker.isRunning())
                and not getattr(self, "mo2_target_occupied", self.mo2_state.get("installed"))
            )
        )
        self.proton_combo.setEnabled(bool(self.proton_builds) and not (self.worker and self.worker.isRunning()))
        self._restore_saved_selection()
        self.proton_combo.blockSignals(False)
        # Resume persistence only after a valid runtime is selected. An unavailable
        # saved path must not be replaced with a guessed/default Proton build.
        self._restoring_selection = not bool(self.proton_combo.currentData())
        # Keep both MO2 panels synchronized with detected Skyrim and the
        # selected Proton runtime. The default prefix is Skyrim's existing
        # Steam compatdata directory; this does not create or reset a prefix.
        self.manage_mo2_library()
        # MO2 Tools depends on the final detected instance inventory and the
        # restored Proton/MO2 paths. Populate its picker only after both are ready.
        self._refresh_mo2_tool_instance_picker()
        # A modded launch stays disabled until every startup check has completed.
        self.startup_checks_complete = True
        # Live MO2 inventory is authoritative; Wyrd registration is not required.
        self._update_active_instance_from_scan()
        active_ready = bool(getattr(self, 'active_launch_ready', False))
        self._update_precheck(
            4, "Detected MO2 environment", active_ready,
            getattr(self, "_active_instance_summary", "MO2 launch readiness was not established."),
        )
        self.precheck_progress.setFormat("")
        self._set_scan_progress(100, "Environment scan complete.")
        self.progress_panel.hide()
        self._refresh_session_ui_status()
        self.precheck_status.setText(
            "Startup checks complete. " +
            ("A detected MO2 instance is ready for launch." if active_ready
             else "Some setup is still needed. Review the unchecked items above.")
        )

    def _discover_game_installation(self) -> None:
        """Discover Skyrim and update the installation checklist and summary."""
        self._set_scan_progress(12, "Scanning Steam libraries for Skyrim Special Edition…")
        self.game_state = detect_skyrim()
        saved_game = self._saved_settings.get("game_path")
        # A fresh Steam AppID 489830 manifest detection is authoritative.
        # Use the saved path only as a fallback when Steam discovery cannot
        # currently find the installation; never override a live result just
        # because a saved path uses a different symlink spelling.
        if not self.game_state.get("found") and saved_game and Path(saved_game).is_dir():
            self.game_state = {
                **self.game_state, "found": True,
                "game_dir": str(Path(saved_game).expanduser().resolve()),
                "library": "saved Wyrd selection",
            }
        self._update_precheck(
            0, "Skyrim installation", bool(self.game_state.get("found")),
            self.game_state.get("game_dir", "Skyrim Special Edition was not detected."),
        )
        if self.game_state.get("found"):
            game_path = self.game_state["game_dir"]
            runtime_version = read_skyrim_runtime_version(Path(game_path))
            self.game_state["runtime_version"] = runtime_version
            version_detail = runtime_version or "Unknown — executable version could not be read"
            self.game_panel.detail_label.setText(
                "Detected:\n" + game_path +
                "\nRuntime version: " + version_detail +
                "\nSteam library: " + self.game_state.get("library", "detected")
            )
            self._log(
                "Skyrim SE detected: " + game_path +
                (f" (runtime {runtime_version})" if runtime_version
                 else " (runtime version unavailable)")
            )
        else:
            roots = self.game_state.get("steam_roots", [])
            self.game_panel.detail_label.setText(
                "Skyrim Special Edition (AppID 489830) was not found. "
                "Install it through Steam and refresh detection.\nSteam roots checked: " +
                (", ".join(roots) if roots else "No Steam library detected.")
            )
            self._log("Skyrim SE not detected.")

    def _populate_proton_runtimes(self, selected: str | None) -> None:
        """Discover Proton builds and restore the preferred existing selection."""
        self._set_scan_progress(28, "Discovering compatible Proton runtimes…")
        self.proton_builds = discover_proton_builds()
        self._update_precheck(
            1, "Compatible Proton runtime", bool(self.proton_builds),
            f"{len(self.proton_builds)} compatible Proton runtime(s) found."
            if self.proton_builds else "No compatible Proton runtime was found.",
        )
        self.proton_combo.clear()
        selected_index = -1
        for build in self.proton_builds:
            label = f'{build["name"]} ({build["architecture"]})'
            self.proton_combo.addItem(label, build["path"])
            self.proton_combo.setItemData(self.proton_combo.count() - 1, build["path"], 3)
            if selected and _same_filesystem_path(selected, build["path"]):
                selected_index = self.proton_combo.count() - 1
        saved_proton = self._saved_settings.get("proton")
        preferred_proton = selected or saved_proton
        if preferred_proton:
            selected_index = next(
                (index for index, build in enumerate(self.proton_builds)
                 if _same_filesystem_path(build["path"], preferred_proton)),
                -1,
            )
        if selected_index >= 0:
            self.proton_combo.setCurrentIndex(selected_index)
        if self.proton_builds:
            self.runtime_status.setText(
                f'{len(self.proton_builds)} compatible Proton build(s) found. '
                "The selected runtime will be saved with this Wyrd installation."
            )
            self._log("Proton discovery: " + ", ".join(item["name"] for item in self.proton_builds))
        else:
            self.runtime_status.setText(
                "No compatible Proton build found. Install a current x86_64 Proton build through Steam or ProtonUp-Qt, then refresh."
            )
            self._log("No compatible Proton builds found.")

    def _verify_mo2_game_mapping(
        self, game_path: Path, proton_value: str | None
    ) -> dict:
        """Delegate Steam/MO2 path verification to the environment service."""
        from mo2_game_mapping import verify_mo2_game_mapping

        prefix_value = self.mo2_state.get("prefix") or _steam_prefix_for_game_path(str(game_path))
        if not prefix_value:
            return {"ok": False, "message": "Skyrim's existing AppID 489830 prefix could not be resolved."}
        state, messages = verify_mo2_game_mapping(
            game_path, Path(prefix_value), proton_value
        )
        for message in messages:
            self._log(message)
        return state


    def ensure_skyrim_registry(self, on_success=None) -> bool:
        """Ensure Bethesda Installed Path is correct, skipping regedit when already set."""
        if self.worker and self.worker.isRunning():
            QMessageBox.warning(
                self, "Skyrim Registry Path",
                "Wait for the current MO2 setup task to finish before checking the registry path.",
            )
            return False
        repair_worker = getattr(self, "_registry_repair_worker", None)
        if repair_worker is not None and repair_worker.isRunning():
            QMessageBox.information(
                self, "Skyrim Registry Path",
                "The Skyrim registry operation is already running.",
            )
            return False
        if not self.game_state.get("found"):
            QMessageBox.warning(
                self, "Skyrim Registry Path",
                "Skyrim Special Edition must be detected before its registry path can be checked.",
            )
            return False

        proton_value = self.proton_combo.currentData()
        if not proton_value:
            QMessageBox.warning(
                self, "Skyrim Registry Path",
                "Select a verified Proton runtime before checking Skyrim's registry path.",
            )
            return False

        game_path = Path(self.game_state["game_dir"]).expanduser()
        try:
            steam_root = _steam_root_for_game(game_path, Path.home()).resolve(strict=True)
            prefix_path = steam_compat_prefix(steam_root)
            expected_prefix = prefix_path.resolve(strict=True)
            if expected_prefix != steam_compat_prefix(steam_root).resolve(strict=True):
                raise RuntimeError("The prefix is not Skyrim AppID 489830 compatdata.")
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(
                self, "Skyrim Registry Path",
                f"Safety check failed: {error}",
            )
            return False

        # Re-derive the drive mapping using the selected runtime without
        # synchronizing or editing any MO2 instance INI files in this flow.
        mapping = discover_wine_game_path(prefix_path, game_path, steam_root)
        if not mapping.get("ok"):
            QMessageBox.warning(
                self, "Skyrim Registry Path",
                mapping.get("message", "The dynamic Proton drive mapping could not be verified."),
            )
            return False
        proton_mapping = verify_wine_game_path(
            Path(proton_value), prefix_path, steam_root,
            mapping["windows_game_path"],
        )
        if not proton_mapping.get("ok"):
            QMessageBox.warning(
                self, "Skyrim Registry Path",
                proton_mapping.get("message", "The selected Proton runtime did not verify the discovered path."),
            )
            return False
        windows_game_path = mapping.get("windows_game_path")
        if not windows_game_path:
            QMessageBox.warning(
                self, "Skyrim Registry Path",
                "Wyrd did not derive a Windows game path from the existing Proton drive mappings.",
            )
            return False

        already = configure_skyrim_se_registry(
            prefix_path, game_path, steam_root, Path(proton_value), windows_game_path,
        )
        if already.get("ok"):
            self._log(
                "Bethesda Installed Path check: already correct; skipped regedit. "
                + str(already.get("windows_path", windows_game_path))
            )
            if callable(on_success):
                on_success()
            return True

        # Keep the check read-only until the user explicitly approves repair.
        reason = already.get(
            "message",
            "The existing Bethesda Installed Path does not resolve to the detected game.",
        )
        answer = QMessageBox.question(
            self, "Fix Skyrim's game location?",
            "Wyrd found that Skyrim's saved game location is missing or does not match the detected installation. "
            "Some Skyrim tools may not be able to find the game correctly.\n\n"
            "Would you like Wyrd to fix this now?\n\n"
            "Wyrd will update only Skyrim's game-location entry in its existing Steam compatibility data. "
            "It will not reset the compatibility prefix or touch your saves, MO2 instances, profiles, or mods.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            self._log("Bethesda registry repair declined; no changes were made.")
            return False
        self._log("User approved Bethesda registry repair from the environment check.")
        self.repair_skyrim_registry(on_success, confirmed=True)
        return False

    def repair_skyrim_registry(self, on_success=None, *, confirmed: bool = False) -> None:
        """Explicitly repair Skyrim's Bethesda Installed Path in its existing prefix."""
        if self.worker and self.worker.isRunning():
            QMessageBox.warning(
                self, "Repair Skyrim Registry",
                "Wait for the current MO2 setup task to finish first.",
            )
            return
        worker = getattr(self, "_registry_repair_worker", None)
        if worker is not None and worker.isRunning():
            QMessageBox.information(
                self, "Repair Skyrim Registry",
                "The registry repair is already running.",
            )
            return
        if not self.game_state.get("found") or not self.mo2_state.get("prefix"):
            QMessageBox.warning(
                self, "Repair Skyrim Registry",
                "Skyrim and its existing AppID 489830 prefix must be detected first.",
            )
            return
        proton_value = self.proton_combo.currentData()
        mapping = self.mo2_discovery_state or {}
        windows_game_path = mapping.get("windows_game_path")
        if not proton_value or not windows_game_path:
            QMessageBox.warning(
                self, "Repair Skyrim Registry",
                "Wyrd has not verified a Proton runtime and dynamic Skyrim drive mapping. "
                "Refresh the environment and resolve mapping errors before repairing.",
            )
            return
        if not (mapping.get("proton_path_verification") or {}).get("ok"):
            QMessageBox.warning(
                self, "Repair Skyrim Registry",
                "The selected Proton runtime has not verified the discovered Windows game path. "
                "No registry changes were made.",
            )
            return
        # Registry repair only requires Skyrim to be stopped. Steam and MO2
        # may stay open; Wyrd never terminates either application.
        quiescence = inspect_downgrade_quiescence(allow_steam=True, allow_mo2=True)
        if not quiescence.get("ok"):
            QMessageBox.warning(
                self, "Repair Skyrim Registry",
                quiescence.get("message", "Close Skyrim before repairing; Steam and MO2 may remain open."),
            )
            return

        game_path = Path(self.game_state["game_dir"]).expanduser()
        prefix_path = Path(self.mo2_state["prefix"]).expanduser()
        try:
            steam_root = _steam_root_for_game(game_path, Path.home())
            expected_prefix = steam_compat_prefix(steam_root).resolve(strict=True)
            if prefix_path.resolve(strict=True) != expected_prefix:
                raise RuntimeError(
                    "The detected prefix is not Skyrim AppID 489830's compatdata directory."
                )
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(
                self, "Repair Skyrim Registry",
                f"Safety check failed: {error} Nothing was changed.",
            )
            return

        existing_registry = configure_skyrim_se_registry(
            prefix_path, game_path, steam_root, Path(proton_value), windows_game_path,
        )
        if existing_registry.get("ok"):
            message = existing_registry.get(
                "message", "Skyrim's Bethesda Installed Path already matches the detected game."
            )
            self._log("Skyrim registry preflight: " + message)
            continuation = on_success if callable(on_success) else None
            if continuation is not None:
                continuation()
            else:
                QMessageBox.information(self, "Registry Path Already Correct", message)
            return

        if not confirmed:
            answer = QMessageBox.question(
                self, "Fix Skyrim's game location?",
                "Wyrd will update the saved game-location entry used by Skyrim's compatibility environment, "
                "then verify that the new location was saved correctly.\n\n"
                "Only this one entry will be changed in the existing Skyrim Steam compatibility data. "
                "The compatibility prefix will not be reset, and saves, MO2 instances, profiles, mods, and game files "
                "will not be touched.\n\n"
                "Close Skyrim before continuing. Steam and MO2 may remain open.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
    
    
        self.repair_skyrim_registry_button.setEnabled(False)
        self._set_interaction_locked(True, "Skyrim registry repair is running.")
        self._log(
            "Starting explicit Skyrim Bethesda registry repair for "
            + windows_game_path + " in AppID 489830 compatdata."
        )
        worker = _SkyrimRegistryRepairWorker(
            prefix_path, game_path, steam_root, Path(proton_value), windows_game_path,
        )
        self._registry_repair_worker = worker
        self._registry_repair_on_success = on_success
        self._registry_repair_silent = False
        self._registry_repair_button_owner = True
        worker.completed.connect(self._on_skyrim_registry_repair_completed)
        worker.start()

    def _on_skyrim_registry_repair_completed(self, result: dict) -> None:
        if getattr(self, "_registry_repair_button_owner", True):
            self.repair_skyrim_registry_button.setEnabled(True)
        self._registry_repair_button_owner = False
        self._set_interaction_locked(False)
        continuation = getattr(self, "_registry_repair_on_success", None)
        silent = bool(getattr(self, "_registry_repair_silent", False))
        self._registry_repair_on_success = None
        self._registry_repair_silent = False
        if result.get("ok"):
            message = result.get("message", "Skyrim registry path repaired and verified.")
            self._log(message + " " + result.get("windows_path", ""))
            self._close_launch_loader("Registry path ready", message)
            if not silent:
                QMessageBox.information(self, "Registry Repair Complete", message)
            self.refresh_all()
            if callable(continuation):
                continuation()
        else:
            message = result.get("message", "Skyrim registry repair failed.")
            self._log("Skyrim registry operation failed: " + message)
            self._close_launch_loader("Registry path not ready", message)
            QMessageBox.warning(
                self, "Registry Repair Failed",
                message + "\n\nNo further changes were attempted.",
            )

    def _update_active_instance_from_scan(self) -> None:
        """Derive launch readiness exclusively from current Steam/MO2 filesystem scans."""
        instances = self.instance_state.get("skyrim_instances", [])
        # The row-level check also verifies that this exact instance has a
        # resolvable Skyrim/SKSE executable. A global environment pass alone
        # is not enough to enable a particular instance's launch button.
        launch_reasons = [
            (item, self.mo2_launch_block_reason(item)) for item in instances
        ]
        ready = any(reason is None for _item, reason in launch_reasons)
        self._active_instance_summary = (
            f"{len(instances)} Skyrim instance(s) discovered; "
            + ("at least one has a verified launch target." if ready
               else "none currently has a verified launch target.")
        )
        self.active_launch_ready = ready
        self.mo2_library_widget.set_launch_ready(ready)

    def mo2_launch_preflight(self, instance: dict, profile_name: str | None = None) -> dict:
        """Return the canonical read-only launch preflight for one MO2 instance."""
        installation = self.instance_state.get("installation", {}) or {}
        if not installation.get("installed"):
            installation = self.mo2_state or {}
        if not self.game_state.get("found"):
            return {
                "ok": False, "reason": "Skyrim Special Edition was not detected.",
                "failed_check": "game_directory", "checks": [],
            }
        if not self.startup_checks_complete:
            return {
                "ok": False, "reason": "Environment scan is still running.",
                "failed_check": "environment_scan", "checks": [],
            }
        if self.worker and self.worker.isRunning():
            return {
                "ok": False, "reason": "Another Wyrd setup or installation task is running.",
                "failed_check": "background_task", "checks": [],
            }
        return inspect_instance_launch(
            instance,
            Path(self.game_state["game_dir"]),
            self.proton_combo.currentData(),
            installation,
            profile_name=profile_name,
        )

    def mo2_launch_block_reason(self, instance: dict) -> str | None:
        """Expose the canonical preflight's first failure to the instance row."""
        result = self.mo2_launch_preflight(instance)
        self._last_mo2_launch_preflight = result
        return result.get("reason") if not result.get("ok") else None

    def mo2_launch_status_detail(self, instance: dict) -> str:
        """Return the required-check status for the instance's Ready tooltip.

        Non-blocking advisories remain in the canonical preflight result for
        diagnostics, but should not make a Ready badge look like a warning.
        """
        result = getattr(self, "_last_mo2_launch_preflight", {}) or {}
        if result.get("ok"):
            return "All required MO2 launch preflight checks pass."
        return result.get("reason", "Launch readiness has not been verified.")

    def manage_mo2_library(self) -> None:
        """Refresh the read-only MO2 inventory widgets from the current scan."""
        saved_game = self.game_state.get("game_dir", "")
        prefix = _steam_prefix_for_game_path(saved_game) if saved_game else None
        install_path = self.mo2_state.get("install") or (
            str(Path(self.mo2_state["executable"]).parent)
            if self.mo2_state.get("executable") else
            str(prefix / "pfx/drive_c/Modding/MO2") if prefix else ""
        )
        context = dict(
            prefix_path=str(prefix) if prefix else "",
            install_path=install_path or "",
            game_path=saved_game or "",
            proton_path=self.proton_combo.currentData() or "",
            installed=bool(self.mo2_state.get("installed")),
        )
        self.mo2_library_widget.update_context(**context)
