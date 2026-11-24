"""Unit tests for the Windows integration orchestration (UIA is mocked)."""
from __future__ import annotations

import pytest

from urc.windows import api
from urc.windows import integration
from urc.windows.uia import SelectionInfo, UIAControlInfo


def _foreground(process="notepad.exe", pid=1234, title="Test"):
    return api.ForegroundInfo(
        hwnd=100,
        title=title,
        class_name="Notepad",
        pid=pid,
        process=process,
        focused_hwnd=101,
        focused_class="Edit",
        elevated=False,
    )


def _control(**changes):
    base = dict(
        control_type="Edit",
        pid=1234,
        hwnd=101,
        automation_id="edit",
        class_name="Edit",
        runtime_id=(42, 101),
        editable=True,
        value_supported=True,
        text_supported=True,
        is_password=False,
        is_readonly=False,
        is_enabled=True,
        bounding_rect=(100, 100, 400, 150),
    )
    base.update(changes)
    return UIAControlInfo(**base)


@pytest.fixture()
def safe_environment(monkeypatch):
    monkeypatch.setattr(integration.api, "get_foreground_info", lambda: _foreground())
    monkeypatch.setattr(integration.api, "is_window_enabled", lambda hwnd: True)
    monkeypatch.setattr(integration.api, "is_sensitive_window", lambda info=None: False)
    monkeypatch.setattr(integration.api, "is_password_control", lambda hwnd: False)
    monkeypatch.setattr(integration.api, "is_current_process_elevated", lambda: False)
    monkeypatch.setattr(integration.uia, "get_focused_control", lambda: _control())


def test_capture_whole_field_value(safe_environment, monkeypatch):
    monkeypatch.setattr(integration.uia, "read_selection", lambda c: SelectionInfo("", 1, 0))
    monkeypatch.setattr(integration.uia, "read_full_text", lambda c, max_chars=200000: "привет")
    target = integration.capture()
    assert target.mode == "field"
    assert target.method == "uia_value"
    assert target.text == "привет"
    assert target.full_before == "привет"


def test_capture_selection(safe_environment, monkeypatch):
    monkeypatch.setattr(integration.uia, "read_selection", lambda c: SelectionInfo("привет", 1, 1))
    monkeypatch.setattr(
        integration.uia, "read_full_text", lambda c, max_chars=200000: "скажи привет всем"
    )
    target = integration.capture()
    assert target.mode == "selection"
    assert target.method == "uia_selection"
    assert target.text == "привет"
    assert target.full_before == "скажи привет всем"


def test_capture_refuses_password(safe_environment, monkeypatch):
    monkeypatch.setattr(integration.uia, "get_focused_control", lambda: _control(is_password=True))
    monkeypatch.setattr(integration.uia, "read_selection", lambda c: None)
    with pytest.raises(integration.IntegrationError) as exc:
        integration.capture()
    assert exc.value.code == "password_field"


def test_capture_refuses_unknown_uia(safe_environment, monkeypatch):
    monkeypatch.setattr(integration.uia, "get_focused_control", lambda: None)
    with pytest.raises(integration.IntegrationError) as exc:
        integration.capture()
    assert exc.value.code == "uia_unavailable"


def test_capture_refuses_whole_word_document(safe_environment, monkeypatch):
    monkeypatch.setattr(
        integration.api, "get_foreground_info", lambda: _foreground(process="winword.exe")
    )
    monkeypatch.setattr(integration.uia, "read_selection", lambda c: SelectionInfo("", 1, 0))
    with pytest.raises(integration.IntegrationError) as exc:
        integration.capture()
    assert exc.value.code == "selection_required"


def test_capture_refuses_whole_document_without_selection(safe_environment, monkeypatch):
    monkeypatch.setattr(
        integration.uia, "get_focused_control", lambda: _control(control_type="Document")
    )
    monkeypatch.setattr(integration.uia, "read_selection", lambda c: SelectionInfo("", 1, 0))
    with pytest.raises(integration.IntegrationError) as exc:
        integration.capture()
    assert exc.value.code == "selection_required"


def test_capture_refuses_elevated_target(safe_environment, monkeypatch):
    elevated = _foreground()
    elevated.elevated = True
    monkeypatch.setattr(integration.api, "get_foreground_info", lambda: elevated)
    with pytest.raises(integration.IntegrationError) as exc:
        integration.capture()
    assert exc.value.code == "elevated_target"


def test_capture_refuses_sensitive_window(safe_environment, monkeypatch):
    monkeypatch.setattr(integration.api, "is_sensitive_window", lambda info=None: True)
    with pytest.raises(integration.IntegrationError) as exc:
        integration.capture()
    assert exc.value.code == "sensitive_window"


def test_apply_value_path(safe_environment, monkeypatch):
    target = integration.CapturedTarget(
        foreground=_foreground(),
        control=_control(),
        mode="field",
        method="uia_value",
        text="привет",
        full_before="привет",
    )
    monkeypatch.setattr(integration.api, "is_window_foreground", lambda hwnd: True)
    monkeypatch.setattr(integration, "_verify_text_unchanged", lambda t: None)
    monkeypatch.setattr(integration, "_verify_foreground", lambda t: None)
    monkeypatch.setattr(integration.uia, "set_value", lambda c, text: True)
    monkeypatch.setattr(integration, "_read_current_full", lambda t: "Привет.")
    result = integration.apply_correction(target, "Привет.")
    assert result.verified
    assert result.full_after == "Привет."


def test_apply_focus_changed(safe_environment, monkeypatch):
    target = integration.CapturedTarget(
        foreground=_foreground(),
        control=_control(),
        mode="field",
        method="uia_value",
        text="привет",
        full_before="привет",
    )
    monkeypatch.setattr(integration.api, "is_window_alive", lambda hwnd: True)
    monkeypatch.setattr(integration.api, "is_window_foreground", lambda hwnd: False)
    monkeypatch.setattr(integration, "_verify_text_unchanged", lambda t: None)
    with pytest.raises(integration.IntegrationError) as exc:
        integration.apply_correction(target, "Привет.")
    assert exc.value.code == "focus_changed"


def test_normalize_newlines():
    normalized, style = integration.normalize_newlines("а\r\nб")
    assert normalized == "а\nб"
    assert style == "\r\n"
    assert integration.restore_newlines(normalized, style) == "а\r\nб"


def test_capture_rejects_password_field(safe_environment, monkeypatch):
    # The optional floating button was removed with the redesign, so the
    # password guard is asserted on the capture path instead.
    monkeypatch.setattr(
        integration.uia, "get_focused_control", lambda: _control(is_password=True)
    )
    with pytest.raises(integration.IntegrationError) as exc:
        integration.capture(allow_clipboard_fallback=False)
    assert exc.value.code == "password_field"


def test_app_name_mapping():
    assert integration.app_display_name(_foreground(process="telegram.exe")) == "Telegram"


def test_password_style_is_detected(monkeypatch):
    monkeypatch.setattr(api.user32, "GetWindowLongW", lambda hwnd, index: 0x00000020)
    assert api.is_password_control(123) is True


def test_ordinary_multiline_edit_is_not_a_password(monkeypatch):
    # WinForms multiline TextBox has style 0x56010044, and EM_GETPASSWORDCHAR
    # returns 1 even though the field is a normal one.  The style must decide.
    monkeypatch.setattr(api.user32, "GetWindowLongW", lambda hwnd, index: 0x56010044)
    assert api.is_password_control(123) is False


def test_zero_handle_is_not_a_password():
    assert api.is_password_control(0) is False
