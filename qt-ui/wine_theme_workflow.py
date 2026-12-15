"""Troubleshooting actions for the bundled Wyrd Wine theme."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QMessageBox

from downgrade_preflight import inspect_downgrade_quiescence
from proton_runtime import _steam_root_for_game
from steam_prefix import steam_compat_prefix
from wine_theme import install_wyrd_theme, set_wyrd_theme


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
        else:
            result = set_wyrd_theme(self.prefix, self.steam, self.proton, _THEME_SOURCE)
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
        if operation == "set":
            answer = QMessageBox.question(
                self, "Set Wyrd Wine Theme?",
                "This changes the Wine user-colour registry in Skyrim's existing AppID 489830 prefix.\n\n"
                "Wyrd first makes a byte-for-byte backup of user.reg, then applies and exports the colours for verification. "
                "Skyrim files, saves, MO2 data and the prefix itself are not reset.\n\nContinue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.wine_theme_install_button.setEnabled(False)
        self.wine_theme_set_button.setEnabled(False)
        self.wine_theme_status.setText(
            "Installing the theme into the existing prefix…" if operation == "install"
            else "Backing up Wine settings and applying the Wyrd palette…"
        )
        worker = _WineThemeWorker(operation, prefix, steam, Path(proton_value), self)
        self._wine_theme_worker = worker
        worker.completed.connect(self._on_wine_theme_completed)
        worker.start()

    def install_wyrd_wine_theme(self) -> None:
        self._run_wine_theme_action("install")

    def set_wyrd_wine_theme(self) -> None:
        self._run_wine_theme_action("set")

    def _on_wine_theme_completed(self, operation: str, result: dict) -> None:
        self.wine_theme_install_button.setEnabled(True)
        self.wine_theme_set_button.setEnabled(True)
        if result.get("ok"):
            self.wine_theme_status.setText(result.get("message", "Wyrd theme operation completed."))
            self._log("Wyrd Wine theme " + operation + ": " + result.get("message", "completed"))
            QMessageBox.information(self, "Wyrd Wine Theme", result.get("message", "Completed."))
        else:
            message = result.get("message", "Unknown theme operation failure.")
            backup = result.get("backup")
            if backup:
                message += "\n\nRegistry backup retained at:\n" + backup
            self.wine_theme_status.setText("Theme operation failed: " + message)
            self._log("Wyrd Wine theme " + operation + " failed: " + message)
            QMessageBox.warning(self, "Wyrd Wine Theme", message)
