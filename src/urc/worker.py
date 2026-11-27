"""Dedicated background worker for capture, correction and replacement.

All UI Automation and SendInput operations happen on one long-lived thread with
its own COM apartment.  The Qt GUI thread only sends tasks and receives signals,
so a slow UIA application or a long LanguageTool request cannot freeze the app.

The original text is kept only in memory, only for the last correction, and
only for :data:`UNDO_TTL_SECONDS`.  There is no history.
"""
from __future__ import annotations

import collections
import logging
import queue
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QObject, Signal

from .correction.engine import RussianCorrectionEngine
from .correction.lt_client import LanguageToolClient
from .learning import LearningService
from .models import (
    CorrectionOptions,
    CorrectionOutcome,
    CorrectionResult,
    TargetInfo,
)
from .windows import integration

log = logging.getLogger(__name__)

UNDO_TTL_SECONDS = 300.0
_CACHE_ENTRIES = 8


@dataclass
class CorrectTask:
    options: CorrectionOptions
    lt_base_url: str | None
    allow_clipboard: bool


@dataclass
class UndoTask:
    token: str


@dataclass
class LearningAcceptTask:
    token: str


@dataclass
class LearningResetTask:
    pass


@dataclass
class StopTask:
    pass


@dataclass
class UndoOutcome:
    success: bool
    message: str
    token: str = ""


@dataclass
class _UndoSnapshot:
    token: str
    target: integration.CapturedTarget
    full_before: str | None
    full_after: str | None
    method: str
    original: str
    corrected: str
    created_at: float


class CorrectionSignals(QObject):
    busy_changed = Signal(bool)
    outcome = Signal(object)
    undo_finished = Signal(object)
    learning_updated = Signal(object)
    learning_reset = Signal(object)


