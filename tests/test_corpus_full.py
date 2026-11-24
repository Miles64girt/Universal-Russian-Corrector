"""Full Russian language corpus, checked with the bundled LanguageTool.

Runs every case (rules + dictionary).  Skipped automatically when the local
LanguageTool/JRE resources are not available; ``test_corpus_rules.py`` still
covers the built-in rule layer in that situation.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from urc.correction.engine import RussianCorrectionEngine
from urc.correction.lt_client import LanguageToolClient
from urc.models import CorrectionOptions

from corpus_utils import load_corpus

CORPUS = load_corpus()


@pytest.fixture(scope="module")
def engine(lt_url):
    return RussianCorrectionEngine(LanguageToolClient(lt_url))


@pytest.mark.parametrize(
    "case", CORPUS, ids=[case["id"] for case in CORPUS]
)
def test_corpus_case(engine, case):
    result = engine.correct(case["input"], CorrectionOptions())
    assert result.error is None
    assert result.corrected == case["expected"], (
        f"[{case['category']}] {case['id']}: {case['input']!r} -> {result.corrected!r}, "
        f"ожидалось {case['expected']!r}"
    )
