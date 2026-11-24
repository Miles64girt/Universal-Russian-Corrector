from __future__ import annotations

import pytest

from urc.correction.engine import RussianCorrectionEngine
from urc.models import CorrectionOptions


@pytest.fixture(scope="module")
def engine():
    return RussianCorrectionEngine(None)


CASES = [
    (
        "привет как дела я сегодня не приду потому что заболел",
        "Привет, как дела? Я сегодня не приду, потому что заболел.",
    ),
    (
        "Я не знаю что делать но думаю что все будет хорошо",
        "Я не знаю, что делать, но думаю, что все будет хорошо.",
    ),
    (
        "Он пришел домой и увидел что дверь открыта",
        "Он пришел домой и увидел, что дверь открыта.",
    ),
    (
        "Мы пошли в кино хотя было поздно",
        "Мы пошли в кино, хотя было поздно.",
    ),
    (
        "Это очень красивый дом который стоит на берегу",
        "Это очень красивый дом, который стоит на берегу.",
    ),
    (
        "Мне кажется что ты устал",
        "Мне кажется, что ты устал.",
    ),
    (
        "Я сегодня опоздал потому что проспал",
        "Я сегодня опоздал, потому что проспал.",
    ),
    (
        "У меня есть кошка собака и попугай",
        "У меня есть кошка, собака и попугай.",
    ),
    (
        "Он сказал что придет завтра",
        "Он сказал, что придет завтра.",
    ),
    (
        "Если ты придешь мы пойдем гулять",
        "Если ты придешь, мы пойдем гулять.",
    ),
    (
        "Когда я был маленький я любил рисовать",
        "Когда я был маленький, я любил рисовать.",
    ),
    (
        "Мама сказала чтобы я помыл посуду",
        "Мама сказала, чтобы я помыл посуду.",
    ),
    (
        "Это был человек которого я давно знал",
        "Это был человек, которого я давно знал.",
    ),
    (
        "Я думаю это неправильно",
        "Я думаю, это неправильно.",
    ),
    (
        "Привет Маша как дела",
        "Привет, Маша, как дела?",
    ),
    (
        "Он пришёл и мы пошли гулять",
        "Он пришёл, и мы пошли гулять.",
    ),
    (
        "Он пришёл и увидел что дверь открыта",
        "Он пришёл и увидел, что дверь открыта.",
    ),
    (
        "Несмотря на то что было поздно мы пошли гулять",
        "Несмотря на то что было поздно, мы пошли гулять.",
    ),
    (
        "Он пришёл для того чтобы помочь",
        "Он пришёл для того, чтобы помочь.",
    ),
    (
        "Он смотрел как заворожённый",
        "Он смотрел как заворожённый.",
    ),
    (
        "Он сказал мне что придет",
        "Он сказал мне, что придет.",
    ),
    (
        "Конечно же он придёт",
        "Конечно же, он придёт.",
    ),
    (
        "Он конечно же прав",
        "Он, конечно же, прав.",
    ),
    (
        "У меня есть красивая дом",
        "У меня есть красивый дом.",
    ),
    (
        "Она пошёл домой",
        "Она пошла домой.",
    ),
    (
        "Он идут домой",
        "Он идёт домой.",
    ),
    (
        "Красивая дом стоит на берегу",
        "Красивый дом стоит на берегу.",
    ),
    (
        "Привет ,как дела ?",
        "Привет, как дела?",
    ),
    (
        "Он пришёл, , домой",
        "Он пришёл, домой.",
    ),
    (
        "Я купил хлеб молоко и сыр",
        "Я купил хлеб, молоко и сыр.",
    ),
]


@pytest.mark.parametrize("source,expected", CASES)
def test_correction_cases(engine, source, expected):
    result = engine.correct(source, CorrectionOptions())
    assert result.corrected == expected
    assert result.error is None


