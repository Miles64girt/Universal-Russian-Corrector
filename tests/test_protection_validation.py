from __future__ import annotations

from urc.correction.protection import find_protected_spans
from urc.correction.validation import validate_correction


def test_protects_links_numbers_code_emoji_latin():
    text = (
        "Смотри https://example.com/x?q=1, код `a, b`, 12.05.2026, "
        "test@example.com, @user, #тест, 😊, Python."
    )
    spans = find_protected_spans(text)
    kinds = {span.kind for span in spans}
    assert "url" in kinds
    assert "number" in kinds
    assert "email" in kinds
    assert "code" in kinds
    assert "emoji" in kinds
    assert "latin" in kinds
    assert "mention" in kinds
    assert "hashtag" in kinds


def test_url_trailing_punctuation_not_in_span():
    text = "Открой https://example.com."
    spans = find_protected_spans(text)
    url = next(span for span in spans if span.kind == "url")
    assert text[url.start : url.end] == "https://example.com"


def test_validate_rejects_lost_link_and_number():
    assert not validate_correction(
        "Смотри https://example.com и 42", "Смотри https://evil.example и 42"
    ).ok
    assert not validate_correction("У меня 42 яблока", "У меня много яблок").ok


def test_validate_allows_punctuation_and_case():
    assert validate_correction(
        "привет как дела", "Привет, как дела?"
    ).ok


def test_validate_rejects_removed_lines():
    assert not validate_correction("Первая\nВторая", "Первая Вторая").ok


def test_names_preserved():
    assert validate_correction(
        "Вчера Иван Петров пришёл", "Вчера Иван Петров пришёл."
    ).ok
    assert not validate_correction(
        "Вчера Иван Петров пришёл", "Вчера Иван Петрович пришёл."
    ).ok
