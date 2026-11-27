"""Compact local SQLite base for personal learning.

The base lives next to ``settings.json`` in ``%APPDATA%`` and is never synced,
uploaded or read by anything except this module.  Two kinds of data are stored:

* **aggregates** — counters per word, per context and per learned rule.  These
  are what the corrector actually consults, and they are a few hundred rows for
  a heavy user.
* **a short evidence journal** — one row per decided change with a fragment of
  at most 64 characters, no sentence and no text of the field.  It is capped at
  :data:`MAX_FEEDBACK` rows and one TTL, so the base stays small and cannot be
  turned into an archive of the user's messages.

Every failure degrades to an in-memory session: learning keeps working until the
application is closed, and the next start simply begins from an empty base.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from pathlib import Path

from .model import RuleEntry, StyleProfile, WordEntry

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1
MAX_FEEDBACK = 2000
FEEDBACK_TTL_DAYS = 120

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    rule TEXT NOT NULL DEFAULT '',
    src TEXT NOT NULL DEFAULT '',
    dst TEXT NOT NULL DEFAULT '',
    final TEXT NOT NULL DEFAULT '',
    ctx TEXT NOT NULL DEFAULT '',
    signal TEXT NOT NULL,
    weight REAL NOT NULL DEFAULT 0,
    ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_feedback_ts ON feedback(ts);
CREATE TABLE IF NOT EXISTS personal_dictionary (
    word TEXT PRIMARY KEY,
    surface TEXT NOT NULL DEFAULT '',
    exposures INTEGER NOT NULL DEFAULT 0,
    accepts INTEGER NOT NULL DEFAULT 0,
    reverts INTEGER NOT NULL DEFAULT 0,
    suspect INTEGER NOT NULL DEFAULT 0,
    last_seen REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS dictionary_context (
    word TEXT NOT NULL,
    ctx TEXT NOT NULL,
    exposures INTEGER NOT NULL DEFAULT 0,
    accepts INTEGER NOT NULL DEFAULT 0,
    reverts INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (word, ctx)
);
CREATE TABLE IF NOT EXISTS learned_rules (
    kind TEXT NOT NULL,
    key TEXT NOT NULL,
    preferred TEXT NOT NULL DEFAULT '',
    positive REAL NOT NULL DEFAULT 0,
    negative REAL NOT NULL DEFAULT 0,
    last_seen REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (kind, key)
);
"""


