"""Context-aware ranking of Russian spelling suggestions.

LanguageTool's Russian Morphologik rules often return several plausible words.
Choosing the first candidate blindly is unsafe.  This module ranks candidates
with a compact local frequency list and a small set of unambiguous common
collocations, and declines to guess when the winner is not clearly ahead.
"""
from __future__ import annotations

import gzip
import logging
import re
import threading

from ..paths import resource_dir

log = logging.getLogger(__name__)

_FILE_NAME = "ru_frequency.tsv.gz"
_LOCK = threading.Lock()
_SCORES: dict[str, float] | None = None
_LOAD_FAILED = False
_WORD_ONLY = re.compile(r"^[А-Яа-яЁё-]+$")

# Only unambiguous, frequent chat/Russian phrases.  The list is deliberately
# short: these are context bonuses, not a phrasebook rewrite engine.
_CONTEXT_BONUS: dict[tuple[str, str], float] = {
    ("как", "дела"): 2.4,
    ("как", "ты"): 1.1,
    ("как", "вы"): 0.9,
    ("привет", "как"): 1.0,
    ("я", "сделал"): 1.3,
    ("я", "сделала"): 1.1,
    ("я", "делал"): 0.4,
    ("я", "делала"): 0.3,
    ("мы", "сделали"): 1.2,
    ("в", "течение"): 1.8,
    ("в", "продолжение"): 1.1,
    ("несмотря", "на"): 0.8,
    ("к", "сожалению"): 1.3,
    ("к", "счастью"): 1.2,
    ("до", "свидания"): 1.2,
    ("спасибо", "за"): 0.7,
    ("пожалуйста", "помоги"): 0.5,
    ("что", "делаешь"): 1.0,
    ("что", "делаете"): 1.0,
    ("где", "ты"): 0.8,
    ("я", "тебя"): 0.5,
    ("люблю", "тебя"): 0.8,
    ("добрый", "день"): 1.0,
    ("доброе", "утро"): 1.0,
    ("добрый", "вечер"): 1.0,
}

# Very common chat misspellings.  Values are lowercase canonical words.
_OVERRIDES: dict[str, str] = {
    "превет": "привет",
    "превед": "привет",
    "привед": "привет",
    "привт": "привет",
    "приветик": "приветик",
    "дила": "дела",
    "зделал": "сделал",
    "зделала": "сделала",
    "зделали": "сделали",
    "зделать": "сделать",
    "зделаю": "сделаю",
    "зделает": "сделает",
    "зделаешь": "сделаешь",
    "зделаем": "сделаем",
    "карова": "корова",
    "каровы": "коровы",
    "малако": "молоко",
    "сабака": "собака",
    "сабаки": "собаки",
    "хароший": "хороший",
    "харошая": "хорошая",
    "харошее": "хорошее",
    "харошие": "хорошие",
    "чесно": "честно",
    "чуствовать": "чувствовать",
    "учавствовать": "участвовать",
    "агенство": "агентство",
    "колличество": "количество",
    "коментарий": "комментарий",
    "коментарии": "комментарии",
    "программирование": "программирование",
    "програмирование": "программирование",
    "программист": "программист",
    "програмист": "программист",
    "девчёнка": "девчонка",
    "мальчёнка": "мальчонка",
    "расчёт": "расчёт",
}


def _load_scores() -> dict[str, float]:
    global _SCORES, _LOAD_FAILED
    if _SCORES is not None or _LOAD_FAILED:
        return _SCORES or {}
    with _LOCK:
        if _SCORES is not None or _LOAD_FAILED:
            return _SCORES or {}
        path = resource_dir() / _FILE_NAME
        if not path.is_file():
            log.warning("Russian frequency list is missing: %s", path)
            _LOAD_FAILED = True
            return {}
        scores: dict[str, float] = {}
        try:
            with gzip.open(path, "rt", encoding="utf-8") as handle:
                for line in handle:
                    if line.startswith("#") or "\t" not in line:
                        continue
                    word, value = line.rstrip("\n").split("\t", 1)
                    try:
                        scores[word] = float(value)
                    except ValueError:
                        continue
        except OSError as exc:
            log.warning("Could not read frequency list: %s", exc)
            _LOAD_FAILED = True
            return {}
        _SCORES = scores
        log.info("Loaded %d Russian word frequencies", len(scores))
        return scores


def _match_case(original: str, candidate: str) -> str:
    if original.isupper():
        return candidate.upper()
    if original[:1].isupper():
        return candidate[:1].upper() + candidate[1:]
    return candidate.lower()


def _normalise_candidate(candidate: str, original: str) -> str | None:
    candidate = candidate.strip()
    if not candidate or not _WORD_ONLY.fullmatch(candidate):
        return None
    if len(candidate) > max(4, len(original) * 3):
        return None
    return _match_case(original, candidate)


def choose_spelling(
    original: str,
    candidates: list[str],
    *,
    previous_word: str = "",
    next_word: str = "",
) -> str | None:
    """Return a candidate only when it is clearly the best local choice."""
    if not candidates:
        return None
    if len(candidates) == 1:
        return _normalise_candidate(candidates[0], original)
    scores = _load_scores()
    previous = previous_word.lower().strip(".,!?;:«»\"'()[]")
    following = next_word.lower().strip(".,!?;:«»\"'()[]")
    original_lower = original.lower()
    override = _OVERRIDES.get(original_lower)
    ranked: list[tuple[float, int, str]] = []
    seen: set[str] = set()
    for index, raw in enumerate(candidates):
        normalised = _normalise_candidate(raw, original)
        if not normalised:
            continue
        key = normalised.casefold()
        if key in seen:
            continue
        seen.add(key)
        if not scores and override is None:
            continue
        score = scores.get(key, 0.0)
        if key == override:
            score += 5.0
        if previous:
            score += _CONTEXT_BONUS.get((previous, key), 0.0)
        if following:
            score += _CONTEXT_BONUS.get((key, following), 0.0)
        # A tiny preference for LanguageTool's ordering breaks exact ties.
        score += max(0.0, 0.08 - index * 0.01)
        # Certain productive typo patterns.
        if original_lower.startswith("здел") and key.startswith("сдел"):
            score += 2.0
        if original_lower.startswith("здан") and key.startswith("сдан"):
            score += 1.5
        ranked.append((score, index, normalised))
    if not ranked:
        return None
    ranked.sort(key=lambda item: (-item[0], item[1]))
    best_score, _best_index, best = ranked[0]
    if len(ranked) == 1:
        if best_score >= 3.0:
            return best
        return best if override and best.casefold() == override else None
    second_score = ranked[1][0]
    if best_score >= 3.2 and best_score - second_score >= 0.45:
        return best
    if override and best.casefold() == override and best_score - second_score >= 0.2:
        return best
    return None


def frequency(word: str) -> float:
    return _load_scores().get(word.lower(), 0.0)
