"""User settings stored as atomic JSON in %APPDATA%."""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

from . import DEFAULT_HOTKEY
from .paths import settings_path

log = logging.getLogger(__name__)

_THEMES = {"system", "light", "dark"}
_HOTKEYS_MAX = 80


@dataclass
class Settings:
    schema_version: int = 1
    enabled: bool = True
    hotkey: str = DEFAULT_HOTKEY
    language: str = "ru-RU"
    check_spelling: bool = True
    check_grammar: bool = True
    check_punctuation: bool = True
    check_typography: bool = True
    check_capitalization: bool = True
    check_final_punctuation: bool = True
    autostart: bool = False
    theme: str = "system"
    floating_button: bool = False
    clipboard_fallback: bool = True
    start_minimized: bool = False
    show_notifications: bool = True
    save_history: bool = False
    save_history_texts: bool = True
    history_limit: int = 100
    max_input_chars: int = 50_000
    first_run_completed: bool = False

    def validate(self) -> list[str]:
        problems: list[str] = []
        if not isinstance(self.hotkey, str) or not self.hotkey.strip():
            self.hotkey = DEFAULT_HOTKEY
            problems.append("hotkey")
        self.hotkey = self.hotkey.strip()[:_HOTKEYS_MAX]
        if self.theme not in _THEMES:
            self.theme = "system"
            problems.append("theme")
        self.language = "ru-RU"
        for name in (
            "enabled",
            "check_spelling",
            "check_grammar",
            "check_punctuation",
            "check_typography",
            "check_capitalization",
            "check_final_punctuation",
            "autostart",
            "floating_button",
            "clipboard_fallback",
            "start_minimized",
            "show_notifications",
            "save_history",
            "save_history_texts",
            "first_run_completed",
        ):
            value = getattr(self, name)
            if not isinstance(value, bool):
                setattr(self, name, bool(value))
                problems.append(name)
        self.history_limit = max(10, min(1000, _safe_int(self.history_limit, 100)))
        self.max_input_chars = max(1_000, min(200_000, _safe_int(self.max_input_chars, 50_000)))
        return problems

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: Any) -> "Settings":
        settings = cls()
        if not isinstance(raw, dict):
            return settings
        known = {f.name for f in fields(cls)}
        for key, value in raw.items():
            if key in known:
                setattr(settings, key, value)
        settings.validate()
        return settings


def _safe_int(value: Any, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


class SettingsStore:
    """Thread-safe load/save wrapper with atomic replacement."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or settings_path()
        self._lock = threading.RLock()
        self._settings = Settings()
        self.load()

    @property
    def settings(self) -> Settings:
        with self._lock:
            return self._settings

    def load(self) -> Settings:
        with self._lock:
            if not self.path.exists():
                self._settings = Settings()
                return self._settings
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                self._settings = Settings.from_dict(raw)
            except (OSError, ValueError, TypeError) as exc:
                log.warning("Could not read settings, using defaults: %s", exc)
                self._settings = Settings()
            return self._settings

    def save(self, settings: Settings | None = None) -> bool:
        with self._lock:
            if settings is not None:
                settings.validate()
                self._settings = settings
            data = json.dumps(
                self._settings.to_dict(), ensure_ascii=False, indent=2
            )
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                fd, tmp_name = tempfile.mkstemp(
                    prefix=".settings-", suffix=".tmp", dir=str(self.path.parent)
                )
                try:
                    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                        handle.write(data)
                        handle.flush()
                        os.fsync(handle.fileno())
                    os.replace(tmp_name, self.path)
                finally:
                    if os.path.exists(tmp_name):
                        try:
                            os.unlink(tmp_name)
                        except OSError:
                            pass
                return True
            except OSError as exc:
                log.error("Could not save settings: %s", exc)
                return False

    def update(self, **changes: Any) -> Settings:
        with self._lock:
            current = self._settings
            for key, value in changes.items():
                if hasattr(current, key):
                    setattr(current, key, value)
            current.validate()
            self.save(current)
            return current

    def reset(self) -> Settings:
        with self._lock:
            self._settings = Settings()
            self.save()
            return self._settings
