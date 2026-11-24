"""Helpers for the Russian language corpus."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

CORPUS_PATH = Path(__file__).resolve().parent / "corpus" / "ru_corpus.json"


def load_corpus(path: Path | None = None) -> list[dict[str, Any]]:
    raw = json.loads((path or CORPUS_PATH).read_text(encoding="utf-8"))
    cases = raw.get("cases")
    if not isinstance(cases, list):
        raise ValueError("Некорректный формат корпуса: нет списка cases")
    for case in cases:
        for key in ("id", "category", "kind", "engine", "input", "expected"):
            if key not in case:
                raise ValueError(f"В кейсе {case.get('id', '?')} нет поля {key}")
        if case["kind"] not in {"fix", "preserve"}:
            raise ValueError(f"Неизвестный kind в кейсе {case['id']}")
        if case["engine"] not in {"rules", "full"}:
            raise ValueError(f"Неизвестный engine в кейсе {case['id']}")
        if "\r" in case["input"]:
            raise ValueError(f"CRLF в кейсе {case['id']}: используйте \\n")
        if case["kind"] == "preserve" and case["input"] != case["expected"]:
            raise ValueError(
                f"Кейс {case['id']} помечен preserve, но ожидание отличается от входа"
            )
        if case["kind"] == "fix" and case["input"] == case["expected"]:
            raise ValueError(
                f"Кейс {case['id']} помечен fix, но ожидание совпадает со входом"
            )
    return cases
