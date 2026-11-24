"""Minimal client for a local LanguageTool HTTP server.

Only localhost is accepted.  No cloud API is ever contacted.
"""
from __future__ import annotations

import http.client
import json
import logging
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger(__name__)


class LanguageToolError(RuntimeError):
    pass


@dataclass
class LTMatch:
    offset: int
    length: int
    message: str
    replacements: list[str]
    rule_id: str
    rule_description: str
    issue_type: str
    category_id: str
    category_name: str
    short_message: str = ""
    context: str = ""

    @property
    def end(self) -> int:
        return self.offset + self.length

    @property
    def primary_replacement(self) -> str | None:
        if not self.replacements:
            return None
        return self.replacements[0]

    def original(self, text: str) -> str:
        return text[self.offset : self.end]


@dataclass
class LTResponse:
    matches: list[LTMatch] = field(default_factory=list)
    language: str = "ru-RU"
    version: str = ""
    warnings: list[str] = field(default_factory=list)


class LanguageToolClient:
    def __init__(self, base_url: str, timeout: float = 12.0) -> None:
        parsed = urllib.parse.urlparse(base_url)
        if parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("LanguageTool client only connects to localhost")
        self.base_url = base_url.rstrip("/")
        self.host = parsed.hostname or "127.0.0.1"
        self.port = parsed.port or 80
        self.timeout = timeout
        self._version = ""

    def health(self) -> bool:
        try:
            connection = http.client.HTTPConnection(
                self.host, self.port, timeout=min(4.0, self.timeout)
            )
            connection.request("GET", "/v2/languages")
            response = connection.getresponse()
            data = response.read()
            connection.close()
            return response.status == 200 and bool(data)
        except (OSError, http.client.HTTPException):
            return False

    def check(self, text: str, language: str = "ru-RU") -> LTResponse:
        if not text:
            return LTResponse(language=language, version=self._version)
        data = urllib.parse.urlencode(
            {
                "language": language,
                "text": text,
                "enabledOnly": "false",
                "level": "picky",
            }
        ).encode("utf-8")
        headers = {
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Accept": "application/json",
            "User-Agent": "UniversalRussianCorrector/1.0 (local, offline)",
        }
        started = time.monotonic()
        try:
            connection = http.client.HTTPConnection(
                self.host, self.port, timeout=self.timeout
            )
            connection.request("POST", "/v2/check", body=data, headers=headers)
            response = connection.getresponse()
            payload = response.read()
            connection.close()
        except (OSError, http.client.HTTPException) as exc:
            raise LanguageToolError(f"Локальный LanguageTool недоступен: {exc}") from exc
        if response.status != 200:
            raise LanguageToolError(
                f"LanguageTool вернул HTTP {response.status}: {payload[:200]!r}"
            )
        try:
            parsed = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LanguageToolError("Некорректный ответ LanguageTool") from exc
        if not isinstance(parsed, dict):
            raise LanguageToolError("Некорректный JSON от LanguageTool")
        self._version = str(parsed.get("software", {}).get("version", self._version))
        matches: list[LTMatch] = []
        for raw in parsed.get("matches", []):
            match = self._parse_match(raw, len(text))
            if match is not None:
                matches.append(match)
        elapsed = time.monotonic() - started
        log.debug(
            "LT check: %d chars, %d matches, %.0f ms",
            len(text),
            len(matches),
            elapsed * 1000,
        )
        warnings = []
        raw_warnings = parsed.get("warnings")
        if isinstance(raw_warnings, dict) and raw_warnings.get("incompleteResults"):
            warnings.append("LanguageTool сообщил о неполной проверке текста.")
        return LTResponse(
            matches=matches,
            language=str(parsed.get("language", {}).get("code", language)),
            version=self._version,
            warnings=warnings,
        )

    @staticmethod
    def _parse_match(raw: Any, text_length: int) -> LTMatch | None:
        if not isinstance(raw, dict):
            return None
        try:
            offset = int(raw.get("offset", -1))
            length = int(raw.get("length", 0))
        except (TypeError, ValueError):
            return None
        if offset < 0 or length < 0 or offset + length > text_length:
            return None
        replacements_raw = raw.get("replacements") or []
        replacements: list[str] = []
        for item in replacements_raw:
            if isinstance(item, dict) and isinstance(item.get("value"), str):
                value = item["value"]
                if value not in replacements:
                    replacements.append(value)
        rule = raw.get("rule") or {}
        category = rule.get("category") or {}
        context = raw.get("context") or {}
        return LTMatch(
            offset=offset,
            length=length,
            message=str(raw.get("message", "")),
            replacements=replacements[:8],
            rule_id=str(rule.get("id", "")),
            rule_description=str(rule.get("description", "")),
            issue_type=str(rule.get("issueType", "")),
            category_id=str(category.get("id", "")),
            category_name=str(category.get("name", "")),
            short_message=str(raw.get("shortMessage", "")),
            context=str(context.get("text", "")),
        )

    @property
    def version(self) -> str:
        return self._version
