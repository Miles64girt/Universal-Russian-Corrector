"""Small, local Russian morphology helpers based on pymorphy3.

Morphology is used only as a conservative signal: is a word known, is it a
stable noun, does a pronoun agree with a verb.  It never rewrites a word by
itself; the callers implement narrow, explainable rules on top of it.
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from functools import lru_cache

log = logging.getLogger(__name__)

_ANALYZER = None
_LOCK = threading.Lock()
_LOAD_FAILED = False

_NOUN_POS = {"NOUN", "NPRO", "PRON"}
_VERB_POS = {"VERB", "INFN", "PRTF", "GRND"}
_NAME_POS = {"Name", "Surn", "Patr", "Geox", "Orgn", "Trad", "Abbr"}
_CASE_TAGS = ("nomn", "gent", "datv", "accs", "ablt", "loct", "voct", "gen2", "acc2", "loc2")
_GENDER_TAGS = ("masc", "femn", "neut")
_PREPOSITIONS = {
    "в",
    "во",
    "на",
    "с",
    "со",
    "к",
    "ко",
    "по",
    "о",
    "об",
    "обо",
    "от",
    "ото",
    "до",
    "из",
    "изо",
    "за",
    "под",
    "подо",
    "над",
    "надо",
    "при",
    "про",
    "для",
    "без",
    "безо",
    "через",
    "между",
    "перед",
    "передо",
    "около",
    "вокруг",
    "после",
    "кроме",
    "из-за",
    "из-под",
    "у",
    "не",
    "ни",
    "и",
    "а",
    "но",
    "или",
    "либо",
    "что",
    "как",
    "же",
    "ли",
    "бы",
    "б",
}


@dataclass(frozen=True)
class ParseInfo:
    pos: str
    tag: str
    lemma: str
    known: bool

    def has(self, marker: str) -> bool:
        return marker in self.tag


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


@lru_cache(maxsize=16384)
def analyse(word: str) -> tuple[ParseInfo, ...]:
    """Return up to four parses for a word (cached; case-insensitive)."""
    analyzer = _get_analyzer()
    if analyzer is None or not word:
        return ()
    try:
        parsed = analyzer.parse(word.lower())
    except Exception:
        return ()
    out: list[ParseInfo] = []
    for item in parsed[:4]:
        tag = item.tag
        try:
            known = bool(getattr(item, "is_known", True))
        except Exception:
            known = True
        out.append(
            ParseInfo(
                pos=str(tag.POS or ""),
                tag=str(tag),
                lemma=str(item.normal_form),
                known=known,
            )
        )
    return tuple(out)


@lru_cache(maxsize=16384)
def word_is_known(word: str) -> bool:
    analyzer = _get_analyzer()
    if analyzer is None or not word:
        return False
    try:
        return bool(analyzer.word_is_known(word.lower()))
    except Exception:
        return any(parse.known for parse in analyse(word))


@lru_cache(maxsize=4096)
def lemma_of(word: str) -> str:
    parses = analyse(word)
    return parses[0].lemma if parses else word.lower()


def is_known(word: str) -> bool:
    return bool(analyse(word))


def _real_noun_parses(word: str) -> list[ParseInfo]:
    """Noun parses that are not abbreviations or fixed indeclinable forms."""
    if not word or len(word) < 2 or not word[0].isalpha():
        return []
    out: list[ParseInfo] = []
    for parse in analyse(word):
        if parse.pos not in _NOUN_POS:
            continue
        if "Abbr" in parse.tag or "Fixd" in parse.tag:
            continue
        out.append(parse)
    return out


def is_likely_noun_or_pronoun(word: str) -> bool:
    if not word or len(word) < 2:
        return False
    if word.lower() in _PREPOSITIONS:
        return False
    return bool(_real_noun_parses(word))


def is_stable_noun(word: str) -> bool:
    """A noun whose parses agree on gender/number/case (unambiguous form)."""
    parses = _real_noun_parses(word)
    if not parses:
        return False
    cores = {(_case_of(p), _number_of(p), _gender_of(p)) for p in parses}
    cores.discard((None, None, None))
    return len(cores) == 1


def is_verb_like(word: str) -> bool:
    if not word or not word[0].isalpha():
        return False
    return any(parse.pos in _VERB_POS for parse in analyse(word)[:3])


def is_adjective_like(word: str) -> bool:
    if not word or not word[0].isalpha():
        return False
    return any(
        parse.pos in {"ADJF", "ADJS", "PRTF", "COMP"} for parse in analyse(word)[:3]
    )


def is_finite_verb(word: str) -> bool:
    for parse in analyse(word)[:3]:
        if parse.pos == "VERB" and ("indc" in parse.tag or "impr" in parse.tag):
            return True
        if parse.pos == "INFN":
            return True
    return False


def is_proper_name(word: str) -> bool:
    if not word or not word[0].isalpha() or not word[0].isupper():
        return False
    for parse in analyse(word):
        if any(marker in parse.tag for marker in _NAME_POS):
            return True
    return False


def has_verb(words: list[str]) -> bool:
    return any(is_finite_verb(word) for word in words)


def is_abbreviation_word(word: str) -> bool:
    parses = analyse(word)
    if not parses:
        return False
    if "Abbr" in parses[0].tag:
        return True
    return len(word) <= 2 and parses[0].pos in {"NOUN", "ADJS"}


def _case_of(parse: ParseInfo) -> str | None:
    return next((item for item in _CASE_TAGS if item in parse.tag), None)


def _number_of(parse: ParseInfo) -> str | None:
    if "plur" in parse.tag:
        return "plur"
    if "sing" in parse.tag:
        return "sing"
    return None


def _gender_of(parse: ParseInfo) -> str | None:
    return next((item for item in _GENDER_TAGS if item in parse.tag), None)


def grammatical_core(parse: ParseInfo) -> tuple[str | None, str | None, str | None]:
    return (_case_of(parse), _number_of(parse), _gender_of(parse))


@lru_cache(maxsize=8192)
def inflect_word(word: str, required: tuple[str, ...], pos: str) -> str | None:
    """Inflect the first parse with the requested POS into the given grammemes."""
    analyzer = _get_analyzer()
    if analyzer is None or not word or not required:
        return None
    try:
        parsed = analyzer.parse(word.lower())
    except Exception:
        return None
    wanted = set(required)
    for item in parsed[:5]:
        if str(item.tag.POS) != pos:
            continue
        try:
            inflected = item.inflect(wanted)
        except Exception:
            continue
        if inflected is not None:
            result = str(inflected.word)
            if result:
                return result
    return None


def stable_core(word: str, pos: str) -> tuple[str | None, str | None, str | None] | None:
    """The single grammatical core of a word, or None when parses disagree."""
    cores = {
        grammatical_core(parse)
        for parse in analyse(word)[:5]
        if parse.pos == pos and "Abbr" not in parse.tag and "Fixd" not in parse.tag
    }
    cores.discard((None, None, None))
    if len(cores) != 1:
        return None
    return next(iter(cores))



def subject_agreement(word: str) -> tuple[str, str, str | None] | None:
    """Person/number/gender required by a personal pronoun, if any."""
    lower = word.lower()
    mapping = {
        "я": ("1per", "sing", None),
        "ты": ("2per", "sing", None),
        "он": ("3per", "sing", "masc"),
        "она": ("3per", "sing", "femn"),
        "оно": ("3per", "sing", "neut"),
        "мы": ("1per", "plur", None),
        "вы": ("2per", "plur", None),
        "они": ("3per", "plur", None),
    }
    return mapping.get(lower)


def verb_agreement_score(word: str, pronoun: str) -> float:
    """How well a candidate verb form agrees with a preceding pronoun."""
    subject = subject_agreement(pronoun)
    if subject is None:
        return 0.0
    required_person, required_number, required_gender = subject
    parses = [parse for parse in analyse(word) if parse.pos == "VERB"]
    if not parses:
        if any(parse.pos in {"GRND", "INFN", "ADJS"} for parse in analyse(word)[:2]):
            return -0.6
        return 0.0
    best = -0.6
    for parse in parses:
        tag = parse.tag
        number = _number_of(parse)
        person = next((item for item in ("1per", "2per", "3per") if item in tag), None)
        score = 0.0
        if number == required_number:
            score += 0.8
        else:
            score -= 0.8
        if "past" in tag:
            gender = _gender_of(parse)
            if required_gender and gender and gender == required_gender:
                score += 0.5
            elif required_gender and gender and number == "sing":
                score -= 0.7
        else:
            if person and person == required_person:
                score += 0.7
            elif person:
                score -= 0.7
        best = max(best, score)
    return best
