"""Context-aware ranking of Russian spelling suggestions.

LanguageTool's Russian Morphologik rules often return several plausible words.
Choosing the first candidate blindly is unsafe.  This module ranks candidates
with:

* a compact local frequency list (wordfreq Zipf values),
* an edit-distance preference (the closest word wins),
* a small set of unambiguous collocation bonuses,
* a conservative morphology check (is the candidate a real word, does a
  pronoun agree with the suggested verb form, is it a proper name),
* a local lexicon search for unknown words when LanguageTool suggests nothing.

When the winner is not clearly ahead the function declines to change anything:
a missed error is always better than a corrupted word.
"""
from __future__ import annotations

import gzip
import logging
import re
import threading

from ..paths import resource_dir
from . import lexicon
from .morphology import (
    analyse,
    lemma_of,
    verb_agreement_score,
    word_is_known,
)

log = logging.getLogger(__name__)

_FILE_NAME = "ru_frequency.tsv.gz"
_LOCK = threading.Lock()
_SCORES: dict[str, float] | None = None
_LOAD_FAILED = False
_INDEX: dict[int, dict[str, float]] | None = None
_WORD_ONLY = re.compile(r"^[А-Яа-яЁё-]+$")
_ALPHABET = "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"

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
    ("что", "делаешь"): 1.0,
    ("что", "делаете"): 1.0,
    ("где", "ты"): 0.8,
    ("я", "тебя"): 0.5,
    ("люблю", "тебя"): 0.8,
    ("добрый", "день"): 1.0,
    ("доброе", "утро"): 1.0,
    ("добрый", "вечер"): 1.0,
}

# Words that are commonly confused with a very close neighbour.  The reward is
# still small: it only breaks an otherwise ambiguous tie.
_PROBABLE_FORMS: frozenset[str] = frozenset(
    {
        "пошёл",
        "пошел",
        "пошла",
        "пошли",
        "пришёл",
        "пришел",
        "пришла",
        "пришли",
        "учусь",
        "хочу",
        "сегодня",
        "привет",
        "интересный",
        "участвовал",
        "девчонка",
    }
)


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


def _index() -> dict[int, dict[str, float]]:
    """Frequency list grouped by length, for one-edit neighbour lookups."""
    global _INDEX
    if _INDEX is not None:
        return _INDEX
    scores = _load_scores()
    index: dict[int, dict[str, float]] = {}
    for word, value in scores.items():
        if "-" in word:
            continue
        index.setdefault(len(word), {})[word] = value
    _INDEX = index
    return _INDEX


def _fold(word: str) -> str:
    return word.lower().replace("ё", "е")


def _frequency(word: str) -> float:
    scores = _load_scores()
    lower = word.lower()
    value = scores.get(lower)
    if value is not None:
        return value
    # The list stores both spellings most of the time; fall back to the
    # ё/е folded form so that «пошёл» and «пошел» are ranked equally.
    folded = _fold(lower)
    if folded != lower:
        return scores.get(folded, 0.0)
    return 0.0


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


def _distance(left: str, right: str, limit: int = 3) -> int:
    """Restricted Damerau-Levenshtein distance with an early exit."""
    left = left.casefold()
    right = right.casefold()
    if left == right:
        return 0
    if abs(len(left) - len(right)) > limit:
        return limit + 1
    previous_previous: list[int] | None = None
    previous = list(range(len(right) + 1))
    for i, left_char in enumerate(left, 1):
        current = [i] + [0] * len(right)
        row_min = current[0]
        for j, right_char in enumerate(right, 1):
            cost = 0 if left_char == right_char else 1
            value = min(
                previous[j] + 1,  # deletion
                current[j - 1] + 1,  # insertion
                previous[j - 1] + cost,  # substitution
            )
            if (
                previous_previous is not None
                and i > 1
                and j > 1
                and left_char == right[j - 2]
                and left[i - 2] == right_char
            ):
                value = min(value, previous_previous[j - 2] + 1)  # transposition
            current[j] = value
            row_min = min(row_min, value)
        if row_min > limit:
            return limit + 1
        previous_previous, previous = previous, current
    return previous[-1]


