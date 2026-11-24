"""Conservative Russian typography and whitespace cleanup."""
from __future__ import annotations

import re

from .protection import (
    find_protected_spans,
    intersecting_span,
    iter_unprotected_segments,
)

_WS_RUN = re.compile(r"[ \t]{2,}")
_SPACE_BEFORE_PUNCT = re.compile(r"[ \t]+([,.;:!?])")
_MISSING_SPACE_AFTER = re.compile(r"([,;:!?])(?=[A-Za-zА-Яа-яЁё0-9@#(\"«])")
_MISSING_SPACE_AFTER_PERIOD = re.compile(r"(?<=[А-Яа-яЁё]{2})\.(?=[А-ЯЁа-яё])")
_SPACE_AFTER_OPEN = re.compile(r"([(\[«\"])([ \t]+)")
_SPACE_BEFORE_CLOSE = re.compile(r"([ \t]+)([)\]}»\"])")
_REPEATED_COMMA = re.compile(r"([,;])\1+")
_EM_DASH_SPACING = re.compile(r"(?<=\S)[ \t]*—[ \t]*(?=\S)")
_TRAILING_BEFORE_NEWLINE = re.compile(r"(?<=\S)[ \t]+(?=\n)")


def _transform_segment(text: str, start: int, end: int) -> str:
    segment = text[start:end]
    if not segment:
        return segment
    segment = _WS_RUN.sub(" ", segment)
    segment = _SPACE_BEFORE_PUNCT.sub(r"\1", segment)
    segment = _MISSING_SPACE_AFTER.sub(r"\1 ", segment)
    segment = _MISSING_SPACE_AFTER_PERIOD.sub(". ", segment)
    segment = _SPACE_AFTER_OPEN.sub(r"\1", segment)
    segment = _SPACE_BEFORE_CLOSE.sub(r"\2", segment)
    segment = _REPEATED_COMMA.sub(r"\1", segment)
    segment = _EM_DASH_SPACING.sub(" — ", segment)
    segment = _TRAILING_BEFORE_NEWLINE.sub("", segment)
    return segment


def fix_typography(text: str) -> str:
    """Normalise double spaces and spaces around punctuation, never in code/URLs."""
    if not text:
        return text
    spans = find_protected_spans(text)
    if not spans:
        return _transform_segment(text, 0, len(text))
    pieces: list[str] = []
    cursor = 0
    for start, end in iter_unprotected_segments(text, spans):
        pieces.append(text[cursor:start])
        pieces.append(_transform_segment(text, start, end))
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


def remove_space_before_punctuation_only(text: str, position: int) -> int:
    """Return position adjusted if whitespace precedes it (used by insertions)."""
    while position > 0 and text[position - 1] in " \t":
        position -= 1
    return position


def insertion_allowed(
    text: str,
    position: int,
    protected_spans: list | None = None,
    previous_word: str = "",
) -> bool:
    if position <= 0 or position >= len(text):
        return False
    spans = protected_spans if protected_spans is not None else find_protected_spans(text)
    if intersecting_span(position - 1, position + 1, spans):
        return False
    left = position - 1
    while left >= 0 and text[left] in " \t":
        left -= 1
    if left < 0:
        return False
    if text[left] in ",;:—–-([{«\"":
        return False
    if text[left] in ".!?…\n":
        return False
    if previous_word.lower() in {
        "не",
        "именно",
        "только",
        "просто",
        "лишь",
        "ещё",
        "еще",
        "и",
        "или",
        "либо",
        "а",
        "но",
        "что",
        "как",
        "тогда",
        "потому",
        "так",
        "то",
        "тем",
    }:
        return False
    return True
