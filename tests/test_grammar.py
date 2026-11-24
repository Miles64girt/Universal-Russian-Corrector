from __future__ import annotations

import pytest

from urc.correction.grammar import fix_grammar


@pytest.mark.parametrize(
    "source,expected",
    [
        ("У меня есть красивая дом", "У меня есть красивый дом"),
        ("Красивая дом стоит на берегу", "Красивый дом стоит на берегу"),
        ("Она пошёл домой", "Она пошла домой"),
        ("Они пошёл в кино", "Они пошли в кино"),
        ("Я идёшь домой", "Я иду домой"),
        ("Ты идёт в школу", "Ты идёшь в школу"),
        ("Он идут домой", "Он идёт домой"),
        ("Мы пошёл в кино", "Мы пошли в кино"),
    ],
)
def test_agreement_fixes(source, expected):
    assert fix_grammar(source) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Как ваши дела",
        "Красная площадь",
        "Красивая девушка",
        "У меня красивый дом",
        "Он сказал что придет",
        "В Москве красивые дома",
    ],
)
def test_agreement_does_not_touch_valid_text(text):
    assert fix_grammar(text) == text
