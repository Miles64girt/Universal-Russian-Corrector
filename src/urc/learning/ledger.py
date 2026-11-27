"""Session ledger: what a correction changed, and what became of it.

The ledger is the only place that touches the user's text for learning, and it
does so in memory only.  It answers a single question: for every change the
corrector made, was it kept, undone, or replaced by something else?

Three honest signals come out of it:

* **reverted** — an explicit undo, or the user put the original word back;
* **kept** — the change survived to the next observation;
* **edited** — the user replaced the suggestion with a third variant, which is
  only trusted after it repeats (see :mod:`urc.learning.service`).

Anything the matcher cannot line up (the user rewrote the field, the text is
much longer or shorter) is reported as unreliable and learned from nowhere.  A
missed lesson is always better than a wrong one.
"""
from __future__ import annotations

import bisect
import difflib
import re
import time
import uuid
from dataclasses import dataclass, field

from ..models import Change
from .context import (
    context_chain,
    fragment,
    key_word,
    punctuation_keys,
    word_matches,
)

MAX_EVENTS = 120
MAX_ADDED = 8
MAX_DIFF_CHARS = 8000
SIMILARITY_FLOOR = 0.55
OPERATION_TTL = 900.0

_WORD_CHARS = set("abcdefghijklmnopqrstuvwxyzабвгдеёжзийклмнопрстуфхцчшщъыьэюя -’'")


class _WordIndex:
    """Word boundaries of one text, reused for every event of that text."""

    __slots__ = ("matches", "starts")

    def __init__(self, text: str) -> None:
        self.matches = word_matches(text)
        self.starts = [match.start() for match in self.matches]

    def around(self, start: int, end: int) -> tuple[str, str]:
        before = bisect.bisect_left(self.starts, start) - 1
        after = bisect.bisect_left(self.starts, end)
        left = self.matches[before].group(0) if before >= 0 else ""
        right = self.matches[after].group(0) if after < len(self.matches) else ""
        return left, right


@dataclass(frozen=True)
class ChangeEvent:
    """One change the corrector made, with the context needed to learn it."""

    kind: str  # "word" | "case" | "grammar" | "comma" | "dash"
    key: str
    src: str
    dst: str
    left: str = ""
    right: str = ""
    coarse: tuple[str, ...] = ()
    at: int = 0
    length: int = 0

    @property
    def context(self) -> str:
        chain = context_chain(self.left, self.right)
        return chain[0] if chain else ""


@dataclass
class Operation:
    """A correction whose outcome is not known yet."""

    op_id: str
    scope: str
    text: str
    events: list[ChangeEvent] = field(default_factory=list)
    undo_token: str = ""
    accept_recorded: bool = False
    created_at: float = field(default_factory=time.monotonic)

    @property
    def expired(self) -> bool:
        return time.monotonic() - self.created_at > OPERATION_TTL

    @property
    def comparable(self) -> bool:
        return bool(self.text)


@dataclass
class Observation:
    kept: list[ChangeEvent] = field(default_factory=list)
    reverted: list[ChangeEvent] = field(default_factory=list)
    edited: list[tuple[ChangeEvent, str]] = field(default_factory=list)
    added: list[ChangeEvent] = field(default_factory=list)
    reliable: bool = True
    similarity: float = 0.0


def new_operation(
    *, corrected: str, changes: list[Change], scope: str, undo_token: str = ""
) -> Operation:
    """Snapshot a fresh correction; only bounded fragments are kept."""
    text = corrected or ""
    return Operation(
        op_id=uuid.uuid4().hex,
        scope=scope or "field",
        text=text if len(text) <= MAX_DIFF_CHARS else "",
        events=build_events(text, changes),
        undo_token=undo_token,
    )


def _is_wordy(value: str) -> bool:
    stripped = (value or "").strip()
    if not stripped or len(stripped) > 40:
        return False
    return all(char.lower() in _WORD_CHARS for char in stripped)


