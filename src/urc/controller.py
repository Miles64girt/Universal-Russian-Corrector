"""Application controller: settings, engine lifecycle, hotkey and history."""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import QObject, QTimer, Signal

from . import autostart
from .history import HistoryStore, summarize_changes
from .hotkeys import HotkeyManager, parse_hotkey
from .lt_manager import EngineStatus, LanguageToolManager
from .models import (
    CaretProbe,
    CorrectionOptions,
    CorrectionOutcome,
)
from .settings import Settings, SettingsStore
from .worker import CorrectionService, UndoOutcome

log = logging.getLogger(__name__)


class AppController(QObject):
    engine_status_changed = Signal(object)
    busy_changed = Signal(bool)
    settings_changed = Signal()
    history_changed = Signal()
    undo_available_changed = Signal(bool)
    activity = Signal(str, str, str)  # title, message, level
    last_outcome_changed = Signal(object)
    hotkey_error = Signal(str)
    probe_result = Signal(object)
    startup_ready = Signal()

    def __init__(self, settings_store: SettingsStore, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.settings_store = settings_store
        self.settings: Settings = settings_store.settings
        self.history = HistoryStore()
        self.lt = LanguageToolManager()
        self.worker = CorrectionService(self)
        self.hotkeys = HotkeyManager(self)
        self._busy = False
        self._shutting_down = False
        self._last_outcome: CorrectionOutcome | None = None
        self._undo_available = False
        self._last_history_id: int | None = None
        self._undo_pending = False
        self._last_engine_state = ""
        self._probe_timer = QTimer(self)
        self._probe_timer.setInterval(1400)
        self._probe_timer.timeout.connect(self._probe_if_needed)
        self._engine_start_time = 0.0

        self.worker.signals.busy_changed.connect(self._on_busy)
        self.worker.signals.outcome.connect(self._on_outcome)
        self.worker.signals.undo_finished.connect(self._on_undo_finished)
        self.worker.signals.probe_result.connect(self._on_probe_result)
        self.hotkeys.activated.connect(self.request_correction)
        self.hotkeys.registration_failed.connect(self.hotkey_error.emit)

    # ------------------------------------------------------------------ start
    def initialize(self) -> None:
        self._sync_autostart_at_startup()
        ok, message = self.hotkeys.register(self.settings.hotkey)
        if not ok:
            log.warning("Initial hotkey unavailable: %s", message)
            self.hotkey_error.emit(message)
        self._engine_start_time = time.monotonic()
        self.lt.start_async(lambda status: self._engine_status_from_thread(status))
        self._update_probe_timer()
        self.startup_ready.emit()

    def _engine_status_from_thread(self, status: EngineStatus) -> None:
        # Called from the manager thread; Qt queues this into the GUI thread.
        self.engine_status_changed.emit(status)

    def _sync_autostart_at_startup(self) -> None:
        actual = autostart.sync(self.settings.autostart)
        if actual != self.settings.autostart:
            self.settings.autostart = actual
            self.settings_store.save()
            self.settings_changed.emit()

    def shutdown(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        self._probe_timer.stop()
        try:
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
        try:
            self.history.close()
        except Exception:
            log.exception("History close failed")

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
            self.activity.emit(
                "Уже выполняется",
                "Дождитесь завершения текущей проверки.",
                "info",
            )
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
        self.worker.submit_correction(
            options,
            base_url,
            allow_clipboard=bool(self.settings.clipboard_fallback),
        )

    def request_undo(self) -> None:
        if self._busy:
            self.activity.emit("Подождите", "Сначала завершится текущая проверка.", "info")
            return
        if not self._undo_available:
            self.activity.emit("Отмена недоступна", "Нет исправления, которое можно отменить.", "info")
            return
        token = self.worker.submit_undo()
        if token is None:
            self._undo_available = False
            self.undo_available_changed.emit(False)
            self.activity.emit("Отмена недоступна", "Исправление уже нельзя отменить.", "warning")
            return
        self._undo_pending = True
        self._busy = True
        self.busy_changed.emit(True)

    def clear_history(self) -> None:
        self.history.clear()
        self._last_history_id = None
        self.history_changed.emit()
        self.activity.emit("История удалена", "Локальные записи исправлений очищены.", "info")

    def history_entries(self):
        if not self.settings.save_history:
            return []
        return self.history.entries(self.settings.history_limit)

    def last_outcome(self) -> CorrectionOutcome | None:
        return self._last_outcome

    @property
    def undo_available(self) -> bool:
        return self._undo_available

    @property
    def busy(self) -> bool:
        return self._busy

    @property
    def engine_status(self) -> EngineStatus:
        return self.lt.status

    # --------------------------------------------------------------- settings
    def _save(self) -> None:
        if not self.settings_store.save(self.settings):
            self.activity.emit(
                "Не удалось сохранить настройки",
                "Проверьте доступ к папке %APPDATA%\\UniversalRussianCorrector.",
                "error",
            )
        self.settings_changed.emit()

    def update(self, **changes) -> None:
        for key, value in changes.items():
            if hasattr(self.settings, key):
                setattr(self.settings, key, value)
        self.settings.validate()
        self._save()

    def set_enabled(self, enabled: bool) -> None:
        self.update(enabled=bool(enabled))
        if not enabled:
            self.probe_result.emit(CaretProbe())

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

    def set_autostart(self, enabled: bool) -> tuple[bool, str]:
        try:
            actual = autostart.sync(bool(enabled))
        except Exception as exc:
            log.error("Autostart failed: %s", exc)
            return False, "Не удалось изменить автозапуск."
        if actual != bool(enabled):
            return False, "Windows не разрешила изменить автозапуск."
        self.update(autostart=actual)
        return True, "Автозапуск включён." if actual else "Автозапуск выключен."

    def set_floating_button(self, enabled: bool) -> None:
        self.update(floating_button=bool(enabled))
        self._update_probe_timer()
        if not enabled:
            self.probe_result.emit(CaretProbe())

    def set_save_history(self, enabled: bool) -> None:
        if enabled and not self.history.available:
            self.activity.emit(
                "История недоступна",
                "Не удалось открыть локальную базу истории.",
                "error",
            )
            return
        self.update(save_history=bool(enabled))
        self.history_changed.emit()
        if not enabled:
            self.activity.emit(
                "История выключена",
                "Новые записи не сохраняются. Старые можно удалить на странице истории.",
                "info",
            )
        else:
            self.activity.emit(
                "История включена",
                "Исправления сохраняются только на этом компьютере.",
                "info",
            )

    def set_history_texts(self, enabled: bool) -> None:
        self.update(save_history_texts=bool(enabled))
        self.history_changed.emit()

    def set_theme(self, theme: str) -> None:
        if theme not in {"system", "light", "dark"}:
            return
        self.update(theme=theme)

    def _update_probe_timer(self) -> None:
        if self.settings.enabled and self.settings.floating_button:
            if not self._probe_timer.isActive():
                self._probe_timer.start()
        else:
            self._probe_timer.stop()
            self.probe_result.emit(CaretProbe())

    def _probe_if_needed(self) -> None:
        if (
            self._shutting_down
            or self._busy
            or not self.settings.enabled
            or not self.settings.floating_button
        ):
            self.probe_result.emit(CaretProbe())
            return
        self.worker.submit_probe()

    # ---------------------------------------------------------------- events
    def _on_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self.busy_changed.emit(self._busy)

    def _on_probe_result(self, probe: CaretProbe) -> None:
        if not self.settings.enabled or not self.settings.floating_button:
            probe = CaretProbe()
        self.probe_result.emit(probe)

    def _on_outcome(self, outcome: CorrectionOutcome) -> None:
        self._busy = False
        self.busy_changed.emit(False)
        self._last_outcome = outcome
        self.last_outcome_changed.emit(outcome)
        if outcome.status == "corrected" and outcome.result is not None:
            result = outcome.result
            self._mark_previous_undo_invalid()
            if self.settings.save_history:
                original = result.original if self.settings.save_history_texts else None
                corrected = result.corrected if self.settings.save_history_texts else None
                summary = summarize_changes(result.change_count)
                entry_id = self.history.add(
                    app_name=outcome.target.app_name if outcome.target else "Приложение",
                    window_title=outcome.target.window_title if outcome.target else "",
                    mode=outcome.mode or "field",
                    method=outcome.method or "",
                    changes=result.change_count,
                    original=original,
                    corrected=corrected,
                    summary=summary,
                    limit=self.settings.history_limit,
                    undo_available=outcome.undo_available,
                )
                self._last_history_id = entry_id
                self.history_changed.emit()
            self._undo_available = outcome.undo_available
            self.undo_available_changed.emit(self._undo_available)
            message = f"{result.change_count} изменени(я) в «{outcome.target.app_name}»." if outcome.target else "Текст исправлен."
            if outcome.result.warnings:
                message += " " + outcome.result.warnings[0]
            self.activity.emit(
                "Текст исправлен",
                message,
                "success",
            )
        elif outcome.status == "no_changes":
            self.activity.emit("Ошибок не найдено", outcome.message, "info")
        else:
            self.activity.emit("Текст не изменён", outcome.message, "warning")

    def _mark_previous_undo_invalid(self) -> None:
        if self._last_history_id:
            self.history.set_undo_available(self._last_history_id, False)
            self._last_history_id = None
        self._undo_available = False
        self.undo_available_changed.emit(False)

    def _on_undo_finished(self, outcome: UndoOutcome) -> None:
        self._busy = False
        self.busy_changed.emit(False)
        self._undo_pending = False
        if outcome.success:
            self._undo_available = False
            self.undo_available_changed.emit(False)
            if self._last_history_id:
                self.history.set_undo_available(self._last_history_id, False)
            self._last_history_id = None
            self.history_changed.emit()
            self.activity.emit("Исправление отменено", outcome.message, "success")
        else:
            self.activity.emit("Не удалось отменить", outcome.message, "warning")

    # ------------------------------------------------------------------ state
    def status_snapshot(self) -> dict:
        return {
            "enabled": self.settings.enabled,
            "hotkey": self.settings.hotkey,
            "engine": self.lt.status,
            "busy": self._busy,
            "undo_available": self._undo_available,
            "history": self.settings.save_history,
            "history_texts": self.settings.save_history_texts,
        }
