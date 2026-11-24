"""Post-correction invariants: a safety net against meaning loss.

Every correction must preserve code, links, numbers, Latin words, emoji,
capitalised names and the general amount of content.  If an invariant fails,
the engine returns the original text instead of guessing.

A capitalised word is treated as a protected name only when the local
dictionary actually knows it as a name; an unknown capitalised token (usually a
typo of a name) may be repaired by the spelling layer.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import lexicon
from .morphology import analyse
from .protection import ProtectedSpan, find_protected_spans

_WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё]+(?:[-’'][A-Za-zА-Яа-яЁё]+)*")
_CYR_WORD_RE = re.compile(r"[А-Яа-яЁё]+(?:[-’'][А-Яа-яЁё]+)*")
_NAME_MARKERS = ("Name", "Surn", "Patr", "Geox", "Orgn", "Trad")

_PRESERVE_KINDS = {
    "url",
    "email",
    "path",
    "code",
    "markdown-link",
    "mention",
    "hashtag",
    "emoji",
    "latin",
    "acronym",
    "html",
}

_DIGITS_RE = re.compile(r"\d+(?:[.,:/-]\d+)*")


@dataclass
class ValidationResult:
    ok: bool
    reasons: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return "; ".join(self.reasons)


def _sentence_initial_positions(text: str) -> set[int]:
    positions: set[int] = set()
    i = 0
    while i < len(text) and text[i].isspace():
        i += 1
    if i < len(text):
        positions.add(i)
    for newline in re.finditer(r"\n", text):
        j = newline.end()
        while j < len(text) and text[j] in " \t":
            j += 1
        if j < len(text):
            positions.add(j)
    for match in re.finditer(r"[.!?…]+[\"»”')\]]*\s+", text):
        j = match.end()
        while j < len(text) and text[j].isspace():
            j += 1
        while j < len(text) and text[j] in "«\"'(":
            j += 1
        if j < len(text):
            positions.add(j)
    return positions


def _protected_payload(text: str, spans: list[ProtectedSpan]) -> list[tuple[str, str]]:
    payload: list[tuple[str, str]] = []
    for span in spans:
        if span.kind not in _PRESERVE_KINDS:
            continue
        value = text[span.start : span.end]
        if value:
            payload.append((span.kind, value))
    return payload


def _ordered_preserved(original: str, corrected: str) -> list[str]:
    reasons: list[str] = []
    spans = find_protected_spans(original)
    cursor = 0
    for kind, value in _protected_payload(original, spans):
        index = corrected.find(value, cursor)
        if index < 0:
            reasons.append(f"не сохранён фрагмент ({kind})")
            break
        cursor = index + len(value)
    return reasons


def _content_signature(text: str) -> list[str]:
    return [word.casefold() for word in _WORD_RE.findall(text)]


def _is_known_name(word: str) -> bool:
    lower = word.casefold()
    if lexicon.proper_noun_lemma(lower) or lower in lexicon.FIRST_NAMES:
        return True
    for parse in analyse(word):
        if parse.known and any(marker in parse.tag for marker in _NAME_MARKERS):
            return True
    return False


def _proper_names(text: str) -> list[str]:
    initial = _sentence_initial_positions(text)
    names: list[str] = []
    for match in _CYR_WORD_RE.finditer(text):
        word = match.group(0)
        if len(word) < 2 or not word[0].isupper():
            continue
        if match.start() in initial:
            continue
        if word.isupper():
            continue
        if _is_known_name(word):
            names.append(word)
    return names


def validate_correction(original: str, corrected: str) -> ValidationResult:
    reasons: list[str] = []
    if not corrected.strip() and original.strip():
        return ValidationResult(False, ["пустой результат"])
    if original.count("\n") != corrected.count("\n"):
        reasons.append("изменилось число строк")
    reasons.extend(_ordered_preserved(original, corrected))

    original_words = _content_signature(original)
    corrected_words = _content_signature(corrected)
    allowed_delta = max(2, round(len(original_words) * 0.15))
    if len(original_words) >= 4 and abs(len(corrected_words) - len(original_words)) > allowed_delta:
        reasons.append("слишком сильно изменился объём текста")
    if len(original) >= 40:
        if len(corrected) > len(original) * 1.35 + 80:
            reasons.append("результат подозрительно длиннее исходника")
        if len(corrected) < len(original) * 0.7 - 20:
            reasons.append("результат подозрительно короче исходника")

    if original.count('"') != corrected.count('"'):
        reasons.append("изменилось количество кавычек")
    if original.count("«") != corrected.count("«") or original.count("»") != corrected.count("»"):
        reasons.append("изменились кавычки-ёлочки")

    # Numbers may only lose a typographic space before «%» or a currency sign;
    # the digit groups themselves must stay identical and in order.
    if _DIGITS_RE.findall(original.replace(" ", "")) != _DIGITS_RE.findall(
        corrected.replace(" ", "")
    ):
        reasons.append("изменились числа")

    original_names = _proper_names(original)
    corrected_tokens = {word.casefold() for word in _CYR_WORD_RE.findall(corrected)}
    for name in original_names:
        if name.casefold() not in corrected_tokens:
            reasons.append("изменено имя или название")
            break

    return ValidationResult(not reasons, reasons)
