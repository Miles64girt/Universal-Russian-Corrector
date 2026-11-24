"""Regression tests for defects found during the audit.

Every test here documents a real false positive or missed rule that was fixed;
none of them needs the LanguageTool server.
"""
from __future__ import annotations

import pytest

from urc.correction import lexicon
from urc.correction.engine import RussianCorrectionEngine
from urc.correction.punctuation import (
    capitalize_proper_nouns,
    capitalize_sentences,
)
from urc.correction.typography import fix_typography
from urc.models import CorrectionOptions


@pytest.fixture(scope="module")
def engine():
    return RussianCorrectionEngine(None)


def correct(engine, text: str, **options) -> str:
    return engine.correct(text, CorrectionOptions(**options)).corrected


def test_no_comma_after_preposition_before_relative_pronoun(engine):
    # pymorphy knows «в» as an abbreviation of «век»; that must never make it a
    # noun for the «который» rule.
    text = "Это очень длинное предложение, в котором есть запятые."
    assert correct(engine, text) == text


def test_no_comma_inside_smiley_after_greeting(engine):
    assert correct(engine, "привет) как ты?") == "Привет) как ты?"


def test_no_greeting_comma_before_plain_continuation(engine):
    assert correct(engine, "Привет всем") == "Привет всем."
    assert correct(engine, "Привет ещё раз") == "Привет ещё раз."


def test_greeting_comma_before_address(engine):
    assert correct(engine, "привет маша") == "Привет, Маша."


def test_abbreviation_period_does_not_capitalise_next_word(engine):
    assert correct(engine, "См. рис. 5 и стр. 12") == "См. рис. 5 и стр. 12."


def test_abbreviation_td_ends_sentence(engine):
    assert (
        correct(engine, "Купи хлеб, молоко и т.д. потом позвони")
        == "Купи хлеб, молоко и т.д. Потом позвони."
    )


def test_effective_abbreviation_does_not_start_sentence():
    assert capitalize_sentences("Это т.е. не важно.") == "Это т.е. не важно."


def test_newlines_start_sentences_but_not_list_items(engine):
    assert correct(engine, "Первая строка\nвторая строка") == "Первая строка\nВторая строка."
    assert correct(engine, "Список:\nхлеб\nмолоко") == "Список:\nхлеб\nмолоко."


def test_direct_speech_after_colon_is_capitalised(engine):
    assert correct(engine, "Она спросила: «ты придёшь?»") == "Она спросила: «Ты придёшь?»"


def test_adjective_agreement_respects_animacy(engine):
    assert correct(engine, "Мы видели красивый машину") == "Мы видели красивую машину."
    assert correct(engine, "Мы видели красивый дом") == "Мы видели красивый дом."


def test_no_agreement_repair_for_abbreviation_nouns(engine):
    # «спс» is parsed as an uninflected abbreviation; it must not trigger an
    # adjective agreement "fix".
    assert correct(engine, "спс большое") == "Спс большое."


def test_proper_noun_capitalisation():
    assert capitalize_proper_nouns("я живу в москве") == "я живу в Москве"
    assert capitalize_proper_nouns("мы были в нижнем новгороде") == "мы были в Нижнем Новгороде"
    assert capitalize_proper_nouns("он вернулся из германии") == "он вернулся из Германии"


def test_ambiguous_words_are_not_capitalised():
    # «вера», «надежда», «курган», «чили», «перу» are ordinary words too.
    for text in ("у меня есть вера", "последняя надежда", "высокий курган", "перец чили", "по перу"):
        assert capitalize_proper_nouns(text) == text


def test_straight_quotes_do_not_lose_spaces():
    text = 'Он сказал "hello" и улыбнулся.'
    assert fix_typography(text) == text


def test_indentation_is_preserved(engine):
    assert correct(engine, "   Текст с отступом") == "   Текст с отступом."


def test_slang_and_informal_words_survive(engine):
    for source, expected in (
        ("щас приду", "Щас приду."),
        ("чё делаешь", "Чё делаешь."),
        ("спс большое", "Спс большое."),
        ("норм всё ок", "Норм всё ок."),
        ("сорян, забыл", "Сорян, забыл."),
    ):
        assert correct(engine, source) == expected


def test_percent_space_is_normalised_once(engine):
    assert correct(engine, "Это 5 % скидка") == "Это 5% скидка."


def test_hyphen_between_words_becomes_dash(engine):
    assert correct(engine, "Это тире - вот так") == "Это тире — вот так."
    assert correct(engine, "Цены выросли на 5-10 процентов") == "Цены выросли на 5-10 процентов."


def test_known_typos_are_applied_without_languagetool(engine):
    assert correct(engine, "Он зделал уроки") == "Он сделал уроки."
    assert correct(engine, "Он пришл домой") == "Он пришёл домой."
    assert correct(engine, "Я незнаю что делать") == "Я не знаю, что делать."


def test_lexicon_values_are_clean():
    for wrong, right in lexicon.KNOWN_TYPOS.items():
        assert wrong == wrong.lower(), wrong
        assert right == right.lower(), right
        assert wrong != right, wrong
        assert all(ch.isalpha() or ch in " -" for ch in right), right


def test_protected_words_are_not_marked_as_typos():
    overlap = set(lexicon.KNOWN_TYPOS) & lexicon.PROTECTED_WORDS
    assert not overlap, f"слова одновременно опечатки и защищённые: {overlap}"


def test_options_disable_punctuation_only(engine):
    source = "привет как дела"
    result = engine.correct(
        source,
        CorrectionOptions(
            punctuation=False,
            capitalize=False,
            final_punctuation=False,
            typography=False,
        ),
    )
    assert result.corrected == source
