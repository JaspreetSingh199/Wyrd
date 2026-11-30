"""Small, paint-only artwork widgets for Wyrd's Qt interface."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QRectF, QSize
from PySide6.QtGui import QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QFrame, QSizePolicy


_ASSET_DIR = Path(__file__).resolve().parent / "assets"


class ArtworkFrame(QFrame):
    """Draw bundled artwork cropped to fill a frame without affecting layout sizing."""

    def __init__(self, artwork: str, parent=None, *, fit: str = "cover") -> None:
        super().__init__(parent)
        if fit not in {"cover", "contain"}:
            raise ValueError("Artwork fit must be 'cover' or 'contain'.")
        self._artwork_name = artwork
        self._pixmap = QPixmap(str(_ASSET_DIR / artwork))
        self._fit = fit
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        if fit == "contain":
            # Contained artwork can advertise its intrinsic ratio to layouts.
            # Fixed-size artwork (such as the sidebar rune) stays fixed.
            policy = self.sizePolicy()
            policy.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
            policy.setVerticalPolicy(QSizePolicy.Policy.Preferred)
            policy.setHeightForWidth(True)
            self.setSizePolicy(policy)

    def hasHeightForWidth(self) -> bool:
        return self._fit == "contain" and not self._pixmap.isNull()

    def heightForWidth(self, width: int) -> int:
        if not self.hasHeightForWidth() or self._pixmap.width() <= 0:
            return super().heightForWidth(width)
        return max(1, round(width * self._pixmap.height() / self._pixmap.width()))

    def sizeHint(self) -> QSize:
        if self.hasHeightForWidth():
            preferred_width = min(self._pixmap.width(), 1200)
            return QSize(preferred_width, self.heightForWidth(preferred_width))
        return super().sizeHint()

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
        source = QRectF(0, 0, source_width, source_height)
        if self._fit == "contain":
            scale = min(target.width() / source_width, target.height() / source_height)
            draw_width = source_width * scale
            draw_height = source_height * scale
            destination = QRectF(
                target.center().x() - draw_width / 2.0,
                target.center().y() - draw_height / 2.0,
                draw_width,
                draw_height,
            )
        else:
            target_ratio = target.width() / target.height()
            source_ratio = source_width / source_height
            if source_ratio > target_ratio:
                crop_width = source_height * target_ratio
                source = QRectF((source_width - crop_width) / 2.0, 0, crop_width, source_height)
            else:
                crop_height = source_width / target_ratio
                source = QRectF(0, (source_height - crop_height) / 2.0, source_width, crop_height)
            destination = target
        painter.drawPixmap(destination, self._pixmap, source)
        painter.end()
