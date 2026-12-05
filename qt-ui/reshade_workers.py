"""Background worker for long-running ReShade downloads, extraction and installs."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QThread, Signal


class ReShadeOperationWorker(QThread):
    """Run a ReShade operation away from the Qt GUI thread and relay progress."""

    progress = Signal(str)
    completed = Signal(dict)

    def __init__(
        self,
        operation: Callable[[Callable[[str], None]], dict],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.operation = operation

    def run(self) -> None:
        try:
            result = self.operation(self.progress.emit)
            if not isinstance(result, dict):
                result = {
                    "ok": False,
                    "message": "The ReShade operation returned an invalid result.",
                }
        except Exception as error:
            result = {
                "ok": False,
                "message": f"ReShade operation stopped safely: {error}",
            }
        self.completed.emit(result)
