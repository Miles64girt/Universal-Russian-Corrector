from __future__ import annotations

import pytest

from urc.correction.engine import RussianCorrectionEngine
from urc.correction.lt_client import LanguageToolClient


pytestmark = pytest.mark.integration


def test_lt_client(lt_url):
    client = LanguageToolClient(lt_url)
    response = client.check("превет как дила")
    assert response.matches


def test_engine_with_local_lt(lt_url):
    engine = RussianCorrectionEngine(LanguageToolClient(lt_url))
    result = engine.correct("превет как дила")
    assert "Привет" in result.corrected
    assert "дела" in result.corrected


def test_lt_corrects_common_grammar(lt_url):
    engine = RussianCorrectionEngine(LanguageToolClient(lt_url))
    assert "в течение" in engine.correct("В течении дня я работал").corrected.casefold()
    assert "их дом" in engine.correct("Это ихний дом").corrected
    assert "сделал" in engine.correct("Я зделал домашнее задание").corrected


def test_lt_preserves_names_and_links(lt_url):
    engine = RussianCorrectionEngine(LanguageToolClient(lt_url))
    source = "Иван Петров открыл https://example.com и написал 42"
    result = engine.correct(source)
    assert "Иван Петров" in result.corrected
    assert "https://example.com" in result.corrected
    assert "42" in result.corrected
