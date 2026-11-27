"""Filesystem locations used by the application.

The executable is a PyInstaller *onedir* build.  Large runtime resources
(LanguageTool and the trimmed JRE) live in ``resources/`` next to the EXE, so
the installer can update them independently of the Python bundle.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_ID = "UniversalRussianCorrector"


def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """Directory containing the EXE (or the repository root in dev mode)."""
    if _is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def resource_dir() -> Path:
    """Find the directory with bundled third-party runtime resources."""
    candidates = [
        app_dir() / "resources",
        Path(getattr(sys, "_MEIPASS", app_dir())) / "resources",
        Path(__file__).resolve().parents[2] / "resources",
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


def data_dir() -> Path:
    """Per-user writable data directory (never next to Program Files).

    The path is always absolute: LanguageTool is started with its own working
    directory, so a relative ``URC_DATA_DIR`` (used by tests and tools) must be
    resolved before it is passed to the Java process.
    """
    override = os.environ.get("URC_DATA_DIR")
    if override:
        path = Path(override).expanduser()
        if not path.is_absolute():
            path = path.resolve()
    else:
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        path = Path(base) / APP_ID
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir() -> Path:
    path = data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def settings_path() -> Path:
    return data_dir() / "settings.json"


def learning_db_path() -> Path:
    """Private personal-learning base; local file, never synchronised."""
    return data_dir() / "learning.sqlite3"


def lt_config_path() -> Path:
    return data_dir() / "languagetool-server.properties"


def lt_runtime_dir() -> Path:
    path = data_dir() / "runtime"
    path.mkdir(parents=True, exist_ok=True)
    return path


def docs_dir() -> Path:
    for candidate in (app_dir() / "docs", Path(__file__).resolve().parents[2] / "docs"):
        if candidate.is_dir():
            return candidate
    return app_dir() / "docs"


def asset_path(*parts: str) -> Path:
    """Find an asset in the source tree or in a frozen build."""
    candidates = [
        Path(__file__).resolve().parents[2] / "assets",
        app_dir() / "assets",
        Path(getattr(sys, "_MEIPASS", app_dir())) / "assets",
    ]
    for base in candidates:
        path = base.joinpath(*parts)
        if path.exists():
            return path
    return candidates[0].joinpath(*parts)
