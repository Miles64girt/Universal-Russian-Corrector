"""Low-level Windows helpers: foreground window, process and security checks.

Only documented Win32 APIs are used.  There is no DLL injection, no hooking and
no reading of another process's memory.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008
TokenElevation = 20
ASFW_ANY = -1
ES_PASSWORD = 0x0020
GWL_STYLE = -16

SENSITIVE_PROCESS_NAMES = {
    "keepass.exe",
    "keepassxc.exe",
    "1password.exe",
    "bitwarden.exe",
    "lastpass.exe",
    "dashlane.exe",
    "nordpass.exe",
    "roboform.exe",
    "enpass.exe",
    "stickyassword.exe",
    "logonui.exe",
    "credentialui.exe",
    "consentui.exe",
    "lsass.exe",
    "winlogon.exe",
    "securityhealthhost.exe",
    "securityhealthsystray.exe",
    "msmpeng.exe",
    "cmd.exe",
    "powershell.exe",
    "pwsh.exe",
    "windowsterminal.exe",
    "openconsole.exe",
}
SENSITIVE_TITLE_FRAGMENTS = (
    "password",
    "пароль",
    "диспетчер учетных данных",
    "учетные данные",
    "credential manager",
    "sign in",
    "вход в",
    "uac",
    "контроль учетных записей",
    "unlock",
    "разблокировать",
)


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wt.DWORD),
        ("Data2", wt.WORD),
        ("Data3", wt.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class TOKEN_ELEVATION(ctypes.Structure):
    _fields_ = [("TokenIsElevated", wt.DWORD)]


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("flags", wt.DWORD),
        ("hwndActive", wt.HWND),
        ("hwndFocus", wt.HWND),
        ("hwndCapture", wt.HWND),
        ("hwndMenuOwner", wt.HWND),
        ("hwndMoveSize", wt.HWND),
        ("hwndCaret", wt.HWND),
        ("rcCaret", wt.RECT),
    ]


@dataclass
class ForegroundInfo:
    hwnd: int = 0
    title: str = ""
    class_name: str = ""
    pid: int = 0
    process: str = ""
    process_path: str = ""
    focused_hwnd: int = 0
    focused_class: str = ""
    elevated: bool | None = None


user32.GetForegroundWindow.restype = wt.HWND
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetGUIThreadInfo.argtypes = [wt.DWORD, ctypes.POINTER(GUITHREADINFO)]
user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.SendMessageW.restype = wt.LPARAM
user32.IsWindow.argtypes = [wt.HWND]
user32.IsWindow.restype = wt.BOOL
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsWindowVisible.restype = wt.BOOL
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.SetForegroundWindow.restype = wt.BOOL
user32.BringWindowToTop.argtypes = [wt.HWND]
user32.BringWindowToTop.restype = wt.BOOL
user32.SetFocus.argtypes = [wt.HWND]
user32.SetFocus.restype = wt.HWND
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.AttachThreadInput.restype = wt.BOOL
user32.SwitchToThisWindow.argtypes = [wt.HWND, wt.BOOL]
user32.AllowSetForegroundWindow.argtypes = [wt.DWORD]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.IsWindowEnabled.argtypes = [wt.HWND]
user32.IsWindowEnabled.restype = wt.BOOL

kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.QueryFullProcessImageNameW.argtypes = [
    wt.HANDLE,
    wt.DWORD,
    wt.LPWSTR,
    ctypes.POINTER(wt.DWORD),
]
advapi32.OpenProcessToken.argtypes = [
    wt.HANDLE,
    wt.DWORD,
    ctypes.POINTER(wt.HANDLE),
]
advapi32.GetTokenInformation.argtypes = [
    wt.HANDLE,
    ctypes.c_int,
    ctypes.c_void_p,
    wt.DWORD,
    ctypes.POINTER(wt.DWORD),
]


def window_title(hwnd: int) -> str:
    if not hwnd:
        return ""
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(max(1, length + 1))
    user32.GetWindowTextW(hwnd, buffer, len(buffer))
    return buffer.value


def window_class(hwnd: int) -> str:
    if not hwnd:
        return ""
    buffer = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buffer, len(buffer))
    return buffer.value


def window_pid(hwnd: int) -> int:
    if not hwnd:
        return 0
    pid = wt.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def process_path(pid: int) -> str:
    if not pid:
        return ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        size = wt.DWORD(len(buffer))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return buffer.value
    finally:
        kernel32.CloseHandle(handle)
    return ""


def process_name(pid: int) -> str:
    path = process_path(pid)
    return Path(path).name.lower() if path else ""


def is_process_elevated(pid: int) -> bool | None:
    if not pid:
        return None
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    token = wt.HANDLE()
    try:
        if not advapi32.OpenProcessToken(handle, TOKEN_QUERY, ctypes.byref(token)):
            return None
        elevation = TOKEN_ELEVATION()
        returned = wt.DWORD(0)
        ok = advapi32.GetTokenInformation(
            token,
            TokenElevation,
            ctypes.byref(elevation),
            ctypes.sizeof(elevation),
            ctypes.byref(returned),
        )
        if not ok:
            return None
        return bool(elevation.TokenIsElevated)
    finally:
        if token:
            kernel32.CloseHandle(token)
        kernel32.CloseHandle(handle)


def is_current_process_elevated() -> bool:
    return bool(is_process_elevated(os.getpid()))


def get_foreground_info() -> ForegroundInfo:
    hwnd = int(user32.GetForegroundWindow() or 0)
    info = ForegroundInfo(hwnd=hwnd)
    if not hwnd:
        return info
    info.title = window_title(hwnd)
    info.class_name = window_class(hwnd)
    info.pid = window_pid(hwnd)
    info.process_path = process_path(info.pid)
    info.process = Path(info.process_path).name.lower() if info.process_path else ""
    info.elevated = is_process_elevated(info.pid)
    focused = get_focused_child_hwnd(hwnd)
    info.focused_hwnd = focused
    info.focused_class = window_class(focused) if focused else ""
    return info


def get_focused_child_hwnd(foreground_hwnd: int | None = None) -> int:
    hwnd = foreground_hwnd or int(user32.GetForegroundWindow() or 0)
    if not hwnd:
        return 0
    thread_id = user32.GetWindowThreadProcessId(hwnd, None)
    if not thread_id:
        return 0
    gui = GUITHREADINFO()
    gui.cbSize = ctypes.sizeof(GUITHREADINFO)
    if not user32.GetGUIThreadInfo(thread_id, ctypes.byref(gui)):
        return 0
    return int(gui.hwndFocus or 0)


def is_password_control(hwnd: int) -> bool:
    """True only for a classic Edit control created with the password style.

    ``EM_GETPASSWORDCHAR`` is deliberately not used as a signal: Windows
    documents its return value as *undefined* when the control does not have
    ``ES_PASSWORD``, and some toolkits (WinForms multiline TextBox, Delphi)
    return a non-zero value there.  Relying on it would reject ordinary fields.
    UIA ``IsPassword`` and the sensitive-window checks cover the remaining
    cases, and both are applied before any text is read.
    """
    if not hwnd:
        return False
    style = int(user32.GetWindowLongW(hwnd, GWL_STYLE) or 0)
    return bool(style & ES_PASSWORD)


def is_sensitive_window(info: ForegroundInfo | None = None) -> bool:
    info = info or get_foreground_info()
    if not info.hwnd:
        return True
    process = info.process.lower()
    if process in SENSITIVE_PROCESS_NAMES:
        return True
    title = (info.title or "").lower()
    if title and any(fragment in title for fragment in SENSITIVE_TITLE_FRAGMENTS):
        return True
    return False


def is_window_alive(hwnd: int) -> bool:
    return bool(hwnd and user32.IsWindow(hwnd))


def is_window_foreground(hwnd: int) -> bool:
    return bool(hwnd and int(user32.GetForegroundWindow() or 0) == hwnd)


def is_window_enabled(hwnd: int) -> bool:
    return bool(hwnd and user32.IsWindowEnabled(hwnd))


def bring_to_foreground(hwnd: int, timeout: float = 1.0) -> bool:
    """Best-effort activation using documented foreground APIs."""
    if not hwnd or not is_window_alive(hwnd):
        return False
    if is_window_foreground(hwnd):
        return True
    try:
        if getattr(user32, "IsIconic", lambda h: False)(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    except Exception:
        pass
    try:
        user32.AllowSetForegroundWindow(ASFW_ANY)
    except Exception:
        pass
    try:
        user32.SwitchToThisWindow(hwnd, True)
    except Exception:
        pass
    if is_window_foreground(hwnd):
        return True
    try:
        foreground = int(user32.GetForegroundWindow() or 0)
        current_thread = kernel32.GetCurrentThreadId()
        foreground_thread = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
        target_thread = user32.GetWindowThreadProcessId(hwnd, None)
        attached_foreground = bool(
            foreground_thread
            and foreground_thread != current_thread
            and user32.AttachThreadInput(current_thread, foreground_thread, True)
        )
        attached_target = bool(
            target_thread
            and target_thread != current_thread
            and target_thread != foreground_thread
            and user32.AttachThreadInput(current_thread, target_thread, True)
        )
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            user32.SetFocus(hwnd)
        finally:
            if attached_target:
                user32.AttachThreadInput(current_thread, target_thread, False)
            if attached_foreground:
                user32.AttachThreadInput(current_thread, foreground_thread, False)
    except Exception:
        pass
    deadline = time.monotonic() + max(0.0, timeout)
    while time.monotonic() < deadline:
        if is_window_foreground(hwnd):
            return True
        time.sleep(0.03)
    return is_window_foreground(hwnd)


def describe_foreground(info: ForegroundInfo) -> str:
    return f"{info.process or '?'} | {info.title[:80]}"
