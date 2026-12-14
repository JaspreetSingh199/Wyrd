"""Qt workflow for verifying and running supported tools through MO2."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtWidgets import QMessageBox, QTableWidgetItem

from mo2_tool_integration import (
    detect_mo2_tool_processes, inspect_mo2_tool_entries, launch_mo2_tool,
)
from process_monitor import detect_mo2_processes, launch_process_status


class Mo2ToolWorkflowMixin:
    """Keep generator execution separate from Skyrim's game-launch session."""

    def _selected_mo2_tools_instance(self) -> dict | None:
        combo = getattr(self, "mo2_tools_instance_combo", None)
        if combo is None or combo.currentData() is None:
            return None
        selected_path = str(combo.currentData())
        return next(
            (
                dict(item) for item in self.instance_state.get("skyrim_instances", [])
                if str(item.get("path") or "") == selected_path
            ),
            None,
        )

    def _mo2_tool_paths(self) -> tuple[Path | None, Path | None, Path | None, Path | None]:
        game_text = str(self.game_state.get("game_dir") or "")
        prefix_text = str(getattr(self.mo2_library_widget, "prefix_path", "") or "")
        install_text = str(getattr(self.mo2_library_widget, "install_path", "") or "")
        proton_text = str(self.proton_combo.currentData() or "")
        return tuple(
            Path(value).expanduser() if value else None
            for value in (prefix_text, install_text, game_text, proton_text)
        )

    def _refresh_mo2_tool_instance_picker(self) -> None:
        combo = getattr(self, "mo2_tools_instance_combo", None)
        if combo is None:
            return
        previous = combo.currentData()
        instances = list(self.instance_state.get("skyrim_instances", []))
        combo.blockSignals(True)
        combo.clear()
        for item in instances:
            name = str(item.get("name") or "Unnamed instance")
            profile = str(item.get("selected_profile") or "No verified profile")
            combo.addItem(f"{name}  ·  {profile}", str(item.get("path") or ""))
        if previous:
            index = combo.findData(previous)
            if index >= 0:
                combo.setCurrentIndex(index)
        combo.setEnabled(bool(instances))
        combo.blockSignals(False)
        self._update_mo2_tool_profile_label()
        self.refresh_mo2_tool_inventory()

    def _update_mo2_tool_profile_label(self) -> None:
        label = getattr(self, "mo2_tools_profile_label", None)
        if label is None:
            return
        instance = self._selected_mo2_tools_instance()
        if not instance:
            label.setText("No Skyrim MO2 instance selected.")
            return
        profile = instance.get("selected_profile") or "Not verified"
        label.setText(
            f"Selected profile: {profile}  ·  "
            f"{'verified' if instance.get('selected_profile_status') == 'verified' else 'not verified'}"
        )

    def refresh_mo2_tool_inventory(self) -> None:
        table = getattr(self, "mo2_tool_entries_table", None)
        if table is None:
            return
        table.setRowCount(0)
        self._update_mo2_tool_profile_label()
        instance = self._selected_mo2_tools_instance()
        if not instance:
            self.mo2_tools_context_status.setText(
                "Detect Skyrim and MO2, then select a discovered Skyrim instance."
            )
            self._set_mo2_tool_card_status([])
            return
        prefix, install, game, proton = self._mo2_tool_paths()
        missing = [
            name for name, value in (
                ("Skyrim prefix", prefix), ("MO2 installation", install),
                ("Skyrim directory", game), ("Proton runtime", proton),
            ) if value is None
        ]
        if missing:
            self.mo2_tools_context_status.setText(
                "Cannot verify tools: " + ", ".join(missing) + " is unavailable."
            )
            self._set_mo2_tool_card_status([])
            return
        result = inspect_mo2_tool_entries(instance, prefix, install, game)
        self._mo2_tool_inventory = result if result.get("ok") else None
        if not result.get("ok"):
            self.mo2_tools_context_status.setText(result.get("message", "MO2 tool verification failed."))
            self._set_mo2_tool_card_status([])
            return
        entries = result.get("entries", [])
        self.mo2_tools_context_status.setText(
            f"{result.get('message', '')}  MO2 settings were read only; nothing was changed."
        )
        self._set_mo2_tool_card_status(entries)
        active_session = bool(
            getattr(self, "_mo2_tool_session", None)
            and self._mo2_tool_session.get("state") in {"launching", "running"}
        )
        for entry in entries:
            row = table.rowCount()
            table.insertRow(row)
            tool_item = QTableWidgetItem(entry.get("tool_name", "Generator"))
            title_item = QTableWidgetItem(entry.get("title", ""))
            binary_item = QTableWidgetItem(Path(entry.get("binary", "")).name)
            binary_item.setToolTip(str(entry.get("binary", "")))
            warnings = "; ".join(entry.get("warnings") or [])
            state_text = entry.get("verification", "Unverified")
            if entry.get("reason"):
                state_text += " · " + entry["reason"]
            elif warnings:
                state_text += " · " + warnings
            state_item = QTableWidgetItem(state_text)
            state_item.setToolTip(
                (entry.get("reason") or "") +
                ("\n\n" + warnings if warnings else "") +
                ("\n\nRegistered binary: " + str(entry.get("binary", "")))
            )
            for column, item in enumerate((tool_item, title_item, binary_item, state_item)):
                table.setItem(row, column, item)
            run_button = self._make_mo2_tool_run_button(entry, disabled=active_session)
            table.setCellWidget(row, 4, run_button)
            table.setRowHeight(row, 42)
        if not entries:
            self.mo2_tools_context_status.setText(
                "No supported entries found. Register Pandora, BodySlide, Outfit Studio, TexGen or DynDOLOD "
                "in MO2's Executables editor, then refresh this page."
            )
        self._set_mo2_tool_controls_enabled(not active_session)

    def _set_mo2_tool_card_status(self, entries: list[dict]) -> None:
        cards = {
            "pandora": self.mo2_tool_pandora_state,
            "bodyslide": self.mo2_tool_bodyslide_state,
            "outfit_studio": self.mo2_tool_bodyslide_state,
            "texgen": self.mo2_tool_dyndolod_state,
            "dyndolod": self.mo2_tool_dyndolod_state,
        }
        counts: dict[str, list[dict]] = {key: [] for key in cards}
        for entry in entries:
            key = entry.get("tool_id")
            if key in counts:
                counts[key].append(entry)
        self.mo2_tool_pandora_state.setText(self._tool_count_text(counts["pandora"]))
        self.mo2_tool_bodyslide_state.setText(
            self._tool_count_text(counts["bodyslide"] + counts["outfit_studio"])
        )
        self.mo2_tool_dyndolod_state.setText(
            self._tool_count_text(counts["texgen"] + counts["dyndolod"])
        )

    @staticmethod
    def _tool_count_text(entries: list[dict]) -> str:
        if not entries:
            return "No matching MO2 executable registered"
        ready = sum(bool(item.get("run_allowed")) for item in entries)
        return f"{ready}/{len(entries)} executable(s) verified and ready"

    def _make_mo2_tool_run_button(self, entry: dict, disabled: bool = False):
        from PySide6.QtWidgets import QPushButton
        button = QPushButton("Run")
        button.setObjectName("secondaryAction" if not entry.get("run_allowed") else "primaryAction")
        button.setMinimumWidth(76)
        button.setEnabled(bool(entry.get("run_allowed")) and not disabled)
        tooltip = (
            "Run this registered executable through MO2's Run command and USVFS."
            if entry.get("run_allowed") else entry.get("reason") or "This entry is not verified."
        )
        warnings = "; ".join(entry.get("warnings") or [])
        if entry.get("run_allowed") and warnings:
            tooltip += "\n\nReview: " + warnings
        button.setToolTip(tooltip)
        button.setProperty("mo2ToolRunnable", bool(entry.get("run_allowed")))
        button.clicked.connect(
            lambda _checked=False, selected=dict(entry): self.run_mo2_tool_entry(selected)
        )
        return button

    def open_selected_mo2_tools_instance(self) -> None:
        instance = self._selected_mo2_tools_instance()
        if not instance:
            QMessageBox.information(self, "MO2 Tools", "Select a discovered Skyrim MO2 instance first.")
            return
        self.launch_mo2_gui(
            instance_name=str(instance.get("name") or ""),
            profile_name=instance.get("selected_profile") or None,
        )

    def run_mo2_tool_entry(self, entry: dict) -> None:
        current = getattr(self, "_mo2_tool_session", None)
        if current and current.get("state") in {"launching", "running"}:
            QMessageBox.information(
                self, "MO2 tool already running",
                "Wait for the current generator process to exit before starting another tool.",
            )
            return
        instance = self._selected_mo2_tools_instance()
        if not instance:
            QMessageBox.warning(self, "MO2 Tools", "The selected MO2 instance is no longer available.")
            return
        prefix, install, game, proton = self._mo2_tool_paths()
        if None in (prefix, install, game, proton):
            QMessageBox.warning(
                self, "MO2 Tools", "The selected MO2, Skyrim or Proton environment is incomplete. Refresh detection."
            )
            return
        result = launch_mo2_tool(instance, entry, prefix, install, game, proton)
        if not result.get("ok"):
            self.mo2_tool_run_status.setText(result.get("message", "MO2 tool launch was refused."))
            self._log("MO2 tool launch refused: " + result.get("message", "Unknown verification failure."))
            QMessageBox.warning(self, "MO2 tool launch blocked", result.get("message", "The tool could not be launched safely."))
            return
        self._mo2_tool_session = result
        self._mo2_tool_monitor.start()
        self.mo2_tool_run_status.setText(result["message"])
        self._log(result["message"] + f" Log: {result.get('log_path')}")
        self._set_mo2_tool_controls_enabled(False)
        self._refresh_mo2_tool_run_buttons()

    def _refresh_mo2_tool_run_buttons(self) -> None:
        table = getattr(self, "mo2_tool_entries_table", None)
        if table is None:
            return
        session = getattr(self, "_mo2_tool_session", None) or {}
        active = session.get("state") in {"launching", "running"}
        for row in range(table.rowCount()):
            button = table.cellWidget(row, 4)
            if button is None:
                continue
            item = table.item(row, 3)
            allowed = bool(item and item.data(256) is True)
            # The row's action is rebuilt by inventory refresh after a session ends.
            button.setEnabled(not active and button.toolTip().find("blocked") < 0 and allowed)

    def _set_mo2_tool_controls_enabled(self, enabled: bool) -> None:
        if hasattr(self, "mo2_tools_refresh_button"):
            self.mo2_tools_refresh_button.setEnabled(bool(enabled))
        combo = getattr(self, "mo2_tools_instance_combo", None)
        if combo is not None:
            combo.setEnabled(bool(enabled) and combo.count() > 0)
        if hasattr(self, "mo2_tools_open_button"):
            self.mo2_tools_open_button.setEnabled(
                bool(enabled) and self._selected_mo2_tools_instance() is not None
            )
        table = getattr(self, "mo2_tool_entries_table", None)
        if table is not None:
            for row in range(table.rowCount()):
                button = table.cellWidget(row, 4)
                if button is not None:
                    button.setEnabled(bool(enabled) and bool(button.property("mo2ToolRunnable")))

    def _poll_mo2_tool_status(self) -> None:
        session = getattr(self, "_mo2_tool_session", None)
        if not session or session.get("state") not in {"launching", "running"}:
            self._mo2_tool_monitor.stop()
            return
        prefix = Path(session["prefix_root"])
        mo2_pid = session.get("mo2_pid")
        mo2_start = session.get("mo2_start_time")
        if mo2_pid is None:
            mo2_scan = detect_mo2_processes(prefix)
            processes = mo2_scan.get("processes", []) if mo2_scan.get("ok") else []
            if len(processes) == 1:
                command = processes[0].get("command") or []
                if "--instance" in command:
                    index = command.index("--instance")
                    active_instance = command[index + 1] if index + 1 < len(command) else None
                else:
                    active_instance = next(
                        (value.split("=", 1)[1] for value in command if value.startswith("--instance=")),
                        None,
                    )
                if active_instance == session.get("instance_name"):
                    mo2_pid = int(processes[0]["pid"])
                    mo2_start = processes[0].get("start_time")
                    session["mo2_pid"] = mo2_pid
                    session["mo2_start_time"] = mo2_start
                else:
                    session["state"] = "failed"
                    session["message"] = (
                        "The MO2 process that appeared is not the selected instance; "
                        "tool process attribution was stopped."
                    )
                    self.mo2_tool_run_status.setText(session["message"])
                    self._mo2_tool_monitor.stop()
                    self._set_mo2_tool_controls_enabled(True)
                    self._log(session["message"])
                    return
            elif len(processes) > 1:
                session["state"] = "failed"
                session["message"] = "Multiple MO2 processes appeared; generator process attribution is ambiguous."
                self.mo2_tool_run_status.setText(session["message"])
                self._mo2_tool_monitor.stop()
                self._set_mo2_tool_controls_enabled(True)
                self._log(session["message"])
                return

        found = detect_mo2_tool_processes(
            session["binary"], prefix,
            launch_token=session.get("launch_token"),
            ancestor_pid=mo2_pid,
            ancestor_start_time=mo2_start,
            min_start_time=session.get("started_after_ticks"),
        )
        if not found.get("ok"):
            self.mo2_tool_run_status.setText(
                "Wyrd cannot currently inspect /proc to verify the generator process. "
                "It will not assume that the tool has exited."
            )
            return
        processes = found.get("processes", [])
        if processes:
            session["process_seen"] = True
            session["last_seen_at"] = time.monotonic()
            session["processes"] = processes
            session["state"] = "running"
            pids = ", ".join(str(item["pid"]) for item in processes)
            message = (
                f"{session['tool_name']} is running through MO2 "
                f"(PID {pids}). MO2/USVFS owns the virtual Data view."
            )
            self.mo2_tool_run_status.setText(message)
            self._set_mo2_tool_controls_enabled(False)
            return
        if session.get("process_seen"):
            self.mo2_tool_run_status.setText(
                f"Checking whether {session['tool_name']} has exited…"
            )
            return

        wrapper = launch_process_status(
            int(session["wrapper_pid"]), session.get("wrapper_start_time")
        )
        elapsed = time.monotonic() - float(session.get("started_at") or time.monotonic())
        if session.get("process_seen") and time.monotonic() - float(session.get("last_seen_at") or 0) >= 5:
            session["state"] = "exited"
            message = (
                f"{session['tool_name']} process exited. Wyrd cannot infer generator success from process exit; "
                "review the output in MO2 before enabling or using it."
            )
            self.mo2_tool_run_status.setText(message)
            self._mo2_tool_monitor.stop()
            self._set_mo2_tool_controls_enabled(True)
            self._log(message)
            self.refresh_mo2_tool_inventory()
        elif wrapper.get("state") in {"exited", "invalid"} and elapsed >= 45:
            session["state"] = "failed"
            message = (
                f"MO2 handoff exited without a verifiable {session['tool_name']} process. "
                "Check the MO2 tool entry and launch log; no completion was assumed."
            )
            self.mo2_tool_run_status.setText(message)
            self._mo2_tool_monitor.stop()
            self._set_mo2_tool_controls_enabled(True)
            self._log(message + f" Log: {session.get('log_path')}")
        elif elapsed >= 120 and wrapper.get("state") in {"exited", "invalid"}:
            session["state"] = "failed"
            message = "The MO2 tool process could not be attributed before the verification deadline."
            self.mo2_tool_run_status.setText(message)
            self._mo2_tool_monitor.stop()
            self._set_mo2_tool_controls_enabled(True)
            self._log(message)
