"""Conservative Russian typography and whitespace cleanup.

Only spacing and punctuation *shape* is touched here: no word is ever
rewritten.  Code blocks, links, file paths and emoji are excluded by the
protected-span layer, and leading indentation of a line is preserved.
"""
from __future__ import annotations

import re

from .protection import (
    find_protected_spans,
    intersecting_span,
    iter_unprotected_segments,
)

# Two or more spaces *inside* a line; leading indentation is preserved.
_WS_RUN = re.compile(r"(?<=\S)[ \t]{2,}")
_SPACE_BEFORE_PUNCT = re.compile(r"[ \t]+([,.;:!?…])")
_MISSING_SPACE_AFTER = re.compile(r"([,;:!?])(?=[A-Za-zА-Яа-яЁё0-9@#(\"«])")
_MISSING_SPACE_AFTER_PERIOD = re.compile(r"(?<=[А-Яа-яЁё]{2})\.(?=[А-ЯЁа-яё])")
_SPACE_AFTER_OPEN = re.compile(r"([(\[«])([ \t]+)")
_SPACE_BEFORE_CLOSE = re.compile(r"([ \t]+)([)\]}»])")
_REPEATED_COMMA = re.compile(r"([,;])\1+")
_EM_DASH_SPACING = re.compile(r"(?<=\S)[ \t]*—[ \t]*(?=\S)")
# «слово - слово» is a dash, but «5-10» and «интернет-магазин» are not.
_HYPHEN_AS_DASH = re.compile(r"(?<=[А-Яа-яЁёA-Za-z])[ \t]+[-\u2013][ \t]+(?=[А-Яа-яЁёA-Za-z])")
_TRAILING_BEFORE_NEWLINE = re.compile(r"(?<=\S)[ \t]+(?=\n)")
_DOUBLE_PERIOD = re.compile(r"(?<!\.)\.\.(?!\.)")
_PERCENT_SPACE = re.compile(r"(?<=\d)[ \t]+%")
_GLOBAL_PERCENT = re.compile(r"(\d)[ \t]+(?=%)")
_SPACE_BEFORE_ELLIPSIS = re.compile(r"[ \t]+\.\.\.")


def _transform_segment(text: str, start: int, end: int, dash_style: str | None = None) -> str:
    segment = text[start:end]
    if not segment:
        return segment
    segment = _SPACE_BEFORE_ELLIPSIS.sub("...", segment)
    segment = _DOUBLE_PERIOD.sub(".", segment)
    segment = _WS_RUN.sub(" ", segment)
    segment = _SPACE_BEFORE_PUNCT.sub(r"\1", segment)
    segment = _MISSING_SPACE_AFTER.sub(r"\1 ", segment)
    segment = _MISSING_SPACE_AFTER_PERIOD.sub(". ", segment)
    segment = _SPACE_AFTER_OPEN.sub(r"\1", segment)
    segment = _SPACE_BEFORE_CLOSE.sub(r"\2", segment)
    segment = _REPEATED_COMMA.sub(r"\1", segment)
    if dash_style != "hyphen":
        # A personal preference for «слово - слово» is learned from repeated
        # undos; the default stays the typographic em dash.
        segment = _HYPHEN_AS_DASH.sub(" — ", segment)
        segment = _EM_DASH_SPACING.sub(" — ", segment)
    segment = _PERCENT_SPACE.sub("%", segment)
    segment = _TRAILING_BEFORE_NEWLINE.sub("", segment)
    return segment


def fix_typography(text: str, dash_style: str | None = None) -> str:
    """Normalise double spaces and spaces around punctuation, never in code/URLs."""
    if not text:
        return text
    spans = find_protected_spans(text)
    if not spans:
        result = _transform_segment(text, 0, len(text), dash_style)
    else:
        pieces: list[str] = []
        cursor = 0
        for start, end in iter_unprotected_segments(text, spans):
            pieces.append(text[cursor:start])
            pieces.append(_transform_segment(text, start, end, dash_style))
            cursor = end
        pieces.append(text[cursor:])
        result = "".join(pieces)
    if "%" in result:
        # The number itself is a protected span, so the space before «%» is
        # normalised separately.  Only structural spans (URLs, paths, code)
        # block the replacement; the «number» span itself must not.
        structural = [span for span in spans if span.kind != "number"]
        result = _GLOBAL_PERCENT.sub(
            lambda match: match.group(0)
            if intersecting_span(match.start(), match.end(), structural)
            else match.group(1),
            result,
        )
    return result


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
