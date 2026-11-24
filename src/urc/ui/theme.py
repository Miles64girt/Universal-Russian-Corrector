"""Windows 11-inspired Fluent theme for PySide6."""
from __future__ import annotations

import ctypes
import logging
from dataclasses import dataclass

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QWidget

from ..paths import asset_path

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ThemeColors:
    dark: bool
    base: str
    surface: str
    surface_alt: str
    card: str
    border: str
    border_strong: str
    text: str
    muted: str
    faint: str
    accent: str
    accent_hover: str
    accent_soft: str
    success: str
    warning: str
    danger: str
    toggle_off: str
    nav_hover: str
    selection: str
    shadow: str


LIGHT = ThemeColors(
    dark=False,
    base="#F5F6F8",
    surface="#FFFFFF",
    surface_alt="#F8F9FB",
    card="#FFFFFF",
    border="#E3E6EB",
    border_strong="#CED3DB",
    text="#1B1C20",
    muted="#5F6673",
    faint="#8A919E",
    accent="#0F6BEF",
    accent_hover="#095BD2",
    accent_soft="#EAF1FF",
    success="#0B7A55",
    warning="#9A5B00",
    danger="#C42B1C",
    toggle_off="#C9CED8",
    nav_hover="#F1F4F8",
    selection="#DCE9FF",
    shadow="#12000000",
)

DARK = ThemeColors(
    dark=True,
    base="#17181C",
    surface="#1F2126",
    surface_alt="#23262C",
    card="#24272D",
    border="#343840",
    border_strong="#4A505C",
    text="#F2F4F7",
    muted="#A8AFBB",
    faint="#7D8592",
    accent="#63ADFF",
    accent_hover="#8AC3FF",
    accent_soft="#1B3350",
    success="#5AD6A1",
    warning="#F3B969",
    danger="#FF857D",
    toggle_off="#4A505B",
    nav_hover="#292C33",
    selection="#284666",
    shadow="#50000000",
)


def _detect_system_dark() -> bool:
    app = QGuiApplication.instance()
    if app is not None:
        try:
            scheme = app.styleHints().colorScheme()
            return scheme == Qt.ColorScheme.Dark
        except Exception:
            pass
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return not bool(value)
    except Exception:
        return False


