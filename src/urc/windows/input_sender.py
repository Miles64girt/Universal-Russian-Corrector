"""Synthetic keyboard input through SendInput (no hooks, no injection)."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import time

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_MENU = 0x12

_KEY_CODES = {
    "a": 0x41,
    "c": 0x43,
    "v": 0x56,
    "x": 0x58,
    "z": 0x5A,
    "y": 0x59,
    "insert": 0x2D,
    "space": 0x20,
}


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wt.WORD),
        ("wScan", wt.WORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wt.LONG),
        ("dy", wt.LONG),
        ("mouseData", wt.DWORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wt.DWORD),
        ("wParamL", wt.WORD),
        ("wParamH", wt.WORD),
    ]


class INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", INPUT_UNION)]


user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wt.UINT
user32.GetForegroundWindow.restype = wt.HWND


def _key_event(vk: int, up: bool = False) -> INPUT:
    event = INPUT()
    event.type = INPUT_KEYBOARD
    event.ki = KEYBDINPUT(
        wVk=vk,
        wScan=0,
        dwFlags=KEYEVENTF_KEYUP if up else 0,
        time=0,
        dwExtraInfo=0,
    )
    return event


def _send(events: list[INPUT]) -> bool:
    if not events:
        return True
    array = (INPUT * len(events))(*events)
    sent = user32.SendInput(len(events), array, ctypes.sizeof(INPUT))
    if sent != len(events):
        log.warning("SendInput sent %d/%d events (error %s)", sent, len(events), ctypes.get_last_error())
        return False
    return True


def send_ctrl_key(key: str, *, delay: float = 0.02) -> bool:
    """Send Ctrl+key to the current foreground window."""
    vk = _KEY_CODES.get(key.lower())
    if not vk:
        raise ValueError(f"Unsupported key: {key}")
    events = [
        _key_event(VK_CONTROL),
        _key_event(vk),
        _key_event(vk, up=True),
        _key_event(VK_CONTROL, up=True),
    ]
    ok = _send(events)
    if delay:
        time.sleep(delay)
    return ok


def send_ctrl_combo(vk: int, shift: bool = False, *, delay: float = 0.03) -> bool:
    events = [_key_event(VK_CONTROL)]
    if shift:
        events.append(_key_event(VK_SHIFT))
    events.extend([_key_event(vk), _key_event(vk, up=True)])
    if shift:
        events.append(_key_event(VK_SHIFT, up=True))
    events.append(_key_event(VK_CONTROL, up=True))
    ok = _send(events)
    if delay:
        time.sleep(delay)
    return ok


def foreground_hwnd() -> int:
    return int(user32.GetForegroundWindow() or 0)
