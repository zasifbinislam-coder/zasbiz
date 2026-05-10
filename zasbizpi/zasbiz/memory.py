from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import datetime
from typing import Any

from .config import CONFIG

log = logging.getLogger("zasbiz.memory")


SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    summary TEXT
);

CREATE TABLE IF NOT EXISTS turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_turns_conv ON turns(conversation_id);
CREATE INDEX IF NOT EXISTS idx_turns_created ON turns(created_at);

CREATE VIRTUAL TABLE IF NOT EXISTS turns_fts USING fts5(
    content,
    content='turns',
    content_rowid='id',
    tokenize='porter unicode61'
);

CREATE TRIGGER IF NOT EXISTS turns_after_insert AFTER INSERT ON turns BEGIN
    INSERT INTO turns_fts(rowid, content) VALUES (new.id, new.content);
END;

CREATE TRIGGER IF NOT EXISTS turns_after_delete AFTER DELETE ON turns BEGIN
    INSERT INTO turns_fts(turns_fts, rowid, content) VALUES ('delete', old.id, old.content);
END;

CREATE TABLE IF NOT EXISTS facts (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS turn_embeddings (
    turn_id INTEGER PRIMARY KEY REFERENCES turns(id) ON DELETE CASCADE,
    vector BLOB NOT NULL,
    dim INTEGER NOT NULL
);
"""


def _serialize(content: Any) -> str:
    if isinstance(content, str):
        return content
    return json.dumps(content, default=str, ensure_ascii=False)


def _sanitize_fts(query: str) -> str:
    """FTS5 MATCH treats some chars as syntax. Quote each term to be safe."""
    terms = [t for t in query.replace('"', " ").split() if t]
    if not terms:
        return ""
    return " ".join(f'"{t}"' for t in terms)


class Memory:
    """SQLite + FTS5 backed episodic memory + key/value fact store."""

    def __init__(self) -> None:
        self.db_path = CONFIG.memory_db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

        self.conversation_id = str(uuid.uuid4())
        self.conn.execute(
            "INSERT INTO conversations (id, started_at) VALUES (?, ?)",
            (self.conversation_id, datetime.utcnow().isoformat() + "Z"),
        )
        self.conn.commit()
        log.info("memory online | conversation=%s | db=%s", self.conversation_id, self.db_path)

    # ---------- turns ----------
    def log_turn(self, role: str, content: Any) -> int:
        text = _serialize(content)
        cur = self.conn.execute(
            "INSERT INTO turns (conversation_id, role, content) VALUES (?, ?, ?)",
            (self.conversation_id, role, text),
        )
        self.conn.commit()
        turn_id = cur.lastrowid or 0

        # Also feed the semantic index. Failures here never affect SQLite logging.
        try:
            from .semantic_memory import get_semantic_index

            cur2 = self.conn.execute(
                "SELECT created_at FROM turns WHERE id = ?", (turn_id,)
            )
            row = cur2.fetchone()
            created_at = row[0] if row else ""
            get_semantic_index().add(
                turn_id=turn_id,
                role=role,
                text=text,
                conversation_id=self.conversation_id,
                created_at=created_at,
            )
        except Exception as e:  # noqa: BLE001
            log.debug("semantic add skipped: %s", e)

        return turn_id

    def search(
        self, query: str, *, limit: int = 5, exclude_current: bool = True
    ) -> list[dict[str, Any]]:
        sanitized = _sanitize_fts(query)
        if not sanitized:
            return []

        sql = """
            SELECT t.id, t.conversation_id, t.role, t.content, t.created_at,
                   snippet(turns_fts, 0, '«', '»', '…', 16) AS excerpt
            FROM turns_fts
            JOIN turns t ON t.id = turns_fts.rowid
            WHERE turns_fts MATCH ?
        """
        params: list[Any] = [sanitized]
        if exclude_current:
            sql += " AND t.conversation_id != ?"
            params.append(self.conversation_id)
        sql += " ORDER BY t.created_at DESC LIMIT ?"
        params.append(limit)

        try:
            cur = self.conn.execute(sql, params)
        except sqlite3.OperationalError as e:
            log.warning("FTS search failed for %r: %s", query, e)
            return []

        out: list[dict[str, Any]] = []
        for row in cur.fetchall():
            out.append(
                {
                    "turn_id": row[0],
                    "conversation_id": row[1],
                    "role": row[2],
                    "content": row[3][:600],
                    "created_at": row[4],
                    "excerpt": row[5],
                }
            )
        return out

    # ---------- facts ----------
    def remember_fact(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO facts (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
            "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')",
            (key.strip(), value.strip()),
        )
        self.conn.commit()

    def forget_fact(self, key: str) -> bool:
        cur = self.conn.execute("DELETE FROM facts WHERE key = ?", (key.strip(),))
        self.conn.commit()
        return cur.rowcount > 0

    def all_facts(self) -> dict[str, str]:
        cur = self.conn.execute("SELECT key, value FROM facts ORDER BY key")
        return {k: v for k, v in cur.fetchall()}

    # ---------- stats ----------
    def stats(self) -> dict[str, Any]:
        cur = self.conn.execute("SELECT COUNT(*) FROM conversations")
        conv_count = cur.fetchone()[0]
        cur = self.conn.execute("SELECT COUNT(*) FROM turns")
        turn_count = cur.fetchone()[0]
        cur = self.conn.execute("SELECT COUNT(*) FROM facts")
        fact_count = cur.fetchone()[0]
        return {
            "conversations": conv_count,
            "turns": turn_count,
            "facts": fact_count,
            "current_conversation": self.conversation_id,
            "db_path": str(self.db_path),
        }

    def close(self) -> None:
        try:
            self.conn.execute(
                "UPDATE conversations SET ended_at = ? WHERE id = ?",
                (datetime.utcnow().isoformat() + "Z", self.conversation_id),
            )
            self.conn.commit()
        except sqlite3.Error:
            pass
        self.conn.close()


_INSTANCE: Memory | None = None


def get_memory() -> Memory:
    """Lazy-init singleton so tests / smoke checks don't open the DB unnecessarily."""
    global _INSTANCE
    if _INSTANCE is None:
        _INSTANCE = Memory()
    return _INSTANCE