def _qss(c: ThemeColors) -> str:
    return f"""
    * {{
        font-family: "Segoe UI Variable Text", "Segoe UI", "Inter", sans-serif;
        outline: none;
    }}
    QMainWindow, QDialog, QWidget#AppRoot {{
        background: {c.base};
        color: {c.text};
    }}
    QWidget {{
        color: {c.text};
        font-size: 10pt;
    }}
    QWidget#Content {{
        background: {c.base};
    }}
    QWidget#Sidebar {{
        background: {c.surface};
        border-right: 1px solid {c.border};
    }}
    QScrollArea {{
        border: none;
        background: transparent;
    }}
    QScrollArea > QWidget > QWidget {{
        background: transparent;
    }}
    QFrame#Card, QFrame#CardSoft {{
        background: {c.card};
        border: 1px solid {c.border};
        border-radius: 12px;
    }}
    QFrame#CardSoft {{
        background: {c.surface_alt};
    }}
    QFrame#Divider {{
        background: {c.border};
        max-height: 1px;
        border: none;
    }}
    QLabel {{
        background: transparent;
    }}
    QLabel#PageTitle {{
        font-family: "Segoe UI Variable Display", "Segoe UI", sans-serif;
        font-size: 25pt;
        font-weight: 600;
        color: {c.text};
    }}
    QLabel#SectionTitle {{
        font-family: "Segoe UI Variable Display", "Segoe UI", sans-serif;
        font-size: 14pt;
        font-weight: 600;
        color: {c.text};
    }}
    QLabel#CardTitle {{
        font-size: 11pt;
        font-weight: 600;
        color: {c.text};
    }}
    QLabel#Caption {{
        color: {c.muted};
        font-size: 9pt;
    }}
    QLabel#Muted {{
        color: {c.muted};
    }}
    QLabel#Faint {{
        color: {c.faint};
        font-size: 9pt;
    }}
    QLabel#Eyebrow {{
        color: {c.accent};
        font-size: 9pt;
        font-weight: 600;
    }}
    QLabel#ErrorLabel {{
        color: {c.danger};
        font-size: 9pt;
    }}
    QLabel#SuccessLabel {{
        color: {c.success};
        font-size: 9pt;
    }}
    QLabel#HotkeyDisplay {{
        background: {c.surface_alt};
        border: 1px solid {c.border};
        border-radius: 8px;
        padding: 7px 12px;
        font-family: "Cascadia Mono", "Consolas", monospace;
        font-size: 10.5pt;
        font-weight: 600;
        color: {c.text};
    }}
    QLabel#BrandTitle {{
        font-family: "Segoe UI Variable Display", "Segoe UI", sans-serif;
        font-size: 12pt;
        font-weight: 600;
        color: {c.text};
    }}
    QPushButton {{
        background: {c.surface_alt};
        color: {c.text};
        border: 1px solid {c.border};
        border-radius: 8px;
        padding: 7px 14px;
        min-height: 20px;
    }}
    QPushButton:hover {{
        background: {c.nav_hover};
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
        background: {c.accent};
        color: {"#08111F" if c.dark else "#FFFFFF"};
        border: 1px solid {c.accent};
        font-weight: 600;
        padding: 8px 16px;
    }}
    QPushButton#Primary:hover {{
        background: {c.accent_hover};
        border-color: {c.accent_hover};
    }}
    QPushButton#Primary:disabled {{
        background: {c.border};
        color: {c.faint};
        border-color: {c.border};
    }}
    QPushButton#Ghost {{
        background: transparent;
        border: 1px solid transparent;
        color: {c.accent};
        padding: 6px 10px;
    }}
    QPushButton#Ghost:hover {{
        background: {c.accent_soft};
        border-color: transparent;
    }}
    QPushButton#Danger {{
        background: transparent;
        border: 1px solid {c.border};
        color: {c.danger};
    }}
    QPushButton#Danger:hover {{
        background: {c.surface_alt};
        border-color: {c.danger};
    }}
    QPushButton#NavButton {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 8px;
        padding: 9px 12px;
        text-align: left;
        color: {c.muted};
        font-weight: 500;
        min-height: 22px;
    }}
    QPushButton#NavButton:hover {{
        background: {c.nav_hover};
        color: {c.text};
    }}
    QPushButton#NavButton:checked {{
        background: {c.accent_soft};
        color: {c.accent};
        font-weight: 600;
    }}
    QPushButton#Segment {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 7px;
        padding: 6px 12px;
        color: {c.muted};
        min-height: 20px;
    }}
    QPushButton#Segment:hover {{
        background: {c.nav_hover};
        color: {c.text};
    }}
    QPushButton#Segment:checked {{
        background: {c.card};
        color: {c.text};
        border-color: {c.border};
        font-weight: 600;
    }}
    QWidget#SegmentBar {{
        background: {c.surface_alt};
        border: 1px solid {c.border};
        border-radius: 9px;
    }}
    QLineEdit, QTextEdit, QPlainTextEdit, QComboBox {{
        background: {c.surface_alt};
        border: 1px solid {c.border};
        border-radius: 8px;
        padding: 7px 10px;
        color: {c.text};
        selection-background-color: {c.selection};
        selection-color: {c.text};
    }}
    QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{
        border: 1px solid {c.accent};
        background: {c.card};
    }}
    QLineEdit#HotkeyInput {{
        font-family: "Cascadia Mono", "Consolas", monospace;
        font-size: 12pt;
        padding: 12px;
        text-align: center;
    }}
    QComboBox::drop-down {{
        border: none;
        width: 24px;
    }}
    QComboBox QAbstractItemView {{
        background: {c.card};
        color: {c.text};
        border: 1px solid {c.border};
        selection-background-color: {c.accent_soft};
        selection-color: {c.text};
        border-radius: 7px;
        padding: 4px;
    }}
    QToolTip {{
        background: {c.card};
        color: {c.text};
        border: 1px solid {c.border};
        padding: 5px 8px;
        border-radius: 6px;
    }}
    QMenu {{
        background: {c.card};
        color: {c.text};
        border: 1px solid {c.border};
        border-radius: 8px;
        padding: 5px;
    }}
    QMenu::item {{
        padding: 7px 26px 7px 12px;
        border-radius: 5px;
    }}
    QMenu::item:selected {{
        background: {c.accent_soft};
        color: {c.text};
    }}
    QMenu::separator {{
        height: 1px;
        background: {c.border};
        margin: 5px 8px;
    }}
    QTableWidget {{
        background: {c.card};
        border: 1px solid {c.border};
        border-radius: 10px;
        gridline-color: transparent;
        color: {c.text};
        selection-background-color: {c.accent_soft};
        selection-color: {c.text};
        alternate-background-color: {c.surface_alt};
    }}
    QHeaderView::section {{
        background: {c.surface_alt};
        color: {c.muted};
        border: none;
        border-bottom: 1px solid {c.border};
        padding: 9px 10px;
        font-size: 9pt;
        font-weight: 600;
    }}
    QTableWidget::item {{
        padding: 8px 10px;
        border: none;
    }}
    QTableWidget::item:selected {{
        background: {c.accent_soft};
        color: {c.text};
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 10px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: {c.border_strong};
        min-height: 30px;
        border-radius: 5px;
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
    QScrollBar:horizontal {{
        background: transparent;
        height: 10px;
        margin: 2px;
    }}
    QScrollBar::handle:horizontal {{
        background: {c.border_strong};
        min-width: 30px;
        border-radius: 5px;
    }}
    QCheckBox {{
        spacing: 8px;
        color: {c.text};
    }}
    QCheckBox::indicator {{
        width: 17px;
        height: 17px;
        border: 1px solid {c.border_strong};
        border-radius: 4px;
        background: {c.surface_alt};
    }}
    QCheckBox::indicator:checked {{
        background: {c.accent};
        border-color: {c.accent};
    }}
    QStatusBar {{
        background: transparent;
        color: {c.muted};
    }}
    QMessageBox {{
        background: {c.base};
    }}
    QListWidget {{
        background: transparent;
        border: none;
        color: {c.text};
    }}
    QListWidget::item {{
        border-radius: 8px;
        padding: 9px 10px;
    }}
    QListWidget::item:selected {{
        background: {c.accent_soft};
        color: {c.text};
    }}
    QWidget#ActivityBanner {{
        background: {c.accent_soft};
        border: 1px solid {c.border};
        border-radius: 9px;
    }}
    QLabel#ActivityText {{
        color: {c.text};
    }}
    QFrame#EmptyState {{
        background: {c.surface_alt};
        border: 1px dashed {c.border_strong};
        border-radius: 12px;
    }}
    QFrame#HeroCard {{
        background: {c.accent_soft};
        border: 1px solid {c.border};
        border-radius: 14px;
    }}
    """


