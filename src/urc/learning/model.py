"""In-memory personal knowledge: words, learned contexts, style, error profile.

The model is written only by the correction worker thread and read through
:class:`urc.learning.gate.PersonalGate`.  It never touches a file or the
network; :class:`urc.learning.storage.LearningStore` persists it.

Evidence is turned into a confidence value with one formula, so every layer
speaks the same language::

    confidence = (positive - 2 * negative) / (positive + 2 * negative + 3)

The smoothing constant is what makes a single decision harmless.  One undo
gives ``-0.40``, two give ``-0.57``, three ``-0.67``; only the last one crosses
the suppression threshold, and a single accepted correction pushes a rule two
undone corrections back.  Nothing is ever a permanent ban: an entry that is not
used for a long time is halved on the next start (see :data:`DECAY_HALF_LIFE_DAYS`).
"""
from __future__ import annotations

import logging
import math
import threading
import time
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

# Evidence weights.  An undo is the only explicit signal, so it counts double
# against an implicit "nothing happened" acceptance.
ACCEPT = 1.0
QUIET_ACCEPT = 0.5
REVERT = 1.0
USER_EDIT = 0.6
# A coarse (word-wide) rule accumulates only part of each event: generalising
# beyond one context has to cost more evidence than reacting inside it.
COARSE_SHARE = 0.5
# Global word counters are a weaker signal than a defended context.
GLOBAL_SHARE = 0.8

SMOOTHING = 3.0
SUPPRESS = -0.62
SUPPORT = 0.5

DECAY_HALF_LIFE_DAYS = 240.0
STALE_DAYS = 400.0
MAX_WORDS = 3000
MAX_RULES = 3000


def confidence(positive: float, negative: float) -> float:
    """Map accumulated evidence onto ``[-1, 1]`` with a neutral start."""
    positive = max(0.0, float(positive))
    negative = max(0.0, float(negative))
    if positive <= 0.0 and negative <= 0.0:
        return 0.0
    value = (positive - 2.0 * negative) / (positive + 2.0 * negative + SMOOTHING)
    return max(-1.0, min(1.0, value))


def _decay(value: float, age_days: float) -> float:
    if value <= 0.0 or age_days <= 0.0:
        return max(0.0, value)
    return value * math.pow(0.5, age_days / DECAY_HALF_LIFE_DAYS)


def word_defence(exposures: int, accepts: int, reverts: int) -> float:
    """How strongly the user defends one word, ``0.0`` … ``1.0``.

    The ladder is deliberately explicit: one undo alone protects nothing, two
    undos stop the statistical spelling layer, and only three undos in the same
    context can override even the curated typo list.
    """
    if accepts >= 3 and accepts > reverts * 2:
        # The user clearly accepts this repair; passive frequency must not win.
        return 0.0
    if reverts >= 3:
        return 1.0
    if reverts >= 2:
        return 0.85
    if reverts >= 1 and exposures >= 2:
        return 0.7
    if reverts >= 1:
        return 0.4
    if exposures >= 8:
        return 0.65
    if exposures >= 6:
        return 0.6
    return 0.0


@dataclass
class WordEntry:
    """One word the user writes plus its per-context evidence."""

    word: str
    surface: str = ""
    exposures: int = 0
    accepts: int = 0
    reverts: int = 0
    last_seen: float = 0.0
    suspect: bool = False
    contexts: dict[str, list[int]] = field(default_factory=dict)

    def strength(self, chain: tuple[str, ...]) -> float:
        """Defence strength for one context chain (specific first)."""
        if self.suspect:
            return 0.0
        best = 0.0
        for index, key in enumerate(chain):
            counts = self.contexts.get(key)
            if not counts:
                continue
            share = 1.0 if index == 0 else 0.9
            best = max(best, word_defence(*counts) * share)
        best = max(
            best,
            word_defence(self.exposures, self.accepts, self.reverts) * GLOBAL_SHARE,
        )
        return min(1.0, best)

    def note(self, ctx: str, *, exposure: int = 0, accept: int = 0, revert: int = 0) -> None:
        self.exposures += exposure
        self.accepts += accept
        self.reverts += revert
        if ctx:
            counts = self.contexts.setdefault(ctx, [0, 0, 0])
            counts[0] += exposure
            counts[1] += accept
            counts[2] += revert


