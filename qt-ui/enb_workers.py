"""Background worker for ENB archive and deployment operations."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QThread, Signal


def run_with_progress(progress, message: str, operation: Callable[[], dict]) -> dict:
    """Report progress without letting the reporter's return value short-circuit work."""
    progress(message)
    return operation()


class EnbOperationWorker(QThread):
    """Keep archive inspection, hashing and filesystem transactions off the UI thread."""

    progress = Signal(str)
    completed = Signal(dict)

    def __init__(self, operation: Callable[[Callable[[str], None]], dict], parent=None) -> None:
        super().__init__(parent)
        self.operation = operation

    def run(self) -> None:
        try:
            result = self.operation(self.progress.emit)
            if not isinstance(result, dict):
                result = {"ok": False, "message": "The ENB operation returned an invalid result."}
        except Exception as error:
            result = {"ok": False, "message": f"ENB operation stopped safely: {error}"}
        self.completed.emit(result)
