"""SQLite-Datenbank für die Persistenz von Turnieren und Lauf-Historie.

Die Datenbank ist die einzige Quelle der Wahrheit für:
- bereits gesehene/benachrichtigte Turniere (Duplikat-Vermeidung)
- Erfolg/Fehler historischer Scans
- kleine Schlüssel-Werte-Metadaten (letzter Scan, Fehler-Cooldown)
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .fetcher import Tournament

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tournaments (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL,
    location            TEXT NOT NULL DEFAULT '',
    start_date          TEXT,
    end_date            TEXT,
    registration_deadline TEXT,
    categories          TEXT NOT NULL DEFAULT '[]',
    levels              TEXT NOT NULL DEFAULT '[]',
    url                 TEXT NOT NULL DEFAULT '',
    first_seen          TEXT NOT NULL,
    last_seen           TEXT NOT NULL,
    notified_at         TEXT,
    reminder_sent_at    TEXT
);

CREATE INDEX IF NOT EXISTS idx_tournaments_start_date ON tournaments(start_date);
CREATE INDEX IF NOT EXISTS idx_tournaments_notified   ON tournaments(notified_at);

CREATE TABLE IF NOT EXISTS runs (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at          TEXT NOT NULL,
    finished_at         TEXT,
    status              TEXT NOT NULL,
    message             TEXT NOT NULL DEFAULT '',
    tournaments_found   INTEGER NOT NULL DEFAULT 0,
    new_tournaments     INTEGER NOT NULL DEFAULT 0,
    notifications_sent  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class TournamentDB:
    """Dünner, thread-sicherer Wrapper um die SQLite-Datenbank."""

    def __init__(self, path: str | Path):
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(
            str(self._path), check_same_thread=False, timeout=30.0
        )
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.executescript(_SCHEMA)
            self._conn.commit()
        logger.debug("Datenbank geöffnet: %s", self._path)

    # ------------------------------------------------------------------
    # Turniere
    # ------------------------------------------------------------------

    def upsert_tournament(self, t: Tournament, seen: date) -> bool:
        """Turnier einfügen oder aktualisieren.

        Returns:
            True wenn das Turnier neu in der Datenbank ist.
        """
        seen_iso = seen.isoformat()
        with self._lock:
            existed = self._conn.execute(
                "SELECT 1 FROM tournaments WHERE id = ?", (t.id,)
            ).fetchone() is not None

            self._conn.execute(
                """
                INSERT INTO tournaments
                    (id, name, location, start_date, end_date,
                     registration_deadline, categories, levels, url,
                     first_seen, last_seen)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name                  = excluded.name,
                    location              = excluded.location,
                    start_date            = COALESCE(excluded.start_date, start_date),
                    end_date              = COALESCE(excluded.end_date, end_date),
                    registration_deadline = COALESCE(excluded.registration_deadline,
                                                       registration_deadline),
                    categories            = excluded.categories,
                    levels                = excluded.levels,
                    url                   = excluded.url,
                    last_seen             = excluded.last_seen
                """,
                (
                    t.id, t.name, t.location or "",
                    t.start_date.isoformat() if t.start_date else None,
                    t.end_date.isoformat() if t.end_date else None,
                    t.registration_deadline.isoformat() if t.registration_deadline else None,
                    json.dumps(t.categories, ensure_ascii=False),
                    json.dumps(t.levels, ensure_ascii=False),
                    t.url or "",
                    seen_iso, seen_iso,
                ),
            )
            self._conn.commit()
            return not existed

    def is_notified(self, tournament_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT notified_at FROM tournaments WHERE id = ?",
                (tournament_id,),
            ).fetchone()
        return row is not None and row["notified_at"] is not None

    def is_reminder_sent(self, tournament_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT reminder_sent_at FROM tournaments WHERE id = ?",
                (tournament_id,),
            ).fetchone()
        return row is not None and row["reminder_sent_at"] is not None

    def mark_notified(self, tournament_id: str, when: date) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE tournaments SET notified_at = ? WHERE id = ?",
                (when.isoformat(), tournament_id),
            )
            self._conn.commit()

    def mark_reminder_sent(self, tournament_id: str, when: date) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE tournaments SET reminder_sent_at = ? WHERE id = ?",
                (when.isoformat(), tournament_id),
            )
            self._conn.commit()

    def list_tournaments(
        self,
        limit: int = 500,
        offset: int = 0,
        q: str | None = None,
        upcoming_only: bool = False,
        today: date | None = None,
    ) -> list[dict[str, Any]]:
        """Turniere für die Web-API auflisten."""
        sql = "SELECT * FROM tournaments"
        params: list[Any] = []
        conditions: list[str] = []

        if upcoming_only and today is not None:
            conditions.append("(start_date IS NULL OR start_date >= ?)")
            params.append(today.isoformat())

        if q:
            conditions.append("(name LIKE ? OR location LIKE ?)")
            like = f"%{q}%"
            params.extend([like, like])

        if conditions:
            sql += " WHERE " + " AND ".join(conditions)

        sql += " ORDER BY start_date IS NULL, start_date ASC, name ASC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()

        result = []
        for row in rows:
            d = dict(row)
            try:
                d["categories"] = json.loads(d.get("categories") or "[]")
            except (json.JSONDecodeError, TypeError):
                d["categories"] = []
            try:
                d["levels"] = json.loads(d.get("levels") or "[]")
            except (json.JSONDecodeError, TypeError):
                d["levels"] = []
            result.append(d)
        return result

    def count_tournaments(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n FROM tournaments"
            ).fetchone()
        return int(row["n"]) if row else 0

    # ------------------------------------------------------------------
    # Lauf-Historie
    # ------------------------------------------------------------------

    def record_run(
        self,
        started_at: datetime,
        finished_at: datetime | None,
        status: str,
        message: str = "",
        tournaments_found: int = 0,
        new_tournaments: int = 0,
        notifications_sent: int = 0,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO runs
                    (started_at, finished_at, status, message,
                     tournaments_found, new_tournaments, notifications_sent)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    started_at.isoformat(),
                    finished_at.isoformat() if finished_at else None,
                    status,
                    message[:2000],
                    tournaments_found,
                    new_tournaments,
                    notifications_sent,
                ),
            )
            self._conn.commit()

    def recent_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Meta (Schlüssel-Werte)
    # ------------------------------------------------------------------

    def get_meta(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM meta WHERE key = ?", (key,)
            ).fetchone()
        return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO meta (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )
            self._conn.commit()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.commit()
                self._conn.close()
            except sqlite3.Error:
                pass

    def __enter__(self) -> "TournamentDB":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()