@dataclass
class RuleEntry:
    """A learned contextual rule: punctuation context, pair or mapping."""

    kind: str
    key: str
    preferred: str = ""
    positive: float = 0.0
    negative: float = 0.0
    last_seen: float = 0.0

    @property
    def confidence(self) -> float:
        return confidence(self.positive, self.negative)

    @property
    def suppressed(self) -> bool:
        return self.confidence <= SUPPRESS

    @property
    def supported(self) -> bool:
        return self.confidence >= SUPPORT


@dataclass
class StyleProfile:
    """Cheap aggregate of the user's habits (no per-sentence data)."""

    words_observed: int = 0
    yo_observed: int = 0
    dash: str = ""
    colloquial: float = 0.0

    @property
    def yo_ratio(self) -> float:
        if self.words_observed <= 0:
            return 0.0
        return self.yo_observed / self.words_observed

    @property
    def prefers_e(self) -> bool:
        """The user almost never writes «ё», so never introduce it."""
        return self.words_observed >= 200 and self.yo_ratio < 0.004


class PersonalModel:
    """Mutable in-memory learning state with bounded size."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.words: dict[str, WordEntry] = {}
        self.rules: dict[tuple[str, str], RuleEntry] = {}
        self.style = StyleProfile()
        self.counters: dict[str, int] = {
            "operations": 0,
            "accepted": 0,
            "reverted": 0,
            "edited": 0,
            "added": 0,
        }
        self.generation = 0
        # Bumped on every change that can alter a decision; the correction
        # cache uses it, so a stale result can never survive new learning.
        self.revision = 0

    # ------------------------------------------------------------------ load
    def load(
        self,
        words: dict[str, WordEntry],
        rules: dict[tuple[str, str], RuleEntry],
        style: StyleProfile,
        counters: dict[str, int] | None = None,
        *,
        now: float | None = None,
    ) -> None:
        """Install loaded state, forgetting what has not been used for long."""
        moment = time.time() if now is None else now
        with self._lock:
            kept_words: dict[str, WordEntry] = {}
            for key, entry in words.items():
                age = (moment - entry.last_seen) / 86400.0 if entry.last_seen else 0.0
                if age > STALE_DAYS:
                    continue
                if age > 30.0:
                    factor = math.pow(0.5, age / DECAY_HALF_LIFE_DAYS)
                    entry.exposures = int(entry.exposures * factor)
                    entry.accepts = int(entry.accepts * factor)
                    entry.reverts = int(entry.reverts * factor)
                    for counts in entry.contexts.values():
                        counts[0] = int(counts[0] * factor)
                        counts[1] = int(counts[1] * factor)
                        counts[2] = int(counts[2] * factor)
                    if not (
                        entry.exposures
                        or entry.accepts
                        or entry.reverts
                        or any(any(counts) for counts in entry.contexts.values())
                    ):
                        continue
                kept_words[key] = entry
            kept_rules: dict[tuple[str, str], RuleEntry] = {}
            for key, entry in rules.items():
                age = (moment - entry.last_seen) / 86400.0 if entry.last_seen else 0.0
                if age > STALE_DAYS:
                    continue
                if age > 1.0:
                    entry.positive = _decay(entry.positive, age)
                    entry.negative = _decay(entry.negative, age)
                if entry.positive < 0.2 and entry.negative < 0.2 and entry.kind != "mapping":
                    continue
                kept_rules[key] = entry
            self.words = kept_words
            self.rules = kept_rules
            self.style = style
            if counters:
                for name, value in counters.items():
                    if name in self.counters:
                        self.counters[name] = int(value)
            self.generation += 1
            self.revision += 1
            log.info(
                "Personal learning loaded: %d words, %d rules", len(self.words), len(self.rules)
            )

    def clear(self) -> None:
        with self._lock:
            self.words = {}
            self.rules = {}
            self.style = StyleProfile()
            for name in self.counters:
                self.counters[name] = 0
            self.generation += 1
            self.revision += 1

    # --------------------------------------------------------------- learning
    def note_word(
        self,
        word: str,
        *,
        surface: str = "",
        ctx: str = "",
        exposure: int = 0,
        accept: int = 0,
        revert: int = 0,
        now: float | None = None,
    ) -> WordEntry | None:
        """Record evidence about one word; ``None`` when the store is full."""
        key = (word or "").casefold()
        if len(key) < 3:
            return None
        with self._lock:
            entry = self.words.get(key)
            if entry is None:
                if len(self.words) >= MAX_WORDS and revert <= 0:
                    return None
                entry = WordEntry(word=key)
                self.words[key] = entry
            entry.note(ctx, exposure=exposure, accept=accept, revert=revert)
            if surface:
                entry.surface = surface
            entry.last_seen = time.time() if now is None else now
            self.revision += 1
            return entry

    def note_rule(
        self,
        kind: str,
        key: str,
        *,
        positive: float = 0.0,
        negative: float = 0.0,
        preferred: str = "",
        now: float | None = None,
    ) -> RuleEntry | None:
        if not kind or not key:
            return None
        with self._lock:
            entry = self.rules.get((kind, key))
            if entry is None:
                if len(self.rules) >= MAX_RULES and negative <= 0:
                    return None
                entry = RuleEntry(kind=kind, key=key)
                self.rules[(kind, key)] = entry
            if preferred and entry.preferred and entry.preferred != preferred:
                # A conflicting preference starts from zero: two half-proven
                # variants must never add up into a confident rule.
                entry.positive = 0.0
                entry.negative = 0.0
            if preferred:
                entry.preferred = preferred
            entry.positive = max(0.0, entry.positive + positive)
            entry.negative = max(0.0, entry.negative + negative)
            entry.last_seen = time.time() if now is None else now
            self.revision += 1
            return entry

    def mark_suspect(self, word: str) -> None:
        """A word the engine tried to repair is not a personal term."""
        key = (word or "").casefold()
        with self._lock:
            entry = self.words.get(key)
            if entry is not None and not entry.suspect:
                entry.suspect = True
                self.revision += 1

    def observe_style(self, *, words_seen: int, yo_seen: int) -> None:
        if words_seen <= 0:
            return
        with self._lock:
            self.style.words_observed += int(words_seen)
            self.style.yo_observed += int(yo_seen)
            self.revision += 1

    def count(self, name: str, value: int = 1) -> int:
        with self._lock:
            self.counters[name] = self.counters.get(name, 0) + int(value)
            return self.counters[name]

    # ------------------------------------------------------------------ read
    def word(self, word: str) -> WordEntry | None:
        return self.words.get((word or "").casefold())

    def rule(self, kind: str, key: str) -> RuleEntry | None:
        return self.rules.get((kind, key))

    def counts(self) -> dict[str, int]:
        with self._lock:
            return dict(self.counters)

    def stats(self) -> dict[str, int | float | bool | str]:
        with self._lock:
            mappings = sum(1 for entry in self.rules.values() if entry.kind == "mapping")
            suppressed = sum(1 for entry in self.rules.values() if entry.suppressed)
            return {
                "words": len(self.words),
                "rules": len(self.rules),
                "mappings": mappings,
                "suppressed": suppressed,
                "operations": self.counters.get("operations", 0),
                "accepted": self.counters.get("accepted", 0),
                "reverted": self.counters.get("reverted", 0),
                "edited": self.counters.get("edited", 0),
                "added": self.counters.get("added", 0),
                "words_observed": self.style.words_observed,
                "dash": self.style.dash,
            }
