from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPixmap
from PySide6.QtWidgets import QWidget


class ScanlineOverlay(QWidget):
    """CRT-style horizontal scanlines. Purely decorative; ignores mouse.

    The overlay covers the whole window, so it is repainted whenever ANY
    widget beneath it repaints: every tab switch and every gauge update.
    Drawing ~300 full-width lines each time made tab switches take
    ~300 ms and froze the UI once a second. The pattern is now rendered
    once into a small tile and painted only over the area being updated,
    which costs almost nothing.
    """

    SPACING = 3
    ALPHA = 26
    _TILE_WIDTH = 64  # any width works; the tile repeats horizontally

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, False)
        self._pattern = self._make_pattern()

    @classmethod
    def _make_pattern(cls) -> QBrush:
        """One dark 1px line, then SPACING-1 transparent rows, as a
        repeating brush (same look as drawing a line every SPACING px)."""
        tile = QPixmap(cls._TILE_WIDTH, cls.SPACING)
        tile.fill(Qt.GlobalColor.transparent)
        painter = QPainter(tile)
        painter.fillRect(0, 0, cls._TILE_WIDTH, 1, QColor(0, 0, 0, cls.ALPHA))
        painter.end()
        return QBrush(tile)

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        # only the region Qt asked for; the brush tiles from the widget's
        # origin, so lines stay aligned however small the region is
        p.fillRect(ev.rect(), self._pattern)
        p.end()