def build_events(corrected: str, changes: list[Change]) -> list[ChangeEvent]:
    """Turn the engine's diff into learnable events.

    Positions are translated into the corrected text, because that is the text
    the user sees and edits; the context words are read from there as well, so
    the key built here is identical to the key the gate uses before inserting a
    comma.
    """
    events: list[ChangeEvent] = []
    if not changes or not corrected:
        return events
    index = _WordIndex(corrected)
    delta = 0
    for change in sorted(changes, key=lambda item: item.start):
        correct_start = change.start + delta
        kind = (change.kind or "").lower()
        source = change.original or ""
        target = change.replacement or ""
        delta += len(target) - len(source)
        if source == target:
            continue
        if kind == "punctuation":
            events.extend(_punctuation_events(corrected, index, correct_start, source, target))
        elif kind == "casing":
            key = key_word(source)
            if len(key) >= 2 and _is_wordy(source) and _is_wordy(target):
                left, right = index.around(correct_start, correct_start + len(target))
                events.append(
                    ChangeEvent(
                        kind="case",
                        key=key,
                        src=fragment(source),
                        dst=fragment(target),
                        left=left,
                        right=right,
                        at=correct_start,
                        length=len(target),
                    )
                )
        elif kind in {"spelling", "grammar"}:
            if not source or not target:
                continue
            left, right = index.around(correct_start, correct_start + len(target))
            if kind == "grammar":
                event_kind = "grammar"
                key = f"{key_word(source)}→{key_word(target)}"
            else:
                event_kind = "word"
                key = key_word(source)
                if not _is_wordy(source) or not _is_wordy(target):
                    continue
            events.append(
                ChangeEvent(
                    kind=event_kind,
                    key=key,
                    src=fragment(source),
                    dst=fragment(target),
                    left=left,
                    right=right,
                    at=correct_start,
                    length=len(target),
                )
            )
        if len(events) >= MAX_EVENTS:
            break
    return events[:MAX_EVENTS]


def _punctuation_events(
    corrected: str, index: _WordIndex, correct_start: int, source: str, target: str
) -> list[ChangeEvent]:
    events: list[ChangeEvent] = []
    added_commas = target.count(",") - source.count(",")
    if added_commas > 0:
        seen = 0
        for offset, char in enumerate(target):
            if char != ",":
                continue
            seen += 1
            if seen > 3:
                break
            position = correct_start + offset
            left, right = index.around(position, position + 1)
            specific, coarse = punctuation_keys(left, right)
            events.append(
                ChangeEvent(
                    kind="comma",
                    key=specific,
                    src="",
                    dst=",",
                    left=left,
                    right=right,
                    coarse=coarse,
                    at=position,
                    length=1,
                )
            )
    for mark in ("—", "–"):
        if mark in target and mark not in source:
            offset = target.index(mark)
            position = correct_start + offset
            left, right = index.around(position, position + 1)
            specific, coarse = punctuation_keys(left, right)
            events.append(
                ChangeEvent(
                    kind="dash",
                    key=specific,
                    src="",
                    dst=mark,
                    left=left,
                    right=right,
                    coarse=coarse,
                    at=position,
                    length=1,
                )
            )
            break
    return events


def _covering(opcodes: list[tuple], starts: list[int], position: int) -> tuple:
    index = bisect.bisect_right(starts, position) - 1
    if index < 0:
        index = 0
    item = opcodes[index]
    if position >= item[2] and index + 1 < len(opcodes):
        item = opcodes[index + 1]
    return item


_TOKEN_RADIUS = 48


def _token_present(text: str, token: str, position: int, *, radius: int = _TOKEN_RADIUS) -> bool:
    """Does ``token`` still occur near ``position`` (whole words only)?"""
    token = (token or "").strip()
    if not token:
        return False
    start = max(0, position - radius)
    end = min(len(text), position + len(token) + radius)
    window = text[start:end]
    if " " not in token:
        return (
            re.search(rf"(?<![\w-]){re.escape(token)}(?![\w-])", window, re.IGNORECASE)
            is not None
        )
    return token.lower() in window.lower()


