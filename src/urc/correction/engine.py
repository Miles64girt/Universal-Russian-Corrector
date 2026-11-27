"""The offline Russian correction engine.

Pipeline (every step is optional and independently safe):

1. LanguageTool suggestions (local server) filtered by the conservative rules
   in :func:`_filter_lt_matches`;
2. the curated typo list and a one-edit lexicon lookup for unknown words;
3. narrow morphology agreement repairs;
4. capitalisation of unambiguous proper nouns;
5. whitespace and punctuation typography;
6. Russian comma/dash/question rules;
7. sentence-initial capital letters and a final punctuation mark.

The result is validated against the original text (protected fragments, line
structure, volume, known names).  Any violation returns the original text: a
missed error is always preferable to a damaged sentence.
"""
from __future__ import annotations

import difflib
import logging
import re
import time
from dataclasses import dataclass
from typing import Iterable

from ..models import Change, CorrectionOptions, CorrectionResult
from . import lexicon
from .grammar import fix_grammar
from .lt_client import LanguageToolClient, LanguageToolError, LTMatch
from .morphology import analyse
from .protection import (
    ProtectedSpan,
    find_protected_spans,
    intersecting_span,
    position_protected,
    sentence_initial_positions,
)
from .punctuation import (
    apply_punctuation,
    capitalize_proper_nouns,
    capitalize_sentences,
    ensure_final_punctuation,
)
from .spelling import choose_spelling, local_candidates, suggest_local
from .typography import fix_typography
from .validation import validate_correction

log = logging.getLogger(__name__)