class ThemeManager(QObject):
    changed = Signal(object)

    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self.app = app
        self.mode = "system"
        self.colors = LIGHT
        self._apply_sequence = 0
        self._icon_cache: dict[tuple[str, str, int, int], QIcon] = {}
        try:
            hints = app.styleHints()
            hints.colorSchemeChanged.connect(self._system_scheme_changed)
        except Exception:
            pass

    def _system_scheme_changed(self, *_args) -> None:
        if self.mode == "system":
            self.apply("system")

    def is_dark(self) -> bool:
        return self.colors.dark

    def resolve(self, mode: str) -> ThemeColors:
        if mode == "dark":
            return DARK
        if mode == "light":
            return LIGHT
        return DARK if _detect_system_dark() else LIGHT

    def apply(self, mode: str) -> ThemeColors:
        self.mode = mode if mode in {"system", "light", "dark"} else "system"
        colors = self.resolve(self.mode)
        self.colors = colors
        self._apply_sequence += 1
        app = self.app
        app.setStyleSheet(_qss(colors))
        palette = QPalette()
        palette.setColor(QPalette.ColorRole.Window, QColor(colors.base))
        palette.setColor(QPalette.ColorRole.WindowText, QColor(colors.text))
        palette.setColor(QPalette.ColorRole.Base, QColor(colors.card))
        palette.setColor(QPalette.ColorRole.AlternateBase, QColor(colors.surface_alt))
        palette.setColor(QPalette.ColorRole.Text, QColor(colors.text))
        palette.setColor(QPalette.ColorRole.Button, QColor(colors.surface))
        palette.setColor(QPalette.ColorRole.ButtonText, QColor(colors.text))
        palette.setColor(QPalette.ColorRole.Highlight, QColor(colors.accent))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF" if not colors.dark else "#08111F"))
        palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(colors.card))
        palette.setColor(QPalette.ColorRole.ToolTipText, QColor(colors.text))
        app.setPalette(palette)
        font = QFont("Segoe UI Variable Text", 10)
        font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        app.setFont(font)
        self._icon_cache.clear()
        self.changed.emit(colors)
        return colors

    def icon(self, name: str, color: str | None = None, size: int = 20) -> QIcon:
        color = color or self.colors.muted
        key = (name, color, size, self._apply_sequence)
        cached = self._icon_cache.get(key)
        if cached is not None:
            return cached
        path = asset_path("icons", f"{name}.svg")
        dpr = 2.0
        pixmap = QPixmap(int(size * dpr), int(size * dpr))
        pixmap.setDevicePixelRatio(dpr)
        pixmap.fill(Qt.GlobalColor.transparent)
        if path.is_file():
            renderer = QSvgRenderer(str(path))
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            renderer.render(painter)
            painter.end()
            tinted = QPixmap(pixmap.size())
            tinted.setDevicePixelRatio(dpr)
            tinted.fill(Qt.GlobalColor.transparent)
            painter = QPainter(tinted)
            painter.drawPixmap(0, 0, pixmap)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            painter.fillRect(tinted.rect(), QColor(color))
            painter.end()
            pixmap = tinted
        icon = QIcon(pixmap)
        self._icon_cache[key] = icon
        return icon

    def apply_window(self, window: QWidget) -> None:
        try:
            hwnd = int(window.winId())
        except Exception:
            return
        try:
            dwmapi = ctypes.WinDLL("dwmapi")
            dark_value = ctypes.c_int(1 if self.colors.dark else 0)
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd),
                ctypes.c_int(20),
                ctypes.byref(dark_value),
                ctypes.sizeof(dark_value),
            )
            corner = ctypes.c_int(2)
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd),
                ctypes.c_int(33),
                ctypes.byref(corner),
                ctypes.sizeof(corner),
            )
        except Exception:
            pass

    def app_icon(self) -> QIcon:
        return QIcon(str(asset_path("app.ico")))