class LearningStore:
    """Thread-safe wrapper around one local database file."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._broken = False

    # ------------------------------------------------------------------ setup
    @property
    def broken(self) -> bool:
        return self._broken

    def _open(self) -> sqlite3.Connection | None:
        if self._broken:
            return None
        if self._conn is not None:
            return self._conn
        with self._lock:
            if self._conn is not None:
                return self._conn
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                connection = sqlite3.connect(
                    str(self.path), timeout=3.0, check_same_thread=False
                )
                connection.execute("PRAGMA journal_size_limit=1048576")
                connection.execute("PRAGMA synchronous=NORMAL")
                try:
                    connection.execute("PRAGMA journal_mode=WAL")
                    connection.execute("PRAGMA wal_autocheckpoint=200")
                except sqlite3.DatabaseError:
                    # A read-only or exotic filesystem still allows the normal
                    # rollback journal.
                    log.debug("WAL is unavailable for the learning base")
                version = int(connection.execute("PRAGMA user_version").fetchone()[0])
                if version > SCHEMA_VERSION:
                    raise sqlite3.DatabaseError(f"newer schema {version}")
                connection.executescript(_SCHEMA)
                if version < SCHEMA_VERSION:
                    connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                    connection.commit()
                self._conn = connection
            except sqlite3.DatabaseError as exc:
                log.warning("Learning base is unusable (%s); recovering", exc)
                self._conn = self._recover()
            except OSError as exc:
                log.warning("Learning base cannot be opened: %s", exc)
                self._broken = True
            return self._conn

    def _recover(self) -> sqlite3.Connection | None:
        """Move a corrupt file aside and start from a clean base."""
        try:
            if self.path.exists():
                target = self.path.with_suffix(f".corrupt-{int(time.time())}.sqlite3")
                self.path.replace(target)
                log.warning("Corrupt learning base moved to %s", target.name)
        except OSError as exc:
            log.warning("Corrupt learning base could not be moved: %s", exc)
            self._broken = True
            return None
        try:
            connection = sqlite3.connect(str(self.path), timeout=3.0, check_same_thread=False)
            connection.executescript(_SCHEMA)
            connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            connection.commit()
            return connection
        except (sqlite3.DatabaseError, OSError) as exc:
            log.warning("Learning base could not be recreated: %s", exc)
            self._broken = True
            return None

    def close(self) -> None:
        with self._lock:
            if self._conn is None:
                return
            try:
                self._conn.commit()
                self._conn.close()
            except sqlite3.Error:
                pass
            self._conn = None

    # ------------------------------------------------------------------- load
    def load(
        self,
    ) -> tuple[dict[str, WordEntry], dict[tuple[str, str], RuleEntry], StyleProfile, dict[str, int]]:
        words: dict[str, WordEntry] = {}
        rules: dict[tuple[str, str], RuleEntry] = {}
        style = StyleProfile()
        counters: dict[str, int] = {}
        with self._lock:
            connection = self._open()
            if connection is None:
                return words, rules, style, counters
            try:
                for row in connection.execute(
                    "SELECT word, surface, exposures, accepts, reverts, suspect, last_seen"
                    " FROM personal_dictionary"
                ):
                    word, surface, exposures, accepts, reverts, suspect, last_seen = row
                    words[str(word)] = WordEntry(
                        word=str(word),
                        surface=str(surface or ""),
                        exposures=int(exposures or 0),
                        accepts=int(accepts or 0),
                        reverts=int(reverts or 0),
                        suspect=bool(suspect),
                        last_seen=float(last_seen or 0.0),
                    )
                for row in connection.execute(
                    "SELECT word, ctx, exposures, accepts, reverts FROM dictionary_context"
                ):
                    word, ctx, exposures, accepts, reverts = row
                    entry = words.get(str(word))
                    if entry is None:
                        continue
                    entry.contexts[str(ctx)] = [
                        int(exposures or 0),
                        int(accepts or 0),
                        int(reverts or 0),
                    ]
                for row in connection.execute(
                    "SELECT kind, key, preferred, positive, negative, last_seen FROM learned_rules"
                ):
                    kind, key, preferred, positive, negative, last_seen = row
                    rules[(str(kind), str(key))] = RuleEntry(
                        kind=str(kind),
                        key=str(key),
                        preferred=str(preferred or ""),
                        positive=float(positive or 0.0),
                        negative=float(negative or 0.0),
                        last_seen=float(last_seen or 0.0),
                    )
                for key, value in connection.execute("SELECT key, value FROM meta"):
                    key = str(key)
                    if key == "counters":
                        try:
                            loaded = json.loads(value)
                        except (TypeError, ValueError):
                            continue
                        if isinstance(loaded, dict):
                            counters = {str(k): int(v) for k, v in loaded.items()}
                    elif key == "style_words":
                        style.words_observed = int(value or 0)
                    elif key == "style_yo":
                        style.yo_observed = int(value or 0)
                    elif key == "style_dash":
                        style.dash = str(value or "")
                    elif key == "style_colloquial":
                        style.colloquial = float(value or 0.0)
            except sqlite3.DatabaseError as exc:
                log.warning("Learning base could not be read: %s", exc)
                return {}, {}, StyleProfile(), {}
        return words, rules, style, counters

    # ------------------------------------------------------------------- save
    def save_word(self, entry: WordEntry) -> None:
        with self._lock:
            connection = self._open()
            if connection is None:
                return
            try:
                connection.execute(
                    "INSERT INTO personal_dictionary"
                    " (word, surface, exposures, accepts, reverts, suspect, last_seen)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT(word) DO UPDATE SET"
                    " surface=excluded.surface, exposures=excluded.exposures,"
                    " accepts=excluded.accepts, reverts=excluded.reverts,"
                    " suspect=excluded.suspect, last_seen=excluded.last_seen",
                    (
                        entry.word,
                        entry.surface,
                        entry.exposures,
                        entry.accepts,
                        entry.reverts,
                        1 if entry.suspect else 0,
                        entry.last_seen,
                    ),
                )
                connection.commit()
            except sqlite3.DatabaseError as exc:
                self._fail("save_word", exc)

    def save_context(self, word: str, ctx: str, counts: list[int]) -> None:
        with self._lock:
            connection = self._open()
            if connection is None:
                return
            try:
                connection.execute(
                    "INSERT INTO dictionary_context (word, ctx, exposures, accepts, reverts)"
                    " VALUES (?, ?, ?, ?, ?)"
                    " ON CONFLICT(word, ctx) DO UPDATE SET"
                    " exposures=excluded.exposures, accepts=excluded.accepts,"
                    " reverts=excluded.reverts",
                    (word, ctx, int(counts[0]), int(counts[1]), int(counts[2])),
                )
                connection.commit()
            except sqlite3.DatabaseError as exc:
                self._fail("save_context", exc)

    def save_rule(self, entry: RuleEntry) -> None:
        with self._lock:
            connection = self._open()
            if connection is None:
                return
            try:
                connection.execute(
                    "INSERT INTO learned_rules"
                    " (kind, key, preferred, positive, negative, last_seen)"
                    " VALUES (?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT(kind, key) DO UPDATE SET"
                    " preferred=excluded.preferred, positive=excluded.positive,"
                    " negative=excluded.negative, last_seen=excluded.last_seen",
                    (
                        entry.kind,
                        entry.key,
                        entry.preferred,
                        entry.positive,
                        entry.negative,
                        entry.last_seen,
                    ),
                )
                connection.commit()
            except sqlite3.DatabaseError as exc:
                self._fail("save_rule", exc)

    def save_style(self, style: StyleProfile) -> None:
        rows = (
            ("style_words", str(style.words_observed)),
            ("style_yo", str(style.yo_observed)),
            ("style_dash", style.dash or ""),
            ("style_colloquial", f"{style.colloquial:.4f}"),
        )
        self._save_meta(rows)

    def save_counters(self, counters: dict[str, int]) -> None:
        self._save_meta((("counters", json.dumps(counters, sort_keys=True)),))

    def _save_meta(self, rows) -> None:
        with self._lock:
            connection = self._open()
            if connection is None:
                return
            try:
                connection.executemany(
                    "INSERT INTO meta (key, value) VALUES (?, ?)"
                    " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    list(rows),
                )
                connection.commit()
            except sqlite3.DatabaseError as exc:
                self._fail("save_meta", exc)

    def add_feedback(
        self,
        *,
        kind: str,
        rule: str,
        src: str,
        dst: str,
        final: str,
        ctx: str,
        signal: str,
        weight: float,
        now: float | None = None,
    ) -> None:
        self.add_feedback_many(
            [
                {
                    "kind": kind,
                    "rule": rule,
                    "src": src,
                    "dst": dst,
                    "final": final,
                    "ctx": ctx,
                    "signal": signal,
                    "weight": weight,
                }
            ],
            now=now,
        )

    def add_feedback_many(self, rows: list[dict], now: float | None = None) -> None:
        """Append several evidence rows in one transaction."""
        if not rows:
            return
        moment = time.time() if now is None else now
        payload = [
            (
                str(row.get("kind", ""))[:24],
                str(row.get("rule", ""))[:64],
                str(row.get("src", ""))[:64],
                str(row.get("dst", ""))[:64],
                str(row.get("final", ""))[:64],
                str(row.get("ctx", ""))[:64],
                str(row.get("signal", ""))[:24],
                float(row.get("weight", 0.0)),
                moment,
            )
            for row in rows[:64]
        ]
        with self._lock:
            connection = self._open()
            if connection is None:
                return
            try:
                connection.executemany(
                    "INSERT INTO feedback (kind, rule, src, dst, final, ctx, signal, weight, ts)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    payload,
                )
                connection.commit()
            except sqlite3.DatabaseError as exc:
                self._fail("add_feedback", exc)

    # ------------------------------------------------------------------ upkeep
    def prune(self, now: float | None = None) -> None:
        """Keep the journal small: newest rows only, and a bounded age."""
        moment = time.time() if now is None else now
        with self._lock:
            connection = self._open()
            if connection is None:
                return
            try:
                connection.execute(
                    "DELETE FROM feedback WHERE id NOT IN"
                    " (SELECT id FROM feedback ORDER BY id DESC LIMIT ?)",
                    (MAX_FEEDBACK,),
                )
                connection.execute(
                    "DELETE FROM feedback WHERE ts < ?",
                    (moment - FEEDBACK_TTL_DAYS * 86400.0,),
                )
                connection.commit()
                self._checkpoint(connection)
            except sqlite3.DatabaseError as exc:
                self._fail("prune", exc)

    def reset(self) -> None:
        """Drop every learned decision, keeping the schema in place."""
        with self._lock:
            connection = self._open()
            if connection is None:
                return
            try:
                for table in (
                    "feedback",
                    "personal_dictionary",
                    "dictionary_context",
                    "learned_rules",
                    "meta",
                ):
                    connection.execute(f"DELETE FROM {table}")
                connection.commit()
                connection.execute("VACUUM")
                connection.commit()
                self._checkpoint(connection)
                log.info("Personal learning reset")
            except sqlite3.DatabaseError as exc:
                self._fail("reset", exc)

    @staticmethod
    def _checkpoint(connection: sqlite3.Connection) -> None:
        """Move the write-ahead log back into the main file to keep it small."""
        try:
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.DatabaseError:
            pass

    def counts(self) -> dict[str, int]:
        result = {"words": 0, "rules": 0, "feedback": 0}
        with self._lock:
            connection = self._open()
            if connection is None:
                return result
            try:
                for name, table in (
                    ("words", "personal_dictionary"),
                    ("rules", "learned_rules"),
                    ("feedback", "feedback"),
                ):
                    row = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
                    result[name] = int(row[0]) if row else 0
            except sqlite3.DatabaseError as exc:
                self._fail("counts", exc)
        return result

    def size_bytes(self) -> int:
        total = 0
        for suffix in ("", "-wal", "-shm"):
            try:
                total += (self.path.parent / (self.path.name + suffix)).stat().st_size
            except OSError:
                continue
        return total

    def _fail(self, action: str, exc: Exception) -> None:
        log.warning("Learning base: %s failed (%s)", action, exc)
        try:
            if self._conn is not None:
                self._conn.rollback()
        except sqlite3.Error:
            pass
        if isinstance(exc, sqlite3.DatabaseError) and "malformed" in str(exc).lower():
            self._broken = True


__all__ = [
    "LearningStore",
    "SCHEMA_VERSION",
    "MAX_FEEDBACK",
]
