"""Shared, UI-independent data models."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

CorrectionStatus = Literal["corrected", "no_changes", "error", "cancelled"]
CaptureMode = Literal["selection", "field"]
CaptureMethod = Literal["uia_value", "uia_text", "uia_selection", "clipboard"]


@dataclass(frozen=True)
class CorrectionOptions:
    spelling: bool = True
    grammar: bool = True
    punctuation: bool = True
    typography: bool = True
    capitalize: bool = True
    final_punctuation: bool = True
    max_chars: int = 50_000
    use_languagetool: bool = True
    language: str = "ru-RU"

    @classmethod
    def from_settings(cls, settings: Any) -> "CorrectionOptions":
        return cls(
            spelling=bool(settings.check_spelling),
            grammar=bool(settings.check_grammar),
            punctuation=bool(settings.check_punctuation),
            typography=bool(settings.check_typography),
            capitalize=bool(settings.check_capitalization),
            final_punctuation=bool(settings.check_final_punctuation),
            max_chars=int(settings.max_input_chars),
            use_languagetool=True,
            language="ru-RU",
        )


@dataclass
class Change:
    kind: str
    start: int
    end: int
    original: str
    replacement: str
    rule_id: str = ""
    message: str = ""
    source: str = "custom"

    @property
    def added(self) -> str:
        return self.replacement

    @property
    def removed(self) -> str:
        return self.original


@dataclass
class CorrectionResult:
    original: str
    corrected: str
    changes: list[Change] = field(default_factory=list)
    applied: int = 0
    rejected: int = 0
    lt_matches: int = 0
    engine: str = "rules"
    duration_ms: int = 0
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    used_fallback: bool = False

    @property
    def changed(self) -> bool:
        return self.corrected != self.original

    @property
    def change_count(self) -> int:
        return len(self.changes)


@dataclass
class CaretProbe:
    """Information for the optional floating button (screen coordinates)."""

    visible: bool = False
    left: int = 0
    top: int = 0
    width: int = 0
    height: int = 0
    hwnd: int = 0


@dataclass
class TargetInfo:
    """Serializable target-window information (safe to keep in history)."""

    hwnd: int = 0
    pid: int = 0
    process: str = ""
    window_title: str = ""
    app_name: str = ""
    control_type: str = ""
    automation_id: str = ""
    class_name: str = ""


@dataclass
class CorrectionOutcome:
    status: CorrectionStatus
    message: str = ""
    result: CorrectionResult | None = None
    target: TargetInfo | None = None
    mode: CaptureMode | None = None
    method: CaptureMethod | None = None
    full_before: str | None = None
    full_after: str | None = None
    undo_token: str = ""
    undo_available: bool = False
    error_code: str = ""

    @property
    def changed(self) -> bool:
        return self.status == "corrected" and bool(self.result and self.result.changed)
