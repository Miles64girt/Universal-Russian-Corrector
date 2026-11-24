"""Minimal widget set for the corrector window.

Everything is monochrome graphite; states are expressed with border and text
colour, not with bright accent fills.  Widgets are keyboard reachable: the
switch is a real button, so Space toggles it.
"""
from __future__ import annotations

from PySide6.QtCore import Property, QEasingCurve, QEvent, QPropertyAnimation, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .theme import PALETTE


class Card(QFrame):
    """A graphite panel with a quiet border and the standard paddings."""

    def __init__(self, parent: QWidget | None = None, *, quiet: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("CardQuiet" if quiet else "Card")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(16, 14, 16, 14)
        self._layout.setSpacing(10)

    def layout(self) -> QVBoxLayout:  # type: ignore[override]
        return self._layout

    def add(self, widget: QWidget, stretch: int = 0) -> None:
        self._layout.addWidget(widget, stretch)

    def add_layout(self, layout) -> None:
        self._layout.addLayout(layout)


class ToggleSwitch(QAbstractButton):
    """A small monochrome switch (42×24) with a short slide animation."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(42, 24)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._offset = 0.0
        self._animation = QPropertyAnimation(self, b"offset", self)
        self._animation.setDuration(120)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)

    def sizeHint(self) -> QSize:
        return QSize(42, 24)

    def _animate(self, checked: bool) -> None:
        self._animation.stop()
        self._animation.setStartValue(self._offset)
        self._animation.setEndValue(1.0 if checked else 0.0)
        self._animation.start()

    def get_offset(self) -> float:
        return self._offset

    def set_offset(self, value: float) -> None:
        self._offset = max(0.0, min(1.0, float(value)))
        self.update()

    offset = Property(float, get_offset, set_offset)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        on = self.isChecked()
        enabled = self.isEnabled()
        track_color = QColor("#4C4C4C" if on else "#2A2A2A")
        if not enabled:
            track_color.setAlpha(90)
        track = self.rect().adjusted(1, 2, -1, -2)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track_color)
        painter.drawRoundedRect(track, 11, 11)
        knob = QColor("#F2F2F2" if on else "#6B6B6B")
        if not enabled:
            knob.setAlpha(120)
        diameter = 18
        travel = self.width() - diameter - 6
        x = 3 + travel * self._offset
        y = (self.height() - diameter) / 2
        painter.setBrush(knob)
        painter.drawEllipse(int(x), int(y), diameter, diameter)
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(PALETTE.muted), 1))
            painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 12, 12)

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.EnabledChange, QEvent.Type.PaletteChange):
            self.update()


class ToggleRow(QWidget):
    """Title, caption and a switch; clicking the labels toggles the switch."""

    toggled = Signal(bool)

    def __init__(
        self,
        title: str,
        caption: str = "",
        *,
        checked: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(16)
        text = QVBoxLayout()
        text.setSpacing(3)
        self.title = QLabel(title)
        self.title.setObjectName("Body")
        self.caption = QLabel(caption)
        self.caption.setObjectName("Caption")
        self.caption.setWordWrap(False)
        text.addWidget(self.title)
        if caption:
            text.addWidget(self.caption)
        layout.addLayout(text, 1)
        self.switch = ToggleSwitch()
        self.switch.setChecked(checked)
        self.switch.set_offset(1.0 if checked else 0.0)
        self.switch.toggled.connect(self._on_switch)
        layout.addWidget(self.switch, 0, Qt.AlignmentFlag.AlignVCenter)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def _text_height(self) -> int:
        title = self.title.fontMetrics().height()
        caption = self.caption.fontMetrics().height() if self.caption.text() else 0
        return title + caption + (6 if caption else 0) + 4

    def sizeHint(self) -> QSize:
        return QSize(super().sizeHint().width(), max(28, self._text_height()))

    def minimumSizeHint(self) -> QSize:
        return QSize(120, max(28, self._text_height()))

    def _on_switch(self, value: bool) -> None:
        self.toggled.emit(value)

    def set_checked(self, checked: bool) -> None:
        self.switch.blockSignals(True)
        self.switch.setChecked(checked)
        self.switch.blockSignals(False)
        self.switch.set_offset(1.0 if checked else 0.0)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self.switch.click()
        super().mouseReleaseEvent(event)

    def setEnabled(self, enabled: bool) -> None:  # noqa: N802
        super().setEnabled(enabled)
        self.setCursor(
            Qt.CursorShape.PointingHandCursor if enabled else Qt.CursorShape.ArrowCursor
        )


class StatusDot(QWidget):
    """A 8×8 dot that shows the engine state without any text colour noise."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(10, 10)
        self._color = QColor(PALETTE.faint)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(1, 1, 8, 8)


class Divider(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(1)
        self.setStyleSheet(f"background: {PALETTE.border}; border: none;")


class QuietButton(QPushButton):
    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("Quiet")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
