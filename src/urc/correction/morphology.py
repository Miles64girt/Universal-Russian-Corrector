"""Small, local Russian morphology helpers based on pymorphy3.

Morphology is used only as a conservative signal (is the previous word a noun,
is there a verb in the clause).  It is never used to rewrite words.
"""
from __future__ import annotations

import logging
import threading
from functools import lru_cache

log = logging.getLogger(__name__)

_ANALYZER = None
_LOCK = threading.Lock()
_LOAD_FAILED = False

_NOUN_POS = {"NOUN", "NPRO", "PRON"}
_VERB_POS = {"VERB", "INFN", "PRTF", "GRND"}
_NAME_POS = {"Name", "Surn", "Patr", "Geox", "Orgn", "Trad"}


def _get_analyzer():
    global _ANALYZER, _LOAD_FAILED
    if _ANALYZER is not None or _LOAD_FAILED:
        return _ANALYZER
    with _LOCK:
        if _ANALYZER is not None or _LOAD_FAILED:
            return _ANALYZER
        try:
            import pymorphy3

            _ANALYZER = pymorphy3.MorphAnalyzer()
        except Exception as exc:  # pragma: no cover - depends on optional data
            log.warning("Russian morphology is unavailable: %s", exc)
            _LOAD_FAILED = True
            _ANALYZER = None
    return _ANALYZER


@lru_cache(maxsize=8192)
def _parses(word: str) -> tuple[tuple[str, str, str], ...]:
    analyzer = _get_analyzer()
    if analyzer is None:
        return ()
    try:
        parsed = analyzer.parse(word.lower())[:4]
    except Exception:
        return ()
    out: list[tuple[str, str, str]] = []
    for item in parsed:
        tag = item.tag
        out.append((str(tag.POS or ""), str(tag), item.normal_form))
    return tuple(out)


def is_known(word: str) -> bool:
    return bool(_parses(word))


def is_likely_noun_or_pronoun(word: str) -> bool:
    if not word or not word[0].isalpha():
        return False
    parses = _parses(word)
    if not parses:
        return False
    # Use the top three parses: pymorphy sometimes offers a rare homonym first.
    return any(pos in _NOUN_POS for pos, _tag, _lemma in parses[:3])


def is_verb_like(word: str) -> bool:
    if not word or not word[0].isalpha():
        return False
    return any(pos in _VERB_POS for pos, _tag, _lemma in _parses(word)[:3])


def is_adjective_like(word: str) -> bool:
    if not word or not word[0].isalpha():
        return False
    return any(
        pos in {"ADJF", "ADJS", "PRTF", "COMP"}
        for pos, _tag, _lemma in _parses(word)[:3]
    )


def is_finite_verb(word: str) -> bool:
    for pos, tag, _lemma in _parses(word)[:3]:
        if pos == "VERB" and ("indc" in tag or "impr" in tag):
            return True
        if pos == "INFN":
            return True
    return False


def is_proper_name(word: str) -> bool:
    if not word or not word[0].isalpha():
        return False
    if not word[0].isupper():
        return False
    for _pos, tag, _lemma in _parses(word):
        if any(marker in tag for marker in _NAME_POS):
            return True
    return False


def has_verb(words: list[str]) -> bool:
    return any(is_finite_verb(word) for word in words)
