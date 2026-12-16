"""MO2 installation, inspection, launch and reset UI workflows."""
from __future__ import annotations

import json
import subprocess
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QThread, Signal, QTimer, QUrl
from PySide6.QtWidgets import QMessageBox
from PySide6.QtGui import QDesktopServices

from proton_runtime import _steam_root_for_game, _runtime_environment
from steam_mo2_discovery import (
    inspect_skyrim_prefix_mo2_installation,
    inspect_external_skyrim_prefix_mo2_installation,
)
from steam_mo2_management import inspect_mo2_removal_plan, remove_mo2_and_instances
from wyrd_settings import reset_wyrd_settings
from steam_prefix import APP_ID, steam_compat_prefix
from ui_path_helpers import _steam_prefix_for_game_path
from steam_workers import SteamPrefixInstallWorker
from process_monitor import detect_mo2_processes, snapshot_wyrd_session
from proton_runtime import managed_paths
from steam_client import activate_steam_client, steam_client_status
from steam_mo2_launch import _persist_mo2_selected_profile, create_skse_virtual_session, create_base_only_virtual_session
from mo2_game_mapping import verify_mo2_game_mapping
from virtual_deployment_session import start_virtual_deployment_session


class _Mo2RemovalWorker(QThread):
    completed = Signal(dict)

    def __init__(self, game_path: Path, proton_path: Path) -> None:
        super().__init__()
        self.game_path = Path(game_path)
        self.proton_path = Path(proton_path)

    def run(self) -> None:
        try:
            result = remove_mo2_and_instances(self.game_path, self.proton_path)
        except Exception as error:
            result = {
                "ok": False,
                "removed": [],
                "message": f"MO2 removal worker failed safely: {error}",
            }
        self.completed.emit(result)

