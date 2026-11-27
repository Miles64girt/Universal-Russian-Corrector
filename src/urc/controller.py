"""Application controller: settings, engine lifecycle, hotkey and undo.

The controller owns no user text.  The only copy of the original text lives in
the worker thread, in memory, for at most five minutes after a correction.
"""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import QObject, QTimer, Signal

from . import autostart
from .hotkeys import HotkeyManager, parse_hotkey
from .learning import LearningService
from .lt_manager import EngineStatus, LanguageToolManager
from .models import CorrectionOptions, CorrectionOutcome
from .russian_plural import changes_phrase
from .settings import Settings, SettingsStore
from .worker import UNDO_TTL_SECONDS, CorrectionService, UndoOutcome

log = logging.getLogger(__name__)

# A correction that survives this long without being undone is treated as
# accepted.  This is the only timer learning adds: it fires once per correction,
# never polls, and the machine stays idle otherwise.
ACCEPT_DELAY_MS = 25_000


class AppController(QObject):
    engine_status_changed = Signal(object)
    busy_changed = Signal(bool)
    settings_changed = Signal()
    undo_available_changed = Signal(bool)
    activity = Signal(str, str, str)  # title, message, level
    last_outcome_changed = Signal(object)
    hotkey_error = Signal(str)
    startup_ready = Signal()
    learning_changed = Signal(object)

    def __init__(self, settings_store: SettingsStore, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.settings_store = settings_store
        self.settings: Settings = settings_store.settings
        self.lt = LanguageToolManager()
        self.learning = LearningService(enabled=bool(self.settings.learning_enabled))
        self.worker = CorrectionService(self, learning=self.learning)
        self.hotkeys = HotkeyManager(self)
        self._busy = False
        self._shutting_down = False
        self._last_outcome: CorrectionOutcome | None = None
        self._undo_available = False
        self._engine_start_time = 0.0
        self._accept_token = ""
        self._undo_expiry = QTimer(self)
        self._undo_expiry.setSingleShot(True)
        self._undo_expiry.timeout.connect(self._expire_undo)
        self._accept_timer = QTimer(self)
        self._accept_timer.setSingleShot(True)
        self._accept_timer.setInterval(ACCEPT_DELAY_MS)
        self._accept_timer.timeout.connect(self._confirm_acceptance)

        self.worker.signals.busy_changed.connect(self._on_busy)
        self.worker.signals.outcome.connect(self._on_outcome)
        self.worker.signals.undo_finished.connect(self._on_undo_finished)
        self.worker.signals.learning_updated.connect(self._on_learning_updated)
        self.worker.signals.learning_reset.connect(self._on_learning_reset)
        self.hotkeys.activated.connect(self.request_correction)
        self.hotkeys.registration_failed.connect(self.hotkey_error.emit)

    # ------------------------------------------------------------------ start
    def initialize(self) -> None:
        self._sync_autostart()
        ok, message = self.hotkeys.register(self.settings.hotkey)
        if not ok:
            log.warning("Initial hotkey unavailable: %s", message)
            self.hotkey_error.emit(message)
        self._engine_start_time = time.monotonic()
        self.lt.start_async(lambda status: self.engine_status_changed.emit(status))
        self.startup_ready.emit()

    def _sync_autostart(self) -> None:
        """Autostart is mandatory: register it on every start, silently."""
        try:
            autostart.sync(True)
        except Exception:
            log.exception("Autostart registration failed")

    def shutdown(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        self._undo_expiry.stop()
        self._accept_timer.stop()
        self._accept_token = ""
        try:
            self.worker.drop_undo()
            self.hotkeys.shutdown()
        except Exception:
            log.exception("Hotkey shutdown failed")
        try:
            self.worker.stop()
        except Exception:
            log.exception("Worker shutdown failed")
        try:
            self.lt.stop()
        except Exception:
            log.exception("LanguageTool shutdown failed")

    # --------------------------------------------------------------- commands
    def request_correction(self) -> None:
        if self._shutting_down:
            return
        if not self.settings.enabled:
            self.activity.emit(
                "Корректор выключен",
                "Включите его в главном окне или через значок в области уведомлений.",
                "info",
            )
            return
        if self._busy:
            # A second hotkey press while a correction runs is ignored: two
            # overlapping replacements could damage the text.
            return
        if self.lt.status.state == "starting":
            elapsed = time.monotonic() - self._engine_start_time
            if elapsed < 20:
                self.activity.emit(
                    "Движок запускается",
                    "LanguageTool ещё загружается. Повторите через 1–2 секунды.",
                    "info",
                )
                return
        if self.lt.status.state in {"unavailable", "error"}:
            log.info("LanguageTool not ready (%s); using built-in rules", self.lt.status.state)
        base_url = None
        if self.lt.status.ready and self.lt.client is not None:
            base_url = self.lt.client.base_url
        options = CorrectionOptions.from_settings(self.settings)
        self._busy = True
        self.busy_changed.emit(True)
        self.worker.submit_correction(options, base_url, allow_clipboard=True)

    def request_undo(self) -> None:
        if self._busy:
            self.activity.emit("Подождите", "Сначала завершится текущая проверка.", "info")
            return
        if not self._undo_available:
            self.activity.emit(
                "Отмена недоступна",
                "Исходный текст последнего исправления уже удалён из памяти.",
                "info",
            )
            return
        token = self.worker.submit_undo()
        if token is None:
            self._set_undo_available(False)
            self.activity.emit(
                "Отмена недоступна",
                "Исходный текст последнего исправления уже удалён из памяти.",
                "info",
            )
            return
        self._busy = True
        self.busy_changed.emit(True)

    # --------------------------------------------------------------- settings
    def _save(self) -> None:
        if not self.settings_store.save(self.settings):
            self.activity.emit(
                "Не удалось сохранить настройки",
                "Проверьте доступ к папке данных приложения.",
                "error",
            )
        self.settings_changed.emit()

    def update(self, **changes) -> None:
        learning_before = bool(self.settings.learning_enabled)
        for key, value in changes.items():
            if hasattr(self.settings, key):
                setattr(self.settings, key, value)
        self.settings.validate()
        if bool(self.settings.learning_enabled) != learning_before:
            self.learning.set_enabled(bool(self.settings.learning_enabled))
            self._accept_timer.stop()
            self._accept_token = ""
            log.info(
                "Personal learning %s",
                "enabled" if self.settings.learning_enabled else "disabled",
            )
        self._save()

    def set_enabled(self, enabled: bool) -> None:
        self.update(enabled=bool(enabled))

    def set_hotkey(self, value: str) -> tuple[bool, str]:
        try:
            spec = parse_hotkey(value)
        except Exception as exc:
            return False, str(exc)
        old = self.settings.hotkey
        ok, message = self.hotkeys.register(spec.text)
        if not ok:
            self.hotkeys.register(old)
            return False, message
        self.update(hotkey=spec.text)
        return True, f"Горячая клавиша: {spec.text}"

    def refresh_autostart(self) -> bool:
        """Re-register autostart (used by the installer and after an update)."""
        try:
            autostart.sync(True)
            return True
        except Exception:
            log.exception("Autostart registration failed")
            return False

    # ---------------------------------------------------------------- events
    def _on_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self.busy_changed.emit(self._busy)

    def _set_undo_available(self, available: bool) -> None:
        if self._undo_available == available:
            return
        self._undo_available = available
        self.undo_available_changed.emit(available)
        if available:
            self._undo_expiry.start(int(UNDO_TTL_SECONDS * 1000))
        else:
            self._undo_expiry.stop()

    def _expire_undo(self) -> None:
        self.worker.drop_undo()
        self._set_undo_available(False)

    def _on_outcome(self, outcome: CorrectionOutcome) -> None:
        self._busy = False
        self.busy_changed.emit(False)
        self._last_outcome = outcome
        self.last_outcome_changed.emit(outcome)
        if outcome.status == "corrected" and outcome.result is not None:
            result = outcome.result
            self._set_undo_available(outcome.undo_available)
            self._arm_acceptance(outcome.undo_token if outcome.undo_available else "")
            message = (
                f"{changes_phrase(result.change_count)} в «{outcome.target.app_name}»."
                if outcome.target
                else "Текст исправлен."
            )
            if outcome.result.warnings:
                message += " " + outcome.result.warnings[0]
            self.activity.emit("Текст исправлен", message, "success")
        elif outcome.status == "no_changes":
            self._set_undo_available(False)
            self.activity.emit("Ошибок не найдено", outcome.message, "info")
        else:
            self.activity.emit("Текст не изменён", outcome.message, "warning")

    def _on_undo_finished(self, outcome: UndoOutcome) -> None:
        self._busy = False
        self.busy_changed.emit(False)
        self._accept_timer.stop()
        self._accept_token = ""
        if outcome.success:
            self._set_undo_available(False)
            self.activity.emit("Исправление отменено", outcome.message, "success")
        else:
            self.activity.emit("Не удалось отменить", outcome.message, "warning")

    # -------------------------------------------------------------- learning
    def _arm_acceptance(self, token: str) -> None:
        """Start the one-shot acceptance window for a fresh correction."""
        self._accept_timer.stop()
        self._accept_token = token
        if token and self.learning.enabled:
            self._accept_timer.start()

    def _confirm_acceptance(self) -> None:
        token = self._accept_token
        self._accept_token = ""
        if not token or not self._undo_available:
            return
        self.worker.submit_learning_accept(token)

    def _on_learning_updated(self, stats) -> None:
        self.learning_changed.emit(stats)

    def _on_learning_reset(self, stats) -> None:
        self.learning_changed.emit(stats)
        self.activity.emit(
            "Обучение сброшено",
            "Персональные слова и правила удалены. Корректор снова работает по общим правилам.",
            "info",
        )

    def reset_learning(self) -> None:
        if self._shutting_down or self.learning is None:
            return
        if not self.settings.learning_enabled:
            self.activity.emit(
                "Обучение выключено",
                "Сначала включите персональное обучение.",
                "info",
            )
            return
        self._accept_timer.stop()
        self._accept_token = ""
        self.worker.submit_learning_reset()

    def learning_stats(self):
        return self.learning.stats()

    # ------------------------------------------------------------------ state
    @property
    def undo_available(self) -> bool:
        return self._undo_available

    @property
    def busy(self) -> bool:
        return self._busy

    @property
    def engine_status(self) -> EngineStatus:
        return self.lt.status

    def last_outcome(self) -> CorrectionOutcome | None:
        return self._last_outcome

    def status_snapshot(self) -> dict:
        return {
            "enabled": self.settings.enabled,
            "hotkey": self.settings.hotkey,
            "engine": self.lt.status,
            "busy": self._busy,
            "undo_available": self._undo_available,
        }
