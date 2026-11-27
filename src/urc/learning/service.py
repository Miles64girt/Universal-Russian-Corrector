"""Personal learning service.

One object owns the learned model, the local base and the session ledger.  It is
created by the controller but *runs on the existing correction worker thread*:
there is no second process, no polling loop and no timer that wakes the machine
up.  The GUI thread only reads :meth:`LearningService.stats`, which is a handful
of integer reads.

What is learned, and from what:

=================================  ============================================
signal                             lesson
=================================  ============================================
explicit undo                      the change was wrong; stronger than any
                                   implicit signal, but one undo decides nothing
correction kept                    the change was right (weak, implicit)
user replaced our word             our suggestion was wrong; after three
                                   repetitions the user's variant becomes the
                                   deterministic answer
user added a comma we never added  our veto in that context was wrong
explicit "nothing happened" after  the change was right (weaker than a kept
25 seconds                         change, but it covers the common case)
word used again and again          it is the user's vocabulary, not a typo
=================================  ============================================
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from ..correction import lexicon
from ..correction.morphology import word_is_known
from ..correction.spelling import frequency, local_candidates
from ..models import Change
from .context import is_cyrillic, key_word, word_matches
from .gate import PersonalGate
from .ledger import (
    ChangeEvent,
    Operation,
    new_operation,
    observe,
)
from .model import (
    ACCEPT,
    COARSE_SHARE,
    QUIET_ACCEPT,
    REVERT,
    USER_EDIT,
    PersonalModel,
)
from .storage import LearningStore

log = logging.getLogger(__name__)

EXPOSURE_LIMIT = 400
EXPOSURE_TEXT_LIMIT = 4000
MAX_PENDING = 3
SUSPECT_AT_EXPOSURES = 6
PRUNE_EVERY = 64

_WORDY_SKIP = {"spelling", "grammar", "casing"}


@dataclass(frozen=True)
class LearningStats:
    """Small, text-free summary safe to show in the window."""

    enabled: bool = True
    ready: bool = False
    words: int = 0
    rules: int = 0
    mappings: int = 0
    suppressed: int = 0
    operations: int = 0
    accepted: int = 0
    reverted: int = 0
    edited: int = 0
    added: int = 0
    db_bytes: int = 0

    @property
    def db_kb(self) -> int:
        return max(0, round(self.db_bytes / 1024))


class LearningService:
    """Learns from correction feedback and answers the gate's questions."""

    def __init__(
        self,
        path: Path | str | None = None,
        *,
        enabled: bool = True,
        clock=time.time,
    ) -> None:
        if path is None:
            try:
                from ..paths import learning_db_path

                path = learning_db_path()
            except Exception:
                # An unwritable profile must never stop the corrector: learning
                # degrades to this session only.
                log.warning("Learning base location is unavailable; memory only")
                path = None
        self.path = Path(path) if path is not None else None
        self.model = PersonalModel()
        self.gate = PersonalGate(self.model)
        self.enabled = bool(enabled)
        self.gate.enabled = self.enabled
        self._clock = clock
        self._lock = threading.RLock()
        self._pending: dict[str, Operation] = {}
        self._store: LearningStore | None = None
        self._ready = False
        self._closed = False
        self._ops = 0

    # --------------------------------------------------------------- lifecycle
    @property
    def ready(self) -> bool:
        return self._ready

    def open(self) -> bool:
        """Load the local base.  Called once, on the worker thread."""
        with self._lock:
            if self._ready:
                return True
            if self._closed:
                return False
            if self.path is None:
                log.warning("Personal learning has no base; this session only")
                self._ready = True
                return True
            try:
                self._store = LearningStore(self.path)
                words, rules, style, counters = self._store.load()
                self.model.load(words, rules, style, counters, now=self._clock())
            except Exception:
                log.exception("Personal learning could not be loaded")
                self._ready = False
                return False
            self._ready = True
            return True

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._pending.clear()
            store = self._store
            self._store = None
        if store is not None:
            try:
                store.save_counters(self.model.counts())
                store.save_style(self.model.style)
            except Exception:
                log.debug("Learning counters could not be saved", exc_info=True)
            try:
                store.close()
            except Exception:
                log.debug("Learning base close failed", exc_info=True)

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        self.gate.enabled = self.enabled
        if not self.enabled:
            with self._lock:
                self._pending.clear()

    # ------------------------------------------------------------------ stats
    def stats(self) -> LearningStats:
        data = self.model.stats()
        size = 0
        store = self._store
        if store is not None:
            size = store.size_bytes()
        return LearningStats(
            enabled=self.enabled,
            ready=self._ready,
            words=int(data.get("words", 0)),
            rules=int(data.get("rules", 0)),
            mappings=int(data.get("mappings", 0)),
            suppressed=int(data.get("suppressed", 0)),
            operations=int(data.get("operations", 0)),
            accepted=int(data.get("accepted", 0)),
            reverted=int(data.get("reverted", 0)),
            edited=int(data.get("edited", 0)),
            added=int(data.get("added", 0)),
            db_bytes=size,
        )

    def diagnostics(self) -> dict:
        """Text-free description for ``--self-test``."""
        stats = self.stats()
        return {
            "enabled": stats.enabled,
            "ready": stats.ready,
            "words": stats.words,
            "rules": stats.rules,
            "mappings": stats.mappings,
            "observations": stats.operations,
            "db_kb": stats.db_kb,
        }

    # ------------------------------------------------------------- feedback in
    def note_applied(
        self,
        *,
        original: str,
        corrected: str,
        changes: list[Change],
        scope: str,
        undo_token: str = "",
    ) -> str:
        """Remember a fresh correction and learn the user's vocabulary from it.

        Returns the ledger id, or an empty string when nothing was recorded.
        """
        if not self.enabled:
            return ""
        self._learn_exposure(original, changes)
        operation = new_operation(
            corrected=corrected, changes=changes, scope=scope, undo_token=undo_token
        )
        self.model.count("operations")
        self._ops += 1
        self._persist_counters()
        if self._ops % PRUNE_EVERY == 0:
            self._prune()
        if not operation.comparable:
            # The text is too long to compare later; only an immediate undo
            # could teach anything, and that needs the events only.
            return ""
        with self._lock:
            for key in [k for k, value in self._pending.items() if value.expired]:
                self._pending.pop(key, None)
            while len(self._pending) >= MAX_PENDING:
                oldest = min(self._pending.values(), key=lambda item: item.created_at)
                self._pending.pop(oldest.op_id, None)
                log.debug("Learning: oldest pending correction evicted")
            self._pending[operation.op_id] = operation
        return operation.op_id

    def note_quiet_accept(self, undo_token: str) -> bool:
        """The undo window closed without an undo: weak acceptance."""
        if not self.enabled or not undo_token:
            return False
        operation = self._find_by_token(undo_token)
        if operation is None or operation.accept_recorded or not operation.events:
            return False
        operation.accept_recorded = True
        rows: list[dict] = []
        for event in operation.events:
            self._note_positive(event, QUIET_ACCEPT, rows, "quiet_accepted")
        self.model.count("accepted")
        self._commit(rows)
        return True

    def note_undo(self, undo_token: str) -> bool:
        """The user pressed «Отменить»: the strongest negative signal."""
        if not self.enabled or not undo_token:
            return False
        with self._lock:
            operation = next(
                (op for op in self._pending.values() if op.undo_token == undo_token), None
            )
            if operation is not None:
                self._pending.pop(operation.op_id, None)
        if operation is None or not operation.events:
            return False
        rows: list[dict] = []
        for event in operation.events:
            self._note_negative(event, REVERT, rows, "reverted")
        self.model.count("reverted")
        self._commit(rows)
        log.info("Learning: correction reverted, %d changes discounted", len(operation.events))
        return True

    def observe_capture(self, *, selection: str = "", full: str | None = None) -> int:
        """Read what became of the pending corrections (usually one)."""
        if not self.enabled:
            return 0
        with self._lock:
            operations = list(self._pending.values())
        learned = 0
        for operation in operations:
            if not operation.comparable:
                with self._lock:
                    self._pending.pop(operation.op_id, None)
                continue
            text = selection if operation.scope == "selection" else (full or "")
            if not text:
                continue
            observation = observe(operation, text)
            with self._lock:
                self._pending.pop(operation.op_id, None)
            if not observation.reliable:
                continue
            learned += self._apply_observation(operation, observation)
        return learned

    # ------------------------------------------------------------ ledger logic
    def _apply_observation(self, operation: Operation, observation) -> int:
        rows: list[dict] = []
        learned = 0
        for event in observation.reverted:
            self._note_negative(event, REVERT, rows, "reverted")
            learned += 1
        if observation.kept and not operation.accept_recorded:
            for event in observation.kept:
                self._note_positive(event, ACCEPT, rows, "accepted")
                learned += 1
        for event, final in observation.edited:
            self._note_edit(event, final, rows)
            learned += 1
        for event in observation.added:
            self._note_added(event, rows)
            learned += 1
        if observation.reverted:
            self.model.count("reverted")
        if observation.kept and not operation.accept_recorded:
            self.model.count("accepted")
        if observation.edited:
            self.model.count("edited")
        if observation.added:
            self.model.count("added")
        if learned:
            self._commit(rows)
        return learned

    def _note_positive(
        self, event: ChangeEvent, weight: float, rows: list[dict], signal: str
    ) -> None:
        kind = event.kind
        if kind == "word":
            entry = self.model.note_word(event.src, surface=event.src, accept=1)
            if entry is not None:
                self._store_word(entry)
            if event.dst and event.dst != event.src and len(event.key) >= 3:
                mapping = self.model.note_rule(
                    "mapping", event.key, positive=weight, preferred=event.dst
                )
                if mapping is not None:
                    self._store_rule(mapping)
        elif kind == "grammar":
            rule = self.model.note_rule("grammar", event.key, positive=weight)
            if rule is not None:
                self._store_rule(rule)
        elif kind == "case":
            rule = self.model.note_rule("casing", event.key, positive=weight)
            if rule is not None:
                self._store_rule(rule)
        elif kind in {"comma", "dash"}:
            self._note_punctuation(event, weight, rows, signal, positive=True)
            return
        self._append_row(rows, event, signal, weight, "")

    def _note_negative(
        self, event: ChangeEvent, weight: float, rows: list[dict], signal: str
    ) -> None:
        kind = event.kind
        if kind == "word":
            entry = self.model.note_word(event.src, surface=event.src, revert=1)
            if entry is not None:
                self._store_word(entry)
            pair = f"{event.key}→{key_word(event.dst)}"
            rule = self.model.note_rule("spelling_pair", pair, negative=weight)
            if rule is not None:
                self._store_rule(rule)
            if event.key:
                mapping = self.model.note_rule("mapping", event.key, negative=weight)
                if mapping is not None:
                    self._store_rule(mapping)
        elif kind == "grammar":
            rule = self.model.note_rule("grammar", event.key, negative=weight)
            if rule is not None:
                self._store_rule(rule)
        elif kind == "case":
            rule = self.model.note_rule("casing", event.key, negative=weight)
            if rule is not None:
                self._store_rule(rule)
        elif kind in {"comma", "dash"}:
            self._note_punctuation(event, weight, rows, signal, positive=False)
            return
        self._append_row(rows, event, signal, weight, "")

    def _note_punctuation(
        self,
        event: ChangeEvent,
        weight: float,
        rows: list[dict],
        signal: str,
        *,
        positive: bool,
    ) -> None:
        kind = event.kind
        if positive:
            rule = self.model.note_rule(kind, event.key, positive=weight)
            if rule is not None:
                self._store_rule(rule)
            for key in event.coarse:
                broad = self.model.note_rule(kind, key, positive=weight * COARSE_SHARE)
                if broad is not None:
                    self._store_rule(broad)
        else:
            rule = self.model.note_rule(kind, event.key, negative=weight)
            if rule is not None:
                self._store_rule(rule)
            for key in event.coarse:
                broad = self.model.note_rule(kind, key, negative=weight * COARSE_SHARE)
                if broad is not None:
                    self._store_rule(broad)
        if kind == "dash":
            style_rule = self.model.note_rule(
                "style",
                "dash",
                positive=weight if positive else 0.0,
                negative=0.0 if positive else weight,
            )
            if style_rule is not None:
                self._store_rule(style_rule)
            self._update_dash_style()
        self._append_row(rows, event, signal, weight, "")

    def _note_edit(self, event: ChangeEvent, final: str, rows: list[dict]) -> None:
        kind = event.kind
        if kind == "word":
            pair = f"{event.key}→{key_word(event.dst)}"
            rule = self.model.note_rule("spelling_pair", pair, negative=USER_EDIT)
            if rule is not None:
                self._store_rule(rule)
            if final and len(event.key) >= 3:
                # The user's own variant is the answer for this word.  It needs
                # three repetitions before the corrector starts using it.
                mapping = self.model.note_rule(
                    "mapping", event.key, positive=ACCEPT, preferred=final
                )
                if mapping is not None:
                    self._store_rule(mapping)
        elif kind == "grammar":
            rule = self.model.note_rule("grammar", event.key, negative=USER_EDIT)
            if rule is not None:
                self._store_rule(rule)
        elif kind == "case":
            rule = self.model.note_rule("casing", event.key, negative=USER_EDIT)
            if rule is not None:
                self._store_rule(rule)
        elif kind in {"comma", "dash"}:
            rule = self.model.note_rule(kind, event.key, negative=USER_EDIT)
            if rule is not None:
                self._store_rule(rule)
        self._append_row(rows, event, "edited", USER_EDIT, final)

    def _note_added(self, event: ChangeEvent, rows: list[dict]) -> None:
        rule = self.model.note_rule("comma", event.key, positive=ACCEPT)
        if rule is not None:
            self._store_rule(rule)
        for key in event.coarse:
            broad = self.model.note_rule("comma", key, positive=ACCEPT * COARSE_SHARE)
            if broad is not None:
                self._store_rule(broad)
        self._append_row(rows, event, "added", ACCEPT, "")

    def _update_dash_style(self) -> None:
        entry = self.model.rule("style", "dash")
        if entry is None:
            return
        if entry.suppressed and self.model.style.dash != "hyphen":
            self.model.style.dash = "hyphen"
            self._persist_style()
        elif entry.supported and self.model.style.dash:
            self.model.style.dash = ""
            self._persist_style()

    # --------------------------------------------------------------- vocabulary
    def _learn_exposure(self, original: str, changes: list[Change]) -> None:
        """Count words the corrector does not know and did not touch."""
        if not self.enabled or not original:
            return
        if len(original) > EXPOSURE_TEXT_LIMIT:
            return
        skip = [
            (change.start, change.end)
            for change in changes
            if (change.kind or "").lower() in _WORDY_SKIP
        ]
        self._observe_style(original)
        seen: dict[str, str] = {}
        for match in word_matches(original):
            word = match.group(0)
            if len(word) < 3 or len(word) > 24:
                continue
            if not is_cyrillic(word):
                continue
            if any(start < match.end() and end > match.start() for start, end in skip):
                continue
            key = word.casefold()
            if key in seen:
                continue
            seen[key] = word
            if len(seen) >= EXPOSURE_LIMIT:
                break
        for key, surface in seen.items():
            if lexicon.is_protected_word(surface):
                continue
            try:
                if word_is_known(surface):
                    continue
                if frequency(surface) > 0.0:
                    continue
            except Exception:
                continue
            self._note_exposure(key, surface)

    def _note_exposure(self, key: str, surface: str) -> None:
        entry = self.model.note_word(key, surface=surface, exposure=1)
        if entry is None:
            return
        if not entry.suspect and entry.exposures == SUSPECT_AT_EXPOSURES:
            # A word that has a plausible one-edit dictionary neighbour is a
            # systematic typo, not a personal term: never defend it.
            try:
                if local_candidates(key, limit=1):
                    entry.suspect = True
            except Exception:
                pass
        self._store_word(entry)

    def _observe_style(self, text: str) -> None:
        matches = word_matches(text)
        if len(matches) < 3:
            return
        lowered = text.lower()
        self.model.observe_style(words_seen=len(matches), yo_seen=lowered.count("ё"))
        self._persist_style()

    # ------------------------------------------------------------------ reset
    def reset(self) -> LearningStats:
        """Forget everything; the gate immediately stops protecting anything."""
        with self._lock:
            self._pending.clear()
            store = self._store
        if store is not None:
            try:
                store.reset()
            except Exception:
                log.exception("Learning base reset failed")
        self.model.clear()
        log.info("Personal learning reset by the user")
        return self.stats()

    # ------------------------------------------------------------------ guards
    def _find_by_token(self, undo_token: str) -> Operation | None:
        with self._lock:
            return next(
                (op for op in self._pending.values() if op.undo_token == undo_token), None
            )

    def _append_row(
        self, rows: list[dict], event: ChangeEvent, signal: str, weight: float, final: str
    ) -> None:
        if len(rows) >= 48:
            return
        rows.append(
            {
                "kind": event.kind,
                "rule": event.key[:64],
                "src": event.src[:64],
                "dst": event.dst[:64],
                "final": (final or "")[:64],
                "ctx": event.context[:64],
                "signal": signal,
                "weight": float(weight),
            }
        )

    def _commit(self, rows: list[dict]) -> None:
        store = self._store
        if store is None:
            return
        self._persist_counters()
        if rows:
            try:
                store.add_feedback_many(rows)
            except Exception:
                log.debug("Learning evidence could not be stored", exc_info=True)

    def _persist_counters(self) -> None:
        store = self._store
        if store is None:
            return
        try:
            store.save_counters(self.model.counts())
        except Exception:
            log.debug("Learning counters could not be stored", exc_info=True)

    def _persist_style(self) -> None:
        store = self._store
        if store is None:
            return
        try:
            store.save_style(self.model.style)
        except Exception:
            log.debug("Learning style could not be stored", exc_info=True)

    def _store_word(self, entry) -> None:
        store = self._store
        if store is None:
            return
        try:
            store.save_word(entry)
            for ctx, counts in entry.contexts.items():
                store.save_context(entry.word, ctx, counts)
        except Exception:
            log.debug("Personal word could not be stored", exc_info=True)

    def _store_rule(self, entry) -> None:
        store = self._store
        if store is None:
            return
        try:
            store.save_rule(entry)
        except Exception:
            log.debug("Learned rule could not be stored", exc_info=True)

    def _prune(self) -> None:
        store = self._store
        if store is None:
            return
        try:
            store.prune()
        except Exception:
            log.debug("Learning base pruning failed", exc_info=True)


__all__ = ["LearningService", "LearningStats"]
