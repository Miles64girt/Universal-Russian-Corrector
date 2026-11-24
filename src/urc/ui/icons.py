"""Small vector icons drawn with QPainter.

Icons are painted at the requested pixel size for the current device pixel
ratio instead of being scaled from an SVG or a font.  That removes the two
problems the previous build had: clipped glyphs and missing characters on
systems without a specific font.  Every icon shares the same 24×24 grid, the
same 1.8 px stroke and the same rounded caps, so they always look like a set.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

_GRID = 24.0
_STROKE = 1.8


def _pen(color: QColor, width: float = _STROKE) -> QPen:
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _path_undo(painter: QPainter, scale: float) -> None:
    # Circular arrow with a chevron head, the usual undo shape.
    head = QPainterPath()
    head.moveTo(4.2 * scale, 3.2 * scale)
    head.lineTo(4.2 * scale, 9.0 * scale)
    head.lineTo(10.0 * scale, 9.0 * scale)
    painter.drawPath(head)
    rect = QRectF(5.2 * scale, 5.2 * scale, 13.6 * scale, 13.6 * scale)
    path = QPainterPath()
    path.arcMoveTo(rect, 80)
    path.arcTo(rect, 80, -300)
    painter.drawPath(path)


def _path_check(painter: QPainter, scale: float) -> None:
    path = QPainterPath()
    path.moveTo(5.0 * scale, 12.6 * scale)
    path.lineTo(10.0 * scale, 17.4 * scale)
    path.lineTo(19.0 * scale, 6.8 * scale)
    painter.drawPath(path)


def _path_close(painter: QPainter, scale: float) -> None:
    painter.drawLine(
        QPointF(6.5 * scale, 6.5 * scale), QPointF(17.5 * scale, 17.5 * scale)
    )
    painter.drawLine(
        QPointF(17.5 * scale, 6.5 * scale), QPointF(6.5 * scale, 17.5 * scale)
    )


def _path_keyboard(painter: QPainter, scale: float) -> None:
    painter.drawRoundedRect(
        QRectF(3.0 * scale, 6.5 * scale, 18.0 * scale, 11.0 * scale),
        2.4 * scale,
        2.4 * scale,
    )
    for column in range(3):
        x = (7.0 + column * 5.0) * scale
        painter.drawPoint(QPointF(x, 10.4 * scale))
    painter.drawLine(
        QPointF(7.5 * scale, 14.0 * scale), QPointF(16.5 * scale, 14.0 * scale)
    )


def _path_chevron(painter: QPainter, scale: float) -> None:
    path = QPainterPath()
    path.moveTo(8.0 * scale, 10.0 * scale)
    path.lineTo(12.0 * scale, 14.0 * scale)
    path.lineTo(16.0 * scale, 10.0 * scale)
    painter.drawPath(path)


def _path_settings(painter: QPainter, scale: float) -> None:
    painter.drawEllipse(QPointF(12 * scale, 12 * scale), 3.1 * scale, 3.1 * scale)
    painter.drawEllipse(QPointF(12 * scale, 12 * scale), 8.2 * scale, 8.2 * scale)


def _path_info(painter: QPainter, scale: float) -> None:
    painter.drawEllipse(QPointF(12 * scale, 12 * scale), 8.2 * scale, 8.2 * scale)
    painter.drawPoint(QPointF(12 * scale, 8.4 * scale))
    painter.drawLine(
        QPointF(12 * scale, 11.6 * scale), QPointF(12 * scale, 16.0 * scale)
    )


def _path_alert(painter: QPainter, scale: float) -> None:
    path = QPainterPath()
    path.moveTo(12 * scale, 4.2 * scale)
    path.lineTo(20.4 * scale, 19.0 * scale)
    path.lineTo(3.6 * scale, 19.0 * scale)
    path.closeSubpath()
    painter.drawPath(path)
    painter.drawLine(
        QPointF(12 * scale, 9.6 * scale), QPointF(12 * scale, 13.8 * scale)
    )
    painter.drawPoint(QPointF(12 * scale, 16.4 * scale))


_PATHS = {
    "undo": _path_undo,
    "check": _path_check,
    "close": _path_close,
    "keyboard": _path_keyboard,
    "chevron": _path_chevron,
    "settings": _path_settings,
    "info": _path_info,
    "alert": _path_alert,
}


def paint(name: str, size: int, color: str, *, stroke: float | None = None) -> QPixmap:
    """Paint one icon on a transparent pixmap of ``size`` logical pixels."""
    size = max(8, int(size))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    path = _PATHS.get(name)
    if path is None:
        return pixmap
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(_pen(QColor(color), (stroke or (_STROKE * size / _GRID))))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    path(painter, size / _GRID)
    painter.end()
    return pixmap


def icon(name: str, color: str, *, size: int = 20, stroke: float | None = None) -> QIcon:
    """A theme-ready icon with a crisp pixmap for every common size."""
    result = QIcon()
    for candidate in (16, 20, 24, 32, 48, 64):
        result.addPixmap(paint(name, candidate, color, stroke=stroke))
    # Make sure a pixmap of the requested logical size exists as well.
    result.addPixmap(paint(name, max(8, int(size)), color, stroke=stroke))
    return result
