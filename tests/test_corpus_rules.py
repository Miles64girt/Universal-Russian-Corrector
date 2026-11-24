"""Corpus integrity checks that never need LanguageTool.

Validates the JSON shape, category coverage and the size of the test set,
then runs every case whose expectation is produced by the built-in rules.
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from urc.correction.engine import RussianCorrectionEngine
from urc.models import CorrectionOptions

from corpus_utils import load_corpus

CORPUS = load_corpus()

REQUIRED_CATEGORIES = {
    "simple_sentence",
    "complex_sentence",
    "spelling",
    "grammar",
    "endings",
    "missing_letters",
    "extra_letters",
    "swapped_letters",
    "comma",
    "period",
    "dash",
    "colon",
    "spaces",
    "brackets",
    "quotes",
    "capitals",
    "colloquial",
    "technical",
    "english_words",
    "proper_names",
    "protected_fragments",
    "multiline",
    "abbreviations",
    "question",
    "no_change",
}


def test_corpus_has_enough_cases():
    assert len(CORPUS) >= 200, f"в корпусе только {len(CORPUS)} предложений"


def test_corpus_covers_all_categories():
    present = {case["category"] for case in CORPUS}
    missing = REQUIRED_CATEGORIES - present
    assert not missing, f"нет категорий: {sorted(missing)}"


def test_corpus_ids_are_unique():
    ids = [case["id"] for case in CORPUS]
    duplicates = [key for key, count in Counter(ids).items() if count > 1]
    assert not duplicates, f"повторяющиеся id: {duplicates}"


@pytest.fixture(scope="module")
def rules_engine():
    return RussianCorrectionEngine(None)


@pytest.mark.parametrize(
    "case",
    [case for case in CORPUS if case["engine"] == "rules"],
    ids=[case["id"] for case in CORPUS if case["engine"] == "rules"],
)
def test_builtin_rules_case(rules_engine, case):
    result = rules_engine.correct(case["input"], CorrectionOptions())
    assert result.error is None
    assert result.corrected == case["expected"], (
        f"[{case['category']}] {case['id']}: {case['input']!r} -> {result.corrected!r}, "
        f"ожидалось {case['expected']!r}"
    )