def _edits_one(word: str) -> set[str]:
    """All strings within one edit (insert/delete/substitute/transpose)."""
    letters = _ALPHABET
    splits = [(word[:i], word[i:]) for i in range(len(word) + 1)]
    out: set[str] = set()
    for left, right in splits:
        if right:
            out.add(left + right[1:])  # delete
            if len(right) > 1:
                out.add(left + right[1] + right[0] + right[2:])  # transpose
            for letter in letters:
                out.add(left + letter + right[1:])  # substitute
        for letter in letters:
            out.add(left + letter + right)  # insert
    return out


def _proper_penalty(candidate: str, *, sentence_initial: bool, capitalised: bool) -> float:
    """Proper names are only plausible where the text can carry one."""
    if capitalised or sentence_initial:
        return 0.0
    for parse in analyse(candidate):
        if any(marker in parse.tag for marker in ("Name", "Surn", "Patr", "Geox", "Orgn")):
            return 1.4
    if lexicon.proper_noun_lemma(lemma_of(candidate)):
        return 1.4
    return 0.0


def _score_candidate(
    original: str,
    candidate: str,
    *,
    previous: str,
    following: str,
    sentence_initial: bool,
    bonus=None,
) -> float:
    key = candidate.casefold()
    folded = _fold(key)
    score = _frequency(candidate)
    if not word_is_known(candidate):
        score -= 3.0
    elif score <= 0.0:
        score -= 0.6
    distance = _distance(original, candidate)
    score -= {0: 0.0, 1: 0.15, 2: 0.9}.get(distance, 1.8)
    score -= _proper_penalty(
        candidate,
        sentence_initial=sentence_initial,
        capitalised=original[:1].isupper(),
    )
    if previous:
        score += _CONTEXT_BONUS.get((previous, folded), 0.0)
        agreement = verb_agreement_score(candidate, previous)
        if agreement:
            score += agreement
        # After a finite verb a bare pronoun («он пришёл мой») is implausible;
        # a noun or an adverb fits the slot.
        if _is_verb_word(previous):
            parses = analyse(candidate)[:3]
            if any(parse.pos == "NPRO" or "Apro" in parse.tag for parse in parses):
                score -= 1.0
    if following:
        score += _CONTEXT_BONUS.get((folded, following), 0.0)
    if key in lexicon.PROTECTED_WORDS or key in lexicon.PROTECTED_TERMS:
        score -= 2.0
    if folded in _PROBABLE_FORMS:
        score += 0.15
    # Prefer the ё spelling that matches the author's habit.
    if ("ё" in original) == ("ё" in candidate):
        score += 0.2
    if bonus is not None:
        # Personal learning only adjusts the ranking of candidates that the
        # Russian rules already produced; it never adds a candidate of its own
        # here (a proven mapping is injected into the pool by the engine).
        try:
            score += float(bonus(original, candidate))
        except Exception:
            pass
    return score


def _is_verb_word(word: str) -> bool:
    return any(
        parse.pos == "VERB" and ("indc" in parse.tag or "impr" in parse.tag)
        for parse in analyse(word)[:3]
    )


def local_candidates(word: str, *, limit: int = 8) -> list[str]:
    """One-edit dictionary neighbours of a word, best first.

    Used to extend LanguageTool's suggestion list: the local lexicon often
    knows the right word when LanguageTool offers only distant alternatives.
    """
    if not word or not _WORD_ONLY.fullmatch(word) or len(word) < 3:
        return []
    lower = word.lower()
    index = _index()
    if not index:
        return []
    edits = _edits_one(lower)
    found: list[tuple[float, str]] = []
    for length in (len(lower) - 1, len(lower), len(lower) + 1):
        table = index.get(length)
        if not table:
            continue
        for edited in edits:
            if len(edited) != length:
                continue
            value = table.get(edited)
            if value is None or value < 2.5:
                continue
            if not word_is_known(edited):
                continue
            found.append((value, edited))
    found.sort(key=lambda item: -item[0])
    result: list[str] = []
    for _value, candidate in found:
        folded = _fold(candidate)
        if folded not in {_fold(item) for item in result}:
            result.append(candidate)
        if len(result) >= limit:
            break
    return result


