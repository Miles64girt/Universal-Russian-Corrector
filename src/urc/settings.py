"""User settings stored as atomic JSON in %APPDATA%.

The schema is intentionally tiny: only settings that change how the corrector
behaves are stored.  Autostart is always on and is not a user option.

Backward compatibility: a settings file written by version 1.0 is migrated
(fields are mapped, unknown keys dropped) and the original file is copied to
``settings.v1.backup.json`` before the first write.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
import threading
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

from . import DEFAULT_HOTKEY
from .paths import data_dir, settings_path

log = logging.getLogger(__name__)

SCHEMA_VERSION = 3
_HOTKEYS_MAX = 80


@dataclass
class Settings:
    schema_version: int = SCHEMA_VERSION
    enabled: bool = True
    hotkey: str = DEFAULT_HOTKEY
    check_spelling: bool = True
    check_grammar: bool = True
    check_punctuation: bool = True
    learning_enabled: bool = True
    max_input_chars: int = 50_000

    def validate(self) -> list[str]:
        problems: list[str] = []
        if not isinstance(self.hotkey, str) or not self.hotkey.strip():
            self.hotkey = DEFAULT_HOTKEY
            problems.append("hotkey")
        self.hotkey = self.hotkey.strip()[:_HOTKEYS_MAX]
        for name in (
            "enabled",
            "check_spelling",
            "check_grammar",
            "check_punctuation",
            "learning_enabled",
        ):
            value = getattr(self, name)
            if not isinstance(value, bool):
                setattr(self, name, bool(value))
                problems.append(name)
        self.max_input_chars = max(
            1_000, min(200_000, _safe_int(self.max_input_chars, 50_000))
        )
        self.schema_version = SCHEMA_VERSION
        return problems

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: Any) -> "Settings":
        settings = cls()
        if not isinstance(raw, dict):
            return settings
        known = {field.name for field in fields(cls)}
        for key, value in raw.items():
            if key in known:
                setattr(settings, key, value)
        settings.validate()
        return settings

    @classmethod
    def migrate_v1(cls, raw: Any) -> "Settings":
        """Map a 1.0 settings file onto the current schema."""
        settings = cls()
        if not isinstance(raw, dict):
            return settings
        settings.enabled = bool(raw.get("enabled", True))
        hotkey = raw.get("hotkey", DEFAULT_HOTKEY)
        if isinstance(hotkey, str) and hotkey.strip():
            settings.hotkey = hotkey.strip()[:_HOTKEYS_MAX]
        for key in ("check_spelling", "check_grammar", "check_punctuation"):
            if key in raw:
                setattr(settings, key, bool(raw[key]))
        # Version 1 split typography/capitalisation into separate toggles; they
        # are part of the punctuation pass now, so one of them being off keeps
        # punctuation checking on but is remembered in the log only.
        settings.max_input_chars = _safe_int(raw.get("max_input_chars"), 50_000)
        settings.validate()
        return settings


def _safe_int(value: Any, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


class SettingsStore:
    """Thread-safe load/save wrapper with atomic replacement and a backup."""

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
                raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError, TypeError) as exc:
                log.warning("Could not read settings, using defaults: %s", exc)
                self._settings = Settings()
                return self._settings
            if not isinstance(raw, dict):
                self._settings = Settings()
                return self._settings
            version = _safe_int(raw.get("schema_version"), 1)
            if version < SCHEMA_VERSION:
                log.info("Migrating settings from schema %s", version)
                self._backup_for_migration(version)
                if version <= 1:
                    self._settings = Settings.migrate_v1(raw)
                else:
                    # 2 → 3 only adds the optional learning switch; every stored
                    # key keeps its meaning, so reading it as-is is the honest
                    # migration.
                    self._settings = Settings.from_dict(raw)
                self.save()
            else:
                self._settings = Settings.from_dict(raw)
            return self._settings

    def _backup_for_migration(self, version: int) -> None:
        try:
            target = data_dir() / f"settings.v{max(1, version)}.backup.json"
            if self.path.exists() and not target.exists():
                shutil.copy2(self.path, target)
                log.info("Settings backup written to %s", target)
        except OSError as exc:
            log.warning("Could not back up settings: %s", exc)

    def save(self, settings: Settings | None = None) -> bool:
        with self._lock:
            if settings is not None:
                settings.validate()
                self._settings = settings
            data = json.dumps(self._settings.to_dict(), ensure_ascii=False, indent=2)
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
