"""Dialogs: capture a new global hotkey."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..hotkeys import HotkeyManager, HotkeyParseError, parse_hotkey
from .widgets import Divider


class HotkeyCapture(QLineEdit):
    """Read-only field that records the next key combination."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setPlaceholderText("Нажмите новую комбинацию…")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._sequence = ""
        self._error = ""

    @property
    def sequence(self) -> str:
        return self._sequence

    @property
    def error(self) -> str:
        return self._error

    def set_sequence(self, value: str) -> None:
        self._sequence = value
        self.setText(value)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            event.ignore()
            return
        modifiers = event.modifiers()
        parts: list[str] = []
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            parts.append("Ctrl")
        if modifiers & Qt.KeyboardModifier.AltModifier:
            parts.append("Alt")
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            parts.append("Shift")
        if modifiers & Qt.KeyboardModifier.MetaModifier:
            parts.append("Win")
        key = event.key()
        if key in {
            Qt.Key.Key_Control,
            Qt.Key.Key_Shift,
            Qt.Key.Key_Alt,
            Qt.Key.Key_Meta,
            Qt.Key.Key_unknown,
        }:
            event.accept()
            return
        key_token = ""
        if Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
            key_token = chr(key)
        elif Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
            key_token = chr(key)
        elif int(Qt.Key.Key_F1) <= int(key) <= int(Qt.Key.Key_F24):
            key_token = f"F{int(key) - int(Qt.Key.Key_F1) + 1}"
        elif key == Qt.Key.Key_Space:
            key_token = "Space"
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            key_token = "Enter"
        elif key == Qt.Key.Key_Insert:
            key_token = "Insert"
        elif key == Qt.Key.Key_Delete:
            key_token = "Delete"
        elif key == Qt.Key.Key_Home:
            key_token = "Home"
        elif key == Qt.Key.Key_End:
            key_token = "End"
        elif key == Qt.Key.Key_PageUp:
            key_token = "PageUp"
        elif key == Qt.Key.Key_PageDown:
            key_token = "PageDown"
        elif key == Qt.Key.Key_Up:
            key_token = "Up"
        elif key == Qt.Key.Key_Down:
            key_token = "Down"
        elif key == Qt.Key.Key_Left:
            key_token = "Left"
        elif key == Qt.Key.Key_Right:
            key_token = "Right"
        elif key == Qt.Key.Key_Backspace:
            key_token = "Backspace"
        else:
            key_token = event.text().upper() if event.text() else ""
        if key_token:
            parts.append(key_token if len(key_token) > 1 else key_token.upper())
            self._sequence = "+".join(parts)
            self.setText(self._sequence)
            try:
                spec = parse_hotkey(self._sequence)
                self._sequence = spec.text
                self.setText(spec.text)
                self._error = ""
                self.setStyleSheet("")
            except HotkeyParseError as exc:
                self._error = str(exc)
                self.setStyleSheet("border: 1px solid #C98A83;")
        event.accept()


class HotkeyDialog(QDialog):
    def __init__(
        self,
        hotkeys: HotkeyManager,
        current: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.hotkeys = hotkeys
        self._accepted_value = ""
        self.setWindowTitle("Горячая клавиша")
        self.setModal(True)
        self.setMinimumWidth(440)
        hotkeys.suspend()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)

        title = QLabel("Новая комбинация")
        title.setObjectName("Title")
        layout.addWidget(title)
        caption = QLabel(
            "Нажмите нужное сочетание. Обязательно используйте Ctrl, Alt или Win, "
            "чтобы не мешать обычному набору текста."
        )
        caption.setObjectName("Caption")
        caption.setWordWrap(True)
        layout.addWidget(caption)

        self.capture = HotkeyCapture()
        self.capture.set_sequence(current)
        layout.addWidget(self.capture)

        self.error = QLabel("")
        self.error.setObjectName("StatusError")
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        layout.addWidget(Divider())

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Отмена")
        cancel.clicked.connect(self.reject)
        apply = QPushButton("Сохранить")
        apply.setObjectName("Primary")
        apply.setDefault(True)
        apply.clicked.connect(self._try_accept)
        buttons.addWidget(cancel)
        buttons.addWidget(apply)
        layout.addLayout(buttons)

    def _try_accept(self) -> None:
        try:
            spec = parse_hotkey(self.capture.sequence)
        except HotkeyParseError as exc:
            self.error.setText(str(exc))
            return
        self._accepted_value = spec.text
        self.accept()

    def apply_hotkey(self, controller) -> tuple[bool, str]:
        if not self._accepted_value:
            return False, ""
        return controller.set_hotkey(self._accepted_value)

    def done(self, result: int) -> None:
        # The old hotkey was suspended while the dialog was open; restore it
        # before the caller registers a new one.
        ok, message = self.hotkeys.resume()
        if not ok:
            self.error.setText(message)
        super().done(result)
