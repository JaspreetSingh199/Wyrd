"""Background worker for the SKSE installation workflow."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal

from skse_manager import install_skse


class SkseInstallWorker(QThread):
    """Run network, archive and filesystem work away from the Qt GUI thread."""

    progress = Signal(str)
    completed = Signal(dict)

    def __init__(
        self,
        game_path: Path,
        archive_path: Path | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.game_path = Path(game_path)
        self.archive_path = Path(archive_path) if archive_path is not None else None

    def run(self) -> None:
        try:
            result = install_skse(
                self.game_path,
                self.archive_path,
                progress_callback=self.progress.emit,
            )
        except Exception as error:
            result = {
                "ok": False,
                "message": f"SKSE installation stopped safely: {error}",
            }
        self.completed.emit(result)
