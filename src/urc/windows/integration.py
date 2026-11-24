"""Universal text capture and replacement through UIA and the clipboard.

Safety rules:
* never read a password field (UIA IsPassword, native ES_PASSWORD);
* never perform clipboard fallback when UIA cannot even identify a text field;
* verify the target and its text immediately before replacing;
* never leave the user's clipboard overwritten;
* keep the original text in memory so the user can undo.
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Literal

from ..models import CaretProbe
from . import api, clipboard, input_sender, uia

log = logging.getLogger(__name__)

CaptureMode = Literal["selection", "field"]
CaptureMethod = Literal["uia_selection", "uia_value", "uia_text", "clipboard"]


class IntegrationError(RuntimeError):
    def __init__(self, code: str, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.user_message = message
        self.detail = detail


@dataclass
class CapturedTarget:
    foreground: api.ForegroundInfo
    control: uia.UIAControlInfo | None
    mode: CaptureMode
    method: CaptureMethod
    text: str
    full_before: str | None
    selected_range_count: int = 0
    clipboard_capture: bool = False
    created_at: float = field(default_factory=time.monotonic)
    warnings: list[str] = field(default_factory=list)

    @property
    def hwnd(self) -> int:
        return self.foreground.hwnd

    @property
    def process(self) -> str:
        return self.foreground.process

    @property
    def app_name(self) -> str:
        return app_display_name(self.foreground)

    @property
    def window_title(self) -> str:
        return self.foreground.title


@dataclass
class ApplyResult:
    full_after: str | None
    verified: bool
    warning: str = ""


@dataclass
class ApplyOutcome:
    success: bool
    full_after: str | None = None
    verified: bool = False
    warning: str = ""


_NEWLINE_RE = re.compile(r"\r\n|\r|\n")
_RICH_EDITORS_REQUIRE_SELECTION = {"winword.exe", "excel.exe", "powerpnt.exe"}


def normalize_newlines(text: str) -> tuple[str, str]:
    """Return engine-normalised text and the observed newline style."""
    if "\r\n" in text:
        return text.replace("\r\n", "\n"), "\r\n"
    if "\r" in text:
        return text.replace("\r", "\n"), "\r"
    return text, "\n"


def restore_newlines(text: str, style: str) -> str:
    if style == "\r\n":
        return text.replace("\n", "\r\n")
    if style == "\r":
        return text.replace("\n", "\r")
    return text


def app_display_name(info: api.ForegroundInfo) -> str:
    process = (info.process or "").lower()
    known = {
        "telegram.exe": "Telegram",
        "discord.exe": "Discord",
        "chrome.exe": "Google Chrome",
        "msedge.exe": "Microsoft Edge",
        "firefox.exe": "Firefox",
        "notepad.exe": "Блокнот",
        "winword.exe": "Microsoft Word",
        "obsidian.exe": "Obsidian",
        "whatsapp.exe": "WhatsApp",
        "slack.exe": "Slack",
        "code.exe": "Visual Studio Code",
        "telegram desktop.exe": "Telegram",
    }
    if process in known:
        return known[process]
    title = info.title.strip()
    if " - " in title:
        return title.rsplit(" - ", 1)[-1][:60]
    return process or title[:60] or "Приложение"


def _same_text(left: str | None, right: str | None) -> bool:
    if left is None or right is None:
        return left is None and right is None
    left_norm, _ = normalize_newlines(left)
    right_norm, _ = normalize_newlines(right)
    return left_norm == right_norm


def _target_control_identity(target: CapturedTarget) -> tuple:
    control = target.control
    if not control:
        return ()
    return (
        control.pid,
        control.runtime_id,
        control.control_type,
        control.automation_id,
        control.class_name,
    )


def _check_security(foreground: api.ForegroundInfo) -> None:
    if not foreground.hwnd:
        raise IntegrationError(
            "no_foreground",
            "Не удалось определить активное окно. Перейдите в поле ввода и повторите.",
        )
    if not api.is_window_enabled(foreground.hwnd):
        raise IntegrationError("disabled_window", "Активное окно сейчас недоступно.")
    if api.is_sensitive_window(foreground):
        raise IntegrationError(
            "sensitive_window",
            "В защищённом окне или поле пароля исправление отключено.",
        )
    if foreground.elevated and not api.is_current_process_elevated():
        raise IntegrationError(
            "elevated_target",
            "Активное приложение запущено от имени администратора. "
            "Запустите корректор от администратора, чтобы работать с ним.",
        )


def _password_hint(foreground: api.ForegroundInfo, control: uia.UIAControlInfo | None) -> None:
    if api.is_password_control(foreground.focused_hwnd):
        raise IntegrationError(
            "password_field", "Поле пароля не проверяется и не изменяется."
        )
    if control and control.is_password:
        raise IntegrationError(
            "password_field", "Поле пароля не проверяется и не изменяется."
        )


def _capture_via_clipboard(
    foreground: api.ForegroundInfo,
    control: uia.UIAControlInfo,
    *,
    allow_whole_field: bool,
) -> CapturedTarget:
    """Capture a selection first, then the whole field if nothing was selected."""
    snapshot = clipboard.snapshot()
    try:
        initial_sequence = clipboard.sequence_number()
        input_sender.send_ctrl_key("c")
        changed = clipboard.wait_for_change(initial_sequence, timeout=0.9)
        copied = clipboard.get_text() if changed else ""
        if copied.strip():
            full = uia.read_full_text(control, max_chars=200_000)
            return CapturedTarget(
                foreground=foreground,
                control=control,
                mode="selection",
                method="clipboard",
                text=copied,
                full_before=full,
                clipboard_capture=True,
            )
        if not allow_whole_field:
            raise IntegrationError(
                "selection_required",
                "Выделите фрагмент текста и повторите. "
                "Замена всего документа в этом приложении отключена, чтобы не потерять форматирование.",
            )
        # No selection (or the app copied an empty selection).  Select the field.
        input_sender.send_ctrl_key("a")
        time.sleep(0.04)
        select_sequence = clipboard.sequence_number()
        input_sender.send_ctrl_key("c")
        changed = clipboard.wait_for_change(select_sequence, timeout=1.0)
        full_text = clipboard.get_text() if changed else ""
        if not full_text.strip():
            raise IntegrationError("empty_field", "В активном поле нет текста для проверки.")
        return CapturedTarget(
            foreground=foreground,
            control=control,
            mode="field",
            method="clipboard",
            text=full_text,
            full_before=full_text,
            clipboard_capture=True,
        )
    finally:
        try:
            clipboard.restore(snapshot)
        except clipboard.ClipboardError as exc:
            log.warning("Could not restore clipboard after capture: %s", exc)


def _focused_control_with_retry(timeout: float = 1.2):
    """Give Chromium/Electron a moment to activate its UIA provider."""
    deadline = time.monotonic() + timeout
    control = uia.get_focused_control()
    attempts = 1
    while time.monotonic() < deadline:
        if control is not None and (
            control.is_password
            or control.editable
            or control.value_supported
            or control.text_supported
        ):
            return control, attempts
        time.sleep(0.09)
        control = uia.get_focused_control()
        attempts += 1
    return control, attempts


def capture(*, allow_clipboard_fallback: bool = True) -> CapturedTarget:
    foreground = api.get_foreground_info()
    _check_security(foreground)
    control, attempts = _focused_control_with_retry()
    _password_hint(foreground, control)
    if control is None:
        raise IntegrationError(
            "uia_unavailable",
            "Не удалось безопасно определить поле ввода через UI Automation. "
            "Кликните прямо в поле и повторите; текст не изменён.",
        )
    if attempts > 1:
        log.debug("Focused UIA control appeared after %d attempts", attempts)
    if control.pid and foreground.pid and control.pid != foreground.pid:
        raise IntegrationError(
            "focus_mismatch",
            "Фокус находится в другом окне. Перейдите в поле ввода и повторите.",
        )
    if not control.is_enabled or control.is_readonly:
        raise IntegrationError(
            "readonly_field", "Это поле только для чтения или сейчас недоступно."
        )
    selection = uia.read_selection(control)
    if selection and selection.multiple:
        raise IntegrationError(
            "multiple_selections",
            "Выделено несколько несвязанных фрагментов. Выделите один фрагмент.",
        )
    has_selection = bool(selection and selection.text.strip())
    if has_selection:
        full = uia.read_full_text(control, max_chars=200_000)
        return CapturedTarget(
            foreground=foreground,
            control=control,
            mode="selection",
            method="uia_selection",
            text=selection.text,
            full_before=full,
            selected_range_count=selection.range_count,
        )
    if not control.editable:
        raise IntegrationError(
            "not_editable",
            "В активном элементе нельзя редактировать текст. "
            "Поставьте курсор в обычное поле ввода.",
        )
    if foreground.process in _RICH_EDITORS_REQUIRE_SELECTION:
        # Whole-document replacement in Word/Excel would destroy formatting.
        raise IntegrationError(
            "selection_required",
            "В этом приложении выделите нужный фрагмент. "
            "Замена всего документа отключена, чтобы сохранить форматирование.",
        )
    # A Document is usually a whole rich editor or even an entire web page.
    # Replacing it without a selection can destroy formatting or page content,
    # so whole-document replacement is deliberately not offered.  Textareas
    # and standard edits (Edit) still support the full-field scenario.
    if control.control_type == "Document" and not has_selection:
        raise IntegrationError(
            "selection_required",
            "Выделите фрагмент текста. В этом редакторе безопасно исправлять "
            "только выделенное, чтобы не перезаписать весь документ или страницу.",
        )
    # Some custom controls do not expose TextPattern selection, but the user
    # may still have selected a fragment.  A clipboard capture detects it
    # before we decide to replace the whole field.
    if not control.text_supported and allow_clipboard_fallback:
        return _capture_via_clipboard(
            foreground,
            control,
            allow_whole_field=control.control_type == "Edit",
        )
    full = uia.read_full_text(control, max_chars=200_000)
    if full is not None:
        if not full.strip():
            raise IntegrationError("empty_field", "Поле пустое — исправлять нечего.")
        method: CaptureMethod = "uia_value" if control.value_supported else "uia_text"
        return CapturedTarget(
            foreground=foreground,
            control=control,
            mode="field",
            method=method,
            text=full,
            full_before=full,
        )
    if allow_clipboard_fallback:
        return _capture_via_clipboard(
            foreground,
            control,
            allow_whole_field=control.control_type == "Edit",
        )
    raise IntegrationError(
        "text_unavailable",
        "Не удалось прочитать текст из поля. Выделите фрагмент и повторите.",
    )


def _verify_foreground(target: CapturedTarget) -> None:
    if not api.is_window_alive(target.hwnd):
        raise IntegrationError("target_closed", "Окно, в котором исправлялся текст, закрыто.")
    if not api.is_window_foreground(target.hwnd):
        raise IntegrationError(
            "focus_changed",
            "Фокус переключился в другое окно. Исправление отменено, текст не изменён.",
        )
    control = uia.get_focused_control()
    if target.control is not None:
        if control is None or _target_control_identity(target) != _target_control_identity(
            CapturedTarget(target.foreground, control, target.mode, target.method, "", None)
        ):
            # Runtime ids are stable; for apps without ids fall back to pid/type.
            if not control or control.pid != target.control.pid or control.control_type != target.control.control_type:
                raise IntegrationError(
                    "control_changed",
                    "Курсор переместился в другое поле. Исправление отменено.",
                )
    _password_hint(target.foreground, control)


def _read_current_full(target: CapturedTarget) -> str | None:
    if target.control is not None:
        full = uia.read_full_text(target.control, max_chars=200_000)
        if full is not None:
            return full
    return None


def _read_selection_via_clipboard(target: CapturedTarget) -> str | None:
    snapshot = clipboard.snapshot()
    try:
        initial = clipboard.sequence_number()
        input_sender.send_ctrl_key("c")
        changed = clipboard.wait_for_change(initial, timeout=0.8)
        if not changed:
            return None
        return clipboard.get_text()
    finally:
        try:
            clipboard.restore(snapshot)
        except clipboard.ClipboardError as exc:
            log.warning("Could not restore clipboard after selection check: %s", exc)


def _read_full_via_clipboard(target: CapturedTarget) -> str | None:
    snapshot = clipboard.snapshot()
    try:
        input_sender.send_ctrl_key("a")
        time.sleep(0.04)
        initial = clipboard.sequence_number()
        input_sender.send_ctrl_key("c")
        changed = clipboard.wait_for_change(initial, timeout=1.0)
        if not changed:
            return None
        return clipboard.get_text()
    finally:
        try:
            clipboard.restore(snapshot)
        except clipboard.ClipboardError as exc:
            log.warning("Could not restore clipboard after full-field check: %s", exc)


def _verify_text_unchanged(target: CapturedTarget) -> None:
    """Verify the captured text immediately before replacing it."""
    if target.mode == "selection":
        current = uia.read_selection(target.control) if target.control else None
        if current is not None:
            if current.multiple or not _same_text(current.text, target.text):
                raise IntegrationError(
                    "text_changed",
                    "Выделенный текст изменился. Исправление отменено.",
                )
            return
        copied = _read_selection_via_clipboard(target)
        if copied is None or not _same_text(copied, target.text):
            raise IntegrationError(
                "text_changed",
                "Не удалось подтвердить, что выделенный текст не изменился. "
                "Исправление отменено, текст не изменён.",
            )
        return
    # Whole field.
    current = _read_current_full(target)
    if current is None:
        current = _read_full_via_clipboard(target)
    if current is None:
        raise IntegrationError(
            "cannot_verify",
            "Не удалось проверить, что поле не изменилось. Исправление отменено.",
        )
    if not _same_text(current, target.full_before if target.full_before is not None else target.text):
        raise IntegrationError(
            "text_changed",
            "Текст в поле изменился во время проверки. Исправление отменено, текст не изменён.",
        )


def _paste_and_restore(text: str, target: CapturedTarget) -> None:
    if not api.is_window_foreground(target.hwnd):
        raise IntegrationError(
            "focus_changed", "Фокус переключился. Вставка отменена, текст не изменён."
        )
    snapshot = clipboard.snapshot()
    expected_sequence = 0
    try:
        expected_sequence = clipboard.set_text(text)
        if not input_sender.send_ctrl_key("v"):
            raise IntegrationError("send_failed", "Windows не принял команду вставки.")
        # The target application reads the clipboard asynchronously.  Keep the
        # corrected text available long enough, then restore the user's data.
        time.sleep(0.55)
    finally:
        try:
            if expected_sequence:
                clipboard.restore(snapshot, expected_sequence=expected_sequence)
            else:
                clipboard.restore(snapshot)
        except clipboard.ClipboardError as exc:
            log.warning("Could not restore clipboard after paste: %s", exc)


def _select_whole_field(target: CapturedTarget) -> None:
    if (
        target.control is not None
        and target.method in {"uia_text", "uia_value"}
        and uia.select_document(target.control)
    ):
        time.sleep(0.03)
        return
    input_sender.send_ctrl_key("a")
    time.sleep(0.04)


def apply_correction(target: CapturedTarget, corrected: str) -> ApplyResult:
    _verify_foreground(target)
    _verify_text_unchanged(target)
    foreground = api.get_foreground_info()
    _check_security(foreground)
    if foreground.hwnd != target.hwnd:
        raise IntegrationError("focus_changed", "Фокус переключился. Текст не изменён.")

    if target.mode == "field" and target.method == "uia_value" and target.control is not None:
        if not uia.set_value(target.control, corrected):
            raise IntegrationError(
                "uia_set_failed",
                "Поле не приняло новый текст через UI Automation. Текст не изменён.",
            )
        time.sleep(0.12)
        full_after = _read_current_full(target)
        if full_after is not None and not _same_text(full_after, corrected):
            # Try to put the original text back; never leave a half-patched field.
            try:
                uia.set_value(target.control, target.full_before or target.text)
            except Exception:
                pass
            raise IntegrationError(
                "verification_failed",
                "Не удалось подтвердить замену текста. Попробуйте ещё раз.",
            )
        return ApplyResult(
            full_after=full_after,
            verified=full_after is not None,
            warning="" if full_after is not None else "Результат вставки не удалось прочитать.",
        )

    # Every other path uses the clipboard and a real Ctrl+V, which works in
    # Chromium, Electron, Win32 edits, rich editors and browser contenteditable.
    if target.mode == "field":
        if not api.is_window_foreground(target.hwnd):
            raise IntegrationError("focus_changed", "Фокус переключился. Текст не изменён.")
        _select_whole_field(target)
    if target.control is not None:
        uia.focus_control(target.control)
    if not api.is_window_foreground(target.hwnd):
        raise IntegrationError("focus_changed", "Фокус переключился. Текст не изменён.")
    _paste_and_restore(corrected, target)
    time.sleep(0.15)
    full_after = _read_current_full(target)
    verified = False
    warning = ""
    if full_after is None:
        warning = "Текст отправлен, но подтвердить его наличие в поле не удалось."
    elif target.mode == "field":
        verified = _same_text(full_after, corrected)
        if not verified:
            # Some rich editors normalise line breaks/spaces.  A containment
            # check is still meaningful, but the caller sees "not verified".
            verified = corrected.strip() and corrected.strip() in full_after
            if not verified:
                warning = "Вставка не подтверждена. Проверьте текст и при необходимости нажмите «Отменить»."
    else:
        verified = corrected.strip() in full_after if corrected.strip() else True
        if not verified:
            warning = "Исправленный фрагмент не найден в поле. Проверьте текст."
    return ApplyResult(full_after=full_after, verified=verified, warning=warning)


def undo_last(
    target: CapturedTarget,
    *,
    full_before: str | None,
    full_after: str | None,
    apply_method: CaptureMethod,
) -> str:
    """Restore the original text, with verification, and return a message."""
    if not api.is_window_alive(target.hwnd):
        raise IntegrationError("target_closed", "Окно уже закрыто — отмена невозможна.")
    if full_before is None:
        raise IntegrationError(
            "undo_unavailable",
            "Исходный текст не был прочитан полностью, поэтому безопасная отмена невозможна. "
            "Нажмите Ctrl+Z в приложении.",
        )
    if not api.bring_to_foreground(target.hwnd):
        raise IntegrationError(
            "cannot_focus",
            "Не удалось вернуть фокус в приложение для отмены.",
        )
    if target.control is not None:
        uia.focus_control(target.control)
    current = _read_current_full(target)
    if current is None:
        raise IntegrationError(
            "cannot_verify",
            "Не удалось прочитать текущий текст для безопасной отмены. "
            "Нажмите Ctrl+Z в приложении.",
        )
    if full_after is not None and not _same_text(current, full_after):
        raise IntegrationError(
            "changed_after",
            "Текст после исправления изменился. Автоматическая отмена остановлена, "
            "чтобы не потерять новые правки.",
        )

    # A real Ctrl+Z preserves rich formatting and the editor's own undo stack.
    native_undo_works = False
    if target.mode == "selection" or target.method in {"uia_text", "clipboard"}:
        if api.is_window_foreground(target.hwnd):
            input_sender.send_ctrl_key("z")
            time.sleep(0.5)
            after_undo = _read_current_full(target)
            if after_undo is not None and _same_text(after_undo, full_before):
                native_undo_works = True
            elif after_undo is None:
                # Cannot verify; do not claim success and do not try to overwrite
                # a potentially correct undo.
                raise IntegrationError(
                    "undo_unverified",
                    "Команда отмены отправлена, но проверить результат не удалось. "
                    "Проверьте текст в приложении.",
                )
    if native_undo_works:
        return "Исправление отменено."

    # Fallback: restore the complete field.  Only done after the current text
    # was proven to equal the post-correction snapshot, so no new edits are lost.
    if target.control is not None and target.control.value_supported:
        if uia.set_value(target.control, full_before):
            time.sleep(0.12)
            if _same_text(_read_current_full(target), full_before):
                return "Исходный текст восстановлен."
    if not api.is_window_foreground(target.hwnd):
        api.bring_to_foreground(target.hwnd)
    if target.control is not None:
        uia.focus_control(target.control)
    if not api.is_window_foreground(target.hwnd):
        raise IntegrationError("cannot_focus", "Не удалось вернуть фокус для отмены.")
    _select_whole_field(target)
    _paste_and_restore(full_before, target)
    time.sleep(0.2)
    restored = _read_current_full(target)
    if restored is not None and _same_text(restored, full_before):
        return "Исходный текст восстановлен."
    raise IntegrationError(
        "undo_failed",
        "Не удалось надёжно восстановить исходный текст. Нажмите Ctrl+Z в приложении.",
    )


def probe_caret() -> CaretProbe:
    """Return a screen position for the optional floating button.

    This deliberately avoids requesting text; it is only shown for an editable
    non-password field in a foreground window.
    """
    foreground = api.get_foreground_info()
    if (
        not foreground.hwnd
        or not api.is_window_foreground(foreground.hwnd)
        or api.is_sensitive_window(foreground)
    ):
        return CaretProbe()
    control = uia.get_focused_control()
    if not control or control.is_password or not control.editable or control.is_offscreen:
        return CaretProbe()
    rect = uia.caret_rect(control)
    if not rect:
        return CaretProbe()
    left, top, right, bottom = rect
    if right <= left or bottom <= top:
        return CaretProbe()
    x = min(max(0, right - 32), 10_000)
    y = min(max(0, bottom + 8), 10_000)
    return CaretProbe(
        visible=True,
        left=x,
        top=y,
        width=32,
        height=32,
        hwnd=foreground.hwnd,
    )
