"""Safe, local diagnostics for support and installation verification.

The report never contains user text, clipboard contents or window titles.
"""
from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import traceback
from pathlib import Path

from . import __version__
from .autostart import is_enabled as autostart_enabled
from .paths import data_dir, logs_dir, resource_dir
from .settings import SettingsStore


def _run(cmd: list[str], timeout: float = 8.0) -> tuple[int, str]:
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=creationflags,
        )
        text = (result.stdout or "") + (result.stderr or "")
        return result.returncode, text.strip()[:1000]
    except Exception as exc:
        return -1, f"{type(exc).__name__}: {exc}"


def collect() -> dict:
    report: dict = {
        "app": "UniversalRussianCorrector",
        "version": __version__,
        "frozen": bool(getattr(sys, "frozen", False)),
        "python": sys.version,
        "platform": platform.platform(),
        "architecture": platform.machine(),
        "executable": sys.executable,
        "data_dir": str(data_dir()),
        "logs_dir": str(logs_dir()),
        "resources": str(resource_dir()),
        "checks": {},
    }
    checks: dict = report["checks"]

    try:
        store = SettingsStore()
        checks["settings"] = {
            "ok": True,
            "enabled": store.settings.enabled,
            "hotkey": store.settings.hotkey,
            "schema_version": store.settings.schema_version,
        }
    except Exception:
        checks["settings"] = {"ok": False, "error": traceback.format_exc(limit=2)}

    try:
        checks["autostart"] = {"ok": True, "enabled": autostart_enabled()}
    except Exception:
        checks["autostart"] = {"ok": False, "error": traceback.format_exc(limit=2)}

    try:
        checks["clipboard"] = {
            "ok": True,
            "unicode_format_available": bool(
                __import__("ctypes").windll.user32.IsClipboardFormatAvailable(13)
            ),
        }
    except Exception:
        checks["clipboard"] = {"ok": False, "error": traceback.format_exc(limit=2)}

    try:
        from .lt_manager import _find_java, _find_lt_root

        lt_root = _find_lt_root()
        java = _find_java()
        checks["languagetool"] = {
            "ok": bool(lt_root and java),
            "root": str(lt_root) if lt_root else "",
            "java": str(java) if java else "",
        }
        if java:
            code, version = _run([str(java), "-version"])
            checks["languagetool"]["java_version_code"] = code
            checks["languagetool"]["java_version"] = version
    except Exception:
        checks["languagetool"] = {"ok": False, "error": traceback.format_exc(limit=2)}

    try:
        import comtypes
        import uiautomation as auto

        checks["comtypes"] = {
            "ok": True,
            "version": str(getattr(comtypes, "__version__", "")),
        }
        checks["uiautomation"] = {"ok": True, "version": str(getattr(auto, "VERSION", ""))}
        try:
            control = auto.GetFocusedControl()
            if control is None:
                checks["uiautomation"]["focused_control"] = None
            else:
                checks["uiautomation"]["focused_control"] = {
                    "type": str(getattr(control, "ControlTypeName", "")),
                    "class": str(getattr(control, "ClassName", "")),
                    "pid": int(getattr(control, "ProcessId", 0) or 0),
                    "enabled": bool(getattr(control, "IsEnabled", False)),
                }
        except Exception:
            checks["uiautomation"]["focused_control_error"] = traceback.format_exc(limit=2)
    except Exception:
        checks["uiautomation"] = {"ok": False, "error": traceback.format_exc(limit=2)}
        checks["comtypes"] = {"ok": False}

    try:
        from PySide6 import __version__ as pyside_version
        from PySide6.QtCore import qVersion

        checks["qt"] = {
            "ok": True,
            "pyside": pyside_version,
            "qt": qVersion(),
        }
    except Exception:
        checks["qt"] = {"ok": False, "error": traceback.format_exc(limit=2)}

    try:
        from .correction.spelling import _load_scores

        checks["frequency_list"] = {
            "ok": bool(_load_scores()),
            "words": len(_load_scores()),
        }
    except Exception:
        checks["frequency_list"] = {"ok": False, "error": traceback.format_exc(limit=2)}

    try:
        from .correction.engine import RussianCorrectionEngine

        sample = RussianCorrectionEngine(None).correct("привет как дела")
        checks["correction_rules"] = {
            "ok": sample.corrected == "Привет, как дела?",
            "changed": sample.changed,
        }
    except Exception:
        checks["correction_rules"] = {
            "ok": False,
            "error": traceback.format_exc(limit=2),
        }

    # Personal learning: aggregate counters only.  The report never contains a
    # word, a fragment or any text the user typed.
    try:
        from .learning.storage import LearningStore
        from .paths import learning_db_path

        enabled = True
        try:
            enabled = bool(SettingsStore().settings.learning_enabled)
        except Exception:
            pass
        learning_store = LearningStore(learning_db_path())
        words, rules, _style, _counters = learning_store.load()
        rows = learning_store.counts()
        size = learning_store.size_bytes()
        learning_store.close()
        checks["learning"] = {
            "ok": not learning_store.broken,
            "enabled": enabled,
            "words": len(words),
            "rules": len(rules),
            "rows": int(rows.get("feedback", 0)),
            "db_kb": int(round(size / 1024)),
        }
    except Exception:
        checks["learning"] = {"ok": False, "error": traceback.format_exc(limit=2)}

    return report


def write_report(path: str | Path) -> Path:
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    report = collect()
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return target
