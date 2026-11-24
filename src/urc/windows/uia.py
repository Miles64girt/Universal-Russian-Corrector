"""Windows UI Automation access to the focused text control.

UIA is used read-only for selection/full-field reads and, where the control
offers ValuePattern, for atomic replacement.  Clipboard-based replacement is
handled by the integration layer.  Password fields are rejected before any
text is read.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)

try:
    import uiautomation as auto
except Exception as exc:  # pragma: no cover - Windows-only dependency
    auto = None
    log.error("UI Automation is unavailable: %s", exc)

_VALUE_PATTERN = 10002
_TEXT_PATTERN = 10014
_LEGACY_PATTERN = 10018


@dataclass
class SelectionInfo:
    text: str
    range_count: int
    nonempty_count: int
    multiple: bool = False


@dataclass
class UIAControlInfo:
    control_type: str = ""
    name: str = ""
    automation_id: str = ""
    class_name: str = ""
    pid: int = 0
    hwnd: int = 0
    bounding_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    is_password: bool = False
    is_enabled: bool = True
    is_offscreen: bool = False
    is_readonly: bool = False
    value_supported: bool = False
    text_supported: bool = False
    runtime_id: tuple[int, ...] = ()
    editable: bool = False
    _control: Any = None


def _safe_attr(obj: Any, name: str, default: Any = None) -> Any:
    try:
        return getattr(obj, name)
    except Exception:
        return default


def _get_pattern(control: Any, pattern_id: int):
    try:
        pattern = control.GetPattern(pattern_id)
        if pattern is not None:
            return pattern
    except Exception:
        pass
    method_name = {
        _VALUE_PATTERN: "GetValuePattern",
        _TEXT_PATTERN: "GetTextPattern",
        _LEGACY_PATTERN: "GetLegacyIAccessiblePattern",
    }.get(pattern_id)
    if method_name:
        try:
            method = getattr(control, method_name)
            return method()
        except Exception:
            return None
    return None


def _is_readonly(control: Any, value_pattern: Any) -> bool:
    if value_pattern is not None:
        try:
            return bool(value_pattern.IsReadOnly)
        except Exception:
            pass
    legacy = _get_pattern(control, _LEGACY_PATTERN)
    if legacy is not None:
        try:
            state = int(legacy.State)
            return bool(state & 0x40)  # STATE_SYSTEM_READONLY
        except Exception:
            pass
    return False


def inspect_control(control: Any) -> UIAControlInfo:
    if control is None:
        return UIAControlInfo()
    control_type = str(_safe_attr(control, "ControlTypeName", "") or "")
    if control_type.endswith("Control"):
        control_type = control_type[: -len("Control")]
    rect = (0, 0, 0, 0)
    try:
        raw = control.BoundingRectangle
        rect = (int(raw.left), int(raw.top), int(raw.right), int(raw.bottom))
    except Exception:
        pass
    value_pattern = _get_pattern(control, _VALUE_PATTERN)
    text_pattern = _get_pattern(control, _TEXT_PATTERN)
    hwnd = int(_safe_attr(control, "NativeWindowHandle", 0) or 0)
    pid = int(_safe_attr(control, "ProcessId", 0) or 0)
    runtime_id: tuple[int, ...] = ()
    try:
        runtime_id = tuple(control.GetRuntimeId())
    except Exception:
        pass
    is_password = bool(_safe_attr(control, "IsPassword", False))
    is_enabled = bool(_safe_attr(control, "IsEnabled", True))
    is_offscreen = bool(_safe_attr(control, "IsOffscreen", False))
    is_readonly = _is_readonly(control, value_pattern)
    editable = bool(
        is_enabled
        and not is_readonly
        and not is_password
        and (value_pattern is not None or text_pattern is not None)
        and (
            control_type in {"Edit", "Document", "Text"}
            or (control_type == "Pane" and value_pattern is not None)
        )
    )
    return UIAControlInfo(
        control_type=control_type,
        name=str(_safe_attr(control, "Name", "") or ""),
        automation_id=str(_safe_attr(control, "AutomationId", "") or ""),
        class_name=str(_safe_attr(control, "ClassName", "") or ""),
        pid=pid,
        hwnd=hwnd,
        bounding_rect=rect,
        is_password=is_password,
        is_enabled=is_enabled,
        is_offscreen=is_offscreen,
        is_readonly=is_readonly,
        value_supported=value_pattern is not None,
        text_supported=text_pattern is not None,
        runtime_id=runtime_id,
        editable=editable,
        _control=control,
    )


def get_focused_control() -> UIAControlInfo | None:
    if auto is None:
        return None
    try:
        control = auto.GetFocusedControl()
    except Exception as exc:
        log.debug("GetFocusedControl failed: %s", exc)
        return None
    if control is None:
        return None
    return inspect_control(control)


def control_from_handle(hwnd: int) -> UIAControlInfo | None:
    if auto is None or not hwnd:
        return None
    try:
        return inspect_control(auto.ControlFromHandle(hwnd))
    except Exception:
        return None


def read_value(info: UIAControlInfo) -> str | None:
    if not info.value_supported or info._control is None:
        return None
    try:
        pattern = _get_pattern(info._control, _VALUE_PATTERN)
        value = pattern.Value
        return "" if value is None else str(value)
    except Exception as exc:
        log.debug("ValuePattern read failed: %s", exc)
        return None


def read_full_text(info: UIAControlInfo, max_chars: int = 200_000) -> str | None:
    if info.value_supported:
        value = read_value(info)
        if value is not None:
            return value[:max_chars]
    if not info.text_supported or info._control is None:
        return None
    try:
        pattern = _get_pattern(info._control, _TEXT_PATTERN)
        document_range = pattern.DocumentRange
        text = document_range.GetText(max_chars)
        return str(text or "")
    except Exception as exc:
        log.debug("TextPattern document read failed: %s", exc)
        return None


def read_selection(info: UIAControlInfo) -> SelectionInfo | None:
    if not info.text_supported or info._control is None:
        return None
    try:
        pattern = _get_pattern(info._control, _TEXT_PATTERN)
        ranges = pattern.GetSelection()
        if not ranges:
            return SelectionInfo("", 0, 0)
        texts: list[str] = []
        nonempty = 0
        for text_range in ranges:
            try:
                value = text_range.GetText(200_000)
            except Exception:
                value = ""
            value = str(value or "")
            texts.append(value)
            if value:
                nonempty += 1
        joined = "".join(texts)
        return SelectionInfo(
            text=joined,
            range_count=len(ranges),
            nonempty_count=nonempty,
            multiple=nonempty > 1 or (len(ranges) > 1 and nonempty > 1),
        )
    except Exception as exc:
        log.debug("TextPattern selection read failed: %s", exc)
        return None


def set_value(info: UIAControlInfo, text: str) -> bool:
    if not info.value_supported or info._control is None:
        return False
    try:
        pattern = _get_pattern(info._control, _VALUE_PATTERN)
        pattern.SetValue(text)
        return True
    except Exception as exc:
        log.info("ValuePattern.SetValue failed: %s", exc)
        return False


def select_document(info: UIAControlInfo) -> bool:
    if not info.text_supported or info._control is None:
        return False
    try:
        pattern = _get_pattern(info._control, _TEXT_PATTERN)
        pattern.DocumentRange.Select()
        return True
    except Exception as exc:
        log.debug("TextPattern document select failed: %s", exc)
        return False


def focus_control(info: UIAControlInfo) -> bool:
    if info._control is None:
        return False
    try:
        info._control.SetFocus()
        return True
    except Exception as exc:
        log.debug("SetFocus failed: %s", exc)
        return False


def caret_rect(info: UIAControlInfo) -> tuple[int, int, int, int] | None:
    """Return a screen rect near the caret, or the field bounds as a fallback."""
    if info._control is None:
        return None
    if info.is_password or not info.editable or info.is_offscreen:
        return None
    if info.text_supported:
        try:
            pattern = _get_pattern(info._control, _TEXT_PATTERN)
            ranges = pattern.GetSelection()
            for text_range in ranges:
                rectangles = text_range.GetBoundingRectangles()
                if rectangles:
                    first = rectangles[0]
                    return (
                        int(first.left),
                        int(first.top),
                        int(first.right),
                        int(first.bottom),
                    )
        except Exception:
            pass
    left, top, right, bottom = info.bounding_rect
    if right > left and bottom > top:
        return (left, top, right, bottom)
    return None


def close_uia() -> None:
    try:
        if auto is not None:
            auto.ResetUIA()
    except Exception:
        pass
