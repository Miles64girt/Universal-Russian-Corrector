"""Dark graphite design system for the corrector window.

Rules of the design:

* one dark theme only, no light theme and no theme switch;
* graphite surfaces, grey secondary text, light grey body text, white for the
  single most important element on the screen;
* no gradients, no bright accents, no decorative illustration;
* one type scale (11/13/15/19/26 px), one corner radius family (8/12 px).

The Qt style sheet is generated once from :class:`Palette` so every widget
shares the same values.
"""
from __future__ import annotations

import ctypes
import logging
from dataclasses import dataclass

from PySide6.QtCore import QObject
from PySide6.QtGui import QColor, QFont, QIcon, QPalette
from PySide6.QtWidgets import QApplication, QWidget

from ..paths import asset_path
from . import icons

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Palette:
    """The complete colour vocabulary of the application."""

    base: str = "#141414"
    surface: str = "#191919"
    surface_alt: str = "#1F1F1F"
    raised: str = "#232323"
    border: str = "#2B2B2B"
    border_strong: str = "#3A3A3A"
    text: str = "#E4E4E4"
    text_strong: str = "#FFFFFF"
    muted: str = "#9B9B9B"
    faint: str = "#6B6B6B"
    selection: str = "#333333"
    hover: str = "#262626"
    inverse_text: str = "#141414"
    ok: str = "#8FAE8B"
    warn: str = "#C3A46B"
    error: str = "#C98A83"


PALETTE = Palette()


def _qss(c: Palette) -> str:
    return f"""
    * {{
        outline: none;
    }}
    QWidget {{
        background: transparent;
        color: {c.text};
        font-family: "Segoe UI Variable Text", "Segoe UI", sans-serif;
        font-size: 13px;
    }}
    QMainWindow, QDialog, QWidget#Root {{
        background: {c.base};
    }}
    QFrame#Card {{
        background: {c.surface};
        border: 1px solid {c.border};
        border-radius: 12px;
    }}
    QFrame#CardQuiet {{
        background: {c.surface_alt};
        border: 1px solid {c.border};
        border-radius: 12px;
    }}
    QLabel {{
        background: transparent;
        border: none;
    }}
    QLabel#Display {{
        color: {c.text_strong};
        font-family: "Segoe UI Variable Display", "Segoe UI", sans-serif;
        font-size: 24px;
        font-weight: 600;
    }}
    QLabel#Title {{
        color: {c.text_strong};
        font-size: 15px;
        font-weight: 600;
    }}
    QLabel#Subtitle {{
        color: {c.muted};
        font-size: 13px;
    }}
    QLabel#Caption {{
        color: {c.faint};
        font-size: 12px;
    }}
    QLabel#Body {{
        color: {c.text};
        font-size: 13px;
    }}
    QLabel#BodyStrong {{
        color: {c.text_strong};
        font-size: 13px;
        font-weight: 600;
    }}
    QLabel#Muted {{
        color: {c.muted};
        font-size: 13px;
    }}
    QLabel#Hotkey {{
        color: {c.text_strong};
        font-family: "Cascadia Mono", "Consolas", monospace;
        font-size: 15px;
        font-weight: 600;
        padding: 2px 0;
    }}
    QLabel#Status {{
        color: {c.muted};
        font-size: 12px;
    }}
    QLabel#StatusOk {{
        color: {c.ok};
        font-size: 12px;
    }}
    QLabel#StatusWarn {{
        color: {c.warn};
        font-size: 12px;
    }}
    QLabel#StatusError {{
        color: {c.error};
        font-size: 12px;
    }}
    QPushButton {{
        background: {c.raised};
        color: {c.text};
        border: 1px solid {c.border_strong};
        border-radius: 8px;
        padding: 7px 14px;
        font-size: 13px;
    }}
    QPushButton:hover {{
        background: {c.hover};
        border-color: {c.border_strong};
    }}
    QPushButton:pressed {{
        background: {c.selection};
    }}
    QPushButton:disabled {{
        color: {c.faint};
        background: {c.surface_alt};
        border-color: {c.border};
    }}
    QPushButton#Primary {{
        background: {c.text};
        color: {c.inverse_text};
        border: 1px solid {c.text};
        font-weight: 600;
    }}
    QPushButton#Primary:hover {{
        background: {c.text_strong};
        border-color: {c.text_strong};
    }}
    QPushButton#Primary:disabled {{
        background: {c.raised};
        color: {c.faint};
        border-color: {c.border};
    }}
    QPushButton#Quiet {{
        background: transparent;
        border: 1px solid transparent;
        color: {c.muted};
        padding: 6px 8px;
    }}
    QPushButton#Quiet:hover {{
        background: {c.hover};
        color: {c.text};
    }}
    QPushButton#Quiet:disabled {{
        color: {c.faint};
        background: transparent;
    }}
    QLineEdit {{
        background: {c.surface_alt};
        border: 1px solid {c.border_strong};
        border-radius: 8px;
        padding: 10px 12px;
        color: {c.text_strong};
        font-family: "Cascadia Mono", "Consolas", monospace;
        font-size: 15px;
        selection-background-color: {c.selection};
        selection-color: {c.text_strong};
    }}
    QLineEdit:focus {{
        border-color: {c.muted};
    }}
    QScrollArea {{
        border: none;
        background: transparent;
    }}
    QScrollArea > QWidget > QWidget {{
        background: transparent;
    }}
    QMenu {{
        background: {c.surface};
        color: {c.text};
        border: 1px solid {c.border_strong};
        border-radius: 8px;
        padding: 6px;
    }}
    QMenu::item {{
        padding: 7px 28px 7px 12px;
        border-radius: 6px;
    }}
    QMenu::item:selected {{
        background: {c.selection};
        color: {c.text_strong};
    }}
    QMenu::separator {{
        height: 1px;
        background: {c.border};
        margin: 5px 8px;
    }}
    QToolTip {{
        background: {c.raised};
        color: {c.text};
        border: 1px solid {c.border_strong};
        padding: 5px 8px;
        border-radius: 6px;
    }}
    QMessageBox {{
        background: {c.base};
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 10px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: {c.border_strong};
        min-height: 32px;
        border-radius: 4px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {c.faint};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0;
    }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: transparent;
    }}
    """


