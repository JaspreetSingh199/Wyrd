"""Small, paint-only artwork widgets for Wyrd's Qt interface."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QFrame


_ASSET_DIR = Path(__file__).resolve().parent / "assets"


class ArtworkFrame(QFrame):
    """Draw bundled artwork cropped to fill a frame without affecting layout sizing."""

    def __init__(self, artwork: str, parent=None) -> None:
        super().__init__(parent)
        self._artwork_name = artwork
        self._pixmap = QPixmap(str(_ASSET_DIR / artwork))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_artwork(self, artwork: str) -> None:
        """Replace the bundled artwork without changing widget geometry."""
        if artwork == self._artwork_name:
            return
        self._artwork_name = artwork
        self._pixmap = QPixmap(str(_ASSET_DIR / artwork))
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._pixmap.isNull() or self.width() <= 0 or self.height() <= 0:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        target = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        clip = QPainterPath()
        clip.addRoundedRect(target, 5.0, 5.0)
        painter.setClipPath(clip)

        source_width = float(self._pixmap.width())
        source_height = float(self._pixmap.height())
        target_ratio = target.width() / target.height()
        source_ratio = source_width / source_height
        if source_ratio > target_ratio:
            crop_width = source_height * target_ratio
            source = QRectF((source_width - crop_width) / 2.0, 0, crop_width, source_height)
        else:
            crop_height = source_width / target_ratio
            source = QRectF(0, (source_height - crop_height) / 2.0, source_width, crop_height)
        painter.drawPixmap(target, self._pixmap, source)
        painter.end()
