"""Immutable fragments that must survive correction byte-for-byte.

The corrector is conservative: links, code, numbers, emoji, Latin words,
mentions and file paths are never passed to a rule that could rewrite them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_EMOJI_RANGES = (
    (0x1F000, 0x1FAFF),
    (0x2600, 0x27BF),
    (0x2190, 0x21FF),
    (0x2300, 0x23FF),
    (0x25A0, 0x25FF),
    (0x2B00, 0x2BFF),
    (0x1F1E6, 0x1F1FF),
    (0x1F3FB, 0x1F3FF),
    (0xFE0F, 0xFE0F),
    (0x20E3, 0x20E3),
)


def _emoji_chars() -> str:
    chars: list[str] = []
    for first, last in _EMOJI_RANGES:
        chars.extend(chr(code) for code in range(first, last + 1))
    chars.extend("\u200d")
    return "".join(chars)


_EMOJI_CLASS = "[" + re.escape(_emoji_chars()) + "]"
_EMOJI_SEQ = re.compile(_EMOJI_CLASS + r"(?:\uFE0F|\u200D" + _EMOJI_CLASS + ")*")

_URL_RE = re.compile(
    r"(?i)\b(?:https?://|ftp://|www\.)[^\s<>\u00ab\u00bb\"']+"
)
_EMAIL_RE = re.compile(
    r"(?i)(?<![\w.+-])[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?"
    r"(?:\.[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?)+"
)
_MD_LINK_RE = re.compile(r"!?\[[^\]\n]{0,300}\]\([^)\n]{0,800}\)")
_FENCE_RE = re.compile(r"(`{3,}|~{3,}).*?(?:\1|\Z)", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`[^`\n]{1,300}`")
_HTML_TAG_RE = re.compile(r"</?[A-Za-z][^<>\n]{0,300}>")
_PATH_RE = re.compile(r"(?:[A-Za-z]:\\|\\\\)[^\s<>\"'|]+")
_UNIX_PATH_RE = re.compile(r"(?<![\w/])/(?:[\w.\-]+/){2,}[\w.\-]*")
_MENTION_RE = re.compile(r"(?<![\w@])@[A-Za-z0-9_]{2,64}")
_HASHTAG_RE = re.compile(r"(?<![\w#])#[A-Za-zА-Яа-яЁё0-9_]{2,64}")
_NUMBER_RE = re.compile(
    r"(?<![\w])(?:\d{1,4}(?:[.,:/]\d{1,4})+|\d+)(?:\s?[%₽$€£])?"
)
_LATIN_RE = re.compile(r"(?<![A-Za-zА-Яа-яЁё])[A-Za-z][A-Za-z0-9_'’\-]{1,64}(?![A-Za-zА-Яа-яЁё])")
_ACRONYM_RE = re.compile(r"(?<![A-Za-zА-Яа-яЁё])[А-ЯЁ]{2,12}(?![A-Za-zА-Яа-яЁё])")
_WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё]+(?:[-’'][A-Za-zА-Яа-яЁё]+)*")


@dataclass(frozen=True, order=True)
class ProtectedSpan:
    start: int
    end: int
    kind: str = "protected"

    @property
    def text(self) -> str:
        return self._text

    _text: str = ""


def _span(start: int, end: int, kind: str, text: str) -> ProtectedSpan | None:
    if end <= start:
        return None
    return ProtectedSpan(start=start, end=end, kind=kind, _text=text[start:end])


def _trim_url_end(text: str, start: int, end: int) -> int:
    """Do not include sentence punctuation that follows a URL.

    Balanced closing parentheses are kept (Wikipedia URLs frequently use
    them); an unbalanced closing bracket is treated as punctuation.
    """
    while end > start:
        ch = text[end - 1]
        if ch in ".,;:!?»\u2019\u201d":
            end -= 1
            continue
        if ch in ")]}":
            fragment = text[start:end]
            opening = "([{"
            closing = ")]}"
            idx = closing.index(ch)
            if fragment.count(closing[idx]) > fragment.count(opening[idx]):
                end -= 1
                continue
        break
    return end


def _iter_regex(text: str, regex: re.Pattern[str], kind: str) -> list[ProtectedSpan]:
    out: list[ProtectedSpan] = []
    for match in regex.finditer(text):
        start, end = match.span()
        if kind in {"url", "email", "path"}:
            end = _trim_url_end(text, start, end)
        span = _span(start, end, kind, text)
        if span:
            out.append(span)
    return out


def sentence_initial_positions(text: str) -> set[int]:
    """Character positions where a new sentence (or a new line) starts."""
    positions: set[int] = set()
    stripped = 0
    while stripped < len(text) and text[stripped].isspace():
        stripped += 1
    if stripped < len(text):
        positions.add(stripped)
    for newline in re.finditer(r"\n", text):
        index = newline.end()
        while index < len(text) and text[index] in " \t":
            index += 1
        if index < len(text):
            positions.add(index)
    for match in re.finditer(r"[.!?…]+[\"»”')\]]*\s+", text):
        index = match.end()
        while index < len(text) and text[index].isspace():
            index += 1
        while index < len(text) and text[index] in "«\"'(—–":
            index += 1
        if index < len(text):
            positions.add(index)
    return positions


def find_protected_spans(text: str, include_latin: bool = True) -> list[ProtectedSpan]:
    """Return sorted, non-overlapping spans of text that must not be changed."""
    if not text:
        return []
    spans: list[ProtectedSpan] = []
    spans += _iter_regex(text, _FENCE_RE, "code")
    spans += _iter_regex(text, _MD_LINK_RE, "markdown-link")
    spans += _iter_regex(text, _INLINE_CODE_RE, "code")
    spans += _iter_regex(text, _HTML_TAG_RE, "html")
    spans += _iter_regex(text, _URL_RE, "url")
    spans += _iter_regex(text, _EMAIL_RE, "email")
    spans += _iter_regex(text, _PATH_RE, "path")
    spans += _iter_regex(text, _UNIX_PATH_RE, "path")
    spans += _iter_regex(text, _MENTION_RE, "mention")
    spans += _iter_regex(text, _HASHTAG_RE, "hashtag")
    spans += _iter_regex(text, _NUMBER_RE, "number")
    spans += _iter_regex(text, _EMOJI_SEQ, "emoji")
    if include_latin:
        spans += _iter_regex(text, _LATIN_RE, "latin")
    spans += _iter_regex(text, _ACRONYM_RE, "acronym")
    spans = [span for span in spans if span and span.end > span.start]
    if not spans:
        return []
    spans.sort(key=lambda item: (item.start, -item.end))
    merged: list[ProtectedSpan] = []
    for span in spans:
        if not merged or span.start >= merged[-1].end:
            merged.append(span)
        else:
            previous = merged[-1]
            merged[-1] = ProtectedSpan(
                previous.start,
                max(previous.end, span.end),
                previous.kind,
                _text=text[previous.start : max(previous.end, span.end)],
            )
    return merged


def overlaps(span: ProtectedSpan, start: int, end: int) -> bool:
    return start < span.end and end > span.start


def position_protected(position: int, spans: list[ProtectedSpan]) -> bool:
    return any(span.start <= position < span.end for span in spans)


def intersecting_span(
    start: int, end: int, spans: list[ProtectedSpan]
) -> ProtectedSpan | None:
    for span in spans:
        if overlaps(span, start, end):
            return span
    return None


def capitalize_words(text: str) -> list[tuple[int, str]]:
    """Return capitalized token spans (used to protect proper names)."""
    return [(m.start(), m.group(0)) for m in _WORD_RE.finditer(text)]


def iter_unprotected_segments(
    text: str, spans: list[ProtectedSpan]
) -> list[tuple[int, int]]:
    """Character ranges outside protected spans, in document order."""
    segments: list[tuple[int, int]] = []
    cursor = 0
    for span in spans:
        if span.start > cursor:
            segments.append((cursor, span.start))
        cursor = max(cursor, span.end)
    if cursor < len(text):
        segments.append((cursor, len(text)))
    return segments


def extract_protected_texts(text: str, spans: list[ProtectedSpan]) -> list[str]:
    return [text[span.start : span.end] for span in spans]
