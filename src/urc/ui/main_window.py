"""The single window of Universal Russian Corrector.

Layout: a short header with the product name and the master switch, the hotkey
card, the three proofreading switches, the result of the last correction with
its undo action, and a one-line footer.  No tabs, no history, no statistics,
no charts — the window is a small system utility, not a text editor.
"""
from __future__ import annotations

import logging
from datetime import datetime

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QScrollArea,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME_RU, __version__
from ..controller import AppController
from ..models import CorrectionOutcome
from ..paths import logs_dir
from ..russian_plural import changes_phrase
from .dialogs import HotkeyDialog
from .theme import ThemeManager
from .widgets import Card, Divider, QuietButton, StatusDot, ToggleRow, ToggleSwitch

log = logging.getLogger(__name__)

_WINDOW_WIDTH = 560
_WINDOW_HEIGHT = 740


class MainWindow(QMainWindow):
    def __init__(self, controller: AppController, theme: ThemeManager) -> None:
        super().__init__()
        self.controller = controller
        self.theme = theme
        self.settings = controller.settings
        self._quitting = False
        self.setWindowTitle(APP_NAME_RU)
        self.setWindowIcon(theme.app_icon())
        self.resize(_WINDOW_WIDTH, _WINDOW_HEIGHT)
        self.setMinimumSize(500, 520)
        self._build_ui()
        self._build_tray()
        self._connect()
        self._refresh_settings()
        self._refresh_engine(controller.engine_status)
        self._refresh_undo(controller.undo_available)
        self._refresh_learning(controller.learning_stats())
        if controller.last_outcome() is not None:
            self._on_outcome(controller.last_outcome())
        self._fit_to_content()

    # ------------------------------------------------------------------- ui
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(20, 16, 20, 12)
        layout.setSpacing(12)

        layout.addWidget(self._build_header())
        layout.addWidget(self._build_hotkey_card())
        layout.addWidget(self._build_checks_card())
        layout.addWidget(self._build_learning_card())
        layout.addWidget(self._build_result_card())
        layout.addStretch(1)
        layout.addWidget(self._build_footer())

        # A scroll area keeps every label readable on small screens and at high
        # display scaling; the window itself stays compact.
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(root)
        self.setCentralWidget(scroll)
        self.theme.apply_window(self)

    def _build_header(self) -> QWidget:
        header = QWidget()
        row = QHBoxLayout(header)
        row.setContentsMargins(2, 0, 2, 0)
        row.setSpacing(12)
        logo = QLabel()
        logo.setPixmap(self.theme.app_icon().pixmap(40, 40))
        logo.setFixedSize(40, 40)
        row.addWidget(logo, 0, Qt.AlignmentFlag.AlignVCenter)

        titles = QVBoxLayout()
        titles.setSpacing(1)
        name = QLabel("Универсальный корректор")
        name.setObjectName("Title")
        subtitle = QLabel("Universal Russian Corrector")
        subtitle.setObjectName("Caption")
        titles.addWidget(name)
        titles.addWidget(subtitle)
        row.addLayout(titles, 1)

        state = QVBoxLayout()
        state.setSpacing(3)
        self.enabled_label = QLabel("Включён")
        self.enabled_label.setObjectName("Status")
        self.enabled_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.enabled_switch = ToggleSwitch()
        self.enabled_switch.setToolTip("Включить или выключить корректор")
        self.enabled_switch.toggled.connect(self.controller.set_enabled)
        state.addWidget(self.enabled_label, 0, Qt.AlignmentFlag.AlignRight)
        state.addWidget(self.enabled_switch, 0, Qt.AlignmentFlag.AlignRight)
        row.addLayout(state, 0)
        return header

    def _build_hotkey_card(self) -> QWidget:
        card = Card()
        label = QLabel("Горячая клавиша")
        label.setObjectName("Caption")
        card.add(label)

        row = QHBoxLayout()
        row.setSpacing(12)
        self.hotkey_label = QLabel(self.settings.hotkey)
        self.hotkey_label.setObjectName("Hotkey")
        row.addWidget(self.hotkey_label, 1)
        change = QuietButton("Изменить")
        change.clicked.connect(self._open_hotkey_dialog)
        row.addWidget(change, 0)
        card.add_layout(row)

        hint = QLabel("Выделите текст или поставьте курсор в поле и нажмите клавишу.")
        hint.setObjectName("Caption")
        hint.setWordWrap(True)
        card.add(hint)

        card.add(Divider())
        engine_row = QHBoxLayout()
        engine_row.setSpacing(8)
        self.engine_dot = StatusDot()
        engine_row.addWidget(self.engine_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        self.engine_label = QLabel("Движок запускается…")
        self.engine_label.setObjectName("Status")
        engine_row.addWidget(self.engine_label, 1)
        card.add_layout(engine_row)

        self.hotkey_message = QLabel("")
        self.hotkey_message.setObjectName("StatusWarn")
        self.hotkey_message.setWordWrap(True)
        self.hotkey_message.setVisible(False)
        card.add(self.hotkey_message)
        return card

    def _build_checks_card(self) -> QWidget:
        card = Card()
        heading = QLabel("Что проверять")
        heading.setObjectName("Caption")
        card.add(heading)
        definitions = [
            ("check_spelling", "Орфография", "Опечатки, пропущенные и лишние буквы"),
            ("check_grammar", "Грамматика", "Согласование слов и формы слов"),
            (
                "check_punctuation",
                "Пунктуация",
                "Запятые, тире, заглавные буквы и знак в конце",
            ),
        ]
        self.check_rows: dict[str, ToggleRow] = {}
        for index, (key, title, caption) in enumerate(definitions):
            if index:
                card.add(Divider())
            row = ToggleRow(title, caption, checked=bool(getattr(self.settings, key)))
            row.toggled.connect(
                lambda value, k=key: self.controller.update(**{k: bool(value)})
            )
            self.check_rows[key] = row
            card.add(row)
        note = QLabel("Пробелы и типографика исправляются всегда.")
        note.setObjectName("Caption")
        card.add(note)
        return card

    def _build_learning_card(self) -> QWidget:
        card = Card()
        heading = QLabel("Персональное обучение")
        heading.setObjectName("Caption")
        card.add(heading)
        self.learning_row = ToggleRow(
            "Учитывать мои правки",
            "Запоминает слова, отмены и стиль — только на этом компьютере",
            checked=bool(self.settings.learning_enabled),
        )
        self.learning_row.toggled.connect(
            lambda value: self.controller.update(learning_enabled=bool(value))
        )
        card.add(self.learning_row)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.learning_stats = QLabel("")
        self.learning_stats.setObjectName("Caption")
        self.learning_stats.setWordWrap(True)
        row.addWidget(self.learning_stats, 1)
        self.learning_reset = QuietButton("Сбросить")
        self.learning_reset.setIcon(self.theme.icon("undo", self.theme.colors.muted, 16))
        self.learning_reset.setToolTip(
            "Удалить персональные слова и правила и начать обучение заново"
        )
        self.learning_reset.clicked.connect(self._reset_learning)
        row.addWidget(self.learning_reset, 0, Qt.AlignmentFlag.AlignVCenter)
        card.add_layout(row)
        return card

    def _build_result_card(self) -> QWidget:
        card = Card(quiet=True)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.result_dot = StatusDot()
        row.addWidget(self.result_dot, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(3)
        self.result_title = QLabel("Пока нет исправлений")
        self.result_title.setObjectName("BodyStrong")
        self.result_caption = QLabel(
            "Результат последней проверки появится здесь."
        )
        self.result_caption.setObjectName("Caption")
        self.result_caption.setWordWrap(True)
        text.addWidget(self.result_title)
        text.addWidget(self.result_caption)
        row.addLayout(text, 1)
        self.undo_button = QuietButton("Отменить")
        self.undo_button.setIcon(self.theme.icon("undo", self.theme.colors.muted, 16))
        self.undo_button.setEnabled(False)
        self.undo_button.setToolTip(
            "Вернуть исходный текст последнего исправления (хранится 5 минут)"
        )
        self.undo_button.clicked.connect(self.controller.request_undo)
        row.addWidget(self.undo_button, 0, Qt.AlignmentFlag.AlignTop)
        card.add_layout(row)
        return card

    def _build_footer(self) -> QWidget:
        footer = QWidget()
        row = QHBoxLayout(footer)
        row.setContentsMargins(2, 0, 2, 0)
        row.setSpacing(8)
        self.footer_label = QLabel(f"Версия {__version__} · локально, без интернета")
        self.footer_label.setObjectName("Caption")
        row.addWidget(self.footer_label, 1)
        logs = QuietButton("Журнал")
        logs.setToolTip("Открыть папку с журналом приложения")
        logs.clicked.connect(self._open_logs)
        row.addWidget(logs, 0)
        return footer

    # ----------------------------------------------------------------- tray
    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(self.theme.tray_icon(), self)
        self.tray.setToolTip(APP_NAME_RU)
        menu = QMenu()
        open_action = QAction("Открыть корректор", self)
        open_action.triggered.connect(self.show_window)
        menu.addAction(open_action)
        self.tray_enabled = QAction("Корректор включён", self)
        self.tray_enabled.setCheckable(True)
        self.tray_enabled.setChecked(self.settings.enabled)
        self.tray_enabled.toggled.connect(self.controller.set_enabled)
        menu.addAction(self.tray_enabled)
        menu.addSeparator()
        self.tray_undo = QAction("Отменить последнее исправление", self)
        self.tray_undo.setEnabled(False)
        self.tray_undo.triggered.connect(self.controller.request_undo)
        menu.addAction(self.tray_undo)
        menu.addSeparator()
        quit_action = QAction("Выход", self)
        quit_action.triggered.connect(self._quit_app)
        menu.addAction(quit_action)
        self.tray_menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

    def _on_tray_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_window()

    # --------------------------------------------------------------- signals
    def _connect(self) -> None:
        c = self.controller
        c.settings_changed.connect(self._refresh_settings)
        c.engine_status_changed.connect(self._refresh_engine)
        c.busy_changed.connect(self._on_busy)
        c.undo_available_changed.connect(self._refresh_undo)
        c.activity.connect(self._on_activity)
        c.last_outcome_changed.connect(self._on_outcome)
        c.hotkey_error.connect(self._on_hotkey_error)
        c.learning_changed.connect(self._refresh_learning)

    # --------------------------------------------------------------- refresh
    def _refresh_settings(self) -> None:
        settings = self.controller.settings
        self.settings = settings
        self.enabled_switch.blockSignals(True)
        self.enabled_switch.setChecked(settings.enabled)
        self.enabled_switch.set_offset(1.0 if settings.enabled else 0.0)
        self.enabled_switch.blockSignals(False)
        self.enabled_label.setText("Включён" if settings.enabled else "Выключен")
        self.enabled_label.setObjectName("Status" if settings.enabled else "Caption")
        self.enabled_label.style().unpolish(self.enabled_label)
        self.enabled_label.style().polish(self.enabled_label)
        self.hotkey_label.setText(settings.hotkey)
        for key, row in self.check_rows.items():
            row.set_checked(bool(getattr(settings, key)))
        self.learning_row.set_checked(bool(settings.learning_enabled))
        if not settings.learning_enabled:
            self.learning_stats.setText(
                "Обучение выключено — исправления не запоминаются."
            )
        self.tray_enabled.blockSignals(True)
        self.tray_enabled.setChecked(settings.enabled)
        self.tray_enabled.blockSignals(False)
        self._refresh_engine(self.controller.engine_status)

    def _refresh_engine(self, status) -> None:
        state = getattr(status, "state", "starting")
        version = getattr(status, "version", "")
        if not self.settings.enabled:
            self.engine_dot.set_color(self.theme.colors.faint)
            self.engine_label.setText("Корректор выключен")
            self.engine_label.setObjectName("Status")
        elif state == "ready":
            self.engine_dot.set_color(self.theme.colors.ok)
            self.engine_label.setText(
                f"LanguageTool {version} · локальный движок".strip()
                if version
                else "Локальный движок готов"
            )
            self.engine_label.setObjectName("StatusOk")
        elif state == "starting":
            self.engine_dot.set_color(self.theme.colors.warn)
            self.engine_label.setText("Локальный движок запускается…")
            self.engine_label.setObjectName("StatusWarn")
        elif state in {"unavailable", "error"}:
            self.engine_dot.set_color(self.theme.colors.error)
            self.engine_label.setText(
                "Локальный словарь недоступен — работают встроенные правила"
            )
            self.engine_label.setObjectName("StatusError")
        else:
            self.engine_dot.set_color(self.theme.colors.faint)
            self.engine_label.setText("Локальный движок остановлен")
            self.engine_label.setObjectName("Status")
        self.engine_label.style().unpolish(self.engine_label)
        self.engine_label.style().polish(self.engine_label)

    def _refresh_undo(self, available: bool) -> None:
        self.undo_button.setEnabled(bool(available))
        self.tray_undo.setEnabled(bool(available))

    def _refresh_learning(self, stats) -> None:
        """Show only aggregate counters: the base keeps no readable history."""
        enabled = bool(getattr(stats, "enabled", True))
        ready = bool(getattr(stats, "ready", False))
        words = int(getattr(stats, "words", 0))
        rules = int(getattr(stats, "rules", 0))
        accepted = int(getattr(stats, "accepted", 0))
        reverted = int(getattr(stats, "reverted", 0))
        self.learning_row.set_checked(enabled)
        self.learning_reset.setEnabled(enabled)
        if not enabled:
            self.learning_stats.setText(
                "Обучение выключено — исправления не запоминаются."
            )
            return
        if not ready and not words and not rules:
            self.learning_stats.setText(
                "Готово к обучению: данные появятся после первых исправлений."
            )
            return
        if not words and not rules and not accepted and not reverted:
            self.learning_stats.setText(
                "Пока ничего не изучено. Правьте текст как обычно — обучение идёт само."
            )
            return
        self.learning_stats.setText(
            f"Слов: {words} · Правил: {rules} · Принято: {accepted} · Отменено: {reverted}"
        )

    def _reset_learning(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Сбросить обучение")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText("Удалить все персональные слова и правила?")
        box.setInformativeText(
            "Корректор снова начнёт работать только по общим правилам русского языка. "
            "Настройки, горячая клавиша и журнал не изменятся."
        )
        keep = box.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
        erase = box.addButton("Сбросить", QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(keep)
        box.exec()
        if box.clickedButton() is erase:
            self.controller.reset_learning()

    def _on_busy(self, busy: bool) -> None:
        self.undo_button.setEnabled(not busy and self.controller.undo_available)
        if busy:
            self.result_dot.set_color(self.theme.colors.warn)
            self.result_title.setText("Проверяю текст…")
            self.result_caption.setText("Результат появится через мгновение.")
        else:
            self._refresh_engine(self.controller.engine_status)

    def _on_outcome(self, outcome: CorrectionOutcome) -> None:
        if outcome.status == "corrected" and outcome.result is not None:
            count = outcome.result.change_count
            app_name = outcome.target.app_name if outcome.target else "приложение"
            self.result_dot.set_color(self.theme.colors.ok)
            self.result_title.setText(f"{changes_phrase(count)} · {app_name}")
            suffix = (
                "Исходный текст сохранён для отмены (5 минут)."
                if outcome.undo_available
                else "Автоматическая отмена недоступна."
            )
            self.result_caption.setText(
                f"{datetime.now().strftime('%H:%M')} · {suffix}"
            )
        elif outcome.status == "no_changes":
            self.result_dot.set_color(self.theme.colors.faint)
            self.result_title.setText("Ошибок не найдено")
            self.result_caption.setText(outcome.message)
        else:
            self.result_dot.set_color(self.theme.colors.error)
            self.result_title.setText("Текст не изменён")
            self.result_caption.setText(outcome.message)
        self._refresh_undo(self.controller.undo_available)

    def _on_activity(self, title: str, message: str, level: str) -> None:
        # Errors and notices are shown inside the window only; the application
        # never creates Windows notification toasts.
        if level == "success":
            return
        self.result_title.setText(title)
        self.result_caption.setText(message)
        self.result_dot.set_color(
            {
                "warning": self.theme.colors.warn,
                "error": self.theme.colors.error,
            }.get(level, self.theme.colors.faint)
        )

    def _on_hotkey_error(self, message: str) -> None:
        self.hotkey_message.setText(message)
        self.hotkey_message.setVisible(bool(message))

    # --------------------------------------------------------------- actions
    def _open_hotkey_dialog(self) -> None:
        dialog = HotkeyDialog(self.controller.hotkeys, self.settings.hotkey, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            ok, message = dialog.apply_hotkey(self.controller)
            self.hotkey_message.setText("" if ok else message)
            self.hotkey_message.setVisible(not ok)
            if ok:
                self.result_dot.set_color(self.theme.colors.ok)
                self.result_title.setText("Горячая клавиша изменена")
                self.result_caption.setText(message)

    def _open_logs(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(logs_dir())))

    def _fit_to_content(self) -> None:
        """Give the window the height of its content, capped by the screen.

        The learning card made the column taller than the fixed height of
        version 1.1.  On a small display the scroll area still keeps every
        control reachable; on a normal one nothing has to be scrolled.
        """
        content = self.centralWidget()
        if not isinstance(content, QScrollArea):
            return
        widget = content.widget()
        if widget is None:
            return
        hint = widget.sizeHint().height() + 2 * content.frameWidth() + 6
        limit = _WINDOW_HEIGHT
        screen = QApplication.primaryScreen()
        if screen is not None:
            limit = max(self.minimumHeight(), screen.availableGeometry().height() - 120)
        self.resize(self.width(), max(self.minimumHeight(), min(hint, limit)))

    # ---------------------------------------------------------------- window
    def show_window(self) -> None:
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def _quit_app(self) -> None:
        self._quitting = True
        if self.tray.isVisible():
            self.tray.hide()
        self.close()
        QApplication.quit()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._quitting or not QSystemTrayIcon.isSystemTrayAvailable():
            self._quitting = True
            event.accept()
            QApplication.quit()
            return
        # Closing the window keeps the utility in the notification area; there
        # is no notification toast, the tooltip of the tray icon is enough.
        event.ignore()
        self.hide()
