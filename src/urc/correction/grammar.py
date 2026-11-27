"""Narrow, explainable Russian agreement repairs.

Only two high-confidence patterns are changed:

* a full adjective that does not agree with an immediately adjacent noun;
* a personal pronoun with an adjacent finite verb in the wrong person/number.

Every candidate is rejected when the morphology is ambiguous (a word with two
possible genders or cases, an abbreviation, a proper name) so the rule can
never "repair" something that was already correct.  Broader rewriting is left
to LanguageTool; ambiguous cases remain untouched.
"""
from __future__ import annotations

import logging
import re

from . import lexicon
from .morphology import (
    analyse,
    grammatical_core,
    inflect_word,
    word_is_known,
)
from .protection import find_protected_spans, intersecting_span

log = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[А-Яа-яЁё]+(?:[-’'][А-Яа-яЁё]+)*")
_GENDER_TAGS = ("masc", "femn", "neut")
_PRONOUN_REQUIREMENTS = {
    "я": ("1per", "sing", None),
    "ты": ("2per", "sing", None),
    "он": ("3per", "sing", "masc"),
    "она": ("3per", "sing", "femn"),
    "оно": ("3per", "sing", "neut"),
    "мы": ("1per", "plur", None),
    "вы": ("2per", "plur", None),
    "они": ("3per", "plur", None),
}


def _keep_case(original: str, replacement: str) -> str:
    if not original or not replacement:
        return replacement
    if original.isupper():
        return replacement.upper()
    if original[:1].isupper():
        return replacement[:1].upper() + replacement[1:]
    return replacement.lower()


def _tokens(text: str):
    return [(m.group(0), m.start(), m.end()) for m in _WORD_RE.finditer(text)]


def _gap_is_space(text: str, left_end: int, right_start: int) -> bool:
    return not text[left_end:right_start].strip()


def _core_to_required(core: tuple[str | None, str | None, str | None]) -> tuple[str, ...]:
    required: list[str] = []
    case, number, gender = core
    if case:
        required.append(case)
    if number:
        required.append(number)
    if number == "sing" and gender:
        required.append(gender)
    return tuple(required)


def _adjective_agreement(text: str, protected) -> list[tuple[int, int, str]]:
    tokens = _tokens(text)
    fixes: list[tuple[int, int, str]] = []
    for index in range(len(tokens) - 1):
        left_text, left_start, left_end = tokens[index]
        right_text, right_start, right_end = tokens[index + 1]
        if not _gap_is_space(text, left_end, right_start):
            continue
        if intersecting_span(left_start, left_end, protected) or intersecting_span(
            right_start, right_end, protected
        ):
            continue
        # A capitalised noun is a proper name; sentence-initial adjectives are
        # fine but re-inflecting around a name is not safe.
        if right_text[:1].isupper():
            continue
        if lexicon.is_protected_word(left_text) or lexicon.is_protected_word(right_text):
            continue
        if not word_is_known(left_text) or not word_is_known(right_text):
            continue
        left_parses = analyse(left_text)
        right_parses = analyse(right_text)
        left_adj = [p for p in left_parses if p.pos == "ADJF" and "Apro" not in p.tag]
        right_adj = [p for p in right_parses if p.pos == "ADJF" and "Apro" not in p.tag]
        left_noun = [p for p in left_parses if p.pos == "NOUN"]
        right_noun = [p for p in right_parses if p.pos == "NOUN"]
        if left_adj and right_noun:
            adjective_text, adjective_start, adjective_end = left_text, left_start, left_end
            noun_text = right_text
        elif left_noun and right_adj:
            # «дом красивый» is valid postpositive usage; only repair it when no
            # noun follows the adjective, otherwise the reading is ambiguous.
            if index + 2 < len(tokens):
                following = analyse(tokens[index + 2][0])
                if any(p.pos == "NOUN" for p in following):
                    continue
            adjective_text, adjective_start, adjective_end = right_text, right_start, right_end
            noun_text = left_text
        else:
            continue
        # A noun may legitimately be syncretic (номинатив/аккузатив); more than
        # three readings means the word is ambiguous or abbreviated, so the
        # agreement cannot be judged safely.
        noun_cores = _unique_cores(noun_text, "NOUN")
        if not noun_cores or len(noun_cores) > 3:
            continue
        adjective_cores = _unique_cores(adjective_text, "ADJF")
        if not adjective_cores:
            continue
        # Animacy is not part of the core comparison: it never changes the
        # spelling of a full adjective outside the accusative.
        if set(adjective_cores) & set(noun_cores):
            continue
        if len(noun_cores) == 1:
            # «в красивый доме»: the noun form is unambiguous, so its own
            # grammatical core is the target even when the cases do not overlap.
            target = noun_cores[0]
        else:
            shared_cases = {core[0] for core in noun_cores} & {
                core[0] for core in adjective_cores
            }
            if not shared_cases:
                continue
            preference = ("nomn", "gent", "datv", "accs", "ablt", "loct", "voct")
            target = None
            for case in preference:
                if case not in shared_cases:
                    continue
                candidates = [core for core in noun_cores if core[0] == case]
                genders = {core[2] for core in candidates if core[1] == "sing"}
                if len(candidates) == 1:
                    target = candidates[0]
                    break
                if genders and None not in genders and len(genders) == 1:
                    target = candidates[0]
                    break
            if target is None:
                continue
        required = list(_core_to_required(target))
        if not required:
            continue
        if target[0] in {"accs", "acc2"} and (
            target[1] == "plur" or target[2] == "masc"
        ):
            # Accusative animacy is only visible for masculine singular and for
            # the plural; a feminine or neuter singular form is the same either
            # way, and pymorphy rejects the extra grammeme there.
            animacy = _animacy(noun_text, target)
            if animacy is None:
                continue
            required.append(animacy)
        inflected = inflect_word(adjective_text, tuple(required), "ADJF")
        if not inflected:
            continue
        replacement = _keep_case(adjective_text, inflected)
        if not replacement or replacement == adjective_text:
            continue
        if not re.fullmatch(r"[А-Яа-яЁё-]+", replacement):
            continue
        fixes.append((adjective_start, adjective_end, replacement))
    return fixes


def _unique_cores(word: str, pos: str) -> list[tuple[str | None, str | None, str | None]]:
    parsed = analyse(word)[:6]
    cores: list[tuple[str | None, str | None, str | None]] = []
    for parse in parsed:
        if parse.pos != pos:
            continue
        if "Abbr" in parse.tag or "Fixd" in parse.tag:
            continue
        core = grammatical_core(parse)
        if core[1] is None:
            continue
        if core not in cores:
            cores.append(core)
    return cores


def _animacy(word: str, core: tuple[str | None, str | None, str | None]) -> str | None:
    """Animacy of the parses that match the target core, if consistent.

    Readings marked as a surname or a place name are ignored: «машину» is a
    car, not a person named Машин.
    """
    values: set[str] = set()
    for parse in analyse(word)[:5]:
        if parse.pos != "NOUN":
            continue
        if any(marker in parse.tag for marker in ("Surn", "Name", "Geox", "Patr", "Orgn")):
            continue
        if grammatical_core(parse) != core:
            continue
        if "anim" in parse.tag:
            values.add("anim")
        elif "inan" in parse.tag:
            values.add("inan")
    if len(values) == 1:
        return next(iter(values))
    return None


def _verb_agreement(text: str, protected) -> list[tuple[int, int, str]]:
    tokens = _tokens(text)
    fixes: list[tuple[int, int, str]] = []
    for index in range(len(tokens) - 1):
        left_text, left_start, left_end = tokens[index]
        right_text, right_start, right_end = tokens[index + 1]
        pronoun = left_text.lower()
        if pronoun not in _PRONOUN_REQUIREMENTS:
            continue
        if not _gap_is_space(text, left_end, right_start):
            continue
        if intersecting_span(left_start, left_end, protected) or intersecting_span(
            right_start, right_end, protected
        ):
            continue
        if right_text[:1].isupper():
            continue
        if not word_is_known(right_text):
            continue
        required_person, required_number, required_gender = _PRONOUN_REQUIREMENTS[pronoun]
        parses = [p for p in analyse(right_text) if p.pos == "VERB"]
        if not parses:
            continue
        # If the surface form belongs to several lemmas, inflection can change
        # the meaning.  Only proceed when all indicative readings agree.
        if len({p.lemma for p in parses}) > 1:
            continue
        indicative = [p for p in parses if "indc" in p.tag]
        if not indicative:
            continue
        if len({p.lemma for p in indicative}) > 1:
            continue
        tag = indicative[0].tag
        is_past = "past" in tag
        current_person = next((item for item in ("1per", "2per", "3per") if item in tag), None)
        current_number = "plur" if "plur" in tag else ("sing" if "sing" in tag else None)
        current_gender = next((item for item in _GENDER_TAGS if item in tag), None)
        agrees = current_number == required_number
        if agrees and not is_past:
            agrees = current_person == required_person
        if agrees and is_past and required_gender:
            agrees = current_gender == required_gender
        if agrees:
            continue
        inflection: list[str] = []
        if is_past:
            inflection.extend(["past"])
            if required_number == "plur":
                if pronoun not in {"мы", "вы", "они"}:
                    continue
                inflection.append("plur")
            else:
                if pronoun in {"мы", "вы", "они"}:
                    inflection.append("plur")
                else:
                    inflection.append("sing")
                    if required_gender:
                        inflection.append(required_gender)
        else:
            if "pres" in tag:
                inflection.append("pres")
            elif "futr" in tag:
                inflection.append("futr")
            else:
                continue
            if required_person:
                inflection.append(required_person)
            inflection.append(required_number)
        inflected = inflect_word(right_text, tuple(inflection), "VERB")
        if not inflected:
            continue
        replacement = _keep_case(right_text, inflected)
        if not replacement or replacement == right_text:
            continue
        if not re.fullmatch(r"[А-Яа-яЁё-]+", replacement):
            continue
        fixes.append((right_start, right_end, replacement))
    return fixes


def _allowed(allow, text: str, fix: tuple[int, int, str]) -> bool:
    """Ask the personal layer about one fix; a failure never blocks a repair."""
    start, end, replacement = fix
    try:
        return bool(allow(text[start:end], replacement))
    except Exception:
        return True


def fix_grammar(text: str, allow=None) -> str:
    if not text or not text.strip():
        return text
    protected = find_protected_spans(text)
    fixes = _adjective_agreement(text, protected) + _verb_agreement(text, protected)
    if fixes and allow is not None:
        fixes = [fix for fix in fixes if _allowed(allow, text, fix)]
    if not fixes:
        return text
    # Deduplicate by span; the adjective rule wins if both somehow target one word.
    by_span: dict[tuple[int, int], str] = {}
    for start, end, replacement in fixes:
        by_span.setdefault((start, end), replacement)
    result = text
    for (start, end), replacement in sorted(by_span.items(), reverse=True):
        result = result[:start] + replacement + result[end:]
    if result != text:
        log.debug("Grammar rule applied %d low-risk agreement fixes", len(by_span))
    return result
