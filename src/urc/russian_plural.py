"""Small Russian pluralisation helpers for UI strings."""
from __future__ import annotations


def ru_plural(number: int, one: str, few: str, many: str) -> str:
    """Pick the Russian noun form for a number.

    >>> ru_plural(1, "исправление", "исправления", "исправлений")
    'исправление'
    >>> ru_plural(3, "исправление", "исправления", "исправлений")
    'исправления'
    >>> ru_plural(11, "исправление", "исправления", "исправлений")
    'исправлений'
    """
    try:
        value = abs(int(number))
    except (TypeError, ValueError):
        return many
    if value % 100 in (11, 12, 13, 14):
        return many
    if value % 10 == 1:
        return one
    if value % 10 in (2, 3, 4):
        return few
    return many


def changes_phrase(number: int) -> str:
    """«1 исправление», «3 исправления», «12 исправлений»."""
    return f"{number} {ru_plural(number, 'исправление', 'исправления', 'исправлений')}"
