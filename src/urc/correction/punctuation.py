"""Russian punctuation, capitalisation and sentence-boundary heuristics.

Russian LanguageTool's punctuation coverage is intentionally limited, so the
application ships its own conservative rule layer.  Every rule is additive
(commas, question marks, capital letters); words, numbers, links and emoji are
never rewritten here.
"""
from __future__ import annotations

import bisect
import re
from dataclasses import dataclass

from .lexicon import (
    CITIES,
    COUNTRIES,
    is_abbreviation,
    is_first_name,
    should_capitalize,
)
from .morphology import (
    has_verb,
    is_adjective_like,
    is_finite_verb,
    is_likely_noun_or_pronoun,
    is_verb_like,
    lemma_of,
)
from .protection import (
    ProtectedSpan,
    find_protected_spans,
    intersecting_span,
)

_WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё]+(?:[-’'][A-Za-zА-Яа-яЁё]+)*")
_WORD_ONLY_RE = re.compile(r"[А-Яа-яЁё]+")
_CYR_FIRST = re.compile(r"[А-ЯЁа-яё]")

# A comma written before «который» must go before the preposition that
# introduces the relative phrase, never after it.
_PREPOSITION_WORDS = {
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
}

PERSONAL_PRONOUNS = {"я", "ты", "вы", "мы", "он", "она", "оно", "они"}
QUESTION_WORDS = {
    "кто",
    "что",
    "где",
    "куда",
    "откуда",
    "когда",
    "почему",
    "зачем",
    "как",
    "какой",
    "какая",
    "какое",
    "какие",
    "который",
    "которая",
    "которое",
    "которые",
    "сколько",
    "чей",
    "чья",
    "чьё",
    "чьи",
    "разве",
    "неужели",
    "можно",
    "нельзя",
}

GREETINGS = (
    "добрый день",
    "добрый вечер",
    "доброе утро",
    "здравствуйте",
    "здравствуй",
    "приветствую",
    "привет",
    "приветик",
    "салют",
)

# Words that start a new clause or an address after a greeting, so the comma
# is correct.  A greeting followed by anything else («привет всем», «привет
# ещё раз») is left exactly as the author wrote it.
_GREETING_CONTINUATIONS: frozenset[str] = frozenset(
    {
        "как",
        "что",
        "где",
        "когда",
        "почему",
        "зачем",
        "куда",
        "откуда",
        "кто",
        "сколько",
        "ты",
        "вы",
        "друг",
        "друзья",
        "ребята",
        "коллеги",
        "коллега",
        "мама",
        "мам",
        "папа",
        "пап",
        "солнце",
        "котик",
        "народ",
        "ну",
    }
)

QUESTION_PHRASES = (
    "как прошёл день",
    "как прошел день",
    "как ваши дела",
    "как твои дела",
    "как у вас дела",
    "как у тебя дела",
    "как ваши успехи",
    "как твои успехи",
    "чем занимаешься",
    "чем занимаетесь",
    "как настроение",
    "как успехи",
    "как здоровье",
    "как работа",
    "как жизнь",
    "что нового",
    "что случилось",
    "что произошло",
    "куда пропал",
    "куда пропала",
    "как дела",
    "как ты",
    "как вы",
    "как оно",
    "где ты",
    "где вы",
    "ты где",
    "вы где",
    "который час",
)

MULTIWORD_CONJUNCTIONS = (
    "несмотря на то что",
    "в связи с тем что",
    "в то время как",
    "с тех пор как",
    "до того как",
    "после того как",
    "перед тем как",
    "потому что",
    "оттого что",
    "так как",
    "так что",
    "как только",
    "с того момента как",
)

SINGLE_CONJUNCTIONS = {
    "если": {"что", "а", "и", "ну", "как"},
    "хотя": {"что", "а", "и", "ну"},
    "когда": {"что", "а", "и", "ну", "тогда", "лишь", "только"},
    "поскольку": set(),
    "чтобы": set(),
}

# Words after which a complement clause introduced by «что» is very likely.
_COMPLEMENT_TRIGGER_LEMMAS = {
    "говорить",
    "сказать",
    "рассказывать",
    "рассказать",
    "сообщать",
    "сообщить",
    "отвечать",
    "ответить",
    "спрашивать",
    "спросить",
    "писать",
    "написать",
    "думать",
    "подумать",
    "знать",
    "узнать",
    "понимать",
    "понять",
    "верить",
    "поверить",
    "надеяться",
    "бояться",
    "чувствовать",
    "почувствовать",
    "видеть",
    "увидеть",
    "слышать",
    "услышать",
    "замечать",
    "заметить",
    "решать",
    "решить",
    "хотеть",
    "захотеть",
    "просить",
    "попросить",
    "объяснять",
    "объяснить",
    "доказывать",
    "доказать",
    "показывать",
    "показать",
    "казаться",
    "показаться",
    "помнить",
    "забыть",
    "забывать",
    "уверять",
    "признавать",
    "признать",
    "считать",
    "полагать",
    "ожидать",
    "предполагать",
    "осознавать",
    "осознать",
    "радоваться",
    "удивляться",
    "жаловаться",
    "соглашаться",
    "согласиться",
    "утверждать",
    "заявить",
    "заявлять",
    "добавлять",
    "добавить",
    "повторять",
    "повторить",
    "уточнять",
    "уточнить",
    "интересоваться",
    "убеждать",
    "убедить",
    "предупреждать",
    "предупредить",
    "надеяться",
}
_COMPLEMENT_TRIGGER_WORDS = {
    "уверен",
    "рад",
    "согласен",
    "согласна",
    "согласны",
    "удивлён",
    "удивлен",
    "важно",
    "нужно",
    "надо",
    "жаль",
    "странно",
    "интересно",
    "понятно",
    "известно",
    "неудивительно",
    "необходимо",
    "видно",
    "слышно",
    "том",
}
_COMPLEMENT_TRIGGER_NOUNS = {
    "мысль",
    "идея",
    "новость",
    "сообщение",
    "слух",
    "чувство",
    "ощущение",
    "надежда",
    "уверенность",
    "факт",
    "мнение",
    "вопрос",
    "ответ",
    "причина",
    "знание",
    "понимание",
}

_OBJECT_PRONOUNS = {
    "мне",
    "тебе",
    "ему",
    "ей",
    "нам",
    "вам",
    "им",
    "меня",
    "тебя",
    "его",
    "её",
    "ее",
    "нас",
    "вас",
    "их",
}
_TIME_ADVERBS = {
    "вчера",
    "сегодня",
    "завтра",
    "сейчас",
    "потом",
    "уже",
    "ещё",
    "еще",
    "тогда",
}

_PERCEPTION_LEMMAS = {
    "видеть",
    "увидеть",
    "слышать",
    "услышать",
    "замечать",
    "заметить",
    "чувствовать",
    "почувствовать",
    "смотреть",
    "посмотреть",
    "наблюдать",
    "казаться",
    "показаться",
}
_INDIRECT_QUESTION_LEMMAS = _COMPLEMENT_TRIGGER_LEMMAS | _PERCEPTION_LEMMAS

_INTRO_PHRASES = (    "к сожалению",
    "к счастью",
    "кроме того",
    "более того",
    "таким образом",
    "как правило",
    "на мой взгляд",
    "на наш взгляд",
    "иными словами",
    "иначе говоря",
    "короче говоря",
    "честно говоря",
    "если честно",
    "в частности",
    "во-первых",
    "во-вторых",
    "в-третьих",
    "по-моему",
    "по-твоему",
    "по-вашему",
    "по-нашему",
    "например",
    "кстати",
    "итак",
    "следовательно",
    "вероятно",
    "безусловно",
    "разумеется",
    "наверное",
    "пожалуй",
    "конечно",
)
_INTRO_BEFORE_ONLY = ("то есть", "в том числе", "а именно")
_INTRO_START_AFTER_ONLY = ("то есть", "а именно")

_LOWER_STOP = {
    "не",
    "именно",
    "только",
    "просто",
    "лишь",
    "ещё",
    "еще",
    "и",
    "или",
    "либо",
    "а",
    "но",
    "что",
    "как",
    "тогда",
    "потому",
    "так",
    "то",
    "тем",
}


@dataclass
class Insertion:
    position: int
    text: str
    rule: str
    message: str


class WordIndex:
    def __init__(self, text: str) -> None:
        self.text = text
        self.matches = list(_WORD_RE.finditer(text))
        self.starts = [m.start() for m in self.matches]

    def prev(self, position: int) -> str:
        idx = bisect.bisect_left(self.starts, position) - 1
        return self.matches[idx].group(0) if idx >= 0 else ""

    def prev_match(self, position: int) -> re.Match[str] | None:
        idx = bisect.bisect_left(self.starts, position) - 1
        return self.matches[idx] if idx >= 0 else None

    def next(self, position: int) -> str:
        idx = bisect.bisect_left(self.starts, position)
        return self.matches[idx].group(0) if idx < len(self.matches) else ""

    def next_match(self, position: int) -> re.Match[str] | None:
        idx = bisect.bisect_left(self.starts, position)
        return self.matches[idx] if idx < len(self.matches) else None

    def between(self, start: int, end: int) -> list[str]:
        left = bisect.bisect_left(self.starts, start)
        right = bisect.bisect_left(self.starts, end)
        return [m.group(0) for m in self.matches[left:right]]

    def first_after(self, position: int, count: int = 12) -> list[str]:
        idx = bisect.bisect_left(self.starts, position)
        return [m.group(0) for m in self.matches[idx : idx + count]]


def _prev_significant(text: str, position: int) -> tuple[int, str]:
    index = position - 1
    while index >= 0 and text[index] in " \t":
        index -= 1
    return index, (text[index] if index >= 0 else "")


def _next_significant(text: str, position: int) -> tuple[int, str]:
    index = position
    while index < len(text) and text[index] in " \t":
        index += 1
    return index, (text[index] if index < len(text) else "")


def _is_clause_start(text: str, position: int) -> bool:
    index, char = _prev_significant(text, position)
    if index < 0 or char in ".!?…\n":
        return True
    if char in "—–":
        return True
    return False


def _already_has_comma(text: str, position: int) -> bool:
    index, char = _prev_significant(text, position)
    return char == ","


def _can_insert_before(text: str, position: int, spans: list[ProtectedSpan]) -> bool:
    if position <= 0 or position >= len(text):
        return False
    if intersecting_span(position - 1, position + 1, spans):
        return False
    index, char = _prev_significant(text, position)
    if index < 0:
        return False
    if char in ",;:—–-([{«\"\n.!?":
        return False
    return True


def _add_comma(
    edits: list[Insertion],
    text: str,
    position: int,
    rule: str,
    message: str,
    spans: list[ProtectedSpan],
    *,
    check_clause_start: bool = True,
) -> None:
    if check_clause_start and _is_clause_start(text, position):
        return
    if _already_has_comma(text, position):
        return
    if not _can_insert_before(text, position, spans):
        return
    edits.append(Insertion(position, ",", rule, message))


def _apply_insertions(text: str, edits: list[Insertion]) -> str:
    if not edits:
        return text
    # De-duplicate identical positions, keeping the first (highest-priority) rule.
    by_position: dict[int, Insertion] = {}
    for edit in sorted(edits, key=lambda item: (item.position, len(item.text))):
        by_position.setdefault(edit.position, edit)
    result = text
    for position in sorted(by_position, reverse=True):
        edit = by_position[position]
        result = result[:position] + edit.text + result[position:]
    return result


def _phrase_regex(phrase: str) -> re.Pattern[str]:
    escaped = re.escape(phrase).replace(r"\ ", r"\s+")
    return re.compile(rf"(?<![\w-]){escaped}(?![\w-])", re.IGNORECASE)


def _lemma(word: str) -> str:
    return lemma_of(word).lower()


def _is_trigger_verb(word: str) -> bool:
    if not word:
        return False
    lemma = _lemma(word)
    if lemma in _COMPLEMENT_TRIGGER_LEMMAS:
        return True
    return is_verb_like(word) and lemma in _COMPLEMENT_TRIGGER_LEMMAS


def _add_multiword_conjunctions(
    text: str, spans: list[ProtectedSpan], edits: list[Insertion]
) -> None:
    index = WordIndex(text)
    for phrase in sorted(MULTIWORD_CONJUNCTIONS, key=len, reverse=True):
        regex = _phrase_regex(phrase)
        for match in regex.finditer(text):
            if intersecting_span(match.start(), match.end(), spans):
                continue
            previous = index.prev(match.start())
            if previous.lower() in _LOWER_STOP:
                continue
            _add_comma(
                edits,
                text,
                match.start(),
                f"comma:{phrase}",
                f"Запятая перед «{phrase}»",
                spans,
            )


def _add_single_conjunctions(
    text: str, spans: list[ProtectedSpan], edits: list[Insertion]
) -> None:
    index = WordIndex(text)
    for match in _WORD_RE.finditer(text):
        word = match.group(0)
        lower = word.lower()
        if lower not in SINGLE_CONJUNCTIONS:
            continue
        if intersecting_span(match.start(), match.end(), spans):
            continue
        if _is_clause_start(text, match.start()):
            continue
        previous = index.prev(match.start()).lower()
        if previous in SINGLE_CONJUNCTIONS[lower]:
            continue
        # Fronted purpose clause: «Для того чтобы помочь, я пришёл» must not
        # become «Для того, чтобы…».  If there is already a finite predicate in
        # the clause, the comma before «чтобы» is appropriate.
        if lower == "чтобы" and previous in {"того", "тем"}:
            previous_match = index.prev_match(match.start())
            clause_start = 0
            if previous_match is not None:
                for separator in (".", "!", "?", "…", "\n"):
                    clause_start = max(clause_start, text.rfind(separator, 0, previous_match.start()) + 1)
            before_words = index.between(clause_start, match.start())
            if not any(is_finite_verb(word) for word in before_words):
                continue
        _add_comma(
            edits,
            text,
            match.start(),
            f"comma:{lower}",
            f"Запятая перед «{lower}»",
            spans,
        )


def _add_complement_clauses(
    text: str, spans: list[ProtectedSpan], edits: list[Insertion]
) -> None:
    index = WordIndex(text)
    for match in _WORD_RE.finditer(text):
        if match.group(0).lower() != "что":
            continue
        if intersecting_span(match.start(), match.end(), spans):
            continue
        if _is_clause_start(text, match.start()):
            continue
        next_word = index.next(match.end()).lower()
        if next_word in {"бы", "ли"}:
            continue
        prefix = text[max(0, match.start() - 35) : match.start()].lower()
        if re.search(r"(?:несмотря|невзирая)\s+на\s+то\s+$", prefix):
            continue
        previous = index.prev(match.start())
        if not previous:
            continue
        previous_lower = previous.lower()
        if previous_lower in {"потому", "так", "оттого", "поскольку", "если"}:
            continue
        lemma = _lemma(previous)
        allowed = (
            previous_lower in _COMPLEMENT_TRIGGER_WORDS
            or previous_lower in _COMPLEMENT_TRIGGER_NOUNS
            or lemma in _COMPLEMENT_TRIGGER_LEMMAS
            or previous_lower in {"том", "всё", "все", "то", "тот", "та", "те", "каждый"}
        )
        if not allowed and previous_lower in (_OBJECT_PRONOUNS | _TIME_ADVERBS):
            previous_match = index.prev_match(match.start())
            if previous_match is not None:
                earlier = index.prev(previous_match.start()).lower()
                earlier_lemma = _lemma(earlier)
                allowed = (
                    earlier_lemma in _COMPLEMENT_TRIGGER_LEMMAS
                    or earlier in _COMPLEMENT_TRIGGER_WORDS
                )
        if not allowed:
            continue
        _add_comma(
            edits,
            text,
            match.start(),
            "comma:chto",
            "Запятая перед придаточным с «что»",
            spans,
        )


def _add_relative_clauses(
    text: str, spans: list[ProtectedSpan], edits: list[Insertion]
) -> None:
    index = WordIndex(text)
    forms = ("который", "которая", "которое", "которые", "которого", "которой", "которым", "котором", "которую", "которыми", "которых")
    for match in _WORD_RE.finditer(text):
        if match.group(0).lower() not in forms:
            continue
        if intersecting_span(match.start(), match.end(), spans):
            continue
        if _is_clause_start(text, match.start()):
            continue
        previous_match = index.prev_match(match.start())
        if not previous_match:
            continue
        previous = previous_match.group(0)
        next_word = index.next(match.end()).lower()
        if previous.lower() in {"час", "год", "раз", "день", "номер", "месяц"}:
            continue
        if next_word in {"час", "год", "раз", "день", "номер", "месяц", "из"}:
            continue
        # «в котором» is a preposition plus a relative pronoun: the comma goes
        # before the preposition, so a preposition can never be the noun the
        # clause modifies.
        if previous.lower() in _PREPOSITION_WORDS:
            continue
        if not is_likely_noun_or_pronoun(previous) and previous.lower() not in {
            "тот",
            "та",
            "те",
            "то",
            "все",
            "всё",
            "каждый",
            "каждая",
            "каждое",
            "каждые",
        }:
            continue
        _add_comma(
            edits,
            text,
            match.start(),
            "comma:kotory",
            "Запятая перед придаточным с «который»",
            spans,
        )


def _add_kak_clauses(
    text: str, spans: list[ProtectedSpan], edits: list[Insertion]
) -> None:
    index = WordIndex(text)
    for match in _WORD_RE.finditer(text):
        if match.group(0).lower() != "как":
            continue
        if intersecting_span(match.start(), match.end(), spans):
            continue
        if _is_clause_start(text, match.start()):
            continue
        previous = index.prev(match.start())
        if not previous:
            continue
        lemma = _lemma(previous)
        if lemma not in _PERCEPTION_LEMMAS and previous.lower() not in {
            "видно",
            "слышно",
            "заметно",
        }:
            continue
        next_word = index.next(match.end()).lower()
        if next_word in {"будто", "бы", "словно"}:
            continue
        # «Он смотрел как заворожённый» is a comparison, not a clause.
        if next_word and is_adjective_like(next_word):
            continue
        _add_comma(
            edits,
            text,
            match.start(),
            "comma:kak",
            "Запятая перед придаточным с «как»",
            spans,
        )


def _add_indirect_questions(
    text: str, spans: list[ProtectedSpan], edits: list[Insertion]
) -> None:
    index = WordIndex(text)
    forms = {
        "где",
        "куда",
        "откуда",
        "почему",
        "зачем",
        "сколько",
        "какой",
        "какая",
        "какое",
        "какие",
    }
    for match in _WORD_RE.finditer(text):
        lower = match.group(0).lower()
        if lower not in forms and lower != "как":
            continue
        if intersecting_span(match.start(), match.end(), spans):
            continue
        if _is_clause_start(text, match.start()):
            continue
        previous = index.prev(match.start())
        if not previous:
            continue
        lemma = _lemma(previous)
        if lemma not in _INDIRECT_QUESTION_LEMMAS and previous.lower() not in {
            "интересно",
            "неизвестно",
            "непонятно",
        }:
            continue
        if lower == "как":
            # «Знаю, как это сделать» needs a comma; «работает как вол» and
            # «как будто» are comparisons and must stay untouched.
            next_word = index.next(match.end()).lower()
            if next_word in {"будто", "бы", "словно", "то", "раз", "следует", "обычно", "правило", "всегда", "минимум", "максимум", "никто", "ничто"}:
                continue
            if next_word and is_adjective_like(next_word):
                continue
        _add_comma(
            edits,
            text,
            match.start(),
            "comma:indirect",
            "Запятая перед косвенным вопросом",
            spans,
        )


def _add_and_clause_comma(
    text: str, spans: list[ProtectedSpan], edits: list[Insertion]
) -> None:
    """Comma before «и» joining two clauses with different subjects."""
    index = WordIndex(text)
    for i, match in enumerate(index.matches):
        if match.group(0).lower() != "и":
            continue
        if intersecting_span(match.start(), match.end(), spans):
            continue
        if _is_clause_start(text, match.start()) or _already_has_comma(text, match.start()):
            continue
        next_match = index.next_match(match.end())
        if not next_match:
            continue
        before_words = index.between(max(0, match.start() - 80), match.start())[-7:]
        if not has_verb(before_words):
            continue
        next_word = next_match.group(0).lower()
        new_subject = next_word in PERSONAL_PRONOUNS
        if not new_subject and is_likely_noun_or_pronoun(next_match.group(0)):
            following_words = index.first_after(next_match.end(), 5)
            new_subject = any(is_finite_verb(word) for word in following_words)
        if not new_subject:
            continue
        _add_comma(
            edits,
            text,
            match.start(),
            "comma:i-clause",
            "Запятая перед «и» между частями сложного предложения",
            spans,
        )


def _add_coordinating_conjunctions(
    text: str, spans: list[ProtectedSpan], edits: list[Insertion]
) -> None:
    index = WordIndex(text)
    for match in _WORD_RE.finditer(text):
        lower = match.group(0).lower()
        if lower not in {"но", "а"}:
            continue
        if intersecting_span(match.start(), match.end(), spans):
            continue
        if _is_clause_start(text, match.start()):
            continue
        previous = index.prev(match.start()).lower()
        if previous in {"и", "или", "либо", "ну", "да", "что", "как"}:
            continue
        if lower == "но":
            _add_comma(
                edits,
                text,
                match.start(),
                "comma:no",
                "Запятая перед «но»",
                spans,
            )
            continue
        # «а» as a connective needs a predicate on both sides.
        before_words = index.between(max(0, match.start() - 80), match.start())[-6:]
        after_words = index.first_after(match.end(), 6)
        if has_verb(before_words) and has_verb(after_words):
            _add_comma(
                edits,
                text,
                match.start(),
                "comma:a",
                "Запятая перед «а»",
                spans,
            )


def _add_introductory_words(
    text: str, spans: list[ProtectedSpan], edits: list[Insertion]
) -> None:
    word_index = WordIndex(text)
    for phrase in sorted(_INTRO_PHRASES, key=len, reverse=True):
        regex = _phrase_regex(phrase)
        for match in regex.finditer(text):
            if intersecting_span(match.start(), match.end(), spans):
                continue
            start = match.start()
            end = match.end()
            index_before, char_before = _prev_significant(text, start)
            at_start = index_before < 0 or char_before in ".!?…\n"
            before_only = phrase in _INTRO_BEFORE_ONLY
            # «Конечно же» / «наверное же» take the comma after «же».
            following_match = word_index.next_match(end)
            if (
                phrase in {"конечно", "наверное", "пожалуй"}
                and following_match is not None
                and following_match.group(0).lower() == "же"
            ):
                end = following_match.end()
            index_after, char_after = _next_significant(text, end)
            if at_start:
                if (
                    not before_only
                    and phrase not in _INTRO_START_AFTER_ONLY
                    and char_after
                    and char_after not in ",.!?…;:—–"
                ):
                    edits.append(
                        Insertion(
                            end,
                            ",",
                            f"intro:{phrase}",
                            f"Запятая после вводного «{phrase}»",
                        )
                    )
            else:
                if char_before not in ",—–;:([{«\"":
                    edits.append(
                        Insertion(
                            start,
                            ",",
                            f"intro-before:{phrase}",
                            f"Запятая перед вводным «{phrase}»",
                        )
                    )
                if (
                    not before_only
                    and char_after
                    and char_after not in ",.!?…;:—–)]}»\""
                ):
                    edits.append(
                        Insertion(
                            end,
                            ",",
                            f"intro-after:{phrase}",
                            f"Запятая после вводного «{phrase}»",
                        )
                    )


def _add_greeting_comma(
    text: str, spans: list[ProtectedSpan], edits: list[Insertion]
) -> None:
    for phrase in GREETINGS:
        match = re.match(rf"(?i){re.escape(phrase)}(?![\w-])", text.lstrip())
        if not match:
            continue
        leading = len(text) - len(text.lstrip())
        start = leading + match.start()
        end = leading + match.end()
        if intersecting_span(start, end, spans):
            return
        index, char = _next_significant(text, end)
        if index >= len(text):
            return
        # A bracket, a smiley or a line break after a greeting is not a place
        # for a comma: «Привет)» and «Привет\nкак дела» stay readable.
        if char in ",.!?…;:—–)]}\n\r":
            return
        if char in "«\"'":
            return
        following = WordIndex(text).next_match(end)
        if following is None:
            return
        word = following.group(0)
        lower = word.lower()
        # «Привет всем» and «Привет ещё раз» are greetings, not addresses:
        # the comma is only added before a name or before a new clause.
        if not (
            word[:1].isupper()
            or is_first_name(word)
            or lower in _GREETING_CONTINUATIONS
        ):
            return
        edits.append(
            Insertion(end, ",", "greeting", f"Запятая после «{phrase}»")
        )
        return


def _add_direct_address_comma(
    text: str, spans: list[ProtectedSpan], edits: list[Insertion]
) -> None:
    """«Привет Маша как дела» -> «Привет, Маша, как дела?»."""
    leading = len(text) - len(text.lstrip())
    head = text[leading:]
    greeting_match = None
    for phrase in GREETINGS:
        candidate = re.match(rf"(?i){re.escape(phrase)}(?![\w-])", head)
        if candidate:
            greeting_match = candidate
            break
    if not greeting_match:
        return
    index = WordIndex(text)
    after_greeting = leading + greeting_match.end()
    name_match = index.next_match(after_greeting)
    if not name_match:
        return
    name = name_match.group(0)
    # A lowercase name is only accepted when it is an unambiguous first name;
    # «привет маша» must become «Привет, Маша, ...».
    if not name[:1].isupper() and not is_first_name(name):
        return
    if name.lower() in PERSONAL_PRONOUNS:
        return
    if name.lower() in QUESTION_WORDS or name.lower() in {"как", "что", "это", "вот", "ну"}:
        return
    if name.lower() in _PREPOSITION_WORDS:
        return
    # Must be the same sentence as the greeting: «Привет! Как дела?» is not an
    # address, while «Привет, Маша, как дела?» is.
    between_greeting_and_name = text[after_greeting : name_match.start()]
    if re.search(r"[.!?…]", between_greeting_and_name):
        return
    # An address may consist of several capitalised words: «Привет, Иван
    # Петров, как дела?».  Extend the span over a short run of names.
    name_end = name_match.end()
    cursor = name_end
    words_added = 0
    while words_added < 2:
        following = index.next_match(cursor)
        if following is None:
            break
        gap = text[cursor : following.start()]
        if not gap or gap.strip() or re.search(r"[,.;:!?…\n]", gap):
            break
        word = following.group(0)
        if not word[:1].isupper() or word.lower() in QUESTION_WORDS:
            break
        name_end = following.end()
        cursor = name_end
        words_added += 1
    following = index.next_match(name_end)
    if not following:
        return
    between = text[name_end : following.start()]
    if re.search(r"[,.;:!?…\n]", between):
        return
    if following.group(0)[:1].isupper():
        # «Привет, Иван Петров» at the end of a phrase: nothing to separate.
        return
    if intersecting_span(name_match.start(), name_end, spans):
        return
    edits.append(
        Insertion(
            name_end,
            ",",
            "direct-address",
            "Запятая после обращения",
        )
    )


_THOUGHT_VERB_LEMMAS = {
    "думать",
    "подумать",
    "полагать",
    "надеяться",
    "казаться",
    "показаться",
    "предполагать",
}
_DEMONSTRATIVE_NEXT = {
    "это",
    "то",
    "я",
    "ты",
    "вы",
    "мы",
    "он",
    "она",
    "они",
    "оно",
    "всё",
    "все",
}


def _add_intro_clause_comma(
    text: str, spans: list[ProtectedSpan], edits: list[Insertion]
) -> None:
    """Insert a comma between «я думаю» and a following clause.

    «Я думаю это неправильно» -> «Я думаю, это неправильно».  Restricted to
    unambiguous thought verbs and a clause-starting pronoun/demonstrative.
    """
    index = WordIndex(text)
    for match in _WORD_RE.finditer(text):
        lemma = _lemma(match.group(0))
        if lemma not in _THOUGHT_VERB_LEMMAS:
            continue
        if intersecting_span(match.start(), match.end(), spans):
            continue
        following = index.next_match(match.end())
        if not following:
            continue
        next_word = following.group(0).lower()
        if next_word not in _DEMONSTRATIVE_NEXT:
            continue
        between = text[match.end() : following.start()]
        if re.search(r"[,.;:!?…]", between) or "\n" in between:
            continue
        # «Кажется, дождь» is also valid, but requires a noun and is outside
        # this conservative pronoun-only rule.
        edits.append(
            Insertion(
                following.start(),
                ",",
                "intro-clause",
                "Запятая после вводного предложения",
            )
        )


def _add_homogeneous_noun_commas(
    text: str, spans: list[ProtectedSpan], edits: list[Insertion]
) -> None:
    """«кошка собака и попугай» -> «кошка, собака и попугай»."""
    index = WordIndex(text)
    for i, match in enumerate(index.matches):
        if match.group(0).lower() != "и":
            continue
        if intersecting_span(match.start(), match.end(), spans):
            continue
        next_match = index.next_match(match.end())
        if not next_match or not is_likely_noun_or_pronoun(next_match.group(0)):
            continue
        run: list[re.Match[str]] = []
        j = i - 1
        while j >= 0 and len(run) < 6:
            candidate = index.matches[j]
            if intersecting_span(candidate.start(), candidate.end(), spans):
                break
            if not is_likely_noun_or_pronoun(candidate.group(0)):
                break
            if run:
                gap = text[candidate.end() : run[-1].start()]
                if gap.strip() or re.search(r"[,.;:!?…\n]", gap):
                    break
            run.append(candidate)
            j -= 1
        run.reverse()
        if len(run) < 2:
            continue
        before_gap = text[run[0].start() - 1 : run[0].start()]
        if before_gap and not before_gap.isspace():
            continue
        # No existing commas anywhere in the list; otherwise LT/user punctuation
        # already handles the enumeration.
        gap_text = text[run[0].start() : match.start()]
        if re.search(r"[,.;:!?…\n]", gap_text):
            continue
        for item in run[:-1]:
            edits.append(
                Insertion(
                    item.end(),
                    ",",
                    "homogeneous-nouns",
                    "Запятая между однородными членами",
                )
            )


def _add_question_boundaries(
    text: str, spans: list[ProtectedSpan], edits: list[Insertion]
) -> None:
    index = WordIndex(text)
    for phrase in sorted(QUESTION_PHRASES, key=len, reverse=True):
        regex = _phrase_regex(phrase)
        for match in regex.finditer(text):
            if intersecting_span(match.start(), match.end(), spans):
                continue
            if not _is_clause_start(text, match.start()) and not _already_has_comma(
                text, match.start()
            ):
                # Allow after a greeting comma only; avoid cutting indirect speech.
                before = text[max(0, match.start() - 2) : match.start()]
                if not before.endswith(", "):
                    continue
            next_match = index.next_match(match.end())
            if not next_match:
                continue
            next_word = next_match.group(0)
            if next_word.lower() not in PERSONAL_PRONOUNS:
                continue
            between = text[match.end() : next_match.start()]
            if "\n" in between:
                continue
            # If there is already a question mark, we're done.
            if "?" in text[match.end() : next_match.start()]:
                continue
            edits.append(
                Insertion(
                    match.end(),
                    "?",
                    "question-boundary",
                    "Вопросительный знак после вопроса",
                )
            )


def _add_fronted_clause_comma(
    text: str, spans: list[ProtectedSpan], edits: list[Insertion]
) -> None:
    """Comma after a fronted subordinate clause: «Если ты придёшь, мы пойдём»."""
    stripped_start = 0
    while stripped_start < len(text) and text[stripped_start].isspace():
        stripped_start += 1
    if stripped_start >= len(text):
        return
    prefix = text[stripped_start : stripped_start + 200]
    match = re.match(
        r"(?i)(несмотря\s+на\s+то\s+что|в\s+связи\s+с\s+тем\s+что|"
        r"для\s+того\s+чтобы|с\s+тем\s+чтобы|вместо\s+того\s+чтобы|"
        r"ради\s+того\s+чтобы|до\s+того\s+как|после\s+того\s+как|"
        r"перед\s+тем\s+как|в\s+то\s+время\s+как|"
        r"если|когда|хотя|поскольку|чтобы|так\s+как)\b",
        prefix,
    )
    if not match:
        return
    clause_start = stripped_start
    # Do not touch a clause that already has punctuation before the main clause.
    words = list(_WORD_RE.finditer(text, clause_start, min(len(text), clause_start + 180)))
    first_verb_index = None
    for i, word_match in enumerate(words):
        if is_finite_verb(word_match.group(0)):
            first_verb_index = i
            break
    if first_verb_index is None or len(words) - first_verb_index < 3:
        return
    for i in range(first_verb_index + 1, min(len(words), first_verb_index + 6)):
        word = words[i].group(0)
        if word.lower() not in PERSONAL_PRONOUNS:
            continue
        position = words[i].start()
        segment = text[words[first_verb_index].end() : position]
        if re.search(r"[,.;:!?…]", segment):
            return
        # The pronoun must introduce the main clause.  Requiring a finite verb
        # right after it prevents «Чтобы понять меня» from becoming «Чтобы
        # понять, меня».
        if i + 1 >= len(words) or not is_finite_verb(words[i + 1].group(0)):
            continue
        _add_comma(
            edits,
            text,
            position,
            "fronted-clause",
            "Запятая после придаточной части",
            spans,
        )
        return


def _gate_insertions(
    text: str, edits: list[Insertion], gate
) -> list[Insertion]:
    """Let personal learning withhold insertions the user keeps removing.

    The gate only ever answers for a context (two neighbouring words) and a
    rule; the Russian rules themselves remain the source of every comma.  A
    failure inside the gate must never break punctuation, so it is treated as
    "allowed".
    """
    if not edits:
        return edits
    index = WordIndex(text)
    kept: list[Insertion] = []
    for edit in edits:
        try:
            allowed = gate.allow_punctuation(
                edit.rule, index.prev(edit.position), index.next(edit.position), inserted=edit.text
            )
        except Exception:
            allowed = True
        if allowed:
            kept.append(edit)
    return kept


def apply_punctuation(text: str, gate=None) -> str:
    if not text or not text.strip():
        return text
    # Stage 1: greeting comma.  Later boundaries (address/question) must see it.
    spans = find_protected_spans(text)
    phase_one: list[Insertion] = []
    _add_greeting_comma(text, spans, phase_one)
    if phase_one:
        text = _apply_insertions(text, phase_one)

    # Stage 2: all remaining punctuation rules on the updated text.
    spans = find_protected_spans(text)
    edits: list[Insertion] = []
    _add_direct_address_comma(text, spans, edits)
    _add_multiword_conjunctions(text, spans, edits)
    _add_single_conjunctions(text, spans, edits)
    _add_complement_clauses(text, spans, edits)
    _add_relative_clauses(text, spans, edits)
    _add_kak_clauses(text, spans, edits)
    _add_indirect_questions(text, spans, edits)
    _add_and_clause_comma(text, spans, edits)
    _add_coordinating_conjunctions(text, spans, edits)
    _add_introductory_words(text, spans, edits)
    _add_intro_clause_comma(text, spans, edits)
    _add_homogeneous_noun_commas(text, spans, edits)
    _add_question_boundaries(text, spans, edits)
    _add_fronted_clause_comma(text, spans, edits)
    if gate is not None:
        edits = _gate_insertions(text, edits, gate)
    return _apply_insertions(text, edits)


def capitalize_sentences(text: str) -> str:
    if not text:
        return text
    spans = find_protected_spans(text)
    changes: list[tuple[int, str]] = []

    def _capitalize_at(index: int) -> None:
        if index < 0 or index >= len(text):
            return
        if intersecting_span(index, index + 1, spans):
            return
        char = text[index]
        if not ("а" <= char <= "я" or char == "ё"):
            return
        changes.append((index, char.upper()))

    def _first_letter_from(position: int) -> int:
        """Skip spaces and opening punctuation, return the first letter index."""
        index = position
        while index < len(text) and text[index] in " \t\n\r«\"'([{—–-•*":
            index += 1
        # Numeric list markers: «1. текст», «2) текст».
        marker = re.match(r"\d{1,2}[.)]\s+", text[position:])
        if marker:
            index = position + marker.end()
        return index

    # Beginning of the text.
    start = _first_letter_from(0)
    if start < len(text) and _CYR_FIRST.match(text[start]):
        _capitalize_at(start)

    # New sentences after ., !, ?, … (including closing quotes/brackets).
    for match in re.finditer(r"([.!?…]+)([\"»”')\]]*)([ \t]*\n?[ \t]*)", text):
        punctuation_start, punctuation_end = match.span(1)
        if intersecting_span(punctuation_start, punctuation_end, spans):
            continue
        if match.group(1) == "." and _is_abbreviation_period(text, punctuation_start):
            continue
        index = _first_letter_from(match.end())
        if index >= len(text) or not _CYR_FIRST.match(text[index]):
            continue
        _capitalize_at(index)

    # Every new line starts a sentence unless the previous line continues it
    # with a comma, a colon or a dash.  Items of a plain list that follows a
    # «Список:» intro line stay lowercase.
    lines = text.split("\n")
    offset = 0
    for index, line in enumerate(lines):
        if index:
            previous_line = lines[index - 1].rstrip()
            continues = previous_line.endswith((",", ";", ":", "—", "–", "-", "("))
            list_context = False
            probe = index - 1
            steps = 0
            while probe >= 0 and steps < 6:
                candidate = lines[probe].rstrip()
                if not candidate.strip():
                    break
                if candidate.endswith(":"):
                    list_context = True
                    break
                probe -= 1
                steps += 1
            if not continues and not list_context and line.strip():
                position = offset
                if not intersecting_span(max(0, position - 1), position + 1, spans):
                    start = _first_letter_from(position)
                    if start < len(text) and _CYR_FIRST.match(text[start]):
                        _capitalize_at(start)
        offset += len(line) + 1

    # Direct speech after a colon is a new sentence: «Она сказала: «Привет»».
    for match in re.finditer(r":[ \t]*([«\"])(?=[ \t]*[а-яё])", text):
        index = _first_letter_from(match.end())
        if index < len(text) and _CYR_FIRST.match(text[index]):
            _capitalize_at(index)

    if not changes:
        return text
    result = text
    for index, replacement in sorted(set(changes), reverse=True):
        result = result[:index] + replacement + result[index + 1 :]
    return result


def capitalize_proper_nouns(text: str) -> str:
    """Capitalise unambiguous names that were typed in lowercase.

    Only curated, unambiguous entries are used: «москва», «санкт-петербурге»,
    «россия», «маша».  Words like «вера», «надежда», «курган» or «чили» stay
    untouched because they are also ordinary words.
    """
    if not text:
        return text
    spans = find_protected_spans(text)
    spans = [span for span in spans if span.kind not in {"code", "url", "email", "path"}]
    tokens = [m for m in _WORD_RE.finditer(text)]
    changes: list[tuple[int, int, str]] = []
    skip_until = 0
    for position, match in enumerate(tokens):
        if match.start() < skip_until:
            continue
        word = match.group(0)
        if intersecting_span(match.start(), match.end(), spans):
            continue
        if not word or word[0].isupper() or word.isupper():
            continue
        if not _CYR_FIRST.match(word[0]):
            continue
        # Multi-word toponyms: «нижний новгород» -> «Нижний Новгород».
        matched_multi = False
        for extra in (1, 2):
            if position + extra >= len(tokens):
                continue
            parts = [tokens[position + index].group(0) for index in range(extra + 1)]
            span_start = tokens[position].start()
            span_end = tokens[position + extra].end()
            if intersecting_span(span_start, span_end, spans):
                continue
            gap_ok = all(
                text[tokens[position + index].end() : tokens[position + index + 1].start()].strip() == ""
                for index in range(extra)
            )
            if not gap_ok:
                continue
            candidate = " ".join(part.lower() for part in parts)
            candidate_lemmas = " ".join(lemma_of(part) for part in parts)
            if candidate in _MULTIWORD_PROPER or candidate_lemmas in _MULTIWORD_PROPER:
                changes.append((span_start, span_end, " ".join(part.capitalize() for part in parts)))
                skip_until = span_end
                matched_multi = True
                break
        if matched_multi:
            continue
        lower = word.lower()
        if lower in _MULTIWORD_PROPER:
            continue
        lemma = lemma_of(word)
        if not should_capitalize(lemma) and not should_capitalize(lower):
            continue
        if "-" in word:
            replacement = "-".join(
                part[:1].upper() + part[1:] if part else part
                for part in word.split("-")
            )
        else:
            replacement = word[:1].upper() + word[1:]
        if replacement != word:
            changes.append((match.start(), match.end(), replacement))
    if not changes:
        return text
    result = text
    for start, end, replacement in sorted(changes, reverse=True):
        result = result[:start] + replacement + result[end:]
    return result


_MULTIWORD_PROPER: frozenset[str] = frozenset(
    name for name in (*CITIES, *COUNTRIES) if " " in name
)


_ABBREVIATION_CONTINUATIONS = frozenset(
    {"и", "а", "но", "или", "либо", "то", "же", "ещё", "еще", "также"}
)


def _is_abbreviation_period(text: str, period_index: int) -> bool:
    # Ellipsis is a sentence boundary, not an abbreviation.
    if period_index >= 2 and text[period_index - 1 : period_index + 1] == "..":
        return False
    preceding = text[max(0, period_index - 14) : period_index + 1]
    match = re.search(r"([А-Яа-яЁёA-Za-z]+)\.$", preceding)
    if not match:
        return False
    word = match.group(1)
    # «И. И. Иванов», «т. е.», «г. Москва»: one or two letters before a dot are
    # initials or a short abbreviation, never a finished sentence.
    if len(word) <= 2:
        # «…и т.д. Потом позвони»: the abbreviation closes the sentence.  Only
        # «т.д.»/«т.п.»/«т.е.» are ambiguous, and a following conjunction («и
        # т.д. и т.п.») tells us the sentence continues.
        tail = text[max(0, period_index - 3) : period_index]
        if re.fullmatch(r"[тТ]\.\s*[дпДП]", tail):
            following = re.match(r"[ \t]+([А-Яа-яЁёA-Za-z]+)", text[period_index + 1 :])
            if following and following.group(1).lower() not in _ABBREVIATION_CONTINUATIONS:
                return False
        return True
    return is_abbreviation(word)


def _last_sentence(text: str) -> str:
    start = 0
    for match in re.finditer(r"[.!?…]+", text):
        start = match.end()
    return text[start:].strip()


def _word_count(text: str) -> int:
    return len(_WORD_RE.findall(text))


def ensure_final_punctuation(text: str, protected_kinds: set[str] | None = None) -> str:
    if not text or not text.strip():
        return text
    end = len(text)
    while end > 0 and text[end - 1].isspace():
        end -= 1
    if end == 0:
        return text
    last = text[end - 1]
    if last in ".!?…;:—–-":
        return text
    if last in "\"'»”)]}":
        return text
    spans = find_protected_spans(text)
    if spans:
        span = intersecting_span(end - 1, end, spans)
        if span and span.kind in {"url", "email", "path", "code", "emoji", "markdown-link"}:
            return text
        if span and span.end == end and span.kind in {"url", "email", "path"}:
            return text
    words = _WORD_RE.findall(text)
    if len(words) < 2:
        return text
    sentence = _last_sentence(text)
    first_words = [w.lower() for w in _WORD_RE.findall(sentence)[:3]]
    question = False
    if first_words:
        first = first_words[0]
        if first in QUESTION_WORDS and not (
            first == "как"
            and len(first_words) > 1
            and first_words[1]
            in {
                "известно",
                "правило",
                "обычно",
                "всегда",
                "минимум",
                "максимум",
                "будто",
                "бы",
                "словно",
                "раз",
                "следует",
                "нибудь",
                "никак",
            }
        ):
            question = True
        # «Когда я был маленький, я любил рисовать» is a statement with a
        # fronted subordinate clause, not a question.
        if first == "когда" and "," in sentence:
            question = False
        if first == "кто" and len(first_words) > 1 and first_words[1] == "то":
            question = False
        if first == "что" and len(first_words) > 1 and first_words[1] in {
            "касается",
            "же",
            "бы",
            "нибудь",
        }:
            question = False
        if first == "когда" and len(first_words) > 1 and first_words[1] in {
            "бы",
            "нибудь",
        }:
            question = False
        if any(word in {"ли", "ль"} for word in first_words[1:]):
            question = True
        lowered = sentence.lower()
        phrase_match = next(
            (phrase for phrase in QUESTION_PHRASES if re.search(rf"(?<![\w-]){re.escape(phrase)}(?![\w-])", lowered)),
            None,
        )
        if phrase_match:
            match = re.search(
                rf"(?<![\w-]){re.escape(phrase_match)}(?![\w-])", lowered
            )
            if match:
                before = lowered[: match.start()].strip().split()
                previous = before[-1] if before else ""
                if previous not in {"не", "знаю", "понимаю"} and _lemma(previous) not in _INDIRECT_QUESTION_LEMMAS:
                    question = True
    return text[:end] + ("?" if question else ".") + text[end:]
