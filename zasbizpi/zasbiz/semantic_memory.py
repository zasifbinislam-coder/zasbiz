"""Semantic recall over the SQLite memory using local ONNX embeddings.

Why this design (and not ChromaDB):
ChromaDB 1.5.x's Rust-backed Add path segfaults on this machine on first call.
The DefaultEmbeddingFunction itself (the ONNX MiniLM model) works fine when
invoked directly — only Chroma's storage/Rust layer is broken. So we use:

  - chromadb.utils.embedding_functions.DefaultEmbeddingFunction  (the embedder)
  - the existing zasbiz_memory.db SQLite file                    (the store)
  - numpy cosine similarity                                       (the search)

That's a ~80-line dependency-light replacement that gives us semantic recall
with zero failure modes from Chroma's storage internals. Embeddings are 384-
dim float32, ~1.5KB per turn — negligible disk impact for personal volume.
"""
from __future__ import annotations

import logging
import sqlite3
from typing import Any

import numpy as np

from .config import CONFIG

log = logging.getLogger("zasbiz.semantic")

MIN_INDEXABLE_CHARS = 12
MAX_INDEXABLE_CHARS = 1500
EMBED_DIM = 384  # all-MiniLM-L6-v2 default


class _NullIndex:
    enabled = False

    def add(self, **_kwargs) -> None:
        return None

    def query(self, *_args, **_kwargs) -> list[dict[str, Any]]:
        return []

    def stats(self) -> dict[str, Any]:
        return {"enabled": False, "reason": "embedder failed to initialize"}


def _normalize(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v)
    return v if n == 0 else v / n


class SemanticIndex:
    """Embeddings are stored in the existing memory DB's `turn_embeddings` table.

    Queries fetch all vectors and do an in-memory cosine similarity. For our
    expected scale (a few thousand turns max), this is microsecond-cheap and
    keeps the implementation single-process and lock-free.
    """

    enabled = True

    def __init__(self) -> None:
        from chromadb.utils import embedding_functions

        log.info("loading default ONNX embedder (all-MiniLM-L6-v2)...")
        self._ef = embedding_functions.DefaultEmbeddingFunction()
        self._db_path = CONFIG.memory_db_path
        log.info("semantic index online | db=%s", self._db_path)

    def _conn(self) -> sqlite3.Connection:
        # Open a fresh connection per call — SQLite handles concurrent readers
        # cleanly with WAL, and writers are short. Avoids cross-thread issues
        # when the scheduler fires from a worker thread.
        conn = sqlite3.connect(self._db_path)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def add(
        self,
        *,
        turn_id: int,
        role: str,
        text: str,
        conversation_id: str,
        created_at: str,
    ) -> None:
        if not text or len(text) < MIN_INDEXABLE_CHARS:
            return
        snippet = text[:MAX_INDEXABLE_CHARS]
        try:
            emb = self._ef([snippet])[0]
        except Exception as e:  # noqa: BLE001
            log.warning("embed failed for turn %d: %s", turn_id, e)
            return

        vec = np.asarray(emb, dtype=np.float32).tobytes()
        try:
            with self._conn() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO turn_embeddings (turn_id, vector, dim) VALUES (?, ?, ?)",
                    (turn_id, vec, len(emb)),
                )
        except sqlite3.Error as e:
            log.warning("semantic add failed for turn %d: %s", turn_id, e)

    def query(
        self,
        text: str,
        *,
        k: int = 5,
        exclude_conversation: str | None = None,
    ) -> list[dict[str, Any]]:
        if not text.strip():
            return []
        try:
            q = np.asarray(self._ef([text])[0], dtype=np.float32)
        except Exception as e:  # noqa: BLE001
            log.warning("query embed failed: %s", e)
            return []
        q_norm = _normalize(q)

        with self._conn() as conn:
            rows = conn.execute(
                "SELECT te.turn_id, te.vector, t.role, t.content, t.conversation_id, t.created_at "
                "FROM turn_embeddings te JOIN turns t ON t.id = te.turn_id"
            ).fetchall()
        if not rows:
            return []

        vecs = np.stack(
            [np.frombuffer(r[1], dtype=np.float32) for r in rows]
        )  # shape (N, D)
        norms = np.linalg.norm(vecs, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        vecs_norm = vecs / norms
        sims = vecs_norm @ q_norm  # (N,)

        idxs = np.argsort(-sims)
        out: list[dict[str, Any]] = []
        for i in idxs:
            row = rows[i]
            if exclude_conversation and row[4] == exclude_conversation:
                continue
            out.append(
                {
                    "turn_id": int(row[0]),
                    "role": row[2],
                    "text": (row[3] or "")[:600],
                    "conversation_id": row[4],
                    "created_at": row[5],
                    "similarity": float(sims[i]),
                }
            )
            if len(out) >= k:
                break
        return out

    def stats(self) -> dict[str, Any]:
        with self._conn() as conn:
            count = conn.execute("SELECT COUNT(*) FROM turn_embeddings").fetchone()[0]
        return {
            "enabled": True,
            "backend": "sqlite+numpy+onnx-minilm",
            "embed_dim": EMBED_DIM,
            "indexed_turns": count,
            "db_path": str(self._db_path),
        }


_INSTANCE: SemanticIndex | _NullIndex | None = None


def get_semantic_index() -> SemanticIndex | _NullIndex:
    global _INSTANCE
    if _INSTANCE is not None:
        return _INSTANCE
    try:
        _INSTANCE = SemanticIndex()
    except Exception as e:  # noqa: BLE001
        log.warning("semantic index disabled: %s", e)
        _INSTANCE = _NullIndex()
    return _INSTANCE