_CYR_RE = re.compile(r"[А-Яа-яЁё]")
_WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё]+(?:[-’'][A-Za-zА-Яа-яЁё]+)*")
_DIGIT_RE = re.compile(r"\d")
_UPPER_CYR_WORD_RE = re.compile(r"\b[А-ЯЁ][а-яёА-ЯЁ-]+")
_NAME_MARKERS = ("Name", "Surn", "Patr", "Geox", "Orgn")

# Rules that are known to be either too aggressive or structurally different
# from simple text replacement.  They are never applied automatically.
_UNSAFE_RULE_PREFIXES = (
    "STYLE_",
    "AI_",
    "LLM_",
    "PREMIUM_",
    "REDUNDANCY_",
    "SEMANTIC_",
)

_SPELLING_CATEGORIES = {"TYPOS", "SPELLING", "MISSPELLING"}
_GRAMMAR_CATEGORIES = {"GRAMMAR", "GRAMMAR_TYPO", "CONFUSION"}
_SPACE_CATEGORIES = {"TYPOGRAPHY", "WHITESPACE", "DUPLICATION"}

# A comma immediately before one of these words is almost always a false
# positive: the word opens a prepositional phrase that belongs to the
# preceding predicate («пришёл для того чтобы»), not a new clause.
_PREPOSITION_STARTS = frozenset(
    {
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
        "ради",
        "вместо",
        "вследствие",
        "благодаря",
        "согласно",
        "вопреки",
    }
)


@dataclass
class _Edit:
    start: int
    end: int
    replacement: str
    rule_id: str
    message: str
    category: str
    issue_type: str
    priority: int = 50


def _nonword_signature(text: str) -> str:
    return re.sub(r"[\W_]+", "", text, flags=re.UNICODE).casefold()


def _is_punctuation_or_space_only(original: str, replacement: str) -> bool:
    return _nonword_signature(original) == _nonword_signature(replacement)


def _is_case_only(original: str, replacement: str) -> bool:
    return original.casefold() == replacement.casefold() and original != replacement


def _is_safe_replacement_shape(original: str, replacement: str) -> bool:
    if "\n" in replacement or "\r" in replacement:
        return False
    if len(replacement) > max(200, len(original) * 3 + 20):
        return False
    if _DIGIT_RE.search(replacement) and not _DIGIT_RE.search(original):
        return False
    if _DIGIT_RE.search(original) and not _DIGIT_RE.search(replacement):
        return False
    return True


def _category_enabled(category: str, options: CorrectionOptions) -> bool:
    upper = category.upper()
    if upper == "PUNCTUATION":
        return options.punctuation
    if upper == "CASING":
        return options.capitalize
    if upper in _SPELLING_CATEGORIES:
        return options.spelling
    if upper in _GRAMMAR_CATEGORIES:
        return options.grammar
    if upper in _SPACE_CATEGORIES:
        return options.typography
    return False


def _contains_uppercase_cyrillic_word(text: str) -> bool:
    for match in _UPPER_CYR_WORD_RE.finditer(text):
        word = match.group(0)
        if len(word) > 1:
            return True
    return False


def _word_neighbours(text: str, start: int, end: int) -> tuple[str, str]:
    before = _WORD_RE.findall(text[:start])
    after = _WORD_RE.findall(text[end:])
    return (before[-1] if before else ""), (after[0] if after else "")


def _keep_case(original: str, replacement: str) -> str:
    if not original or not replacement:
        return replacement
    if original.isupper():
        return replacement.upper()
    if original[:1].isupper():
        return replacement[:1].upper() + replacement[1:]
    return replacement


def _candidate_is_name(word: str) -> bool:
    """True when a spelling candidate is a dictionary-proven proper noun."""
    if lexicon.proper_noun_lemma(word.casefold()):
        return True
    for parse in analyse(word):
        if any(marker in parse.tag for marker in _NAME_MARKERS):
            return True
    return False


# ---------------------------------------------------------------------------
# Personal learning hooks.
#
# The engine only talks to a duck-typed gate: ``allow_*`` questions and a
# ``spelling_bonus``.  ``None`` means "pure rules", so every existing call site
# and every test keeps its exact behaviour.  The gate can only withhold a
# change; the Russian rules stay the only source of corrections.
# ---------------------------------------------------------------------------
def _personal_mapping(personal, word: str) -> str:
    if personal is None:
        return ""
    try:
        return personal.mapping_for(word) or ""
    except Exception:
        return ""


def _spelling_bonus(personal):
    if personal is None:
        return None
    return getattr(personal, "spelling_bonus", None)


def _spelling_allowed(
    personal, original: str, replacement: str, left: str, right: str, *, source: str = "stat"
) -> bool:
    if personal is None:
        return True
    try:
        return bool(personal.allow_spelling(original, replacement, left, right, source=source))
    except Exception:
        return True


def _casing_allowed(personal, original: str, replacement: str, left: str, right: str) -> bool:
    if personal is None:
        return True
    try:
        return bool(personal.allow_casing(original, replacement, left, right))
    except Exception:
        return True


def _grammar_allowed(personal, original: str, replacement: str, left: str, right: str) -> bool:
    if personal is None:
        return True
    try:
        return bool(personal.allow_grammar(original, replacement, left, right))
    except Exception:
        return True


def _punctuation_allowed(personal, rule: str, left: str, right: str, inserted: str = ",") -> bool:
    if personal is None:
        return True
    try:
        return bool(personal.allow_punctuation(rule, left, right, inserted=inserted))
    except Exception:
        return True


def _grammar_gate(personal):
    """Adapter for :func:`grammar.fix_grammar`, which works on word pairs."""
    if personal is None:
        return None

    def allow(original: str, replacement: str) -> bool:
        return _grammar_allowed(personal, original, replacement, "", "")

    return allow


def _dash_style(personal) -> str | None:
    if personal is None:
        return None
    try:
        return personal.dash_style() or None
    except Exception:
        return None


def _initial_positions(text: str) -> set[int]:
    return sentence_initial_positions(text)


def _inserted_comma_before_preposition(original: str, replacement: str) -> bool:
    """True when a newly inserted comma directly precedes a preposition."""
    limit = min(len(original), len(replacement))
    index = 0
    while index < limit and original[index] == replacement[index]:
        index += 1
    position = index
    inserted = False
    while position < len(replacement) and replacement[position] in ", \t":
        if replacement[position] == ",":
            inserted = True
        position += 1
    if not inserted:
        return False
    word = _WORD_RE.match(replacement, position)
    if word is None:
        return False
    return word.group(0).casefold() in _PREPOSITION_STARTS


def _filter_lt_matches(
    text: str,
    matches: Iterable[LTMatch],
    options: CorrectionOptions,
    spans: list[ProtectedSpan],
    initial_positions: set[int] | None = None,
    personal: object | None = None,
) -> tuple[list[_Edit], int]:
    accepted: list[_Edit] = []
    rejected = 0
    initials = initial_positions if initial_positions is not None else _initial_positions(text)
    for match in matches:
        if match.length == 0 and match.offset == 0 and text:
            # Some rules report a whole-sentence insertion at offset 0; those
            # are too broad to apply safely without evaluating the sentence.
            rejected += 1
            continue
        if match.offset < 0 or match.end > len(text):
            rejected += 1
            continue
        if match.length:
            span = intersecting_span(match.offset, match.end, spans)
            if span:
                rejected += 1
                continue
        elif position_protected(match.offset, spans):
            rejected += 1
            continue
        original = text[match.offset : match.end]
        if "\n" in original or "\r" in original:
            # A multi-line replacement would collapse the author's line breaks.
            rejected += 1
            continue
        category = match.category_id.upper()
        rule_id = match.rule_id.upper()
        if any(rule_id.startswith(prefix) for prefix in _UNSAFE_RULE_PREFIXES):
            rejected += 1
            continue
        if category == "STYLE" or match.issue_type.lower() in {"style", "register", "locale"}:
            rejected += 1
            continue
        raw_replacements = list(match.replacements)
        # Deletion is only safe when the whole match is punctuation/whitespace
        # (an extra comma or a duplicated space), never for words.
        deletion_allowed = bool(original) and not re.search(r"[A-Za-zА-Яа-яЁё0-9]", original)
        replacements = [
            value for value in raw_replacements if value or deletion_allowed
        ]
        if not replacements:
            rejected += 1
            continue
        sentence_initial = match.offset in initials
        if "" in replacements:
            if len(replacements) > 1:
                rejected += 1
                continue
            replacement = ""
        elif category in _SPELLING_CATEGORIES:
            if lexicon.is_protected_word(original):
                rejected += 1
                continue
            previous_word, next_word = _word_neighbours(text, match.offset, match.end)
            # A word the user has put back three times gets their own variant
            # first, so the ranker cannot outvote it.
            mapping = _personal_mapping(personal, original)
            # LanguageTool sometimes misses the obvious neighbour; the local
            # lexicon contributes one-edit candidates as well.
            pool: list[str] = []
            seen_candidates: set[str] = set()
            for candidate in ([mapping] if mapping else []) + list(replacements) + local_candidates(
                original
            ):
                folded = candidate.casefold().replace("ё", "е")
                if folded in seen_candidates:
                    continue
                seen_candidates.add(folded)
                pool.append(candidate)
            chosen = choose_spelling(
                original,
                pool,
                previous_word=previous_word,
                next_word=next_word,
                sentence_initial=sentence_initial,
                bonus=_spelling_bonus(personal),
            )
            if not chosen:
                rejected += 1
                continue
            # A capitalised word outside the sentence start is almost always a
            # proper name: only a dictionary-proven name may replace it.
            if original[:1].isupper() and not sentence_initial and not _candidate_is_name(chosen):
                rejected += 1
                continue
            replacement = chosen
            source = "learned" if mapping and replacement == mapping else "stat"
            if not _spelling_allowed(
                personal, original, replacement, previous_word, next_word, source=source
            ):
                rejected += 1
                continue
        elif len(set(replacements)) != 1:
            # Ambiguous non-spelling suggestions are not applied.
            rejected += 1
            continue
        else:
            replacement = replacements[0]
        if category == "CASING":
            previous_word, next_word = _word_neighbours(text, match.offset, match.end)
            if not _casing_allowed(personal, original, replacement, previous_word, next_word):
                rejected += 1
                continue
        elif category in _GRAMMAR_CATEGORIES:
            previous_word, next_word = _word_neighbours(text, match.offset, match.end)
            if not _grammar_allowed(personal, original, replacement, previous_word, next_word):
                rejected += 1
                continue
        if replacement == original:
            continue
        if not _is_safe_replacement_shape(original, replacement):
            rejected += 1
            continue
        if not _category_enabled(category, options):
            # Unknown categories are accepted only if the change is purely
            # punctuation/whitespace and punctuation checking is enabled.
            if category or not _is_punctuation_or_space_only(original, replacement):
                rejected += 1
                continue
        punctuation_only = _is_punctuation_or_space_only(original, replacement)
        case_only = _is_case_only(original, replacement)
        if category in _SPELLING_CATEGORIES:
            if not options.spelling or not original or not replacement:
                rejected += 1
                continue
            if len(original) > 60 or len(replacement) > 80:
                rejected += 1
                continue
            ratio = difflib.SequenceMatcher(
                None, original.casefold(), replacement.casefold()
            ).ratio()
            if ratio < 0.5:
                rejected += 1
                continue
            if " " in replacement and " " not in original:
                rejected += 1
                continue
        else:
            if not punctuation_only and _contains_uppercase_cyrillic_word(original):
                # Never let a grammar/typography rule touch a capitalised name.
                rejected += 1
                continue
        if category == "PUNCTUATION" and not punctuation_only:
            rejected += 1
            continue
        if category == "PUNCTUATION" and replacement.count(",") > original.count(","):
            if _inserted_comma_before_preposition(original, replacement):
                rejected += 1
                continue
            if personal is not None:
                previous_word, next_word = _word_neighbours(text, match.offset, match.end)
                if not _punctuation_allowed(
                    personal, rule_id, previous_word, next_word, inserted=","
                ):
                    rejected += 1
                    continue
        if category == "PUNCTUATION" and replacement.count(",") < original.count(","):
            # Removing a comma is only safe when the author duplicated one
            # («слово,, слово»).  A missing comma is a minor flaw; a deleted
            # comma changes the sentence structure.
            if not re.search(r"[,;]{2,}", original):
                rejected += 1
                continue
        if category in _SPACE_CATEGORIES:
            line_start = match.offset == 0 or text[match.offset - 1 : match.offset] == "\n"
            if line_start and not original.strip():
                # Leading indentation is the author's formatting.
                rejected += 1
                continue
        if category == "CASING" and not case_only:
            rejected += 1
            continue
        if category in _SPACE_CATEGORIES and not punctuation_only:
            rejected += 1
            continue
        if category in _GRAMMAR_CATEGORIES:
            if len(original) > 160:
                rejected += 1
                continue
            if any(char in replacement for char in "?!"):
                rejected += 1
                continue
        priority = {
            "CASING": 90,
            "PUNCTUATION": 80,
            "TYPOGRAPHY": 75,
            "WHITESPACE": 75,
            "DUPLICATION": 75,
            "TYPOS": 65,
            "SPELLING": 65,
            "MISSPELLING": 65,
            "GRAMMAR": 60,
            "GRAMMAR_TYPO": 60,
            "CONFUSION": 55,
        }.get(category, 40)
        accepted.append(
            _Edit(
                start=match.offset,
                end=match.end,
                replacement=replacement,
                rule_id=match.rule_id,
                message=match.message,
                category=category,
                issue_type=match.issue_type,
                priority=priority,
            )
        )
    # Pick a non-overlapping set, preferring high-confidence categories.
    accepted.sort(key=lambda edit: (-edit.priority, edit.start, edit.end))
    selected: list[_Edit] = []
    for edit in accepted:
        if any(not (edit.end <= other.start or edit.start >= other.end) for other in selected):
            rejected += 1
            continue
        selected.append(edit)
    selected.sort(key=lambda edit: edit.start)
    return selected, rejected


def _apply_edits(text: str, edits: list[_Edit]) -> str:
    result = text
    for edit in sorted(edits, key=lambda item: item.start, reverse=True):
        result = result[: edit.start] + edit.replacement + result[edit.end :]
    return result


def _lexical_fixes(
    text: str,
    options: CorrectionOptions,
    spans: list[ProtectedSpan],
    initials: set[int],
    personal: object | None = None,
) -> tuple[list[_Edit], int]:
    """Curated typos, proven personal corrections and a one-edit lexicon search."""
    fixes: list[_Edit] = []
    rejected = 0
    for match in _WORD_RE.finditer(text):
        word = match.group(0)
        if len(word) < 3:
            continue
        if intersecting_span(match.start(), match.end(), spans):
            continue
        if lexicon.is_protected_word(word):
            continue
        original = word
        previous_word, next_word = _word_neighbours(text, match.start(), match.end())
        # A correction the user has confirmed three times is deterministic and
        # runs before the statistical layers.
        mapping = _personal_mapping(personal, original)
        if mapping and mapping.casefold() != original.casefold():
            replacement = _keep_case(original, mapping)
            if replacement != original:
                fixes.append(
                    _Edit(
                        start=match.start(),
                        end=match.end(),
                        replacement=replacement,
                        rule_id="URC_LEARNED_FIX",
                        message="Как вы обычно пишете",
                        category="TYPOS",
                        issue_type="misspelling",
                        priority=67,
                    )
                )
            continue
        fix = lexicon.typo_fix(original)
        if fix and fix != original.casefold():
            replacement = _keep_case(original, fix)
            if replacement != original:
                if not _spelling_allowed(
                    personal,
                    original,
                    replacement,
                    previous_word,
                    next_word,
                    source="curated",
                ):
                    rejected += 1
                    continue
                fixes.append(
                    _Edit(
                        start=match.start(),
                        end=match.end(),
                        replacement=replacement,
                        rule_id="URC_KNOWN_TYPO",
                        message="Частая опечатка",
                        category="TYPOS",
                        issue_type="misspelling",
                        priority=66,
                    )
                )
            continue
        if not options.spelling:
            continue
        suggestion = suggest_local(
            original,
            previous_word=previous_word,
            next_word=next_word,
            sentence_initial=match.start() in initials,
            bonus=_spelling_bonus(personal),
        )
        if not suggestion or suggestion == original:
            continue
        if not _spelling_allowed(
            personal, original, suggestion, previous_word, next_word, source="stat"
        ):
            rejected += 1
            continue
        fixes.append(
            _Edit(
                start=match.start(),
                end=match.end(),
                replacement=suggestion,
                rule_id="URC_LOCAL_LEXICON",
                message="Опечатка",
                category="TYPOS",
                issue_type="misspelling",
                priority=63,
            )
        )
    return fixes, rejected


def _split_for_language_tool(text: str, max_chars: int = 12_000) -> list[tuple[int, str]]:
    if len(text) <= max_chars:
        return [(0, text)]
    chunks: list[tuple[int, str]] = []
    cursor = 0
    length = len(text)
    while cursor < length:
        if length - cursor <= max_chars:
            chunks.append((cursor, text[cursor:]))
            break
        soft_start = cursor + int(max_chars * 0.55)
        hard_end = min(length, cursor + max_chars)
        boundary = -1
        for separator in ("\n\n", "\n", ". ", "! ", "? ", "; ", ", "):
            index = text.rfind(separator, soft_start, hard_end)
            if index > cursor:
                boundary = index + len(separator)
                break
        if boundary <= cursor:
            boundary = hard_end
        chunks.append((cursor, text[cursor:boundary]))
        cursor = boundary
    return chunks


def _classify_change(original: str, replacement: str) -> str:
    if original.casefold() == replacement.casefold() and original != replacement:
        return "casing"
    if _is_punctuation_or_space_only(original, replacement):
        if any(char in replacement for char in ",.!?;:—–") or any(
            char in original for char in ",.!?;:—–"
        ):
            return "punctuation"
        return "typography"
    if len(_WORD_RE.findall(original)) == len(_WORD_RE.findall(replacement)) == 1:
        return "spelling"
    return "grammar"


def _build_changes(original: str, corrected: str) -> list[Change]:
    if original == corrected:
        return []
    matcher = difflib.SequenceMatcher(None, original, corrected, autojunk=False)
    changes: list[Change] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        before = original[i1:i2]
        after = corrected[j1:j2]
        changes.append(
            Change(
                kind=_classify_change(before, after),
                start=i1,
                end=i2,
                original=before,
                replacement=after,
                source="local",
            )
        )
    return changes


class RussianCorrectionEngine:
    def __init__(
        self, client: LanguageToolClient | None = None, personal: object | None = None
    ) -> None:
        self.client = client
        self.lt_enabled = client is not None
        # Optional personal-learning gate.  ``None`` keeps the engine purely
        # rule based, which is what every test and the self-test use.
        self.personal = personal

    def set_client(self, client: LanguageToolClient | None) -> None:
        self.client = client
        self.lt_enabled = client is not None

    def set_personal(self, personal: object | None) -> None:
        self.personal = personal

    def _collect_lt_matches(
        self, text: str, options: CorrectionOptions
    ) -> tuple[list[LTMatch], list[str], bool]:
        client = self.client
        if client is None or not options.use_languagetool:
            return [], ["Локальный словарь LanguageTool недоступен — применены встроенные правила."], True
        matches: list[LTMatch] = []
        warnings: list[str] = []
        fallback = False
        for offset, chunk in _split_for_language_tool(text):
            try:
                response = client.check(chunk, language=options.language)
            except LanguageToolError as exc:
                log.warning("LanguageTool request failed: %s", exc)
                warnings.append("LanguageTool временно недоступен — применены встроенные правила.")
                fallback = True
                break
            warnings.extend(response.warnings)
            for match in response.matches:
                match.offset += offset
                matches.append(match)
        return matches, warnings, fallback

    def _local_pass(self, text: str, options: CorrectionOptions) -> tuple[str, int]:
        """Apply every rule that does not need LanguageTool."""
        rejected = 0
        personal = self.personal
        spans = find_protected_spans(text)
        initials = _initial_positions(text)
        result = text
        if options.spelling:
            fixes, rejected = _lexical_fixes(result, options, spans, initials, personal)
            if fixes:
                result = _apply_edits(result, fixes)
        if options.grammar:
            result = fix_grammar(result, _grammar_gate(personal))
        if options.capitalize:
            result = capitalize_proper_nouns(result)
        if options.typography:
            result = fix_typography(result, _dash_style(personal))
        if options.punctuation:
            result = apply_punctuation(result, personal)
        if options.capitalize:
            result = capitalize_sentences(result)
        if options.final_punctuation:
            result = ensure_final_punctuation(result)
        if options.typography:
            result = fix_typography(result, _dash_style(personal))
        return result, rejected

    def correct(
        self, text: str, options: CorrectionOptions | None = None
    ) -> CorrectionResult:
        options = options or CorrectionOptions()
        started = time.monotonic()
        if text is None:
            text = ""
        if not isinstance(text, str):
            text = str(text)
        base = CorrectionResult(original=text, corrected=text, engine="rules")
        if not text:
            return base
        if len(text) > options.max_chars:
            base.error = (
                f"Текст слишком длинный: {len(text)} символов. "
                f"Максимум — {options.max_chars}."
            )
            base.warnings.append(base.error)
            return base
        if not _CYR_RE.search(text):
            base.warnings.append("В тексте нет русских букв — изменения не требуются.")
            return base

        warnings: list[str] = []
        used_fallback = False
        matches: list[LTMatch] = []
        rejected = 0
        candidate = text
        if options.use_languagetool and any(
            (options.spelling, options.grammar, options.punctuation, options.capitalize)
        ):
            matches, lt_warnings, used_fallback = self._collect_lt_matches(text, options)
            warnings.extend(lt_warnings)
            spans = find_protected_spans(text)
            edits, rejected = _filter_lt_matches(
                text, matches, options, spans, _initial_positions(text), self.personal
            )
            if edits:
                candidate = _apply_edits(text, edits)

        candidate, local_rejected = self._local_pass(candidate, options)
        rejected += local_rejected
        validation = validate_correction(text, candidate)
        if not validation.ok:
            log.warning("Correction validation failed: %s", validation.summary())
            fallback_candidate, _ = self._local_pass(text, options)
            fallback_validation = validate_correction(text, fallback_candidate)
            if fallback_validation.ok:
                candidate = fallback_candidate
                warnings.append(
                    "Часть словарных исправлений отклонена проверкой безопасности."
                )
                used_fallback = True
            else:
                candidate = text
                warnings.append(
                    "Исправления отклонены проверкой безопасности: текст оставлен без изменений."
                )
                used_fallback = True

        if candidate == text:
            base.duration_ms = int((time.monotonic() - started) * 1000)
            base.lt_matches = len(matches)
            base.rejected = rejected
            base.warnings = _dedupe(warnings)
            base.used_fallback = used_fallback
            base.engine = self._engine_name(matches)
            return base

        changes = _build_changes(text, candidate)
        base.corrected = candidate
        base.changes = changes
        base.applied = len(changes)
        base.rejected = rejected
        base.lt_matches = len(matches)
        base.duration_ms = int((time.monotonic() - started) * 1000)
        base.warnings = _dedupe(warnings)
        base.used_fallback = used_fallback
        base.engine = self._engine_name(matches)
        log.info(
            "Correction: %d chars, %d changes, %d LT matches, %d rejected, %d ms",
            len(text),
            len(changes),
            len(matches),
            rejected,
            base.duration_ms,
        )
        return base

    def _engine_name(self, matches: list[LTMatch]) -> str:
        if self.client is None:
            return "встроенные правила"
        version = getattr(self.client, "version", "") or ""
        return f"LanguageTool {version} + правила".strip()


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result
