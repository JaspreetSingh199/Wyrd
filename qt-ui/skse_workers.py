"""Background worker for downloading and preparing SKSE's virtual payload."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal

from skse_virtual_layer import prepare_skse_virtual_layer


class SksePrepareWorker(QThread):
    """Run download, archive validation and extraction away from the Qt GUI thread.

    The historical class name is retained for compatibility with the UI and
    tests; this worker does not install files into the physical game directory.
    """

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
            result = prepare_skse_virtual_layer(
                self.game_path,
                self.archive_path,
                progress_callback=self.progress.emit,
                explicit=True,
            )
        except Exception as error:
            result = {
                "ok": False,
                "game_files_changed": False,
                "message": f"SKSE preparation stopped safely: {error}",
            }
        self.completed.emit(result)