class CorrectionService:
    def __init__(
        self, parent: QObject | None = None, learning: LearningService | None = None
    ) -> None:
        self.signals = CorrectionSignals(parent)
        self._queue: queue.Queue[Any] = queue.Queue()
        self._learning = learning
        self._busy = False
        self._stop = False
        self._engine = RussianCorrectionEngine(
            None, learning.gate if learning is not None else None
        )
        self._client: LanguageToolClient | None = None
        self._client_url = ""
        self._undo: _UndoSnapshot | None = None
        self._undo_lock = threading.Lock()
        # Repeated checks of the same unchanged text (the user presses the
        # hotkey twice, or the field is rejected) must not hit LanguageTool
        # again: the last few results are kept in memory only.
        self._cache: collections.OrderedDict[tuple, CorrectionResult] = (
            collections.OrderedDict()
        )
        self._cache_lock = threading.Lock()
        # The thread starts last so that it can never observe a half-built
        # object: opening the learning base happens on that thread immediately.
        self._thread = threading.Thread(
            target=self._run, name="URC-CorrectionWorker", daemon=True
        )
        self._thread.start()

    @property
    def busy(self) -> bool:
        return self._busy

    def submit_correction(
        self,
        options: CorrectionOptions,
        lt_base_url: str | None,
        *,
        allow_clipboard: bool,
    ) -> None:
        self._queue.put(CorrectTask(options, lt_base_url, allow_clipboard))

    def submit_undo(self) -> str | None:
        snapshot = self._valid_undo()
        if snapshot is None:
            return None
        self._queue.put(UndoTask(snapshot.token))
        return snapshot.token

    def submit_learning_accept(self, token: str) -> None:
        """Report a correction the user did not undo in time (weak acceptance)."""
        if token and self._learning is not None:
            self._queue.put(LearningAcceptTask(token))

    def submit_learning_reset(self) -> None:
        if self._learning is not None:
            self._queue.put(LearningResetTask())

    def _valid_undo(self) -> _UndoSnapshot | None:
        with self._undo_lock:
            snapshot = self._undo
            if snapshot is None:
                return None
            if time.monotonic() - snapshot.created_at > UNDO_TTL_SECONDS:
                # The original text is dropped from memory, not only hidden.
                self._undo = None
                return None
            return snapshot

    def drop_undo(self) -> None:
        with self._undo_lock:
            self._undo = None

    def stop(self) -> None:
        self._stop = True
        self.drop_undo()
        self._queue.put(StopTask())
        if self._thread.is_alive():
            self._thread.join(timeout=4.0)

    def _configure_engine(self, base_url: str | None) -> None:
        if not base_url:
            self._engine.set_client(None)
            self._client = None
            self._client_url = ""
            self._clear_cache()
            return
        if base_url != self._client_url or self._client is None:
            self._client = LanguageToolClient(base_url)
            self._client_url = base_url
            self._clear_cache()
        self._engine.set_client(self._client)

    def _clear_cache(self) -> None:
        with self._cache_lock:
            self._cache.clear()

    def _run(self) -> None:
        try:
            import pythoncom

            pythoncom.CoInitialize()
        except Exception:
            log.warning("COM could not be initialized in the worker", exc_info=True)

        self._open_learning()
        try:
            while not self._stop:
                task = self._queue.get()
                if isinstance(task, StopTask):
                    break
                if isinstance(task, CorrectTask):
                    self._execute_correction(task)
                elif isinstance(task, UndoTask):
                    self._execute_undo(task)
                elif isinstance(task, LearningAcceptTask):
                    self._execute_learning_accept(task.token)
                elif isinstance(task, LearningResetTask):
                    self._execute_learning_reset()
        finally:
            self._close_learning()
            try:
                from .windows.uia import close_uia

                close_uia()
            except Exception:
                pass
            try:
                import pythoncom

                pythoncom.CoUninitialize()
            except Exception:
                pass

    def _set_busy(self, value: bool) -> None:
        self._busy = value
        self.signals.busy_changed.emit(value)

    # -------------------------------------------------------------- learning
    def _open_learning(self) -> None:
        if self._learning is None:
            return
        try:
            if self._learning.open():
                self.signals.learning_updated.emit(self._learning.stats())
        except Exception:
            log.exception("Personal learning could not be started")

    def _close_learning(self) -> None:
        if self._learning is None:
            return
        try:
            self._learning.close()
        except Exception:
            log.debug("Personal learning close failed", exc_info=True)

    def _emit_learning(self) -> None:
        if self._learning is None:
            return
        try:
            self.signals.learning_updated.emit(self._learning.stats())
        except Exception:
            log.debug("Learning statistics could not be emitted", exc_info=True)

    def _observe_capture(
        self, target: integration.CapturedTarget, normalized: str
    ) -> None:
        """Learn what became of the previous correction in this very field."""
        if self._learning is None:
            return
        try:
            full: str | None = None
            if target.full_before is not None:
                full, _ = integration.normalize_newlines(target.full_before)
            if self._learning.observe_capture(selection=normalized, full=full):
                self._emit_learning()
        except Exception:
            log.exception("Learning could not read the field state")

    def _note_learning(
        self,
        original: str,
        result: CorrectionResult,
        scope: str,
        token: str,
    ) -> None:
        if self._learning is None:
            return
        try:
            self._learning.note_applied(
                original=original,
                corrected=result.corrected,
                changes=result.changes,
                scope=scope,
                undo_token=token,
            )
            self._emit_learning()
        except Exception:
            log.exception("Learning could not record the correction")

    def _note_undo(self, token: str) -> None:
        if self._learning is None:
            return
        try:
            if self._learning.note_undo(token):
                self._emit_learning()
        except Exception:
            log.exception("Learning could not record the undo")

    def _execute_learning_accept(self, token: str) -> None:
        if self._learning is None:
            return
        try:
            if self._learning.note_quiet_accept(token):
                self._emit_learning()
        except Exception:
            log.exception("Learning could not record an acceptance")

    def _execute_learning_reset(self) -> None:
        if self._learning is None:
            return
        try:
            stats = self._learning.reset()
        except Exception:
            log.exception("Personal learning reset failed")
            return
        self.signals.learning_reset.emit(stats)
        self.signals.learning_updated.emit(stats)

    def _correct_cached(
        self, text: str, options: CorrectionOptions
    ) -> CorrectionResult:
        revision = 0
        if self._learning is not None:
            revision = int(getattr(self._learning.model, "revision", 0))
        key = (
            text,
            options.spelling,
            options.grammar,
            options.punctuation,
            options.use_languagetool,
            self._client_url,
            revision,
        )
        with self._cache_lock:
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.move_to_end(key)
                log.debug("Correction served from cache (%d chars)", len(text))
                return cached
        result = self._engine.correct(text, options)
        if not result.error:
            with self._cache_lock:
                self._cache[key] = result
                self._cache.move_to_end(key)
                while len(self._cache) > _CACHE_ENTRIES:
                    self._cache.popitem(last=False)
        return result

    def _execute_correction(self, task: CorrectTask) -> None:
        self._set_busy(True)
        try:
            self._configure_engine(task.lt_base_url)
            try:
                target = integration.capture(
                    allow_clipboard_fallback=task.allow_clipboard
                )
            except integration.IntegrationError as exc:
                log.info("Capture rejected: %s (%s)", exc.code, exc.detail)
                self.signals.outcome.emit(
                    CorrectionOutcome(
                        status="error",
                        message=exc.user_message,
                        error_code=exc.code,
                    )
                )
                return
            except Exception:
                log.exception("Unexpected capture error")
                self.signals.outcome.emit(
                    CorrectionOutcome(
                        status="error",
                        message="Не удалось прочитать текст из активного поля.",
                        error_code="capture_failed",
                    )
                )
                return

            normalized, newline_style = integration.normalize_newlines(target.text)
            if len(normalized) > task.options.max_chars:
                self.signals.outcome.emit(
                    CorrectionOutcome(
                        status="error",
                        message=(
                            f"Текст слишком длинный: {len(normalized)} символов. "
                            f"Максимум — {task.options.max_chars}."
                        ),
                        error_code="too_long",
                    )
                )
                return
            self._observe_capture(target, normalized)
            try:
                result = self._correct_cached(normalized, task.options)
            except Exception:
                log.exception("Correction engine failed")
                self.signals.outcome.emit(
                    CorrectionOutcome(
                        status="error",
                        message="Внутренняя ошибка механизма исправления. Текст не изменён.",
                        error_code="engine_failed",
                    )
                )
                return
            if result.error:
                self.signals.outcome.emit(
                    CorrectionOutcome(
                        status="error",
                        message=result.error,
                        result=result,
                        error_code="engine_rejected",
                    )
                )
                return
            target_info = _target_info(target)
            if not result.changed:
                message = "Ошибок не найдено."
                if result.warnings:
                    message = result.warnings[0]
                self._note_learning(normalized, result, target.mode, "")
                self.signals.outcome.emit(
                    CorrectionOutcome(
                        status="no_changes",
                        message=message,
                        result=result,
                        target=target_info,
                        mode=target.mode,
                        method=target.method,
                        full_before=target.full_before,
                        full_after=target.full_before,
                    )
                )
                return

            corrected_raw = integration.restore_newlines(result.corrected, newline_style)
            try:
                apply_result = integration.apply_correction(target, corrected_raw)
            except integration.IntegrationError as exc:
                log.info("Apply rejected: %s (%s)", exc.code, exc.detail)
                self.signals.outcome.emit(
                    CorrectionOutcome(
                        status="error",
                        message=exc.user_message,
                        result=result,
                        target=target_info,
                        error_code=exc.code,
                    )
                )
                return
            except Exception:
                log.exception("Unexpected apply error")
                self.signals.outcome.emit(
                    CorrectionOutcome(
                        status="error",
                        message="Не удалось заменить текст. Текст не изменён.",
                        result=result,
                        target=target_info,
                        error_code="apply_failed",
                    )
                )
                return

            undo_available = bool(
                target.full_before is not None and apply_result.full_after is not None
            )
            token = uuid.uuid4().hex if undo_available else ""
            with self._undo_lock:
                self._undo = None
                if undo_available:
                    self._undo = _UndoSnapshot(
                        token=token,
                        target=target,
                        full_before=target.full_before,
                        full_after=apply_result.full_after,
                        method=target.method,
                        original=integration.restore_newlines(result.original, newline_style),
                        corrected=corrected_raw,
                        created_at=time.monotonic(),
                    )
            message = "Исправлено"
            if result.change_count:
                if result.change_count == 1:
                    message = "Исправление готово"
                else:
                    message = f"Исправлений: {result.change_count}"
            warning = apply_result.warning
            if result.warnings:
                warning = (warning + " " + result.warnings[0]).strip()
            if not apply_result.verified:
                message += ". Проверьте текст в поле."
            self.signals.outcome.emit(
                CorrectionOutcome(
                    status="corrected",
                    message=message,
                    result=result,
                    target=target_info,
                    mode=target.mode,
                    method=target.method,
                    full_before=target.full_before,
                    full_after=apply_result.full_after,
                    undo_token=token,
                    undo_available=undo_available,
                    error_code="",
                )
            )
            self._note_learning(result.original, result, target.mode, token)
            if warning:
                log.info("Correction applied with warning: %s", warning)
        finally:
            self._set_busy(False)

    def _execute_undo(self, task: UndoTask) -> None:
        snapshot = self._valid_undo()
        if snapshot is None or snapshot.token != task.token:
            self.signals.undo_finished.emit(
                UndoOutcome(False, "Отменять уже нечего.", task.token)
            )
            return
        self._set_busy(True)
        try:
            try:
                message = integration.undo_last(
                    snapshot.target,
                    full_before=snapshot.full_before,
                    full_after=snapshot.full_after,
                    apply_method=snapshot.method,
                )
            except integration.IntegrationError as exc:
                self.signals.undo_finished.emit(
                    UndoOutcome(False, exc.user_message, task.token)
                )
                return
            except Exception:
                log.exception("Unexpected undo error")
                self.signals.undo_finished.emit(
                    UndoOutcome(
                        False,
                        "Не удалось безопасно отменить исправление. "
                        "Нажмите Ctrl+Z в приложении.",
                        task.token,
                    )
                )
                return
            self.drop_undo()
            self._note_undo(task.token)
            self.signals.undo_finished.emit(UndoOutcome(True, message, task.token))
        finally:
            self._set_busy(False)


def _target_info(target: integration.CapturedTarget) -> TargetInfo:
    control = target.control
    return TargetInfo(
        hwnd=target.hwnd,
        pid=target.foreground.pid,
        process=target.foreground.process,
        window_title=target.foreground.title[:200],
        app_name=target.app_name,
        control_type=control.control_type if control else "",
        automation_id=control.automation_id if control else "",
        class_name=control.class_name if control else "",
    )
