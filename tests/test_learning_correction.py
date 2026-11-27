"""The learning layer must change real corrections — and must not spoil them.

These tests run the actual correction engine with a real (temporary) learning
base behind its gate.  They are the proof of the requirement "не ограничивайся
созданием базы данных: самообучение должно реально влиять на будущие
результаты исправления".
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from urc.correction.engine import RussianCorrectionEngine
from urc.learning import LearningService
from urc.models import Change, CorrectionOptions

from corpus_utils import load_corpus

CORPUS = load_corpus()


@pytest.fixture()
def service(tmp_path):
    service = LearningService(tmp_path / "learning.sqlite3")
    assert service.open()
    yield service
    service.close()


def gated(service) -> RussianCorrectionEngine:
    return RussianCorrectionEngine(None, service.gate)


def apply(service, original, corrected, changes=(), token=""):
    return service.note_applied(
        original=original,
        corrected=corrected,
        changes=list(changes),
        scope="field",
        undo_token=token,
    )


def comma_change(position: int) -> Change:
    return Change(kind="punctuation", start=position, end=position, original="", replacement=",")


# ------------------------------------------------------------- пунктуация
def test_comma_veto_reaches_the_engine(service):
    text = "Я думаю это правильно"
    corrected = "Я думаю, это правильно."
    plain = RussianCorrectionEngine(None)
    assert plain.correct(text, CorrectionOptions()).corrected == corrected
    assert gated(service).correct(text, CorrectionOptions()).corrected == corrected

    for token in ("a", "b", "c"):
        apply(service, text, corrected, [comma_change(7)], token)
        service.note_undo(token)

    assert gated(service).correct(text, CorrectionOptions()).corrected == "Я думаю это правильно."
    # An unrelated construction keeps its comma: the veto is contextual.
    assert (
        gated(service).correct("Он сказал что придет", CorrectionOptions()).corrected
        == "Он сказал, что придет."
    )


def test_comma_is_restored_after_the_user_adds_it(service):
    """A comma the user adds where our rules also wanted one lifts the veto."""
    text = "Я думаю это правильно"
    corrected = "Я думаю, это правильно."
    for token in ("a", "b", "c"):
        apply(service, text, corrected, [comma_change(7)], token)
        service.note_undo(token)
    assert gated(service).correct(text, CorrectionOptions()).corrected == "Я думаю это правильно."
    for _ in range(3):
        apply(service, "Я думаю это правильно", "Я думаю это правильно.")
        service.observe_capture(selection=corrected, full=corrected)
    assert gated(service).correct(text, CorrectionOptions()).corrected == corrected


# -------------------------------------------------------- орфография и стиль
def test_curated_typo_yields_to_three_undos(service):
    text = "Он зделал уроки"
    corrected = "Он сделал уроки."
    change = Change(kind="spelling", start=3, end=9, original="зделал", replacement="сделал")
    assert gated(service).correct(text, CorrectionOptions()).corrected == corrected
    for token in ("a", "b", "c"):
        apply(service, text, corrected, [change], token)
        service.note_undo(token)
    assert gated(service).correct(text, CorrectionOptions()).corrected == "Он зделал уроки."
    # Another form of the same verb is a different pair and stays repaired.
    assert (
        "сделала" in gated(service).correct("Она зделала уроки", CorrectionOptions()).corrected
    )


def test_learned_mapping_reaches_the_engine(service):
    change = Change(kind="spelling", start=4, end=11, original="канфета", replacement="конфетка")
    for _ in range(3):
        apply(service, "Дай канфета", "Дай конфетка", [change])
        service.observe_capture(selection="Дай конфета", full="Дай конфета")
    assert service.gate.mapping_for("канфета") == "конфета"
    result = gated(service).correct("Дай канфета", CorrectionOptions()).corrected
    assert "конфета" in result
    assert "канфета" not in result


def test_dash_style_is_learned_from_repeated_undos(service):
    text = "Это - тире"
    corrected = "Это — тире."
    change = Change(kind="punctuation", start=3, end=5, original=" -", replacement=" —")
    assert gated(service).correct(text, CorrectionOptions()).corrected == corrected
    for token in ("a", "b", "c"):
        apply(service, text, corrected, [change], token)
        service.note_undo(token)
    assert service.gate.dash_style() == "hyphen"
    assert gated(service).correct(text, CorrectionOptions()).corrected == "Это - тире."


def test_colloquial_text_is_preserved(service):
    """The engine keeps informal wording, and learning never makes it formal."""
    engine = gated(service)
    for _ in range(3):
        apply(service, "щас приду", "Щас приду.")
        service.observe_capture(selection="Щас приду.", full="Щас приду.")
    for source, expected in (
        ("щас приду", "Щас приду."),
        ("чё делаешь", "Чё делаешь."),
        ("спс большое", "Спс большое."),
        ("сорян, забыл", "Сорян, забыл."),
    ):
        assert engine.correct(source, CorrectionOptions()).corrected == expected


# ------------------------------------------------- общая грамотность цела
def test_learning_never_breaks_the_rules_corpus(tmp_path):
    """Below-threshold noise must not change a single built-in rule result."""
    service = LearningService(tmp_path / "learning.sqlite3")
    service.open()
    for index in range(200):
        service.model.note_word(f"слово{index}", exposure=2)
        service.model.note_rule("comma", f"after:слово{index}", negative=1.0)
        service.model.note_rule("spelling_pair", f"слово{index}→слово", negative=1.0)
        service.model.note_rule("grammar", f"слово{index}→слово2", negative=1.0)
    service.model.note_word("думаю", exposure=3)
    for _ in range(5):
        service.model.note_rule("comma", "after:например|before:это", negative=1.0)

    plain = RussianCorrectionEngine(None)
    learned = RussianCorrectionEngine(None, service.gate)
    checked = 0
    for case in CORPUS:
        if case["engine"] != "rules":
            continue
        expected = plain.correct(case["input"], CorrectionOptions()).corrected
        actual = learned.correct(case["input"], CorrectionOptions()).corrected
        assert actual == expected, f"[{case['category']}] {case['id']}"
        checked += 1
    assert checked >= 200
    service.close()


def test_learning_does_not_touch_other_words_in_the_same_sentence(service):
    text = "Он зделал уроки и купил хлеб молоко и сыр"
    corrected = "Он сделал уроки и купил хлеб, молоко и сыр."
    change = Change(kind="spelling", start=3, end=9, original="зделал", replacement="сделал")
    for token in ("a", "b", "c"):
        apply(service, text, corrected, [change], token)
        service.note_undo(token)
    result = gated(service).correct(text, CorrectionOptions()).corrected
    assert "зделал" in result
    assert "хлеб, молоко и сыр" in result