class ThemeManager(QObject):
    """Applies the single dark theme and owns painted icons."""

    def __init__(self, app: QApplication) -> None:
        super().__init__(app)
        self.app = app
        self.colors = PALETTE
        self._icons: dict[tuple[str, str, int], QIcon] = {}

    # ------------------------------------------------------------- lifecycle
    def apply(self) -> None:
        app = self.app
        app.setStyleSheet(_qss(self.colors))
        palette = QPalette()
        palette.setColor(QPalette.ColorRole.Window, QColor(self.colors.base))
        palette.setColor(QPalette.ColorRole.WindowText, QColor(self.colors.text))
        palette.setColor(QPalette.ColorRole.Base, QColor(self.colors.surface))
        palette.setColor(QPalette.ColorRole.AlternateBase, QColor(self.colors.surface_alt))
        palette.setColor(QPalette.ColorRole.Text, QColor(self.colors.text))
        palette.setColor(QPalette.ColorRole.Button, QColor(self.colors.raised))
        palette.setColor(QPalette.ColorRole.ButtonText, QColor(self.colors.text))
        palette.setColor(QPalette.ColorRole.Highlight, QColor(self.colors.selection))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor(self.colors.text_strong))
        palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(self.colors.raised))
        palette.setColor(QPalette.ColorRole.ToolTipText, QColor(self.colors.text))
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(self.colors.faint))
        app.setPalette(palette)
        font = QFont("Segoe UI Variable Text", 10)
        font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        app.setFont(font)
        app.setWindowIcon(self.app_icon())

    def apply_window(self, window: QWidget) -> None:
        """Dark title bar and rounded corners, using documented DWM calls."""
        try:
            hwnd = int(window.winId())
        except Exception:
            return
        try:
            dwmapi = ctypes.WinDLL("dwmapi")
            dark = ctypes.c_int(1)
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd), ctypes.c_int(20), ctypes.byref(dark), ctypes.sizeof(dark)
            )
            corner = ctypes.c_int(2)
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd), ctypes.c_int(33), ctypes.byref(corner), ctypes.sizeof(corner)
            )
        except Exception:
            log.debug("DWM dark title bar unavailable", exc_info=True)

    # ----------------------------------------------------------------- icons
    def icon(self, name: str, color: str | None = None, size: int = 20) -> QIcon:
        color = color or self.colors.muted
        key = (name, color, size)
        cached = self._icons.get(key)
        if cached is not None:
            return cached
        result = icons.icon(name, color, size=size)
        self._icons[key] = result
        return result

    def app_icon(self) -> QIcon:
        path = asset_path("app.ico")
        if path.is_file():
            return QIcon(str(path))
        png = asset_path("app.png")
        if png.is_file():
            return QIcon(str(png))
        return icons.icon("check", self.colors.text, size=48)

    def tray_icon(self) -> QIcon:
        path = asset_path("tray.ico")
        if path.is_file():
            return QIcon(str(path))
        return self.app_icon()

