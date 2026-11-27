"""Bounded context keys for personal learning.

Only a short fragment and at most one neighbouring word on each side are ever
kept.  The learning base must never become an archive of the user's texts: the
word "контекст" here always means "the two words around the change", nothing
more.

Keys are plain strings so they can be indexed by SQLite and compared on the hot
path without any parsing:

``думаю|это``      exact context of a change
``думаю|*``        left neighbour only
``*|это``          right neighbour only
``*``              no context at all

Punctuation keys are anchored on the inserted mark: ``comma:after:думаю`` or
``comma:before:это``.  The same function builds the key when a rule is about to
insert a comma and when the user's decision is recorded, which is what makes
learning and applying agree without any rule bookkeeping.
"""
from __future__ import annotations

import re

# A word as the correction engine understands it (Cyrillic, Latin, inner hyphen).
_WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё]+(?:[-’'][A-Za-zА-Яа-яЁё]+)*")
_CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")
_SPACE_RE = re.compile(r"\s+")

FRAGMENT_LIMIT = 64
WORD_LIMIT = 24
GLOBAL = "*"
_STRIP = " \t\r\n.,!?;:()[]{}\"'«»“”„…-–—"


def fold(value: str) -> str:
    """Case-folded form used for all comparisons."""
    return (value or "").casefold()


def key_word(value: str) -> str:
    """Lookup key of a single word: folded, bounded, punctuation stripped."""
    return fold((value or "").strip(_STRIP))[:WORD_LIMIT]


def fragment(value: str) -> str:
    """Bounded one-line fragment stored as evidence (never a whole sentence)."""
    text = _SPACE_RE.sub(" ", value or "").strip()
    if len(text) > FRAGMENT_LIMIT:
        return text[: FRAGMENT_LIMIT - 1] + "…"
    return text


def words(text: str) -> list[str]:
    return _WORD_RE.findall(text or "")


def word_matches(text: str) -> list[re.Match[str]]:
    """All word matches of a text, for callers that need positions as well."""
    return list(_WORD_RE.finditer(text or ""))


def is_cyrillic(value: str) -> bool:
    return bool(_CYRILLIC_RE.search(value or ""))


def neighbours(text: str, start: int, end: int) -> tuple[str, str]:
    """Nearest word left of ``start`` and right of ``end`` (empty when absent)."""
    if not text:
        return "", ""
    before = _WORD_RE.findall(text[: max(0, start)])
    after = _WORD_RE.findall(text[max(0, end) :])
    return (before[-1] if before else "", after[0] if after else "")


def context_chain(left: str, right: str) -> tuple[str, ...]:
    """Context keys from the most specific to the most general one."""
    left_key = key_word(left)
    right_key = key_word(right)
    chain: list[str] = []
    if left_key and right_key:
        chain.append(f"{left_key}|{right_key}")
    if left_key:
        chain.append(f"{left_key}|{GLOBAL}")
    if right_key:
        chain.append(f"{GLOBAL}|{right_key}")
    chain.append(GLOBAL)
    return tuple(chain)


def punctuation_kind(inserted: str) -> str:
    """Learning kind of an inserted punctuation mark."""
    return "comma" if (inserted or "").strip().startswith(",") else "dash"


def punctuation_keys(
    left: str, right: str
) -> tuple[str, tuple[str, ...]]:
    """Specific key and coarse fallbacks for an inserted punctuation mark.

    ``("after:думаю|before:это", ("after:думаю", "before:это"))``
    """
    left_key = key_word(left)
    right_key = key_word(right)
    coarse: list[str] = []
    if left_key:
        coarse.append(f"after:{left_key}")
    if right_key:
        coarse.append(f"before:{right_key}")
    specific = "|".join(coarse) if coarse else GLOBAL
    return specific, tuple(coarse)
