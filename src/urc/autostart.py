"""Per-user Windows autostart registration (HKCU, no elevation needed)."""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

log = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "UniversalRussianCorrector"
AUTOSTART_ARG = "--autostart"


def _command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}" {AUTOSTART_ARG}'
    entry = Path(__file__).resolve().parents[2] / "main.py"
    python = Path(sys.executable).resolve()
    return f'"{python}" "{entry}" {AUTOSTART_ARG}'


def is_enabled() -> bool:
    if os.name != "nt":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, VALUE_NAME)
            return bool(value)
    except OSError:
        return False


def set_enabled(enabled: bool) -> None:
    if os.name != "nt":
        raise RuntimeError("Автозапуск поддерживается только в Windows.")
    import winreg

    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
    ) as key:
        if enabled:
            winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, _command())
        else:
            try:
                winreg.DeleteValue(key, VALUE_NAME)
            except FileNotFoundError:
                pass


def sync(desired: bool) -> bool:
    """Best-effort sync; returns the actual state."""
    try:
        current = is_enabled()
        if desired != current:
            set_enabled(desired)
        return is_enabled()
    except OSError as exc:
        log.error("Autostart operation failed: %s", exc)
        return is_enabled()