def test_empty_and_whitespace(engine):
    assert engine.correct("", CorrectionOptions()).corrected == ""
    result = engine.correct("   ", CorrectionOptions())
    assert result.corrected == "   "
    assert not result.changed


def test_english_only_untouched(engine):
    text = "Hello, this is English text."
    result = engine.correct(text, CorrectionOptions())
    assert result.corrected == text
    assert result.warnings


def test_urls_numbers_emoji_names_are_preserved(engine):
    text = (
        "Привет Иван Петров, смотри https://example.com/a?b=1 и пиши на test@example.com. "
        "Встреча 12.05.2026 в 15:30, цена 12 500 ₽. 😊"
    )
    result = engine.correct(text, CorrectionOptions())
    for token in (
        "https://example.com/a?b=1",
        "test@example.com",
        "12.05.2026",
        "15:30",
        "12 500",
        "😊",
        "Иван Петров",
    ):
        assert token in result.corrected


def test_no_self_rewrite_rules(engine):
    text = "Я люблю Python и JavaScript, но не люблю php"
    result = engine.correct(text, CorrectionOptions())
    assert "Python" in result.corrected
    assert "JavaScript" in result.corrected
    assert "php" in result.corrected
    assert result.corrected.endswith(".")


def test_multiline_preserved(engine):
    text = "Первая строка без точки\nвторая строка"
    result = engine.correct(text, CorrectionOptions())
    assert result.corrected.count("\n") == 1


def test_final_question(engine):
    assert engine.correct("как дела", CorrectionOptions()).corrected == "Как дела?"
    assert engine.correct("почему ты опоздал", CorrectionOptions()).corrected == "Почему ты опоздал?"


def test_do_not_question_fronted_when_clause(engine):
    result = engine.correct("когда я был маленький я любил рисовать", CorrectionOptions())
    assert result.corrected.endswith(".")
    assert "?" not in result.corrected


def test_fronted_purpose_does_not_split_chtoby(engine):
    result = engine.correct("Для того чтобы помочь я пришёл", CorrectionOptions())
    assert "того," not in result.corrected
    assert "того чтобы" in result.corrected


def test_options_disable(engine):
    source = "привет как дела"
    result = engine.correct(
        source,
        CorrectionOptions(punctuation=False, capitalize=False, final_punctuation=False),
    )
    assert result.corrected == source


def test_ambiguous_spelling_not_guessed_without_ranker(engine, monkeypatch):
    # Without the frequency list ordinary ambiguity must be declined.
    # (A word from the curated typo list is still repaired: that list is not a
    # statistical guess.)
    import urc.correction.spelling as spelling

    monkeypatch.setattr(spelling, "_SCORES", {})
    monkeypatch.setattr(spelling, "_LOAD_FAILED", True)
    monkeypatch.setattr(spelling, "_INDEX", {})
    assert (
        spelling.choose_spelling(
            "канфета", ["конфета", "конфетка", "конфеты"]
        )
        is None
    )


def test_spelling_ranker_context():
    from urc.correction.spelling import choose_spelling

    assert choose_spelling(
        "дила", ["дело", "дела", "делу", "сила"], previous_word="как"
    ) == "дела"
    assert choose_spelling("зделал", ["делал", "сделал", "уделал"], previous_word="я") == "сделал"
    # Standalone lowercase input stays lowercase here; sentence capitalisation
    # is applied later by the punctuation/capitalisation stage.
    assert choose_spelling(
        "превет", ["Привет", "Привить", "Принять", "Править"]
    ) == "привет"


LONG_TEXT = "привет как дела " * 1800


def test_large_text_does_not_crash(engine):
    result = engine.correct(LONG_TEXT, CorrectionOptions(max_chars=60_000))
    assert result.error is None
    assert result.corrected
    assert len(result.corrected) < 60_000


def test_too_long_returns_original(engine):
    text = "а" * 100
    result = engine.correct(text, CorrectionOptions(max_chars=50))
    assert result.corrected == text
    assert result.error