class Mo2ManagementWorkflowMixin:
    def open_mo2_instance(self, instance_name: str | None = None, profile_name: str | None = None, *, qt_scale_factor: float | None = None) -> None:
        """Open MO2's native instance picker, or a specifically selected instance."""
        # Header-level Open MO2 intentionally does not depend on Wyrd's instance
        # scan. MO2's own Instance Manager is the authority for creating/selecting
        # an instance, and must remain reachable even when Wyrd discovers none.
        if instance_name is not None:
            inventory = getattr(self, "instance_state", {}) or {}
            instances = list(inventory.get("skyrim_instances", []))
            available_names = {str(item.get("name") or "") for item in instances}
            if instance_name not in available_names:
                QMessageBox.warning(
                    self, "MO2 instance unavailable",
                    "That instance is no longer in the current discovery results. Refresh the environment and try again.",
                )
                return
            selected = next((item for item in instances if str(item.get("name") or "") == instance_name), None)
            if profile_name is not None and (selected is None or profile_name not in selected.get("profiles", [])):
                QMessageBox.warning(
                    self, "MO2 profile unavailable",
                    "That profile is no longer present in the verified profile list. Refresh the environment and try again.",
                )
                return

        if getattr(self, "_steam_launch_pending", None) or getattr(self, "_mo2_steam_launch_pending", None):
            QMessageBox.information(
                self, "Steam is starting",
                "Wyrd is already waiting for Steam to become ready. Please wait for that action to finish.",
            )
            return
        steam_result = activate_steam_client()
        if not steam_result.get("ok"):
            message = steam_result.get("message", "Could not open Steam.")
            self._log("Open MO2 blocked: " + message)
            QMessageBox.warning(self, "Steam unavailable", message)
            return
        self._mo2_steam_launch_pending = {
            "instance_name": instance_name,
            "profile_name": profile_name,
            "qt_scale_factor": qt_scale_factor,
            "attempts": 0,
            "ready_streak": 0,
            "last_status": None,
        }
        self._show_launch_loader(
            "Opening MO2…" if instance_name is None else "Opening MO2 instance…",
            "Waiting for Steam to become ready before opening MO2's Instance Manager."
            if instance_name is None else "Waiting for Steam to become ready before opening the selected MO2 instance.",
        )
        if not hasattr(self, "_mo2_steam_wait_timer"):
            self._mo2_steam_wait_timer = QTimer(self)
            self._mo2_steam_wait_timer.setInterval(1000)
            self._mo2_steam_wait_timer.timeout.connect(self._poll_steam_before_mo2_open)
        self._log(
            "Steam client activation requested for Open MO2 "
            f"(bootstrap PID {steam_result.get('pid', 'unknown')}); waiting for Steam UI readiness. "
            + ("MO2 native Instance Manager will be opened." if instance_name is None else f"Instance: {instance_name}.")
        )
        self.progress_label.setText(
            "Opening Steam… waiting for its client and UI helper before opening MO2."
        )
        self._mo2_steam_wait_timer.start()

    def launch_mo2_qt_scaled_test(self) -> None:
        """Launch MO2 once with a temporary Qt scale override."""
        self._log("Starting MO2 Qt scaling test with QT_SCALE_FACTOR=1.25.")
        self.open_mo2_instance(qt_scale_factor=1.25)

    def _poll_steam_before_mo2_open(self) -> None:
        """Wait for Steam readiness, then open MO2 without launching Skyrim."""
        pending = getattr(self, "_mo2_steam_launch_pending", None)
        if not pending:
            if getattr(self, "_mo2_steam_wait_timer", None) is not None:
                self._mo2_steam_wait_timer.stop()
            return

        pending["attempts"] += 1
        status = steam_client_status()
        if not status.get("ok"):
            self._mo2_steam_wait_timer.stop()
            self._mo2_steam_launch_pending = None
            message = status.get("message", "Could not inspect Steam client readiness.")
            self._log("Open MO2 blocked: " + message)
            self._close_launch_loader("Steam status unavailable", message)
            QMessageBox.warning(self, "Steam status unavailable", message)
            self.progress_label.setText("Steam status could not be verified; MO2 was not launched.")
            return

        status_message = status.get("message", "Checking Steam client status.")
        self._update_launch_loader(
            "Opening Steam…",
            f"{status_message} ({pending['attempts']}/120)",
        )
        if status_message != pending["last_status"]:
            self._log("Open MO2: " + status_message)
            pending["last_status"] = status_message

        pending["ready_streak"] = pending["ready_streak"] + 1 if status.get("ready") else 0
        if pending["ready_streak"] >= 2:
            self._mo2_steam_wait_timer.stop()
            self._mo2_steam_launch_pending = None
            instance_name = pending["instance_name"]
            profile_name = pending.get("profile_name")
            qt_scale_factor = pending.get("qt_scale_factor")
            self._log("Steam is ready. Checking Skyrim's Bethesda Installed Path before opening MO2.")
            self.progress_label.setText("Steam is ready; checking Skyrim's registry path…")
            self._close_launch_loader("Steam ready", "Checking Skyrim's registry path.")
            def open_after_mapping(name=instance_name, profile=profile_name, scale=qt_scale_factor):
                try:
                    game = Path(self.game_state.get("game_dir", "")).expanduser()
                    prefix = _steam_prefix_for_game_path(str(game))
                    proton_value = self.proton_combo.currentData()
                    install_value = (
                        (getattr(self, "instance_state", {}) or {}).get("installation", {}) or {}
                    ).get("install")
                    mapping_state, mapping_messages = verify_mo2_game_mapping(
                        game, prefix, str(proton_value) if proton_value else None,
                        install_root=Path(install_value).expanduser() if install_value else None,
                    )
                    for line in mapping_messages:
                        self._log(line)
                    if not mapping_state.get("ok"):
                        detail = mapping_state.get("message", "Unknown game-path verification failure.")
                        self.progress_label.setText("MO2 was not opened: Skyrim game path could not be verified.")
                        QMessageBox.warning(
                            self, "MO2 game path could not be verified",
                            "Wyrd could not safely verify/synchronize Skyrim's game path in MO2. "
                            "No MO2 window was opened.\n\n" + detail,
                        )
                        return
                except Exception as error:
                    self._log("MO2 game-path synchronization failed safely: " + str(error))
                    QMessageBox.warning(self, "MO2 game path could not be verified", str(error))
                    return
                self.ensure_skyrim_registry(
                    on_success=lambda: QTimer.singleShot(
                        0, lambda: self.launch_mo2_gui(instance_name=name, profile_name=profile, qt_scale_factor=scale)
                    )
                )
            QTimer.singleShot(0, open_after_mapping)
            return

        if pending["attempts"] >= 120:
            self._mo2_steam_wait_timer.stop()
            self._mo2_steam_launch_pending = None
            message = (
                "Steam did not become ready within 120 seconds. MO2 was not launched. "
                "Open Steam manually, wait for its Library to finish loading, then retry."
            )
            self._log(message)
            self._close_launch_loader("Steam startup timed out", message)
            QMessageBox.warning(self, "Steam startup timed out", message)
            self.progress_label.setText("Steam startup timed out; MO2 was not launched.")

    def reset_managed_mo2(self) -> None:
        """Remove MO2 program files and all discovered instances, but not Skyrim's prefix or saves."""
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "MO2 is busy", "Wait for the current setup operation to finish before removing MO2.")
            return
        current_removal = getattr(self, "_mo2_removal_worker", None)
        if current_removal is not None and current_removal.isRunning():
            QMessageBox.information(self, "MO2 removal running", "MO2 removal is already in progress.")
            return
        if not self.game_state.get("found"):
            QMessageBox.warning(self, "MO2 removal unavailable", "Skyrim Special Edition must be detected before Wyrd can safely identify its MO2 data.")
            return
        game_path = Path(self.game_state["game_dir"]).expanduser()
        plan = inspect_mo2_removal_plan(game_path)
        if not plan.get("ok"):
            QMessageBox.warning(self, "MO2 removal refused", plan.get("message", "Wyrd could not safely identify MO2 files to remove."))
            return
        targets = plan.get("targets", [])
        installer_targets = plan.get("installer_targets", [])
        if (
            not targets and not installer_targets
            and not plan.get("registry_cleanup_needed")
        ):
            QMessageBox.information(self, "MO2 not found", "No MO2 program, known instances, Wyrd MO2 installer cache or stale MO2 instance registration was found in Skyrim's existing AppID 489830 environment.")
            return
        target_lines = "\n".join(f"  • {path}" for path in targets) or "  • No MO2 program/instance folders found"
        installer_lines = "\n".join(f"  • {path}" for path in installer_targets)
        retained = plan.get("retained_custom_storage", [])
        retained_lines = "\n".join(
            f"  • {item['instance']} — {item['category']}: {item['path']}"
            for item in retained
        )
        storage_note = (
            "\n\nCUSTOM STORAGE LEFT IN PLACE (outside the dedicated MO2 folders):\n" + retained_lines
            if retained_lines else
            "\n\nNo external custom storage paths were detected."
        )
        installer_note = "\n\nWyrd MO2 installer cache to remove:\n" + installer_lines if installer_lines else ""
        registry_note = (
            "\n\nStale MO2 current-instance reference to clear: "
            + str(plan.get("current_instance_reference") or "(none)")
            if plan.get("registry_cleanup_needed") else ""
        )
        answer = QMessageBox.warning(
            self, "Remove MO2 Completely?",
            "This removes the MO2 program and all discovered MO2 instance folders in Skyrim's existing AppID 489830 prefix, including profiles, mods, downloads, overwrite and cache data stored inside those folders.\n\n"
            f"Instances found: {plan.get('instance_count', 0)}\n"
            "MO2 folders to remove:\n" + target_lines + installer_note + registry_note + storage_note + "\n\n"
            "MO2 and Skyrim must be closed. Steam may remain open.\n\n"
            "NEVER DELETED: Skyrim's Steam compatdata/489830 prefix itself, Skyrim game files, saves, Proton runtime files, or data outside the listed MO2 folders.\n\n"
            "This operation cannot be undone. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        proton_value = self.proton_combo.currentData()
        if not proton_value:
            QMessageBox.warning(
                self, "MO2 removal unavailable",
                "Select a valid Proton runtime before Wyrd can clear MO2's stale instance registration.",
            )
            return
        self._log("Starting complete MO2 removal after explicit confirmation.")
        self._set_interaction_locked(True, "Removing MO2 program and instance data.")
        self._show_launch_loader(
            "Removing MO2…",
            "Removing the MO2 program and discovered instance data. Skyrim's prefix and saves are being preserved.",
        )
        worker = _Mo2RemovalWorker(game_path, Path(proton_value))
        self._mo2_removal_worker = worker
        worker.completed.connect(self._on_mo2_removal_completed)
        worker.start()

    def _on_mo2_removal_completed(self, result: dict) -> None:
        self._set_interaction_locked(False)
        self._close_launch_loader(
            "MO2 removed" if result.get("ok") else "MO2 removal stopped",
            result.get("message", "MO2 removal finished."),
        )
        self._log(result.get("message", "MO2 removal completed."))
        if result.get("ok"):
            settings_result = reset_wyrd_settings()
            if settings_result.get("ok"):
                self._saved_settings = {"first_run_completed": False}
                self._saved_game_path = None
                self._restoring_selection = True
                self.proton_combo.blockSignals(True)
                if self.proton_combo.count():
                    self.proton_combo.setCurrentIndex(0)
                self.proton_combo.blockSignals(False)
                self.mo2_library_widget.preferred_instance_id = ""
                self._saved_settings["first_run_completed"] = False
                self._log("MO2 program and instances removed; Wyrd preferences reset.")
                self.progress_label.setText("MO2 removed. Wyrd preferences reset.")
                message = result.get("message", "MO2 was removed.")
                if result.get("retained_custom_storage"):
                    message += "\n\nCustom storage outside MO2's dedicated folders was preserved. Review the removal confirmation for its locations if you also want to delete it manually."
                QMessageBox.information(
                    self, "MO2 Removed",
                    message + "\n\nWyrd preferences were also reset. Skyrim's AppID 489830 prefix and saves were preserved.",
                )
            else:
                self._log("MO2 removed, but Wyrd settings could not be reset: " + settings_result.get("message", "Unknown error"))
                QMessageBox.warning(
                    self, "MO2 removed; settings reset incomplete",
                    result.get("message", "MO2 was removed.") + "\n\nWyrd preferences could not be reset: "
                    + settings_result.get("message", "Unknown error"),
                )
            self._restoring_selection = False
        else:
            details = result.get("message", "MO2 removal failed safely.")
            remaining = result.get("remaining_instances", [])
            if remaining:
                details += "\n\nRemaining MO2 data:\n" + "\n".join(remaining)
            QMessageBox.warning(self, "MO2 removal incomplete", details)
        self.refresh_all()
        self._update_active_instance_from_scan()


    def open_mo2_installation_folder(self) -> None:
        """Open the verified MO2 program directory in the desktop file manager."""
        game_value = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_value:
            QMessageBox.information(
                self, "MO2 installation unavailable",
                "Skyrim Special Edition must be detected before Wyrd can locate its MO2 installation.",
            )
            return
        game = Path(game_value).expanduser()
        try:
            state = inspect_skyrim_prefix_mo2_installation(game)
            if not state.get("installed"):
                external_state = inspect_external_skyrim_prefix_mo2_installation(game)
                if external_state.get("installed"):
                    state = external_state
            install_value = state.get("install")
            if not state.get("installed") or not install_value:
                raise OSError(
                    state.get("message", "No verified MO2 installation directory was found.")
                )
            install = Path(install_value).expanduser()
            if install.is_symlink() or not install.is_dir():
                raise OSError("The verified MO2 installation folder is missing or unsafe.")
            resolved = install.resolve(strict=True)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(resolved))):
                raise OSError("The desktop environment could not open the MO2 installation folder.")
            self._log("Opened MO2 installation folder: " + str(resolved))
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(
                self, "Could not open MO2 installation folder", str(error)
            )
            self._log("Could not open MO2 installation folder: " + str(error))


    def check_mo2_installation(self) -> None:
        """Show a read-only inventory of Skyrim prefix, MO2 files and instances."""
        lines = []
        game_value = self.game_state.get("game_dir") if self.game_state.get("found") else None
        if not game_value:
            lines.append("Skyrim game: NOT DETECTED")
            prefix = None
        else:
            game = Path(game_value).expanduser()
            lines.append(f"Skyrim game: {'OK' if game.is_dir() else 'MISSING'}")
            lines.append(f"Game path: {game}")
            try:
                state = inspect_skyrim_prefix_mo2_installation(game)
            except Exception as error:
                state = {"installed": False, "message": str(error)}
            prefix_value = state.get("prefix")
            prefix = Path(prefix_value).expanduser() if prefix_value else None
            if prefix is None:
                try:
                    prefix = steam_compat_prefix(_steam_root_for_game(game, Path.home()))
                except Exception as error:
                    lines.append(f"Steam prefix: UNKNOWN ({error})")
            if prefix is not None:
                pfx = prefix / "pfx"
                drive_c = pfx / "drive_c"
                lines.append(f"Skyrim compatdata prefix: {'EXISTS' if prefix.is_dir() else 'MISSING'}")
                lines.append(f"Prefix initialized (pfx/drive_c): {'YES' if drive_c.is_dir() else 'NO'}")
                lines.append(f"Prefix path: {prefix}")
                install = prefix / "pfx/drive_c/Modding/MO2"
                executable = install / "ModOrganizer.exe"
                marker = install / ".wyrd-managed.json"
                lines.append(f"MO2 install directory: {'EXISTS' if install.is_dir() else 'MISSING'}")
                lines.append(f"ModOrganizer.exe: {'EXISTS' if executable.is_file() and not executable.is_symlink() else 'MISSING'}")
                lines.append(f"Wyrd ownership marker: {'EXISTS' if marker.is_file() and not marker.is_symlink() else 'MISSING'}")
                try:
                    from steam_mo2_discovery import inspect_any_skyrim_prefix_mo2_instances
                    inventory = inspect_any_skyrim_prefix_mo2_instances(game)
                    instances = inventory.get("instances", []) if inventory.get("ok") else []
                    skyrim_instances = inventory.get("skyrim_instances", []) if inventory.get("ok") else []
                    lines.append(f"MO2 instance folders found: {len(instances)}")
                    lines.append(f"Skyrim SE instances found: {len(skyrim_instances)}")
                    for item in instances:
                        lines.append(f"  • {item.get('name', 'Unnamed')} — {item.get('path') or item.get('instance_path') or 'path unknown'}")
                    if not inventory.get("ok"):
                        lines.append("Instance scan: " + inventory.get("message", "unavailable"))
                except Exception as error:
                    lines.append(f"MO2 instance scan: ERROR ({error})")

        QMessageBox.information(self, "MO2 installation check", "\n".join(lines))


    def launch_mo2_gui(
        self, instance_name: str | None = None, profile_name: str | None = None,
        qt_scale_factor: float | None = None,
    ) -> None:
        """Open MO2's native Instance Manager or a requested instance/profile directly."""
        active_session = (
            getattr(self, "_mo2_session_timer", None) is not None
            and self._mo2_session_timer.isActive()
        )
        # A successful process scan is authoritative for whether MO2 is
        # currently open. Do not require _mo2_session_seen or a polling grace
        # count: both caused a closed/undetected MO2 window to leave a stale
        # active timer that blocked every subsequent Open MO2 request.
        if active_session:
            previous_prefix = getattr(self, "_mo2_session_prefix", None)
            if previous_prefix is None:
                self._mo2_session_timer.stop()
                active_session = False
                self._log("Cleared MO2 session with no registered prefix before reopening.")
            else:
                current = detect_mo2_processes(previous_prefix)
                if current.get("ok") and not current.get("processes"):
                    self._mo2_session_timer.stop()
                    self._mo2_session_prefix = None
                    self._mo2_session_seen = False
                    self._mo2_session_polls = 0
                    self._mo2_session_loader_active = False
                    self._mo2_session_launch_token = None
                    self._mo2_session_wrapper_pid = None
                    self._log("No live MO2 process found in Skyrim's prefix; cleared stale session before reopening.")
                    active_session = False
                elif not current.get("ok"):
                    detail = str(current.get("message") or "process scan failed")
                    self._log("Could not verify MO2 process state before reopening: " + detail)
                    QMessageBox.warning(
                        self, "Cannot verify MO2 process state",
                        "Wyrd could not inspect the MO2 process table, so it cannot safely "
                        "decide whether another MO2 launch is already running.\n\n" + detail,
                    )
                    return
        if active_session:
            QMessageBox.information(
                self, "MO2 already opening",
                "Wyrd is already opening or monitoring an MO2 window in Skyrim's prefix.",
            )
            return
        existing_loader = getattr(self, "_launch_progress_dialog", None)
        if existing_loader is not None and existing_loader.isVisible():
            QMessageBox.information(
                self, "Another launch is in progress",
                "Wait for the current launch to finish before opening another MO2 window.",
            )
            return
        try:
            installation = self.instance_state.get("installation", {}) or {}
            executable_value = (
                self.mo2_state.get("executable")
                or installation.get("executable")
            )
            executable = Path(executable_value or "").expanduser()
            game_path = Path(self.game_state.get("game_dir", "")).expanduser()
            prefix = _steam_prefix_for_game_path(str(game_path)) if game_path else None
            proton_value = self.proton_combo.currentData()
            if not executable_value or executable.is_symlink() or not executable.is_file():
                raise RuntimeError("No verified ModOrganizer.exe was found. Instances can be inspected, but MO2 cannot be launched.")
            if installation.get("installed") and not self.mo2_state.get("installed"):
                try:
                    executable.resolve(strict=True).relative_to(
                        Path(installation.get("install", "")).resolve(strict=True)
                    )
                except (OSError, ValueError, RuntimeError):
                    raise RuntimeError("The discovered external MO2 executable is outside its verified installation directory.")
            if not game_path.is_dir() or game_path.is_symlink() or prefix is None:
                raise RuntimeError("Skyrim's existing Steam compatdata prefix could not be resolved.")
            if not proton_value:
                raise RuntimeError("Select a valid Proton runtime before launching MO2.")
            proton = Path(proton_value).expanduser()
            if proton.is_symlink() or not (proton / "proton").is_file():
                raise RuntimeError("The selected Proton runtime is no longer valid.")
            steam_root = _steam_root_for_game(game_path, Path.home())
            if not steam_root:
                raise RuntimeError("Could not identify the Steam library containing Skyrim.")
            env = _runtime_environment(proton, Path(steam_root), prefix)
            if qt_scale_factor is not None:
                if not isinstance(qt_scale_factor, (int, float)) or not 1.0 <= float(qt_scale_factor) <= 2.0:
                    raise ValueError("MO2 Qt scale factor must be between 1.0 and 2.0.")
                env["QT_SCALE_FACTOR"] = str(float(qt_scale_factor))
            launch_token = uuid.uuid4().hex
            env.update({
                "SteamAppId": APP_ID,
                "SteamGameId": APP_ID,
                "STEAM_COMPAT_APP_ID": APP_ID,
                "STEAM_COMPAT_DATA_PATH": str(prefix.resolve()),
                # Experimental: use Proton/Wine's native no-window-manager-
                # decoration mode for this MO2 session. Proton reads this at
                # startup; it may affect every Wine window in the shared prefix,
                # not only Pandora. Keep the KWin watcher as the Pandora-only
                # fallback/observer until the user verifies the result.
                "PROTON_NO_WM_DECORATION": "1",
                "WINE_NO_WM_DECORATION": "1",
                "WYRD_LAUNCHED": "1",
                "WYRD_LAUNCH_ID": launch_token,
            })
            mo2_scan = detect_mo2_processes(prefix)
            if not mo2_scan.get("ok"):
                raise RuntimeError(
                    mo2_scan.get("message", "Could not verify whether MO2 is already running.")
                )
            if mo2_scan.get("processes"):
                raise RuntimeError(
                    "Close the existing MO2 window for Skyrim's AppID 489830 before opening a Wyrd-managed virtual session. "
                    "A running MO2 process cannot be moved into the private mount namespace."
                )
            open_instance_picker = instance_name is None
            selected_instance = None
            if open_instance_picker:
                # Header-level Open MO2 opens MO2's native Instance Manager.
                # This remains available even when Wyrd has no discovered instances.
                mo2_args = ["--pick"]
            else:
                # Resolve the exact scanned instance. A portable instance lives
                # beside ModOrganizer.exe; passing its folder name to --instance
                # makes MO2 look for a global instance under AppData/Local and
                # produces the "Instance ... not found" error.
                inventory = self.instance_state.get("skyrim_instances", [])
                selected_instance = next(
                    (item for item in inventory if str(item.get("name") or "") == instance_name),
                    None,
                )
                if selected_instance is None:
                    raise RuntimeError("That MO2 instance is no longer in the current discovery results.")
                if profile_name is not None:
                    if profile_name not in selected_instance.get("profiles", []):
                        raise RuntimeError("That MO2 profile is no longer in the verified profile list.")
                    _persist_mo2_selected_profile(selected_instance, profile_name, prefix)

                if selected_instance.get("is_portable"):
                    # MO2's CLI --instance option only addresses global
                    # instances. There is no portable-name argument; use the
                    # supported picker so selecting Portable and pressing Next
                    # follows MO2's own portable-instance launch path.
                    open_instance_picker = True
                    mo2_args = ["--pick"]
                else:
                    mo2_args = ["--instance", instance_name]
                    if profile_name is not None:
                        mo2_args.extend(["--profile", profile_name])

            # Preserve Skyrim's established AppID 489830 Proton context.
            diagnostics = managed_paths()["root"] / "logs" / "skyrim-launch.log"
            diagnostics.parent.mkdir(parents=True, exist_ok=True)
            with diagnostics.open("a", encoding="utf-8") as log:
                log.write("\n=== Wyrd Open MO2 session (Steam AppID 489830) ===\n")
                log.write(f"runtime: {proton}\nprefix: {prefix}\nlaunch_id: {launch_token}\n")
                log.write("PROTON_NO_WM_DECORATION=1; WINE_NO_WM_DECORATION=1 (experimental; inherited by Wine tools in this session)\n")
                log.write(f"instance: {instance_name or '<native instance manager>'}\n")
                log.write("monitoring: session RSS, process/thread count, CPU, winedbg count, host RAM and swap\n")
                command = [str(proton / "proton"), "run", str(executable), *mo2_args]
                virtual = create_skse_virtual_session(
                    game_path, Path.home(), command, executable.parent, prefix,
                )
                skse_disabled = bool(virtual.get("disabled"))
                if skse_disabled:
                    virtual = create_base_only_virtual_session(
                        game_path, Path.home(), command, executable.parent, prefix,
                    )
                if skse_disabled:
                    log.write("virtual_skse: disabled by user; creating base-only session overlay\n")
                else:
                    log.write(
                        "virtual_skse_layer: "
                        + json.dumps({
                            "layer_id": virtual["layer"]["layer_id"],
                            "file_count": virtual["layer"]["file_count"],
                            "required_file_count": virtual["layer"]["required_file_count"],
                            "loader_sha256": virtual["layer"]["loader_sha256"],
                            "runtime": virtual["layer"]["runtime"],
                            "skse_version": virtual["layer"]["skse_version"],
                            "path": str(virtual["layer"]["path"]),
                        })
                        + "\n"
                    )
                log.write("virtual_session_config: " + str(virtual["session"]["config_path"]) + "\n")
                log.flush()
                process = start_virtual_deployment_session(
                    virtual["session"]["config_path"],
                    env,
                    working_directory=executable.parent,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
                wrapper_kind = "virtual-deployment supervisor"
                log.write(f"wrapper_pid: {process.pid}\n")
                log.write(f"wrapper_kind: {wrapper_kind}\n")
                log.flush()
            self._mo2_session_prefix = prefix
            # The native Proton no-decoration experiment is active for this
            # session. Do not also apply KWin geometry changes: that would
            # contaminate the test and could clip Pandora's client controls.
            self._log("Pandora KWin decoration watcher paused for PROTON_NO_WM_DECORATION experiment.")
            self._mo2_session_seen = False
            self._mo2_session_polls = 0
            self._mo2_session_launch_token = launch_token
            self._mo2_session_wrapper_pid = process.pid
            self._mo2_session_log_path = diagnostics
            self._mo2_session_last_log = 0.0
            self._mo2_session_peak_rss = 0
            self._mo2_session_peak_processes = 0
            self._mo2_session_warned = set()
            self._mo2_session_loader_active = True
            self._show_launch_loader(
                "Opening MO2…",
                (
                    ("Opening MO2's Instance Manager in a fresh base-only OverlayFS session without SKSE. Select Portable and click Next."
                     if skse_disabled else
                     "Opening MO2's Instance Manager in a fresh SKSE OverlayFS session. Select Portable and click Next.")
                    if open_instance_picker and instance_name is not None
                    else ("Opening MO2's native Instance Manager in a fresh base-only OverlayFS session without SKSE. Waiting for Mod Organizer to appear."
                          if skse_disabled else
                          "Opening MO2's native Instance Manager in a fresh SKSE OverlayFS session. Waiting for Mod Organizer to appear.")
                    if open_instance_picker
                    else (f"Starting MO2 instance '{instance_name}' in a fresh base-only OverlayFS session without SKSE. Waiting for Mod Organizer to appear."
                          if skse_disabled else
                          f"Starting MO2 instance '{instance_name}' in a fresh SKSE OverlayFS session. Waiting for Mod Organizer to appear.")
                ),
            )
            self._mo2_session_timer.start()
            self._log(
                (
                    (
                        f"MO2 portable instance picker opened (PID {process.pid}); "
                        if instance_name is not None
                        else f"MO2 Instance Manager opened (PID {process.pid}); "
                    )
                    if open_instance_picker
                    else f"MO2 instance '{instance_name}' opened directly (PID {process.pid}); "
                ) + "resource monitoring active."
            )
            self.progress_label.setText(
                (
                    "Opening MO2 portable instance picker…"
                    if open_instance_picker and instance_name is not None
                    else "Opening MO2 Instance Manager…"
                    if open_instance_picker
                    else f"Opening MO2 mod list for {instance_name}…"
                )
            )
        except Exception as error:
            if getattr(self, "_mo2_session_loader_active", False):
                self._mo2_session_loader_active = False
                self._close_launch_loader("MO2 launch failed", str(error))
            self._log(f"MO2 mod-list launch failed: {error}")
            QMessageBox.warning(self, "Open MO2 Mod List", str(error))


    def _poll_mo2_session(self) -> None:
        """Refresh MO2 instances and profiles after the launched MO2 process exits."""
        prefix = getattr(self, "_mo2_session_prefix", None)
        if prefix is None:
            self._mo2_session_timer.stop()
            return

        self._mo2_session_polls += 1
        token = getattr(self, "_mo2_session_launch_token", None)
        if token:
            snapshot = snapshot_wyrd_session(token, getattr(self, "_mo2_session_wrapper_pid", None))
            if snapshot.get("ok"):
                rss = snapshot["rss_bytes"]
                count = snapshot["process_count"]
                self._mo2_session_peak_rss = max(getattr(self, "_mo2_session_peak_rss", 0), rss)
                self._mo2_session_peak_processes = max(getattr(self, "_mo2_session_peak_processes", 0), count)
                thresholds = ((2 * 1024**3, "2 GiB"), (4 * 1024**3, "4 GiB"))
                warned = getattr(self, "_mo2_session_warned", set())
                for threshold, label in thresholds:
                    if rss >= threshold and label not in warned:
                        warned.add(label)
                        self._log(f"MO2 resource warning: Wyrd session RSS reached {label}.")
                if snapshot["winedbg_count"] >= 8 and "winedbg" not in warned:
                    warned.add("winedbg")
                    self._log(f"MO2 resource warning: {snapshot['winedbg_count']} winedbg processes detected.")
                self._mo2_session_warned = warned
                now = time.monotonic()
                if now - getattr(self, "_mo2_session_last_log", 0.0) >= 10:
                    self._mo2_session_last_log = now
                    try:
                        mem = {}
                        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                            key, _, value = line.partition(":")
                            parts = value.split()
                            if parts and parts[0].isdigit():
                                mem[key] = int(parts[0]) * 1024
                        with self._mo2_session_log_path.open("a", encoding="utf-8") as log:
                            log.write(
                                f"RESOURCE sample: session_rss={rss} process_count={count} "
                                f"thread_count={snapshot['thread_count']} cpu_ticks={snapshot['cpu_ticks']} "
                                f"winedbg_count={snapshot['winedbg_count']} "
                                f"host_mem_available={mem.get('MemAvailable', 0)} "
                                f"swap_free={mem.get('SwapFree', 0)}\n"
                            )
                            for item in snapshot["processes"][:8]:
                                log.write(
                                    f"  PID={item['pid']} PPID={item['ppid']} RSS={item['rss_bytes']} "
                                    f"threads={item['threads']} state={item['state']} name={item['name']}\n"
                                )
                    except (OSError, AttributeError):
                        pass
        scan = detect_mo2_processes(prefix)
        if scan.get("ok") and scan.get("processes"):
            if not self._mo2_session_seen:
                self._mo2_session_seen = True
                processes = scan.get("processes", [])
                pids = ", ".join(str(item.get("pid")) for item in processes)
                self._log(
                    "MO2 process detected in Skyrim's Steam prefix"
                    + (f" (PID {pids})" if pids else "")
                    + "; monitoring until it closes."
                )
                self.progress_label.setText("MO2 is open. Wyrd will refresh instances and profiles when it closes.")
                if getattr(self, "_mo2_session_loader_active", False):
                    self._mo2_session_loader_active = False
                    self._close_launch_loader(
                        "MO2 opened",
                        "Mod Organizer is running in Skyrim's existing Proton prefix."
                        + (f" Detected PID(s): {pids}." if pids else ""),
                    )
            return

        if not self._mo2_session_seen:
            if (
                getattr(self, "_mo2_session_loader_active", False)
                and self._mo2_session_polls % 3 == 0
            ):
                self._update_launch_loader(
                    "Opening MO2…",
                    f"Waiting for Mod Organizer in Skyrim's Proton prefix "
                    f"({self._mo2_session_polls}/80 checks).",
                )
            # Proton may take a few seconds to start Wine/MO2. Stop after a
            # bounded startup window rather than silently polling forever.
            if self._mo2_session_polls >= 80:
                self._mo2_session_timer.stop()
                self._mo2_session_prefix = None
                message = (
                    "MO2 did not appear in Skyrim's existing Proton prefix within 120 seconds. "
                    "No automatic inventory refresh was triggered."
                )
                self._log(message)
                if getattr(self, "_mo2_session_loader_active", False):
                    self._mo2_session_loader_active = False
                    self._close_launch_loader("MO2 startup not detected", message + " Check the MO2 launch log.")
                self.progress_label.setText("MO2 startup was not detected. Check the MO2 launch log.")
            return

        self._mo2_session_timer.stop()
        self._mo2_session_prefix = None
        self._mo2_session_seen = False
        self._log("MO2 has closed. Refreshing Skyrim instances and profiles…")
        self.progress_label.setText("MO2 closed. Refreshing instances and profiles…")
        self.refresh_all()

    def install_mo2(self, *, confirm: bool = True) -> None:
        if self.worker and self.worker.isRunning():
            return
        if not self.game_state.get("found"):
            QMessageBox.warning(self, "Wyrd setup", "Skyrim Special Edition was not detected.")
            return
        proton_path = self.proton_combo.currentData()
        if not proton_path:
            QMessageBox.warning(self, "Wyrd setup", "No compatible Proton build is selected.")
            return
        game_path = Path(self.game_state["game_dir"])
        state = inspect_skyrim_prefix_mo2_installation(game_path)
        if not state.get("installed"):
            state = inspect_external_skyrim_prefix_mo2_installation(game_path)
        if state.get("installed"):
            self._log("MO2 installation already exists in Skyrim's Steam prefix; refreshing detection.")
            self.refresh_all()
            return
        occupied_target = Path(state["install"]).expanduser() if state.get("install") else None
        if occupied_target is not None and (occupied_target.exists() or occupied_target.is_symlink()):
            self._log(f"MO2 installation target is occupied; refusing to overwrite: {occupied_target}")
            QMessageBox.warning(
                self, "MO2 installation target is occupied",
                state.get("message") or (
                    f"The MO2 target already exists but is not a verified Wyrd installation:\n{occupied_target}\n\n"
                    "Wyrd will leave it untouched. Inspect or connect the existing installation instead."
                ),
            )
            self.refresh_all()
            return
        if confirm:
            answer = QMessageBox.question(
                self, "Install Mod Organizer 2",
                "Install official MO2 inside Skyrim's existing Steam compatdata prefix? "
                "The prefix must already be initialized by launching Skyrim through Steam. "
                "Wyrd will not reset the prefix or overwrite an unowned MO2 directory. "
                "Normal Proton/MO2 runtime files may be written there. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.worker = SteamPrefixInstallWorker(str(proton_path), self.game_state["game_dir"])
        self.worker.progress.connect(self._on_install_progress)
        self.worker.completed.connect(self._on_install_completed)
        self.mo2_library_widget.open_mo2_button.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self.proton_combo.setEnabled(False)
        self.progress.setValue(0)
        self.progress_label.setText("Starting MO2 installation…")
        self._show_launch_loader(
            "Preparing MO2 installer",
            "Wyrd is preparing the official installer in Skyrim's existing Proton prefix. "
            "This can take a little while.",
        )
        self._log("Starting MO2 installation in Skyrim's Steam prefix.")
        self.worker.start()


    def _on_install_progress(self, value: int, message: str) -> None:
        self.progress.setValue(value)
        self.progress_label.setText(message)
        if value < 40:
            title = "Preparing MO2 installer"
        elif value < 45:
            title = "Starting MO2 installer"
        elif value < 100:
            title = "MO2 installer running"
        else:
            title = "Verifying MO2 installation"
        self._update_launch_loader(title, message)
        dialog = getattr(self, "_launch_progress_dialog", None)
        if dialog is not None:
            if 5 <= value <= 35:
                # The worker reports real download progress only while bytes
                # are being transferred. Show a determinate bar for this phase.
                dialog.setRange(0, 100)
                dialog.setValue(value)
                dialog.setLabelText(self._launch_loader_label(message))
            else:
                # Download is complete; return to an indeterminate wait while
                # Proton starts and the user completes the interactive wizard.
                dialog.setRange(0, 0)
        self._log(message)


    def _on_install_completed(self, result: dict) -> None:
        if result.get("ok"):
            # The worker result is not the final trust boundary: re-open the
            # installed target and validate both ModOrganizer.exe and the
            # Wyrd ownership marker before reporting success to the user.
            game_dir = self.game_state.get("game_dir")
            verified = (
                inspect_skyrim_prefix_mo2_installation(Path(game_dir))
                if game_dir else {"installed": False, "message": "Skyrim game path is unavailable."}
            )
            if not verified.get("installed"):
                result = {
                    "ok": False,
                    "message": "MO2 installer returned success, but post-install ownership/executable verification failed: "
                               + verified.get("message", "installation could not be verified."),
                }
        if result.get("ok"):
            self._close_launch_loader(
                "MO2 installed",
                "The installer has closed and Wyrd verified ModOrganizer.exe and its ownership marker.",
            )
            self.progress.setValue(100)
            self.progress_label.setText("MO2 installed and verified.")
            self._log(result.get("message", "MO2 setup completed."))
            QMessageBox.information(
                self, "MO2 installed",
                result.get("message", "MO2 is ready.")
                + "\n\nContinue by creating or connecting an MO2 instance.",
            )
        else:
            self._close_launch_loader(
                "MO2 installation stopped",
                result.get("message", "Wyrd could not verify the MO2 installation."),
            )
            self.progress_label.setText("Setup stopped. Review the log for details.")
            self._log("MO2 setup failed: " + result.get("message", "Unknown error"))
            QMessageBox.warning(self, "Wyrd setup failed", result.get("message", "MO2 setup failed."))
        self.refresh_button.setEnabled(True)
        self.refresh_all()