def _token_near(text: str, position: int, *, radius: int = _TOKEN_RADIUS) -> str:
    """The word the user left at ``position`` — the final variant for learning."""
    start = max(0, position - 4)
    end = min(len(text), position + radius)
    matches = word_matches(text[start:end])
    if not matches:
        return ""
    nearest = min(matches, key=lambda match: abs((start + match.start()) - position))
    return nearest.group(0)


def observe(operation: Operation, current: str) -> Observation:
    """Compare the text now present in the field with what we wrote."""
    observation = Observation()
    base = operation.text or ""
    text = current or ""
    if not base or not text:
        observation.reliable = False
        return observation
    if base == text:
        observation.similarity = 1.0
        observation.kept = list(operation.events)
        return observation
    if len(text) > 3 * len(base) + 80 or len(base) > 3 * len(text) + 80:
        observation.reliable = False
        return observation
    matcher = difflib.SequenceMatcher(None, base, text, autojunk=False)
    if matcher.real_quick_ratio() < SIMILARITY_FLOOR or matcher.quick_ratio() < SIMILARITY_FLOOR:
        observation.reliable = False
        return observation
    ratio = matcher.ratio()
    observation.similarity = ratio
    if ratio < SIMILARITY_FLOOR:
        observation.reliable = False
        return observation
    opcodes = matcher.get_opcodes()
    starts = [item[0] for item in opcodes]
    for event in operation.events:
        if event.kind in {"comma", "dash"}:
            tag, i1, i2, j1, j2 = _covering(opcodes, starts, event.at)
            if tag == "equal":
                observation.kept.append(event)
                continue
            mark = "," if event.kind == "comma" else event.dst
            before = base[i1:i2].count(mark)
            after = text[j1:j2].count(mark)
            if after > before:
                observation.kept.append(event)
            elif after < before:
                observation.reverted.append(event)
            continue
        # A word change is judged by the word itself, not by the diff opcode:
        # the matcher may fuse the changed word with untouched neighbours.
        if event.kind == "case":
            if _token_present(text, event.dst, event.at) and not _token_present(
                text, event.src, event.at
            ):
                observation.kept.append(event)
            elif _token_present(text, event.src, event.at):
                observation.reverted.append(event)
            else:
                final = _token_near(text, event.at)
                if final:
                    observation.edited.append((event, fragment(final)))
                else:
                    observation.reverted.append(event)
            continue
        if _token_present(text, event.dst, event.at) and not _token_present(
            text, event.src, event.at
        ):
            observation.kept.append(event)
        elif _token_present(text, event.src, event.at):
            observation.reverted.append(event)
        else:
            final = _token_near(text, event.at)
            if final:
                observation.edited.append((event, fragment(final)))
            else:
                observation.reverted.append(event)
    index = _WordIndex(text)
    for tag, i1, i2, j1, j2 in opcodes:
        if tag not in {"replace", "insert"}:
            continue
        old_piece = base[i1:i2]
        new_piece = text[j1:j2]
        if new_piece.count(",") <= old_piece.count(","):
            continue
        for offset, char in enumerate(new_piece):
            if char != ",":
                continue
            position = j1 + offset
            left, right = index.around(position, position + 1)
            specific, coarse = punctuation_keys(left, right)
            observation.added.append(
                ChangeEvent(
                    kind="comma",
                    key=specific,
                    src="",
                    dst=",",
                    left=left,
                    right=right,
                    coarse=coarse,
                    at=position,
                    length=1,
                )
            )
            if len(observation.added) >= MAX_ADDED:
                break
        if len(observation.added) >= MAX_ADDED:
            break
    return observation


__all__ = [
    "ChangeEvent",
    "Observation",
    "Operation",
    "build_events",
    "new_operation",
    "observe",
    "MAX_DIFF_CHARS",
    "OPERATION_TTL",
]
