"""Optional local correction history (SQLite).

History is opt-in.  By default the application keeps only the last undo record
in memory.  If the user explicitly enables history, records are stored locally
in %APPDATA% and never leave the machine.  Storing texts themselves is a
separate opt-in flag.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .paths import history_db_path

log = logging.getLogger(__name__)


@dataclass
class HistoryEntry:
    id: int
    created_at: str
    app_name: str
    window_title: str
    mode: str
    method: str
    changes: int
    original: str | None
    corrected: str | None
    summary: str
    undo_available: bool = False

    @property
    def local_time(self) -> str:
        try:
            dt = datetime.fromisoformat(self.created_at)
            return dt.astimezone().strftime("%d.%m.%Y %H:%M")
        except ValueError:
            return self.created_at


class HistoryStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or history_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection: sqlite3.Connection | None = None
        self._open()

    def _open(self) -> None:
        try:
            self._connection = sqlite3.connect(
                str(self.path), timeout=3.0, check_same_thread=False
            )
            self._connection.row_factory = sqlite3.Row
            with self._connection:
                self._connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS corrections (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_at TEXT NOT NULL,
                        app_name TEXT NOT NULL DEFAULT '',
                        window_title TEXT NOT NULL DEFAULT '',
                        mode TEXT NOT NULL DEFAULT 'field',
                        method TEXT NOT NULL DEFAULT '',
                        changes INTEGER NOT NULL DEFAULT 0,
                        original TEXT,
                        corrected TEXT,
                        summary TEXT NOT NULL DEFAULT '',
                        undo_available INTEGER NOT NULL DEFAULT 0
                    )
                    """
                )
                self._connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_corrections_created "
                    "ON corrections(created_at DESC)"
                )
        except sqlite3.Error as exc:
            log.error("Could not open history database: %s", exc)
            self._connection = None

    @property
    def available(self) -> bool:
        return self._connection is not None

    @staticmethod
    def _started_at() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def add(
        self,
        *,
        app_name: str,
        window_title: str,
        mode: str,
        method: str,
        changes: int,
        original: str | None,
        corrected: str | None,
        summary: str,
        limit: int = 100,
        undo_available: bool = False,
    ) -> int | None:
        if not self._connection:
            return None
        title = (window_title or "")[:200]
        summary = (summary or "")[:240]
        with self._lock:
            try:
                with self._connection:
                    cursor = self._connection.execute(
                        """
                        INSERT INTO corrections
                            (created_at, app_name, window_title, mode, method,
                             changes, original, corrected, summary, undo_available)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            self._started_at(),
                            app_name[:120],
                            title,
                            mode[:30],
                            method[:30],
                            int(changes),
                            original,
                            corrected,
                            summary,
                            int(undo_available),
                        ),
                    )
                    self._prune_locked(max(10, min(1000, int(limit))))
                    return int(cursor.lastrowid)
            except sqlite3.Error as exc:
                log.error("Could not save history entry: %s", exc)
                return None

    def _prune_locked(self, limit: int) -> None:
        if not self._connection:
            return
        self._connection.execute(
            """
            DELETE FROM corrections
            WHERE id NOT IN (
                SELECT id FROM corrections ORDER BY id DESC LIMIT ?
            )
            """,
            (limit,),
        )

    def entries(self, limit: int = 100) -> list[HistoryEntry]:
        if not self._connection:
            return []
        with self._lock:
            try:
                rows = self._connection.execute(
                    """
                    SELECT id, created_at, app_name, window_title, mode, method,
                           changes, original, corrected, summary, undo_available
                    FROM corrections ORDER BY id DESC LIMIT ?
                    """,
                    (max(1, min(1000, int(limit))),),
                ).fetchall()
            except sqlite3.Error as exc:
                log.error("Could not read history: %s", exc)
                return []
        return [
            HistoryEntry(
                id=int(row["id"]),
                created_at=str(row["created_at"]),
                app_name=str(row["app_name"]),
                window_title=str(row["window_title"]),
                mode=str(row["mode"]),
                method=str(row["method"]),
                changes=int(row["changes"]),
                original=row["original"],
                corrected=row["corrected"],
                summary=str(row["summary"]),
                undo_available=bool(row["undo_available"]),
            )
            for row in rows
        ]

    def set_undo_available(self, entry_id: int | None, available: bool) -> None:
        if not entry_id or not self._connection:
            return
        with self._lock:
            try:
                with self._connection:
                    self._connection.execute(
                        "UPDATE corrections SET undo_available = ? WHERE id = ?",
                        (int(available), int(entry_id)),
                    )
            except sqlite3.Error as exc:
                log.warning("Could not update undo flag: %s", exc)

    def clear(self) -> None:
        if not self._connection:
            return
        with self._lock:
            try:
                with self._connection:
                    self._connection.execute("DELETE FROM corrections")
                # VACUUM cannot run inside a transaction.
                self._connection.execute("VACUUM")
            except sqlite3.Error as exc:
                log.error("Could not clear history: %s", exc)

    def close(self) -> None:
        with self._lock:
            if self._connection:
                try:
                    self._connection.close()
                finally:
                    self._connection = None


def summarize_changes(changes: int) -> str:
    if changes <= 0:
        return "без изменений"
    if changes == 1:
        return "1 исправление"
    if changes < 5:
        return f"{changes} исправления"
    return f"{changes} исправлений"
