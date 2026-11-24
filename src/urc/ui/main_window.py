"""Main settings window with tray integration and floating action button."""
from __future__ import annotations

import logging
from datetime import datetime

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, APP_NAME_RU, __version__
from ..controller import AppController
from ..history import HistoryEntry
from ..models import CaretProbe, CorrectionOutcome
from ..paths import docs_dir, logs_dir
from .dialogs import HotkeyDialog
from .floating import FloatingCorrectorButton
from .theme import ThemeManager
from .widgets import (
    ActivityBanner,
    Card,
    EmptyState,
    KeyValueRow,
    NavButton,
    SegmentedControl,
    StatusPill,
    ToggleRow,
    ToggleSwitch,
    divider,
    page_title,
)

log = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    def __init__(self, controller: AppController, theme: ThemeManager) -> None:
        super().__init__()
        self.controller = controller
        self.theme = theme
        self.settings = controller.settings
        self._quitting = False
        self._tray_hint_shown = False
        self._applied_theme_mode = ""
        self._last_success: CorrectionOutcome | None = None
        self._history_entries: list[HistoryEntry] = []
        self.setWindowTitle(f"{APP_NAME_RU}")
        self.setWindowIcon(theme.app_icon())
        self.resize(1100, 760)
        self.setMinimumSize(900, 620)
        self._build_ui()
        self._build_tray()
        self._build_floating()
        self._connect()
        self._refresh_all()
        self._apply_theme(force=True)
        self._set_page(0)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("AppRoot")
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self._build_sidebar())
        root_layout.addWidget(self._build_content(), 1)
        self.setCentralWidget(root)

    def _build_sidebar(self) -> QWidget:
        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(244)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(16, 20, 16, 16)
        layout.setSpacing(8)

        brand = QWidget()
        brand_layout = QHBoxLayout(brand)
        brand_layout.setContentsMargins(4, 0, 0, 0)
        brand_layout.setSpacing(10)
        icon_label = QLabel()
        icon_label.setPixmap(self.theme.app_icon().pixmap(34, 34))
        brand_layout.addWidget(icon_label)
        text_layout = QVBoxLayout()
        text_layout.setSpacing(0)
        title = QLabel("Русский корректор")
        title.setObjectName("BrandTitle")
        subtitle = QLabel("Universal Russian")
        subtitle.setObjectName("Faint")
        text_layout.addWidget(title)
        text_layout.addWidget(subtitle)
        brand_layout.addLayout(text_layout, 1)
        layout.addWidget(brand)
        layout.addSpacing(18)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: list[NavButton] = []
        entries = [
            ("Главная", "home"),
            ("История", "history"),
            ("Настройки", "settings"),
            ("Помощь", "help"),
        ]
        for index, (text, icon) in enumerate(entries):
            button = NavButton(text, icon, self.theme)
            button.clicked.connect(lambda _checked=False, i=index: self._set_page(i))
            self.nav_group.addButton(button, index)
            self.nav_buttons.append(button)
            layout.addWidget(button)
        layout.addStretch(1)

        status_card = Card(soft=True)
        status_card.layout().setContentsMargins(12, 11, 12, 11)
        status_card.layout().setSpacing(5)
        self.sidebar_pill = StatusPill()
        status_card.add(self.sidebar_pill)
        self.sidebar_hotkey = QLabel(self.settings.hotkey)
        self.sidebar_hotkey.setObjectName("HotkeyDisplay")
        self.sidebar_hotkey.setAlignment(Qt.AlignmentFlag.AlignCenter)
        status_card.add(self.sidebar_hotkey)
        hint = QLabel("Выделите текст или поставьте курсор в поле")
        hint.setObjectName("Faint")
        hint.setWordWrap(True)
        status_card.add(hint)
        layout.addWidget(status_card)
        layout.addSpacing(8)
        version = QLabel(f"Версия {__version__} · Windows 11")
        version.setObjectName("Faint")
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(version)
        return sidebar

    def _build_content(self) -> QWidget:
        content = QWidget()
        content.setObjectName("Content")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(28, 20, 28, 16)
        layout.setSpacing(12)
        self.activity_banner = ActivityBanner()
        layout.addWidget(self.activity_banner)
        self.stack = QStackedWidget()
        self.home_page = self._build_home_page()
        self.history_page = self._build_history_page()
        self.settings_page = self._build_settings_page()
        self.help_page = self._build_help_page()
        for page in (self.home_page, self.history_page, self.settings_page, self.help_page):
            self.stack.addWidget(page)
        layout.addWidget(self.stack, 1)
        return content

    @staticmethod
    def _scroll_page(body: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        return scroll

    def _build_home_page(self) -> QWidget:
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 6, 24)
        layout.setSpacing(16)
        header = page_title(
            "Русский текст без ошибок",
            "Исправляйте орфографию, грамматику и пунктуацию прямо в активном приложении.",
        )
        layout.addWidget(header)

        hero = QFrame()
        hero.setObjectName("HeroCard")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(22, 18, 22, 18)
        hero_layout.setSpacing(24)
        left = QVBoxLayout()
        left.setSpacing(5)
        self.hero_title = QLabel("Корректор включён")
        self.hero_title.setObjectName("SectionTitle")
        left.addWidget(self.hero_title)
        self.hero_caption = QLabel(
            "Выделите текст или поставьте курсор в поле в любом приложении "
            "и нажмите горячую клавишу."
        )
        self.hero_caption.setObjectName("Muted")
        self.hero_caption.setWordWrap(True)
        left.addWidget(self.hero_caption)
        left.addSpacing(9)
        self.enabled_switch = ToggleSwitch()
        self.enabled_switch.setChecked(self.settings.enabled)
        self.enabled_switch.toggled.connect(self.controller.set_enabled)
        left.addWidget(self.enabled_switch, 0, Qt.AlignmentFlag.AlignLeft)
        hero_layout.addLayout(left, 1)

        right = QVBoxLayout()
        right.setSpacing(6)
        hotkey_caption = QLabel("ГОРЯЧАЯ КЛАВИША")
        hotkey_caption.setObjectName("Eyebrow")
        right.addWidget(hotkey_caption, 0, Qt.AlignmentFlag.AlignRight)
        self.home_hotkey = QLabel(self.settings.hotkey)
        self.home_hotkey.setObjectName("HotkeyDisplay")
        self.home_hotkey.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right.addWidget(self.home_hotkey)
        change_hotkey = QPushButton("Изменить")
        change_hotkey.setObjectName("Ghost")
        change_hotkey.setCursor(Qt.CursorShape.PointingHandCursor)
        change_hotkey.clicked.connect(self._open_hotkey_dialog)
        right.addWidget(change_hotkey, 0, Qt.AlignmentFlag.AlignRight)
        hero_layout.addLayout(right)
        layout.addWidget(hero)

        checks = Card()
        checks.layout().addWidget(self._card_title("Что проверять", "Настройки применяются к следующему исправлению."))
        self.check_rows: dict[str, ToggleRow] = {}
        check_defs = [
            ("check_punctuation", "Пунктуация", "Запятые, тире и знаки в конце предложения"),
            ("check_grammar", "Грамматика", "Согласование слов и формы слов"),
            ("check_spelling", "Орфография", "Опечатки и словарные ошибки"),
            ("check_typography", "Пробелы и типографика", "Двойные пробелы, лишние знаки"),
        ]
        for index, (key, title, caption) in enumerate(check_defs):
            row = ToggleRow(title, caption, checked=bool(getattr(self.settings, key)))
            row.toggled.connect(lambda value, k=key: self.controller.update(**{k: value}))
            self.check_rows[key] = row
            if index:
                checks.add(divider())
            checks.add(row)
        layout.addWidget(checks)

        columns = QHBoxLayout()
        columns.setSpacing(16)
        engine_card = Card()
        engine_head = QHBoxLayout()
        engine_head.setSpacing(10)
        engine_icon = QLabel()
        engine_icon.setPixmap(self.theme.icon("shield", self.theme.colors.accent, 21).pixmap(21, 21))
        engine_head.addWidget(engine_icon)
        engine_head.addWidget(self._card_title("Локальный движок"))
        engine_head.addStretch(1)
        self.engine_pill = StatusPill()
        engine_head.addWidget(self.engine_pill)
        engine_card.add_layout(engine_head)
        self.engine_version = QLabel("LanguageTool · проверка запускается…")
        self.engine_version.setObjectName("CardTitle")
        engine_card.add(self.engine_version)
        self.engine_detail = QLabel(
            "Русские правила работают на этом компьютере. Интернет не используется."
        )
        self.engine_detail.setObjectName("Caption")
        self.engine_detail.setWordWrap(True)
        engine_card.add(self.engine_detail)
        engine_card.add_stretch()
        columns.addWidget(engine_card, 1)

        privacy = Card()
        privacy_head = QHBoxLayout()
        privacy_head.setSpacing(10)
        shield = QLabel()
        shield.setPixmap(self.theme.icon("shield", self.theme.colors.success, 21).pixmap(21, 21))
        privacy_head.addWidget(shield)
        privacy_head.addWidget(self._card_title("Приватность по умолчанию"))
        privacy_head.addStretch(1)
        privacy.add_layout(privacy_head)
        privacy_text = QLabel(
            "Текст не отправляется в интернет. Поля паролей пропускаются. "
            "Буфер обмена восстанавливается после каждой вставки."
        )
        privacy_text.setObjectName("Caption")
        privacy_text.setWordWrap(True)
        privacy.add(privacy_text)
        self.history_state_label = QLabel("История исправлений выключена")
        self.history_state_label.setObjectName("SuccessLabel")
        privacy.add(self.history_state_label)
        privacy.add_stretch()
        columns.addWidget(privacy, 1)
        layout.addLayout(columns)

        last = Card()
        last_row = QHBoxLayout()
        last_row.setSpacing(12)
        text_layout = QVBoxLayout()
        text_layout.setSpacing(3)
        self.last_title = QLabel("Пока нет исправлений")
        self.last_title.setObjectName("CardTitle")
        self.last_caption = QLabel(
            "Нажмите горячую клавишу в любом приложении — результат появится здесь."
        )
        self.last_caption.setObjectName("Caption")
        self.last_caption.setWordWrap(True)
        text_layout.addWidget(self.last_title)
        text_layout.addWidget(self.last_caption)
        last_row.addLayout(text_layout, 1)
        self.undo_button = QPushButton("Отменить последнее")
        self.undo_button.setObjectName("Ghost")
        self.undo_button.setEnabled(False)
        self.undo_button.clicked.connect(self.controller.request_undo)
        last_row.addWidget(self.undo_button)
        last.add_layout(last_row)
        layout.addWidget(last)
        layout.addStretch(1)
        privacy_footer = QLabel(
            "Universal Russian Corrector · всё работает офлайн, без регистрации и подписки."
        )
        privacy_footer.setObjectName("Faint")
        privacy_footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(privacy_footer)
        return self._scroll_page(body)

    @staticmethod
    def _row_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("Muted")
        return label

    @staticmethod
    def _card_title(title: str, caption: str = "") -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        title_label = QLabel(title)
        title_label.setObjectName("CardTitle")
        layout.addWidget(title_label)
        if caption:
            caption_label = QLabel(caption)
            caption_label.setObjectName("Caption")
            caption_label.setWordWrap(True)
            layout.addWidget(caption_label)
        return widget

    def _build_history_page(self) -> QWidget:
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 6, 24)
        layout.setSpacing(16)
        header = page_title(
            "История исправлений",
            "Локальные записи о том, что было исправлено. Тексты сохраняются только по вашему выбору.",
        )
        layout.addWidget(header)

        header_row = QHBoxLayout()
        header_row.addStretch(1)
        self.history_undo_btn = QPushButton("Отменить последнее")
        self.history_undo_btn.setEnabled(False)
        self.history_undo_btn.clicked.connect(self.controller.request_undo)
        header_row.addWidget(self.history_undo_btn)
        self.clear_history_btn = QPushButton("Очистить историю")
        self.clear_history_btn.setObjectName("Danger")
        self.clear_history_btn.clicked.connect(self._confirm_clear_history)
        header_row.addWidget(self.clear_history_btn)
        layout.addLayout(header_row)

        self.history_settings_card = Card(soft=True)
        self.history_save_row = ToggleRow(
            "Сохранять историю",
            "Записи хранятся в SQLite на этом компьютере. По умолчанию выключено.",
            checked=self.settings.save_history,
        )
        self.history_save_row.toggled.connect(self.controller.set_save_history)
        self.history_texts_row = ToggleRow(
            "Сохранять тексты целиком",
            "Если выключено, в истории останутся только приложение, время и число исправлений.",
            checked=self.settings.save_history_texts,
        )
        self.history_texts_row.toggled.connect(self.controller.set_history_texts)
        self.history_settings_card.add(self.history_save_row)
        self.history_settings_card.add(divider())
        self.history_settings_card.add(self.history_texts_row)
        layout.addWidget(self.history_settings_card)

        self.history_empty = EmptyState(
            "История пока пуста",
            "Включите сохранение истории и исправьте первый текст. "
            "Данные останутся на этом компьютере.",
        )
        self.history_enable_btn = QPushButton("Включить историю")
        self.history_enable_btn.setObjectName("Primary")
        self.history_enable_btn.clicked.connect(
            lambda: self.controller.set_save_history(True)
        )
        self.history_empty.add_action(self.history_enable_btn)
        layout.addWidget(self.history_empty)

        self.history_content = QWidget()
        history_layout = QVBoxLayout(self.history_content)
        history_layout.setContentsMargins(0, 0, 0, 0)
        history_layout.setSpacing(12)
        self.history_table = QTableWidget(0, 4)
        self.history_table.setHorizontalHeaderLabels(
            ["Время", "Приложение", "Изменения", "Фрагмент"]
        )
        self.history_table.verticalHeader().setVisible(False)
        self.history_table.setShowGrid(False)
        self.history_table.setAlternatingRowColors(True)
        self.history_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.history_table.setSelectionMode(
            QTableWidget.SelectionMode.SingleSelection
        )
        self.history_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.history_table.horizontalHeader().setStretchLastSection(True)
        self.history_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.history_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        self.history_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.ResizeToContents
        )
        self.history_table.verticalHeader().setDefaultSectionSize(38)
        self.history_table.itemSelectionChanged.connect(self._history_selection_changed)
        history_layout.addWidget(self.history_table, 1)

        preview = Card(soft=True)
        preview.layout().addWidget(self._card_title("Подробности"))
        preview_columns = QHBoxLayout()
        preview_columns.setSpacing(12)
        before_col = QVBoxLayout()
        before_label = QLabel("До")
        before_label.setObjectName("Eyebrow")
        before_col.addWidget(before_label)
        self.history_before = QTextEdit()
        self.history_before.setReadOnly(True)
        self.history_before.setPlaceholderText("Текст не сохраняется")
        self.history_before.setFixedHeight(110)
        before_col.addWidget(self.history_before)
        after_col = QVBoxLayout()
        after_label = QLabel("После")
        after_label.setObjectName("Eyebrow")
        after_col.addWidget(after_label)
        self.history_after = QTextEdit()
        self.history_after.setReadOnly(True)
        self.history_after.setPlaceholderText("Текст не сохраняется")
        self.history_after.setFixedHeight(110)
        after_col.addWidget(self.history_after)
        preview_columns.addLayout(before_col, 1)
        preview_columns.addLayout(after_col, 1)
        preview.layout().addLayout(preview_columns)
        history_layout.addWidget(preview)
        layout.addWidget(self.history_content, 1)
        layout.addStretch(0)
        return self._scroll_page(body)

    def _build_settings_page(self) -> QWidget:
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 6, 24)
        layout.setSpacing(16)
        layout.addWidget(
            page_title("Настройки", "Поведение, внешний вид и безопасность корректора.")
        )

        appearance = Card()
        appearance.add(self._card_title("Внешний вид"))
        appearance.add(self._row_label("Тема оформления"))
        self.theme_control = SegmentedControl(
            [("system", "Системная"), ("light", "Светлая"), ("dark", "Тёмная")],
            self.settings.theme,
        )
        self.theme_control.changed.connect(self.controller.set_theme)
        appearance.add(self.theme_control)
        self.notifications_row = ToggleRow(
            "Показывать уведомления",
            "Короткие сообщения о результате проверки в области уведомлений.",
            checked=self.settings.show_notifications,
        )
        self.notifications_row.toggled.connect(
            lambda value: self.controller.update(show_notifications=value)
        )
        appearance.add(divider())
        appearance.add(KeyValueRow("Язык проверки", "Русский (ru-RU)"))
        language_caption = QLabel(
            "В этой версии доступен только русский язык. Английские слова и "
            "латиница сохраняются без изменения."
        )
        language_caption.setObjectName("Caption")
        language_caption.setWordWrap(True)
        appearance.add(language_caption)
        appearance.add(divider())
        appearance.add(self.notifications_row)
        self.start_minimized_row = ToggleRow(
            "Запускать свёрнутым",
            "При обычном запуске окно будет скрыто, программа останется в области уведомлений.",
            checked=self.settings.start_minimized,
        )
        self.start_minimized_row.toggled.connect(
            lambda value: self.controller.update(start_minimized=value)
        )
        appearance.add(divider())
        appearance.add(self.start_minimized_row)
        layout.addWidget(appearance)

        hotkey_card = Card()
        hotkey_card.add(self._card_title("Горячая клавиша", "Работает глобально, поверх активного приложения."))
        hotkey_row = QHBoxLayout()
        hotkey_row.setSpacing(10)
        self.settings_hotkey = QLabel(self.settings.hotkey)
        self.settings_hotkey.setObjectName("HotkeyDisplay")
        hotkey_row.addWidget(self.settings_hotkey)
        hotkey_row.addStretch(1)
        change = QPushButton("Изменить комбинацию")
        change.setObjectName("Primary")
        change.clicked.connect(self._open_hotkey_dialog)
        hotkey_row.addWidget(change)
        hotkey_card.add_layout(hotkey_row)
        self.hotkey_message = QLabel("")
        self.hotkey_message.setObjectName("Caption")
        self.hotkey_message.setWordWrap(True)
        hotkey_card.add(self.hotkey_message)
        layout.addWidget(hotkey_card)

        startup = Card()
        startup.add(self._card_title("Запуск вместе с Windows"))
        self.autostart_row = ToggleRow(
            "Автозапуск",
            "Добавляет приложение в автозагрузку текущего пользователя Windows.",
            checked=self.settings.autostart,
        )
        self.autostart_row.toggled.connect(self._on_autostart_toggled)
        startup.add(self.autostart_row)
        self.autostart_message = QLabel("")
        self.autostart_message.setObjectName("Caption")
        startup.add(self.autostart_message)
        layout.addWidget(startup)

        extras = Card()
        extras.add(self._card_title("Дополнительные возможности"))
        self.floating_row = ToggleRow(
            "Плавающая кнопка у поля ввода",
            "Небольшая кнопка рядом с активным полем. Не забирает фокус и не перекрывает текст.",
            checked=self.settings.floating_button,
        )
        self.floating_row.toggled.connect(self.controller.set_floating_button)
        extras.add(self.floating_row)
        extras.add(divider())
        self.clipboard_row = ToggleRow(
            "Резервный режим через буфер обмена",
            "Используется только после проверки UI Automation, что поле не является паролем. "
            "Исходное содержимое буфера обмена восстанавливается.",
            checked=self.settings.clipboard_fallback,
        )
        self.clipboard_row.toggled.connect(
            lambda value: self.controller.update(clipboard_fallback=value)
        )
        extras.add(self.clipboard_row)
        layout.addWidget(extras)

        engine = Card()
        engine_head = QHBoxLayout()
        engine_head.addWidget(self._card_title("Движок и диагностика"))
        engine_head.addStretch(1)
        self.settings_engine_pill = StatusPill()
        engine_head.addWidget(self.settings_engine_pill)
        engine.add_layout(engine_head)
        self.settings_engine_text = QLabel("")
        self.settings_engine_text.setObjectName("Caption")
        self.settings_engine_text.setWordWrap(True)
        engine.add(self.settings_engine_text)
        engine_actions = QHBoxLayout()
        engine_actions.addStretch(1)
        logs = QPushButton("Открыть журнал")
        logs.clicked.connect(self._open_logs)
        engine_actions.addWidget(logs)
        diag = QPushButton("Диагностика")
        diag.clicked.connect(self._save_diagnostics)
        engine_actions.addWidget(diag)
        docs = QPushButton("Документация")
        docs.clicked.connect(self._open_docs)
        engine_actions.addWidget(docs)
        engine.add_layout(engine_actions)
        layout.addWidget(engine)

        security = Card(soft=True)
        security.add(self._card_title("Безопасность"))
        bullets = [
            "Текст не отправляется в интернет: LanguageTool работает на 127.0.0.1.",
            "Глобальная клавиша зарегистрирована через Windows, без перехвата нажатий.",
            "Поля паролей и защищённые окна не читаются и не изменяются.",
            "Буфер обмена восстанавливается, временный текст не остаётся в нём.",
            "История по умолчанию выключена и хранится только локально.",
        ]
        for text in bullets:
            label = QLabel("•  " + text)
            label.setObjectName("Muted")
            label.setWordWrap(True)
            security.add(label)
        layout.addWidget(security)
        layout.addStretch(1)
        return self._scroll_page(body)

    def _build_help_page(self) -> QWidget:
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 6, 24)
        layout.setSpacing(16)
        layout.addWidget(
            page_title("Как пользоваться", "Четыре шага, одна горячая клавиша.")
        )

        steps = Card()
        step_defs = [
            ("1", "Откройте любое приложение", "Telegram, браузер, Word, Obsidian, почта — любое поле ввода."),
            ("2", "Напишите или выделите текст", "Если ничего не выделено, корректор попробует проверить всё поле."),
            ("3", "Нажмите горячую клавишу", f"По умолчанию {self.settings.hotkey}. Текст заменится на исправленный."),
            ("4", "Проверьте результат", "Если что-то пошло не так, нажмите «Отменить последнее» в приложении."),
        ]
        for index, (number, title, caption) in enumerate(step_defs):
            row = QHBoxLayout()
            row.setSpacing(12)
            badge = QLabel(number)
            badge.setFixedSize(28, 28)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setStyleSheet(
                f"background:{self.theme.colors.accent_soft}; color:{self.theme.colors.accent};"
                "border-radius:14px; font-weight:700;"
            )
            row.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
            text = QVBoxLayout()
            text.setSpacing(2)
            t = QLabel(title)
            t.setObjectName("CardTitle")
            c = QLabel(caption)
            c.setObjectName("Caption")
            c.setWordWrap(True)
            text.addWidget(t)
            text.addWidget(c)
            row.addLayout(text, 1)
            steps.add_layout(row)
            if index < len(step_defs) - 1:
                steps.add(divider())
        layout.addWidget(steps)

        limitations = Card()
        limitations.add(
            self._card_title(
                "Поддержка приложений",
                "Корректор не заявляет о поддержке того, что не было проверено на этой сборке.",
            )
        )
        support = [
            ("Блокнот Windows", "Поддерживается архитектурно; ждёт ручной приёмки"),
            ("Google Chrome и поля веб-сайтов", "Поля Edit/textarea; contenteditable — по выделению"),
            ("Microsoft Word", "Только выделенный фрагмент; полный документ не заменяется"),
            ("Telegram Desktop", "Проверьте на своей версии; поддержка не заявляется без теста"),
            ("Obsidian", "Только выделенный фрагмент или проверенное поле"),
            ("Discord / WhatsApp / Firefox", "Не проверялись в этой сборке; без обещаний поддержки"),
        ]
        for app, note in support:
            row = KeyValueRow(app, note)
            row.value.setObjectName("Caption")
            limitations.add(row)
        layout.addWidget(limitations)

        security = Card(soft=True)
        security.add(self._card_title("Ограничения и безопасность"))
        notes = [
            "Приложения, полностью скрывающие своё поле от UI Automation, не поддерживаются: "
            "корректор не угадывает поле и не использует клавиатурные шпионы.",
            "В защищённых или запущенных от администратора приложениях нужен запуск корректора "
            "с теми же правами.",
            "Замена всего rich-документа может затронуть форматирование. В Word используйте выделение.",
            "Если поле не удаётся безопасно прочитать, текст остаётся без изменений.",
        ]
        for note in notes:
            label = QLabel("•  " + note)
            label.setObjectName("Muted")
            label.setWordWrap(True)
            security.add(label)
        layout.addWidget(security)

        links = Card()
        links.add(self._card_title("Документы и журналы"))
        row = QHBoxLayout()
        row.addStretch(1)
        open_docs = QPushButton("Открыть документацию")
        open_docs.clicked.connect(self._open_docs)
        row.addWidget(open_docs)
        open_logs = QPushButton("Открыть журнал")
        open_logs.clicked.connect(self._open_logs)
        row.addWidget(open_logs)
        links.add_layout(row)
        about = QLabel(
            f"{APP_NAME} {__version__}\n"
            "Локальный корректор русского текста. Без интернета, регистрации и подписки."
        )
        about.setObjectName("Faint")
        about.setAlignment(Qt.AlignmentFlag.AlignCenter)
        links.add(about)
        layout.addWidget(links)
        layout.addStretch(1)
        return self._scroll_page(body)

    # ------------------------------------------------------------------ tray
    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(self.theme.app_icon(), self)
        self.tray.setToolTip(APP_NAME_RU)
        menu = QMenu()
        self.tray_open = QAction("Открыть корректор", self)
        self.tray_open.triggered.connect(self.show_window)
        menu.addAction(self.tray_open)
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
        self.tray_history = QAction("История", self)
        self.tray_history.triggered.connect(lambda: self._show_page(1))
        menu.addAction(self.tray_history)
        self.tray_settings = QAction("Настройки", self)
        self.tray_settings.triggered.connect(lambda: self._show_page(2))
        menu.addAction(self.tray_settings)
        menu.addSeparator()
        self.tray_quit = QAction("Выход", self)
        self.tray_quit.triggered.connect(self._quit_app)
        menu.addAction(self.tray_quit)
        self.tray_menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

    def _build_floating(self) -> None:
        self.floating = FloatingCorrectorButton(self.theme)
        self.floating.clicked.connect(self.controller.request_correction)

    # --------------------------------------------------------------- signals
    def _connect(self) -> None:
        c = self.controller
        c.settings_changed.connect(self._on_settings_changed)
        c.engine_status_changed.connect(self._on_engine_status)
        c.busy_changed.connect(self._on_busy)
        c.undo_available_changed.connect(self._on_undo_available)
        c.history_changed.connect(self._refresh_history)
        c.activity.connect(self._on_activity)
        c.last_outcome_changed.connect(self._on_last_outcome)
        c.probe_result.connect(self._on_probe)
        c.hotkey_error.connect(self._on_hotkey_error)
        self.theme.changed.connect(self._on_theme_changed)

    # ------------------------------------------------------------- refresh
    def _refresh_all(self) -> None:
        self._refresh_settings()
        self._refresh_history()
        self._on_engine_status(self.controller.engine_status)
        self._on_undo_available(self.controller.undo_available)
        if self.controller.last_outcome() is not None:
            self._on_last_outcome(self.controller.last_outcome())

    def _refresh_settings(self) -> None:
        s = self.controller.settings
        self.settings = s
        self.enabled_switch.blockSignals(True)
        self.enabled_switch.setChecked(s.enabled)
        self.enabled_switch.set_offset(1.0 if s.enabled else 0.0)
        self.enabled_switch.blockSignals(False)
        self.hero_title.setText("Корректор включён" if s.enabled else "Корректор выключен")
        self.hero_caption.setText(
            "Выделите текст или поставьте курсор в поле в любом приложении "
            "и нажмите горячую клавишу."
            if s.enabled
            else "Включите корректор, чтобы использовать горячую клавишу."
        )
        self.home_hotkey.setText(s.hotkey)
        self.sidebar_hotkey.setText(s.hotkey)
        self.settings_hotkey.setText(s.hotkey)
        self.check_rows["check_punctuation"].set_checked(s.check_punctuation)
        self.check_rows["check_grammar"].set_checked(s.check_grammar)
        self.check_rows["check_spelling"].set_checked(s.check_spelling)
        self.check_rows["check_typography"].set_checked(s.check_typography)
        self.theme_control.set_value(s.theme)
        self.notifications_row.set_checked(s.show_notifications)
        self.start_minimized_row.set_checked(s.start_minimized)
        self.autostart_row.set_checked(s.autostart)
        self.floating_row.set_checked(s.floating_button)
        self.clipboard_row.set_checked(s.clipboard_fallback)
        self.history_save_row.set_checked(s.save_history)
        self.history_texts_row.set_checked(s.save_history_texts)
        self.history_texts_row.switch.setEnabled(s.save_history)
        self.history_state_label.setText(
            "История включена (локально)" if s.save_history else "История исправлений выключена"
        )
        self.history_state_label.setObjectName(
            "SuccessLabel" if s.save_history else "Caption"
        )
        self.tray_enabled.blockSignals(True)
        self.tray_enabled.setChecked(s.enabled)
        self.tray_enabled.blockSignals(False)
        self.tray_undo.setEnabled(self.controller.undo_available)
        self._set_theme_control(s.theme)
        if s.theme != self._applied_theme_mode:
            self._apply_theme(force=True)
        self._refresh_undo_button()
        self._refresh_history()

    def _set_theme_control(self, value: str) -> None:
        try:
            self.theme_control.blockSignals(True)
            self.theme_control.set_value(value)
        finally:
            self.theme_control.blockSignals(False)

    def _refresh_undo_button(self) -> None:
        available = self.controller.undo_available
        self.undo_button.setEnabled(available)
        self.history_undo_btn.setEnabled(available)
        self.tray_undo.setEnabled(available)

    def _on_settings_changed(self) -> None:
        self._refresh_settings()

    def _on_engine_status(self, status) -> None:
        state = getattr(status, "state", "starting")
        message = getattr(status, "message", "")
        version = getattr(status, "version", "")
        if state == "ready":
            pill_level, pill_text = "ok", "Работает"
            engine_text = f"LanguageTool {version} · локальный сервер" if version else "LanguageTool · локальный сервер"
        elif state == "starting":
            pill_level, pill_text = "warn", "Запускается"
            engine_text = "LanguageTool · проверка запускается…"
        elif state in {"error", "unavailable"}:
            pill_level, pill_text = "error", "Недоступен"
            engine_text = message or "Локальный движок недоступен"
        else:
            pill_level, pill_text = "idle", "Остановлен"
            engine_text = message or "Локальный движок остановлен"
        for pill in (
            getattr(self, "engine_pill", None),
            getattr(self, "settings_engine_pill", None),
            getattr(self, "sidebar_pill", None),
        ):
            if pill is not None:
                pill.set_status(pill_level, pill_text)
        self.engine_version.setText(engine_text)
        if hasattr(self, "settings_engine_text"):
            detail = getattr(status, "detail", "")
            self.settings_engine_text.setText(
                f"{message}" + (f"\n{detail}" if detail else "")
            )
        self._refresh_tray_tooltip()
        if state == "ready" and getattr(status, "version", ""):
            self.engine_detail.setText(
                f"LanguageTool {version} + русские правила. Всё работает локально, интернет не требуется."
            )

    def _refresh_tray_tooltip(self) -> None:
        status = self.controller.engine_status
        state = getattr(status, "state", "")
        suffix = "готов" if state == "ready" else getattr(status, "message", "")
        self.tray.setToolTip(f"{APP_NAME_RU}\n{suffix}")

    def _on_busy(self, busy: bool) -> None:
        self.floating.setEnabled(not busy)
        if busy:
            self.sidebar_pill.set_status("warn", "Проверяю…")
            self.engine_pill.set_status("warn", "Проверяю…")
        else:
            self._on_engine_status(self.controller.engine_status)

    def _on_undo_available(self, available: bool) -> None:
        self._refresh_undo_button()

    def _on_last_outcome(self, outcome: CorrectionOutcome) -> None:
        if outcome.status == "corrected" and outcome.result is not None:
            self._last_success = outcome
            count = outcome.result.change_count
            app = outcome.target.app_name if outcome.target else "приложение"
            self.last_title.setText(f"Исправлено: {count} · {app}")
            suffix = (
                " · исходный текст сохранён для отмены"
                if outcome.undo_available
                else " · автоматическая отмена недоступна"
            )
            self.last_caption.setText(datetime.now().strftime("%H:%M") + suffix)
        elif outcome.status == "no_changes":
            self.last_title.setText("Ошибок не найдено")
            self.last_caption.setText(outcome.message)
        elif outcome.status == "error":
            self.last_title.setText("Последняя попытка не удалась")
            self.last_caption.setText(outcome.message)

    def _on_activity(self, title: str, message: str, level: str) -> None:
        if self.isVisible():
            self.activity_banner.show_message(title, message, level)
        if self.settings.show_notifications and self.tray.isVisible():
            icon = {
                "success": QSystemTrayIcon.MessageIcon.Information,
                "info": QSystemTrayIcon.MessageIcon.Information,
                "warning": QSystemTrayIcon.MessageIcon.Warning,
                "error": QSystemTrayIcon.MessageIcon.Critical,
            }.get(level, QSystemTrayIcon.MessageIcon.Information)
            self.tray.showMessage(title, message, icon, 4500)

    def _on_probe(self, probe: CaretProbe) -> None:
        if not self.settings.enabled or not self.settings.floating_button or self._busy:
            self.floating.hide()
            return
        if self.isActiveWindow():
            self.floating.hide()
            return
        self.floating.place(probe)

    def _on_hotkey_error(self, message: str) -> None:
        self.hotkey_message.setText(message)
        self.hotkey_message.setObjectName("ErrorLabel")
        self.activity_banner.show_message("Горячая клавиша", message, "warning")

    @property
    def _busy(self) -> bool:
        return self.controller.busy

    # ------------------------------------------------------------ settings
    def _on_autostart_toggled(self, value: bool) -> None:
        ok, message = self.controller.set_autostart(value)
        self.autostart_message.setText(message)
        self.autostart_message.setObjectName("SuccessLabel" if ok else "ErrorLabel")
        if not ok:
            self._refresh_settings()

    def _open_hotkey_dialog(self) -> None:
        dialog = HotkeyDialog(self.controller.hotkeys, self.settings.hotkey, self)
        result = dialog.exec()
        if result == QDialog.DialogCode.Accepted:
            ok, message = dialog.apply_hotkey(self.controller)
            self.hotkey_message.setText(message)
            self.hotkey_message.setObjectName("SuccessLabel" if ok else "ErrorLabel")
            if ok:
                self.activity_banner.show_message("Горячая клавиша", message, "success")
            else:
                self.activity_banner.show_message("Горячая клавиша", message, "warning")
        else:
            if dialog.error.text():
                self.hotkey_message.setText(dialog.error.text())

    # -------------------------------------------------------------- history
    def _refresh_history(self) -> None:
        enabled = self.settings.save_history
        self.history_enable_btn.setVisible(not enabled)
        self.clear_history_btn.setEnabled(enabled)
        if not enabled:
            self.history_empty.setVisible(True)
            self.history_content.setVisible(False)
            self.history_empty.title.setText("История выключена")
            self.history_empty.description.setText(
                "Сохранение истории — это ваш выбор. Без него приложение не записывает тексты "
                "и не создаёт записей."
            )
            self.history_table.setRowCount(0)
            self._history_entries = []
            self.history_before.clear()
            self.history_after.clear()
            return
        entries = self.controller.history_entries()
        self._history_entries = entries
        self.history_empty.title.setText("История пока пуста")
        self.history_empty.description.setText(
            "Исправьте первый текст — здесь появится локальная запись. "
            "Тексты сохраняются только при включённой настройке."
        )
        self.history_empty.setVisible(not entries)
        self.history_content.setVisible(bool(entries))
        self.history_table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            snippet = entry.summary or ""
            if entry.corrected:
                snippet = " ".join(entry.corrected.split())
                if len(snippet) > 90:
                    snippet = snippet[:87] + "…"
            elif not self.settings.save_history_texts:
                snippet = "Тексты не сохраняются"
            values = [
                entry.local_time,
                entry.app_name or "Приложение",
                str(entry.changes),
                snippet or "—",
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column in {2}:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                item.setToolTip(value)
                self.history_table.setItem(row, column, item)
        if entries:
            self.history_table.selectRow(0)
            self._show_history_entry(entries[0])
        else:
            self.history_before.clear()
            self.history_after.clear()

    def _history_selection_changed(self) -> None:
        row = self.history_table.currentRow()
        if 0 <= row < len(self._history_entries):
            self._show_history_entry(self._history_entries[row])

    def _show_history_entry(self, entry: HistoryEntry) -> None:
        if entry.original is None or entry.corrected is None:
            self.history_before.setPlainText("")
            self.history_after.setPlainText("")
            self.history_before.setPlaceholderText(
                "Тексты не сохраняются согласно настройке приватности."
            )
            self.history_after.setPlaceholderText(
                "Включите «Сохранять тексты целиком», чтобы видеть содержимое."
            )
            return
        self.history_before.setPlaceholderText("")
        self.history_after.setPlaceholderText("")
        self.history_before.setPlainText(entry.original)
        self.history_after.setPlainText(entry.corrected)

    def _confirm_clear_history(self) -> None:
        answer = QMessageBox.question(
            self,
            "Очистить историю?",
            "Все локальные записи исправлений будут удалены без возможности восстановления.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.controller.clear_history()

    # ---------------------------------------------------------------- theme
    def _apply_theme(self, *, force: bool = False) -> None:
        mode = self.settings.theme
        self.theme.apply(mode)
        self._applied_theme_mode = mode
        self.theme.apply_window(self)
        self._refresh_icons()

    def _on_theme_changed(self, _colors) -> None:
        self.theme.apply_window(self)
        self._refresh_icons()

    def _refresh_icons(self) -> None:
        for button in getattr(self, "nav_buttons", []):
            button.refresh_theme()
        if hasattr(self, "undo_button"):
            self.undo_button.setIcon(self.theme.icon("undo", self.theme.colors.accent, 17))
        if hasattr(self, "history_undo_btn"):
            self.history_undo_btn.setIcon(
                self.theme.icon("undo", self.theme.colors.accent, 17)
            )
            self.clear_history_btn.setIcon(
                self.theme.icon("trash", self.theme.colors.danger, 16)
            )
        self.floating.update()
        self.update()

    # ---------------------------------------------------------------- pages
    def _set_page(self, index: int) -> None:
        if index < 0 or index >= self.stack.count():
            return
        self.stack.setCurrentIndex(index)
        button = self.nav_group.button(index)
        if button is not None:
            button.setChecked(True)
        if index == 1:
            self._refresh_history()

    def _show_page(self, index: int) -> None:
        self.show_window()
        self._set_page(index)

    # ---------------------------------------------------------------- window
    def show_window(self) -> None:
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def _on_tray_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_window()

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
        event.ignore()
        self.hide()
        if not self._tray_hint_shown:
            self._tray_hint_shown = True
            self.tray.showMessage(
                "Корректор продолжает работать",
                f"Нажмите {self.settings.hotkey} в любом приложении. "
                "Окно можно открыть через значок в области уведомлений.",
                QSystemTrayIcon.MessageIcon.Information,
                4000,
            )

    # -------------------------------------------------------------- actions
    def _open_docs(self) -> None:
        path = docs_dir()
        if path.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        else:
            self.activity_banner.show_message(
                "Документация", "Папка с документами не найдена.", "warning"
            )

    def _open_logs(self) -> None:
        path = logs_dir()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _save_diagnostics(self) -> None:
        try:
            from ..diagnostics import write_report

            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            target = logs_dir() / f"diagnostic-{stamp}.json"
            write_report(target)
            self.activity_banner.show_message(
                "Диагностика сохранена",
                f"JSON-отчёт: {target.name}. Он не содержит текста переписки.",
                "success",
            )
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        except Exception as exc:
            log.exception("Diagnostics failed")
            self.activity_banner.show_message(
                "Не удалось собрать диагностику", str(exc)[:200], "error"
            )