def choose_spelling(
    original: str,
    candidates: list[str],
    *,
    previous_word: str = "",
    next_word: str = "",
    sentence_initial: bool = False,
    bonus=None,
) -> str | None:
    """Return a candidate only when it is clearly the best local choice."""
    if not candidates or not original:
        return None
    if lexicon.is_protected_word(original):
        return None
    previous = previous_word.lower().strip(".,!?;:«»\"'()[]")
    following = next_word.lower().strip(".,!?;:«»\"'()[]")
    typo_fix = lexicon.typo_fix(original)
    ranked: list[tuple[float, int, str]] = []
    seen: dict[str, int] = {}
    for index, raw in enumerate(candidates):
        normalised = _normalise_candidate(raw, original)
        if not normalised:
            continue
        if normalised.casefold() == original.casefold():
            # A pure case change is handled by the CASING rules, not here.
            continue
        folded = _fold(normalised)
        score = _score_candidate(
            original,
            normalised,
            previous=previous,
            following=following,
            sentence_initial=sentence_initial,
            bonus=bonus,
        )
        # Collapse ё/е duplicates: keep the form matching the original's habit.
        if folded in seen:
            position = seen[folded]
            best_score, _best_index, best = ranked[position]
            if score > best_score:
                ranked[position] = (score, index, normalised)
            continue
        seen[folded] = len(ranked)
        ranked.append((score, index, normalised))
    if not ranked:
        return None
    if typo_fix:
        for score, _index, normalised in ranked:
            if normalised.casefold() == typo_fix:
                return normalised
    ranked.sort(key=lambda item: (-item[0], item[1]))
    best_score, _best_index, best = ranked[0]
    if len(ranked) == 1:
        if best_score >= 2.6:
            return best
        return None
    second_score = ranked[1][0]
    margin = best_score - second_score
    best_distance = _distance(original, best)
    if best_score >= 3.0 and margin >= 0.8:
        return best
    if best_score >= 2.6 and best_distance <= 1 and margin >= 0.6:
        return best
    return None


def suggest_local(
    word: str,
    *,
    previous_word: str = "",
    next_word: str = "",
    sentence_initial: bool = False,
    bonus=None,
) -> str | None:
    """Find a one-edit neighbour for a word that the dictionary does not know.

    Used only when LanguageTool offered no suggestion at all (or when the local
    ranker rejected every suggestion).  The thresholds are intentionally high.
    """
    if not word or not _WORD_ONLY.fullmatch(word):
        return None
    if len(word) < 4 or lexicon.is_protected_word(word):
        return None
    lower = word.lower()
    # A word that the morphological dictionary knows is left alone here; the
    # curated typo list covers the rare known-but-wrong forms.
    if word_is_known(word):
        return None
    index = _index()
    if not index:
        return None
    edits = _edits_one(lower)
    options: list[tuple[float, str]] = []
    for length in (len(lower) - 1, len(lower), len(lower) + 1):
        table = index.get(length)
        if not table:
            continue
        for edited in edits:
            if len(edited) != length:
                continue
            value = table.get(edited)
            if value is None:
                continue
            if not word_is_known(edited):
                continue
            score = _score_candidate(
                word,
                edited,
                previous=previous_word.lower().strip(".,!?;:«»\"'()[]"),
                following=next_word.lower().strip(".,!?;:«»\"'()[]"),
                sentence_initial=sentence_initial,
                bonus=bonus,
            )
            options.append((score, edited))
    if not options:
        return None
    # Merge ё/е duplicates.
    merged: dict[str, tuple[float, str]] = {}
    for score, candidate in options:
        folded = _fold(candidate)
        current = merged.get(folded)
        if current is None or score > current[0]:
            merged[folded] = (score, candidate)
    ranked = sorted(merged.values(), key=lambda item: -item[0])
    best_score, best = ranked[0]
    second_score = ranked[1][0] if len(ranked) > 1 else 0.0
    if best_score < 3.6:
        return None
    if len(ranked) > 1 and best_score - second_score < 1.0:
        return None
    # A capitalized word outside the sentence start must be a proper noun.
    if word[:1].isupper() and not sentence_initial:
        if not lexicon.proper_noun_lemma(lemma_of(best)):
            return None
    return _match_case(word, best)


def frequency(word: str) -> float:
    return _frequency(word)
