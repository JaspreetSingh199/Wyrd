"""Read-only ReShade detection workflow for the Modding Tools page."""
from __future__ import annotations

from pathlib import Path

from reshade_detection import inspect_reshade_environment


class ReShadeWorkflowMixin:
    def refresh_reshade_detection(self) -> None:
        """Inspect the selected Skyrim/Proton environment without changing files."""
        if not self.game_state.get("found"):
            self.reshade_status_label.setText("Waiting for Skyrim detection")
            self.reshade_details_label.setText(
                "Open Launch and refresh the environment scan. No files were inspected or changed."
            )
            return
        game_path = self.game_state.get("game_dir")
        proton_path = self.proton_combo.currentData()
        if not game_path or not proton_path:
            self.reshade_status_label.setText("Environment incomplete")
            self.reshade_details_label.setText(
                "A detected Skyrim installation and selected Proton runtime are required."
            )
            return
        self.reshade_status_label.setText("Inspecting…")
        self.reshade_details_label.setText("Read-only inspection in progress.")
        try:
            result = inspect_reshade_environment(Path(game_path), Path(proton_path))
        except Exception as error:
            result = {"ok": False, "message": f"Inspection failed safely: {error}"}
        if not result.get("ok"):
            self.reshade_status_label.setText("Needs attention")
            self.reshade_details_label.setText(result.get("message", "ReShade inspection failed."))
            self._log(f"ReShade inspection failed: {result.get('message', 'unknown error')}")
            return

        present = [
            Path(item["path"]).name for item in result["hook_files"]
            if item.get("state") == "present"
        ]
        unsafe = [
            Path(item["path"]).name for item in result["hook_files"]
            if item.get("state") in {"symlink", "not_regular_file", "inspection_error"}
        ]
        markers = [
            Path(item["path"]).name for item in result["reshade_markers"]
            if item.get("state") == "present"
        ]
        self.reshade_status_label.setText(
            "Existing hook files found — ownership requires verification"
            if present or unsafe else "No known hook DLLs found"
        )
        lines = [
            f"Skyrim: {result['game_path']}",
            f"Proton: {result['proton'].get('name', Path(proton_path).name)}",
            f"AppID 489830 prefix: {result['prefix'].get('state', 'unknown')}",
            "Hook files: " + (", ".join(present) if present else "none detected"),
            "ReShade markers: " + (", ".join(markers) if markers else "none detected"),
            "Shader directory: " + result["shader_directory"]["state"],
            result["install_plan"]["message"],
            "Read-only: no files changed.",
        ]
        if unsafe:
            lines.append("Unsafe/unreadable hook paths: " + ", ".join(unsafe))
        self.reshade_details_label.setText("\n".join(lines))
        self._log(
            "ReShade environment inspected (read-only): "
            f"{len(present)} hook file(s), {len(markers)} ReShade marker(s)."
        )
