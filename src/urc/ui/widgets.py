"""Reusable Fluent-style widgets."""
from __future__ import annotations

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QEvent,
    QPropertyAnimation,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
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

from .theme import ThemeManager


class ToggleSwitch(QAbstractButton):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(42, 24)
        self._offset = 0.0
        self._animation = QPropertyAnimation(self, b"offset", self)
        self._animation.setDuration(140)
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
        palette = self.palette()
        checked = self.isChecked()
        enabled = self.isEnabled()
        track_rect = self.rect().adjusted(1, 2, -1, -2)
        if checked:
            track = palette.color(QPalette.ColorRole.Highlight)
            if not enabled:
                track.setAlpha(110)
        else:
            track = palette.color(QPalette.ColorRole.Mid)
            if not enabled:
                track.setAlpha(90)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(track_rect, 11, 11)
        knob_diameter = 18
        travel = self.width() - knob_diameter - 6
        x = 3 + travel * self._offset
        y = (self.height() - knob_diameter) / 2
        knob = palette.color(QPalette.ColorRole.BrightText)
        if knob.lightness() < 80:
            knob = QColor("#FFFFFF")
        painter.setBrush(knob)
        painter.drawEllipse(int(x), int(y), knob_diameter, knob_diameter)
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            pen = QPen(palette.color(QPalette.ColorRole.Highlight), 1.5)
            painter.setPen(pen)
            painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 12, 12)

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.EnabledChange, QEvent.Type.PaletteChange):
            self.update()


