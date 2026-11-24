from __future__ import annotations

import ctypes

import pytest

from urc.hotkeys import HotkeyManager, HotkeyParseError, parse_hotkey

pytestmark = pytest.mark.windows


def test_parse_hotkey():
    spec = parse_hotkey("Ctrl+Shift+Space")
    assert spec.vk == 0x20
    assert spec.text == "Ctrl+Shift+Space"


def test_parse_hotkey_rejects_unsafe():
    with pytest.raises(HotkeyParseError):
        parse_hotkey("Space")
    with pytest.raises(HotkeyParseError):
        parse_hotkey("Ctrl+Nope")


def test_register_and_dispatch(qtbot):
    manager = HotkeyManager()
    ok, message = manager.register("Ctrl+Alt+F12")
    if not ok:
        pytest.skip(message)
    activated: list[bool] = []
    manager.activated.connect(lambda: activated.append(True))
    try:
        ctypes.windll.user32.PostMessageW(manager._hwnd, 0x0312, manager.hotkey_id, 0)
        qtbot.waitUntil(lambda: bool(activated), timeout=1500)
        assert activated
    finally:
        manager.shutdown()
