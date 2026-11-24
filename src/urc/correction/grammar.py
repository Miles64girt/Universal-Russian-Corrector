"""Narrow, explainable Russian agreement repairs.

Only two high-confidence patterns are changed:
* a full adjective that does not agree with an immediately adjacent noun;
* a personal pronoun with an adjacent finite verb in the wrong person/number.

Broader rewriting is deliberately left to LanguageTool; ambiguous cases remain
untouched.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from .morphology import _get_analyzer
from .protection import find_protected_spans, intersecting_span

log = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[А-Яа-яЁё]+(?:[-’'][А-Яа-яЁё]+)*")
_CASE_TAGS = {"nomn", "gent", "datv", "accs", "ablt", "loct", "voct", "gen2", "acc2", "loc2"}
_GENDER_TAGS = {"masc", "femn", "neut"}
_PRONOUNS = {
    "я": {"1per", "sing"},
    "ты": {"2per", "sing"},
    "он": {"3per", "sing", "masc"},
    "она": {"3per", "sing", "femn"},
    "оно": {"3per", "sing", "neut"},
    "мы": {"1per", "plur"},
    "вы": {"2per", "plur"},
    "они": {"3per", "plur"},
}


@dataclass
class _Token:
    text: str
    start: int
    end: int


def _tokens(text: str) -> list[_Token]:
    return [_Token(m.group(0), m.start(), m.end()) for m in _WORD_RE.finditer(text)]


def _gap_only_space(text: str, left: _Token, right: _Token) -> bool:
    return not text[left.end : right.start].strip()


def _parse_first(word: str):
    analyzer = _get_analyzer()
    if analyzer is None:
        return None
    try:
        parses = analyzer.parse(word)
    except Exception:
        return None
    return parses[0] if parses else None


def _keep_case(original: str, replacement: str) -> str:
    if not original or not replacement:
        return replacement
    if original.isupper():
        return replacement.upper()
    if original[:1].isupper():
        return replacement[:1].upper() + replacement[1:]
    return replacement.lower()


def _agreement_tags(parse) -> set[str] | None:
    tag = parse.tag
    case = next((item for item in _CASE_TAGS if item in tag), None)
    number = "plur" if "plur" in tag else "sing" if "sing" in tag else None
    if not case or not number:
        return None
    required = {case, number}
    if number == "sing":
        gender = next((item for item in _GENDER_TAGS if item in tag), None)
        if not gender:
            return None
        required.add(gender)
    if case in {"accs", "acc2"} and ("anim" in tag or "inan" in tag):
        required.add("anim" if "anim" in tag else "inan")
    return required


def _adjective_agreement(text: str, protected) -> list[tuple[int, int, str]]:
    tokens = _tokens(text)
    fixes: list[tuple[int, int, str]] = []
    analyzer = _get_analyzer()
    if analyzer is None:
        return fixes
    for index in range(len(tokens) - 1):
        left = tokens[index]
        right = tokens[index + 1]
        if not _gap_only_space(text, left, right):
            continue
        if intersecting_span(left.start, left.end, protected) or intersecting_span(
            right.start, right.end, protected
        ):
            continue
        # A capitalised noun is normally a proper name; do not re-inflect an
        # adjective around it.  A capitalised adjective at sentence start is OK.
        if right.text[:1].isupper():
            continue
        try:
            left_parses = analyzer.parse(left.text)
            right_parses = analyzer.parse(right.text)
        except Exception:
            continue
        adjective_parses = [p for p in left_parses if p.tag.POS == "ADJF"]
        noun_parses_after = [p for p in right_parses if p.tag.POS == "NOUN"]
        noun_parses_before = [p for p in left_parses if p.tag.POS == "NOUN"]
        adjective_parses_after = [p for p in right_parses if p.tag.POS == "ADJF"]
        if adjective_parses and noun_parses_after:
            adjective_token = left
            adjective_candidates = adjective_parses
            noun_candidates = noun_parses_after
        elif noun_parses_before and adjective_parses_after:
            # «В Москве красивые дома»: «Москве» is not modified by
            # «красивые»; the adjective belongs to the following noun.  Only
            # infer a postpositive adjective when it is not followed by a noun.
            if index + 2 < len(tokens):
                after_adjective = _parse_first(tokens[index + 2].text)
                if after_adjective is not None and after_adjective.tag.POS == "NOUN":
                    continue
            adjective_token = right
            adjective_candidates = adjective_parses_after
            noun_candidates = noun_parses_before
        else:
            continue
        # Pronominal adjectives («который», «ваш», «этот») have complex
        # syntactic roles; never re-inflect them as simple agreement.
        adjective_candidates = [
            parse for parse in adjective_candidates if "Apro" not in parse.tag
        ]
        if not adjective_candidates:
            continue
        # If any combination already agrees, this is a valid ambiguous reading.
        already_agrees = False
        for adjective in adjective_candidates[:5]:
            adjective_required = _agreement_tags(adjective)
            if not adjective_required:
                continue
            for noun in noun_candidates[:5]:
                noun_required = _agreement_tags(noun)
                if noun_required:
                    # Compare the grammatical core (gender/number/case), not animacy.
                    core = adjective_required - {"anim", "inan"}
                    noun_core = noun_required - {"anim", "inan"}
                    if core == noun_core:
                        already_agrees = True
                        break
            if already_agrees:
                break
        if already_agrees:
            continue
        adjective = adjective_candidates[0]
        noun = noun_candidates[0]
        required = _agreement_tags(noun)
        if not required:
            continue
        try:
            inflected = adjective.inflect(required)
        except Exception:
            continue
        if inflected is None:
            continue
        replacement = _keep_case(adjective_token.text, inflected.word)
        if not replacement or replacement == adjective_token.text or not re.fullmatch(r"[А-Яа-яЁё-]+", replacement):
            continue
        fixes.append((adjective_token.start, adjective_token.end, replacement))
    return fixes


def _verb_agreement(text: str, protected) -> list[tuple[int, int, str]]:
    tokens = _tokens(text)
    fixes: list[tuple[int, int, str]] = []
    for index in range(len(tokens) - 1):
        left = tokens[index]
        right = tokens[index + 1]
        if not _gap_only_space(text, left, right):
            continue
        pronoun = left.text.lower()
        if pronoun not in _PRONOUNS:
            continue
        if intersecting_span(left.start, left.end, protected) or intersecting_span(
            right.start, right.end, protected
        ):
            continue
        required = _PRONOUNS[pronoun]
        required_person = next((tag for tag in {"1per", "2per", "3per"} if tag in required), None)
        required_number = "plur" if "plur" in required else "sing"
        analyzer = _get_analyzer()
        if analyzer is None:
            continue
        try:
            all_parses = analyzer.parse(right.text)
        except Exception:
            continue
        indicative = [p for p in all_parses if p.tag.POS == "VERB" and "indc" in p.tag]
        if not indicative:
            continue
        # If the surface form belongs to several lemmas, inflection can change
        # the meaning.  Only proceed when all indicative readings agree.
        if len({p.normal_form for p in indicative}) > 1:
            continue
        parse = indicative[0]
        tag = parse.tag
        if tag.POS != "VERB" or "indc" not in tag:
            continue
        # Do not touch reflexive/passive forms or participles.
        if "PRTF" in str(tag) or "GRND" in str(tag):
            continue
        is_past = "past" in tag
        current_person = next(
            (item for item in {"1per", "2per", "3per"} if item in tag), None
        )
        current_number = "plur" if "plur" in tag else "sing" if "sing" in tag else None
        current_gender = next((item for item in _GENDER_TAGS if item in tag), None)
        already_agrees = current_number == required_number
        if already_agrees and not is_past:
            already_agrees = current_person == required_person
        if already_agrees and is_past:
            if pronoun in {"я", "ты", "мы", "вы", "они"}:
                already_agrees = True
            else:
                needed_gender = (
                    "masc" if pronoun == "он" else "femn" if pronoun == "она" else "neut"
                )
                already_agrees = current_gender == needed_gender
        if already_agrees:
            continue
        inflection: set[str] = set()
        if is_past:
            if "plur" in tag:
                if pronoun not in {"мы", "вы", "они"}:
                    if pronoun in {"я", "ты"}:
                        continue
                    inflection = {"sing", "past"}
                    gender = (
                        "masc" if pronoun == "он" else "femn" if pronoun == "она" else "neut"
                    )
                    inflection.add(gender)
            else:
                if pronoun in {"мы", "вы", "они"}:
                    inflection = {"plur", "past"}
                else:
                    needed_gender = (
                        "masc" if pronoun == "он" else "femn" if pronoun == "она" else "neut"
                    )
                    current_gender = next((g for g in _GENDER_TAGS if g in tag), None)
                    if pronoun in {"я", "ты"} or current_gender == needed_gender:
                        continue
                    inflection = {"sing", "past", needed_gender}
        else:
            if "pres" in tag:
                inflection.add("pres")
            elif "futr" in tag:
                inflection.add("futr")
            else:
                continue
            if required_person:
                inflection.add(required_person)
            inflection.add(required_number)
        if not inflection:
            continue
        if is_past:
            inflection.discard("pres")
        try:
            inflected = parse.inflect(inflection)
        except Exception:
            continue
        if inflected is None:
            continue
        replacement = _keep_case(right.text, inflected.word)
        if not replacement or replacement == right.text or not re.fullmatch(r"[А-Яа-яЁё-]+", replacement):
            continue
        fixes.append((right.start, right.end, replacement))
    return fixes


def fix_grammar(text: str) -> str:
    if not text or not text.strip():
        return text
    protected = find_protected_spans(text)
    fixes = _adjective_agreement(text, protected) + _verb_agreement(text, protected)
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
