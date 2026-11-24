"""Optional non-activating correction button next to the focused field."""
from __future__ import annotations

import ctypes

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ..models import CaretProbe
from .theme import ThemeManager

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080


class FloatingCorrectorButton(QWidget):
    clicked = Signal()

    def __init__(self, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.theme = theme
        self._hover = False
        self._native_styled = False
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setFixedSize(38, 38)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Исправить текущее поле")
        self.hide()

    def _style_native(self) -> None:
        if self._native_styled:
            return
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            hwnd = int(self.winId())
            get_long = user32.GetWindowLongW
            get_long.argtypes = [ctypes.c_void_p, ctypes.c_int]
            get_long.restype = ctypes.c_long
            set_long = user32.SetWindowLongW
            set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
            set_long.restype = ctypes.c_long
            style = get_long(hwnd, GWL_EXSTYLE)
            set_long(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
            self._native_styled = True
        except Exception:
            pass

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._style_native()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        colors = self.theme.colors
        fill = QColor(colors.accent_hover if self._hover else colors.accent)
        if not self.isEnabled():
            fill = QColor(colors.border_strong)
        painter.setBrush(fill)
        pen = QPen(QColor(255, 255, 255, 50), 1)
        painter.setPen(pen)
        painter.drawEllipse(1, 1, self.width() - 2, self.height() - 2)
        icon = self.theme.icon("wand", "#FFFFFF" if not colors.dark else "#08111F", 19)
        pixmap = icon.pixmap(19, 19)
        x = (self.width() - pixmap.width()) // 2
        y = (self.height() - pixmap.height()) // 2
        painter.drawPixmap(x, y, pixmap)
        if self._hover:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(255, 255, 255, 110), 1.5))
            painter.drawEllipse(3, 3, self.width() - 6, self.height() - 6)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.hide()
            self.clicked.emit()
        super().mousePressEvent(event)

    def place(self, probe: CaretProbe) -> None:
        if not probe.visible:
            self.hide()
            return
        screen = QGuiApplication.screenAt(QPoint(probe.left, probe.top))
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is None:
            self.hide()
            return
        available = screen.availableGeometry()
        x = probe.left
        y = probe.top
        if x + self.width() > available.right():
            x = available.right() - self.width() - 6
        if y + self.height() > available.bottom():
            # Do not cover the text: hide rather than floating over the field.
            self.hide()
            return
        self.move(max(available.left() + 4, x), max(available.top() + 4, y))
        if not self.isVisible():
            self.show()
        self.raise_()
