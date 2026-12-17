"""Troubleshooting actions for the bundled Wyrd Wine theme."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QMessageBox

from downgrade_preflight import inspect_downgrade_quiescence
from proton_runtime import _steam_root_for_game
from steam_prefix import steam_compat_prefix
from wine_theme import install_wyrd_theme, set_wyrd_theme, revert_wyrd_theme, revert_mo2_wine_appearance, apply_mo2_wine_appearance, open_proton_winecfg


_THEME_SOURCE = Path(__file__).resolve().parent / "assets" / "wine-themes" / "wyrd-nordic-brass.theme"


class _WineThemeWorker(QThread):
    completed = Signal(str, dict)

    def __init__(self, operation: str, prefix: Path, steam: Path,
                 proton: Path | None = None, parent=None) -> None:
        super().__init__(parent)
        self.operation = operation
        self.prefix = prefix
        self.steam = steam
        self.proton = proton

    def run(self) -> None:
        if self.operation == "install":
            result = install_wyrd_theme(self.prefix, self.steam, _THEME_SOURCE)
        elif self.operation == "set-full":
            result = set_wyrd_theme(self.prefix, self.steam, self.proton, _THEME_SOURCE)
        elif self.operation == "set-decorations":
            result = set_wyrd_theme(self.prefix, self.steam, self.proton, _THEME_SOURCE, decoration_only=True)
        elif self.operation == "appearance":
            result = apply_mo2_wine_appearance(self.prefix, self.steam, self.proton)
        elif self.operation == "revert":
            result = revert_mo2_wine_appearance(self.prefix, self.steam)
        elif self.operation == "revert-decorations":
            result = revert_wyrd_theme(self.prefix, self.steam, decoration_only=True)
        elif self.operation == "winecfg":
            result = open_proton_winecfg(self.prefix, self.steam, self.proton)
        else:
            result = {"ok": False, "message": "Unknown Wine theme operation."}
        self.completed.emit(self.operation, result)


class WineThemeWorkflowMixin:
    def _run_wine_theme_action(self, operation: str) -> None:
        worker = getattr(self, "_wine_theme_worker", None)
        if worker is not None and worker.isRunning():
            QMessageBox.information(self, "Wyrd Wine Theme", "A theme operation is already running.")
            return
        if not self.game_state.get("found") or not self.mo2_state.get("prefix"):
            QMessageBox.warning(self, "Wyrd Wine Theme", "Detect Skyrim and its existing AppID 489830 Proton prefix first.")
            return
        game = Path(self.game_state["game_dir"]).expanduser()
        prefix = Path(self.mo2_state["prefix"]).expanduser()
        proton_value = self.proton_combo.currentData()
        if not proton_value:
            QMessageBox.warning(self, "Wyrd Wine Theme", "Select a verified Proton runtime first.")
            return
        try:
            steam = _steam_root_for_game(game, Path.home())
            expected = steam_compat_prefix(steam).resolve(strict=True)
            if prefix.resolve(strict=True) != expected:
                raise RuntimeError("The selected prefix is not Skyrim AppID 489830 compatdata.")
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(self, "Wyrd Wine Theme", f"Safety check failed: {error}\nNothing was changed.")
            return
        quiescence = inspect_downgrade_quiescence(allow_steam=True, allow_mo2=False)
        if not quiescence.get("ok"):
            QMessageBox.warning(
                self, "Wyrd Wine Theme",
                "Close Skyrim and MO2 before changing Wine's theme. Steam may remain open.\n\n"
                + quiescence.get("message", "The process scan could not verify that the prefix is idle."),
            )
            return
        if operation in {"set", "set-full", "set-decorations", "appearance", "revert", "revert-decorations"}:
            is_font_revert = operation == "revert"
            is_colour_revert = operation == "revert-decorations"
            is_revert = is_font_revert or is_colour_revert
            if is_font_revert:
                title = "Revert MO2 Font Fix?"
                scope = "Restores the newest valid unused backup from before Wyrd's MO2 font fix. A separate safety copy of the current registry is made first; no backups are deleted."
                effect = "This restores registry settings in Skyrim's existing AppID 489830 Proton prefix."
            elif is_colour_revert:
                title = "Revert Title Bar Colours?"
                scope = "Restores the newest valid unused backup from before Wyrd's title-bar colour change. A separate safety copy of the current registry is made first; no backups are deleted."
                effect = "This restores registry settings in Skyrim's existing AppID 489830 Proton prefix."
            elif operation == "set-decorations":
                title = "Set Title Bar Colours?"
                scope = "Applies only Wyrd's active/inactive title, border, gradient and frame colours. It does not change fonts or KDE/KWin."
                effect = "This changes the Wine user-colour registry in Skyrim's existing AppID 489830 prefix."
            else:
                title = "Apply MO2 Font Fix?"
                scope = "Applies the selected Wine font settings after making a byte-for-byte backup of user.reg."
                effect = "This changes registry settings in Skyrim's existing AppID 489830 prefix."
            answer = QMessageBox.question(
                self, title,
                effect + "\\n\\n" + scope + "\\n\\nSkyrim files, saves and MO2 data are not reset. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        for name in ("wine_theme_decorations_button", "wine_theme_decorations_revert_button", "wine_theme_appearance_button", "wine_theme_revert_button", "winecfg_button"):
            button = getattr(self, name, None)
            if button is not None:
                button.setEnabled(False)
        labels = {"install": "Installing theme file…", "revert": "Restoring previous Wine registry…",
                  "set-decorations": "Applying Wine title-bar/frame colours…",
                  "set-full": "Applying full Wyrd Wine palette…", "appearance": "Applying MO2 font fix…"}
        status = getattr(self, "wine_theme_status", None)
        if status is not None:
            status.setText(labels.get(operation, "Working on Wine theme…"))
        worker = _WineThemeWorker(operation, prefix, steam, Path(proton_value), self)
        self._wine_theme_worker = worker
        worker.completed.connect(self._on_wine_theme_completed)
        worker.start()

    def install_wyrd_wine_theme(self) -> None:
        self._run_wine_theme_action("install")

    def set_wyrd_wine_theme(self) -> None:
        self._run_wine_theme_action("set-full")

    def set_wyrd_wine_decorations(self) -> None:
        self._run_wine_theme_action("set-decorations")

    def apply_mo2_wine_appearance(self) -> None:
        self._run_wine_theme_action("appearance")

    def revert_wyrd_wine_decorations(self) -> None:
        self._run_wine_theme_action("revert-decorations")

    def open_proton_winecfg(self) -> None:
        self._run_wine_theme_action("winecfg")

    def revert_wyrd_wine_theme(self) -> None:
        self._run_wine_theme_action("revert")

    def _on_wine_theme_completed(self, operation: str, result: dict) -> None:
        for name in ("wine_theme_decorations_button", "wine_theme_decorations_revert_button", "wine_theme_appearance_button", "wine_theme_revert_button", "winecfg_button"):
            button = getattr(self, name, None)
            if button is not None:
                button.setEnabled(True)
        if result.get("ok"):
            status = getattr(self, "wine_theme_status", None)
            if status is not None:
                status.setText(result.get("message", "Wyrd theme operation completed."))
            self._log("Wyrd Wine theme " + operation + ": " + result.get("message", "completed"))
            QMessageBox.information(self, "Wyrd Wine Theme", result.get("message", "Completed."))
        else:
            message = result.get("message", "Unknown theme operation failure.")
            backup = result.get("backup")
            if backup:
                message += "\n\nRegistry backup retained at:\n" + backup
            status = getattr(self, "wine_theme_status", None)
            if status is not None:
                status.setText("Theme operation failed: " + message)
            self._log("Wyrd Wine theme " + operation + " failed: " + message)
            QMessageBox.warning(self, "Wyrd Wine Theme", message)
