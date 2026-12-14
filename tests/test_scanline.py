"""Scanline overlay: same look, painted from a cached tile (offscreen Qt)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPixmap, QRegion
from PySide6.QtWidgets import QWidget

from pulse_hwm.ui.widgets.scanline import ScanlineOverlay

GREY = QColor(128, 128, 128)


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _render(width: int, height: int):
    """Grab the overlay over a flat grey host, so the lines show as darker rows."""
    host = QWidget()
    host.resize(width, height)
    host.setStyleSheet(f"background: {GREY.name()}")
    overlay = ScanlineOverlay(host)
    overlay.setGeometry(0, 0, width, height)
    # Render into a DPR=1 canvas: grab() follows the screen's scale, so at
    # 200% it returns a 2x image and the row maths below would be off.
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.setDevicePixelRatio(1.0)
    image.fill(Qt.GlobalColor.transparent)
    host.render(image)
    return image


def test_a_dark_line_every_spacing_rows_across_the_full_width(app):
    image = _render(150, 31)
    spacing = ScanlineOverlay.SPACING
    for y in range(image.height()):
        row = {image.pixelColor(x, y).name() for x in range(image.width())}
        # one colour per row: the tile repeats across the width with no seams
        assert len(row) == 1, f"row {y} is not uniform: {row}"
        is_line = QColor(row.pop()) != GREY
        assert is_line == (y % spacing == 0), f"row {y}"


def _paint(overlay: ScanlineOverlay, region: QRect) -> QImage:
    """Paint only `region` of the overlay (paintEvent gets just that rect)
    onto a transparent canvas the size of the whole overlay."""
    canvas = QPixmap(overlay.size())
    canvas.fill(Qt.GlobalColor.transparent)
    overlay.render(canvas, region.topLeft(), QRegion(region))
    return canvas.toImage()


def test_partial_repaints_keep_the_lines_aligned(app):
    overlay = ScanlineOverlay()
    overlay.resize(120, 60)
    full = _paint(overlay, overlay.rect())
    # a small update starting on an off-pattern row (as a gauge repaint
    # would request) must put the lines on the same rows as a full paint
    region = QRect(10, 7, 30, 11)
    partial = _paint(overlay, region)
    for y in range(region.top(), region.bottom() + 1):
        for x in range(region.left(), region.right() + 1):
            assert partial.pixelColor(x, y) == full.pixelColor(x, y), (x, y)
