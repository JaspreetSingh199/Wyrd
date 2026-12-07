"""Background worker for ENB archive and package-library operations."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QThread, Signal


class EnbOperationWorker(QThread):
    """Run archive hashing, extraction and package validation outside the GUI thread."""

    progress = Signal(str)
    completed = Signal(dict)

    def __init__(self, operation: Callable[[Callable[[str], None]], dict], parent=None) -> None:
        super().__init__(parent)
        self.operation = operation

    def run(self) -> None:
        try:
            result = self.operation(self.progress.emit)
            if not isinstance(result, dict):
                result = {
                    "ok": False,
                    "message": "The ENB operation returned an invalid result.",
                }
        except Exception as error:
            result = {
                "ok": False,
                "message": f"ENB operation stopped safely: {error}",
            }
        self.completed.emit(result)
