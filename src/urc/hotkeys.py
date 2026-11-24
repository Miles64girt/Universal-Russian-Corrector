"""Global hotkey registration using RegisterHotKey.

RegisterHotKey is preferable to a low-level keyboard hook: it does not observe
ordinary keystrokes, cannot capture passwords and consumes almost no CPU.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import re
import time
from dataclasses import dataclass

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Qt, Signal
from PySide6.QtWidgets import QWidget

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.RegisterHotKey.restype = wt.BOOL
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wt.BOOL

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_KEY_NAMES = {
    "space": 0x20,
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "escape": 0x1B,
    "backspace": 0x08,
    "insert": 0x2D,
    "ins": 0x2D,
    "delete": 0x2E,
    "del": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "minus": 0xBD,
    "plus": 0xBB,
    "=": 0xBB,
    "-": 0xBD,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
    ";": 0xBA,
    "'": 0xDE,
    "[": 0xDB,
    "]": 0xDD,
    "\\": 0xDC,
    "`": 0xC0,
}
for _index in range(1, 25):
    _KEY_NAMES[f"f{_index}"] = 0x6F + _index


class HotkeyParseError(ValueError):
    pass


@dataclass(frozen=True)
class HotkeySpec:
    modifiers: int
    vk: int
    text: str


def parse_hotkey(value: str) -> HotkeySpec:
    tokens = [token.strip() for token in re.split(r"\s*\+\s*", value.strip()) if token.strip()]
    if len(tokens) < 2:
        raise HotkeyParseError("Нужна комбинация из модификатора и клавиши, например Ctrl+Shift+Space.")
    modifiers = 0
    key_token = ""
    for token in tokens:
        lower = token.lower()
        if lower in {"ctrl", "control"}:
            modifiers |= MOD_CONTROL
        elif lower == "shift":
            modifiers |= MOD_SHIFT
        elif lower in {"alt", "menu"}:
            modifiers |= MOD_ALT
        elif lower in {"win", "windows", "meta"}:
            modifiers |= MOD_WIN
        else:
            if key_token:
                raise HotkeyParseError("В комбинации должна быть только одна обычная клавиша.")
            key_token = lower
    if not key_token:
        raise HotkeyParseError("Добавьте обычную клавишу, например Space или F9.")
    if not modifiers & (MOD_CONTROL | MOD_ALT | MOD_WIN):
        raise HotkeyParseError(
            "Используйте хотя бы Ctrl, Alt или Win, чтобы не мешать обычному набору."
        )
    vk = _KEY_NAMES.get(key_token)
    if vk is None:
        if len(key_token) == 1 and key_token.isalpha() and "a" <= key_token <= "z":
            vk = ord(key_token.upper())
        elif len(key_token) == 1 and key_token.isdigit():
            vk = ord(key_token)
        else:
            raise HotkeyParseError(f"Клавиша «{key_token}» не поддерживается.")
    parts: list[str] = []
    if modifiers & MOD_CONTROL:
        parts.append("Ctrl")
    if modifiers & MOD_ALT:
        parts.append("Alt")
    if modifiers & MOD_SHIFT:
        parts.append("Shift")
    if modifiers & MOD_WIN:
        parts.append("Win")
    display_key = key_token
    if len(key_token) == 1:
        display_key = key_token.upper()
    elif key_token in {"space", "enter", "return", "tab", "esc", "escape", "backspace", "insert", "ins", "delete", "del", "home", "end", "pageup", "pagedown", "up", "down", "left", "right"}:
        display_key = key_token.capitalize()
    else:
        display_key = key_token.upper()
    parts.append(display_key)
    return HotkeySpec(modifiers=modifiers, vk=vk, text="+".join(parts))


class _NativeEventFilter(QAbstractNativeEventFilter):
    def __init__(self, owner: "HotkeyManager") -> None:
        super().__init__()
        self.owner = owner

    def nativeEventFilter(self, eventType, message):  # noqa: N802 - Qt API
        try:
            if eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and int(msg.wParam) == self.owner.hotkey_id:
                    self.owner._activate_once()
                    return True, 0
        except Exception:
            pass
        return False, 0


class HotkeyManager(QObject):
    activated = Signal()
    registration_failed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.hotkey_id = 0x5A31
        self._spec: HotkeySpec | None = None
        self._registered = False
        self._suspended = False
        self._last_activation = 0.0
        self._host = QWidget()
        self._host.setWindowFlag(Qt.Tool, True)
        self._host.setAttribute(Qt.WA_DontShowOnScreen, True)
        self._host.resize(1, 1)
        self._hwnd = int(self._host.winId())
        self._filter = _NativeEventFilter(self)
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        if app is not None:
            app.installNativeEventFilter(self._filter)

    def _activate_once(self) -> None:
        now = time.monotonic()
        if now - self._last_activation < 0.35:
            return
        self._last_activation = now
        self.activated.emit()

    @property
    def spec(self) -> HotkeySpec | None:
        return self._spec

    @property
    def registered(self) -> bool:
        return self._registered

    def register(self, value: str) -> tuple[bool, str]:
        try:
            spec = parse_hotkey(value)
        except HotkeyParseError as exc:
            return False, str(exc)
        self.unregister()
        if user32.RegisterHotKey(
            self._hwnd, self.hotkey_id, spec.modifiers | MOD_NOREPEAT, spec.vk
        ):
            self._spec = spec
            self._registered = True
            self._suspended = False
            log.info("Global hotkey registered: %s", spec.text)
            return True, spec.text
        error = ctypes.get_last_error()
        self._spec = spec
        self._registered = False
        message = (
            f"Комбинацию {spec.text} не удалось зарегистрировать: "
            "она уже занята другой программой."
        )
        log.warning("RegisterHotKey failed for %s, error %s", spec.text, error)
        self.registration_failed.emit(message)
        return False, message

    def unregister(self) -> None:
        if self._registered:
            user32.UnregisterHotKey(self._hwnd, self.hotkey_id)
            self._registered = False

    def suspend(self) -> None:
        if self._registered:
            user32.UnregisterHotKey(self._hwnd, self.hotkey_id)
            self._registered = False
            self._suspended = True

    def resume(self) -> tuple[bool, str]:
        if not self._suspended or not self._spec:
            return self._registered, self._spec.text if self._spec else ""
        self._suspended = False
        if user32.RegisterHotKey(
            self._hwnd,
            self.hotkey_id,
            self._spec.modifiers | MOD_NOREPEAT,
            self._spec.vk,
        ):
            self._registered = True
            return True, self._spec.text
        return False, "Комбинация занята другой программой."

    def shutdown(self) -> None:
        self.unregister()
        try:
            from PySide6.QtWidgets import QApplication

            app = QApplication.instance()
            if app is not None:
                app.removeNativeEventFilter(self._filter)
        except Exception:
            pass
        self._host.deleteLater()