class Card(QFrame):
    def __init__(self, parent: QWidget | None = None, *, soft: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("CardSoft" if soft else "Card")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(18, 16, 18, 16)
        self._layout.setSpacing(9)

    def layout(self) -> QVBoxLayout:  # type: ignore[override]
        return self._layout

    def add(self, widget: QWidget, stretch: int = 0) -> None:
        self._layout.addWidget(widget, stretch)

    def add_layout(self, layout) -> None:
        self._layout.addLayout(layout)

    def add_stretch(self) -> None:
        self._layout.addStretch(1)


class StatusPill(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        self.dot = QLabel()
        self.dot.setFixedSize(8, 8)
        self.label = QLabel("Проверка")
        self.label.setObjectName("Caption")
        layout.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.label)
        self.set_status("idle", "Проверка")

    def set_status(self, level: str, text: str) -> None:
        colors = {
            "ok": "#0B7A55",
            "warn": "#B46A00",
            "error": "#C42B1C",
            "idle": self.palette().color(QPalette.ColorRole.Mid).name(),
        }
        color = colors.get(level, colors["idle"])
        self.dot.setStyleSheet(f"background:{color}; border-radius:4px;")
        self.label.setText(text)


class NavButton(QPushButton):
    def __init__(
        self, text: str, icon_name: str, theme: ThemeManager, parent: QWidget | None = None
    ) -> None:
        super().__init__(text, parent)
        self.setObjectName("NavButton")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._icon_name = icon_name
        self._theme = theme
        self.setIconSize(QSize(18, 18))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(40)
        self.toggled.connect(self._refresh_icon)
        self._refresh_icon()

    def _refresh_icon(self, *_args) -> None:
        color = (
            self._theme.colors.accent
            if self.isChecked()
            else self._theme.colors.muted
        )
        self.setIcon(self._theme.icon(self._icon_name, color, 18))

    def refresh_theme(self) -> None:
        self._refresh_icon()


class SegmentedControl(QWidget):
    changed = Signal(str)

    def __init__(
        self,
        options: list[tuple[str, str]],
        current: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._buttons: dict[str, QPushButton] = {}
        self._current = current
        self.setObjectName("SegmentBar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(3)
        for value, label in options:
            button = QPushButton(label)
            button.setObjectName("Segment")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setChecked(value == current)
            button.clicked.connect(lambda _checked=False, v=value: self.set_value(v))
            layout.addWidget(button)
            self._buttons[value] = button
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def value(self) -> str:
        return self._current

    def set_value(self, value: str, *, emit: bool = False) -> None:
        if value not in self._buttons:
            return
        self._current = value
        for key, button in self._buttons.items():
            button.setChecked(key == value)
        if emit:
            self.changed.emit(value)


class ToggleRow(QWidget):
    toggled = Signal(bool)

    def __init__(
        self,
        title: str,
        caption: str = "",
        *,
        checked: bool = False,
        theme: ThemeManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(12)
        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)
        self.title = QLabel(title)
        self.title.setObjectName("CardTitle")
        self.caption = QLabel(caption)
        self.caption.setObjectName("Caption")
        self.caption.setWordWrap(True)
        text_layout.addWidget(self.title)
        if caption:
            text_layout.addWidget(self.caption)
        layout.addLayout(text_layout, 1)
        self.switch = ToggleSwitch()
        self.switch.setChecked(checked)
        self.switch.toggled.connect(self.toggled.emit)
        layout.addWidget(self.switch, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_checked(self, checked: bool) -> None:
        self.switch.blockSignals(True)
        self.switch.setChecked(checked)
        self.switch.blockSignals(False)
        # Blocking signals also blocks the animation callback; keep the knob
        # in sync when the controller updates the value programmatically.
        self.switch.set_offset(1.0 if checked else 0.0)


class KeyValueRow(QWidget):
    def __init__(
        self, label: str, value: str = "", parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 1, 0, 1)
        layout.setSpacing(12)
        self.label = QLabel(label)
        self.label.setObjectName("Muted")
        self.value = QLabel(value)
        self.value.setObjectName("CardTitle")
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.label, 1)
        layout.addWidget(self.value, 0)

    def set_value(self, text: str) -> None:
        self.value.setText(text)


class ActivityBanner(QFrame):
    dismissed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ActivityBanner")
        self.setVisible(False)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 9, 8, 9)
        layout.setSpacing(10)
        self.icon = QLabel("✓")
        self.icon.setFixedWidth(18)
        self.text = QLabel("")
        self.text.setObjectName("ActivityText")
        self.text.setWordWrap(True)
        layout.addWidget(self.icon)
        layout.addWidget(self.text, 1)
        close = QPushButton("×")
        close.setObjectName("Ghost")
        close.setFixedSize(24, 24)
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.clicked.connect(self.hide_banner)
        layout.addWidget(close)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide_banner)

    def show_message(self, title: str, message: str, level: str = "info", msec: int = 7000) -> None:
        prefix = {"success": "✓", "warning": "!", "error": "×", "info": "i"}.get(level, "i")
        self.icon.setText(prefix)
        color = {
            "success": "#0B7A55",
            "warning": "#B46A00",
            "error": "#C42B1C",
            "info": self.palette().color(QPalette.ColorRole.Highlight).name(),
        }.get(level, self.palette().color(QPalette.ColorRole.Highlight).name())
        self.icon.setStyleSheet(f"color:{color}; font-weight:700; font-size:12pt;")
        self.text.setText(f"<b>{title}</b> &nbsp; {message}")
        self.setVisible(True)
        self._timer.start(max(2500, msec))

    def hide_banner(self) -> None:
        self._timer.stop()
        self.setVisible(False)
        self.dismissed.emit()


class EmptyState(QFrame):
    def __init__(
        self,
        title: str,
        description: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("EmptyState")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 28, 28, 28)
        layout.setSpacing(8)
        self.title = QLabel(title)
        self.title.setObjectName("SectionTitle")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.description = QLabel(description)
        self.description.setObjectName("Muted")
        self.description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.description.setWordWrap(True)
        layout.addStretch(1)
        layout.addWidget(self.title)
        layout.addWidget(self.description)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        self.actions.addStretch(1)
        layout.addSpacing(8)
        layout.addLayout(self.actions)
        layout.addStretch(1)

    def add_action(self, button: QPushButton) -> None:
        self.actions.addWidget(button)
        self.actions.addStretch(1)


def divider() -> QFrame:
    line = QFrame()
    line.setObjectName("Divider")
    line.setFrameShape(QFrame.Shape.HLine)
    line.setFixedHeight(1)
    return line


def page_title(text: str, subtitle: str = "") -> QWidget:
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 4)
    layout.setSpacing(4)
    title = QLabel(text)
    title.setObjectName("PageTitle")
    layout.addWidget(title)
    if subtitle:
        sub = QLabel(subtitle)
        sub.setObjectName("Muted")
        sub.setWordWrap(True)
        layout.addWidget(sub)
    return widget
