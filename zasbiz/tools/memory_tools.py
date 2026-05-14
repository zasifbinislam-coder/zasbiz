from __future__ import annotations

from datetime import datetime, timedelta

from ..memory import get_memory
from .registry import tool


@tool(
    name="recall_memories",
    description=(
        "Keyword search over past conversations (SQLite FTS5). Best for finding "
        "specific words, names, IDs, or exact phrases the operator mentioned. "
        "By default excludes the current conversation. For meaning-based recall "
        "(e.g. 'find anything related to deployment strategies' even if the word "
        "'deployment' wasn't used) use recall_semantic instead."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Keywords to search for (FTS5 syntax — plain words work).",
            },
            "limit": {"type": "integer", "default": 5},
            "include_current": {
                "type": "boolean",
                "default": False,
                "description": "Include turns from the current conversation.",
            },
        },
        "required": ["query"],
    },
)
def recall_memories(query: str, limit: int = 5, include_current: bool = False) -> dict:
    mem = get_memory()
    hits = mem.search(query, limit=limit, exclude_current=not include_current)
    return {"query": query, "count": len(hits), "hits": hits}


@tool(
    name="recall_semantic",
    description=(
        "Semantic search over past conversations using local ONNX embeddings (no "
        "API calls, no cost). Use when the operator references a topic by meaning "
        "rather than exact words — e.g. 'what did we say about deployment' should "
        "find turns mentioning 'rolling release', 'production push', etc. Returns "
        "top-K matches ranked by cosine similarity. Falls back to empty list if "
        "the semantic index isn't available."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Natural-language description of what you're looking for."},
            "limit": {"type": "integer", "default": 5},
            "include_current": {"type": "boolean", "default": False},
        },
        "required": ["query"],
    },
)
def recall_semantic(query: str, limit: int = 5, include_current: bool = False) -> dict:
    from ..semantic_memory import get_semantic_index

    mem = get_memory()
    idx = get_semantic_index()
    if not idx.enabled:
        return {
            "query": query,
            "count": 0,
            "hits": [],
            "note": "semantic index not available; try recall_memories for keyword search",
        }
    exclude = mem.conversation_id if not include_current else None
    hits = idx.query(query, k=limit, exclude_conversation=exclude)
    return {"query": query, "count": len(hits), "hits": hits}


@tool(
    name="remember_fact",
    description=(
        "Save a durable key-value fact to long-term memory. Persists across sessions and "
        "is injected into the system prompt on next startup. Use for: operator preferences, "
        "ongoing project context, important dates, recurring people/places, and any "
        "non-obvious detail you want future-you to know. Overwrites if the key exists."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "key": {
                "type": "string",
                "description": "Short slug-like identifier, e.g. 'preferred_editor', 'birthday', 'startup_name'.",
            },
            "value": {"type": "string", "description": "The fact's content."},
        },
        "required": ["key", "value"],
    },
)
def remember_fact(key: str, value: str) -> dict:
    if not key.strip():
        return {"error": "key cannot be empty"}
    mem = get_memory()
    mem.remember_fact(key, value)
    return {"saved": True, "key": key.strip(), "value": value.strip()}


@tool(
    name="list_facts",
    description="Return every persisted fact currently in long-term memory.",
    input_schema={"type": "object", "properties": {}, "required": []},
)
def list_facts() -> dict:
    mem = get_memory()
    facts = mem.all_facts()
    return {"count": len(facts), "facts": facts}


@tool(
    name="forget_fact",
    description=(
        "Delete a fact from long-term memory by key. Idempotent. "
        "Use when the operator says something is no longer true or asks you to forget."
    ),
    input_schema={
        "type": "object",
        "properties": {"key": {"type": "string"}},
        "required": ["key"],
    },
)
def forget_fact(key: str) -> dict:
    mem = get_memory()
    removed = mem.forget_fact(key)
    return {"key": key, "removed": removed}


@tool(
    name="memory_stats",
    description=(
        "Return memory subsystem statistics: total conversations, total turns, fact count, "
        "current conversation id, DB path, and semantic-index status."
    ),
    input_schema={"type": "object", "properties": {}, "required": []},
)
def memory_stats() -> dict:
    from ..semantic_memory import get_semantic_index

    base = get_memory().stats()
    base["semantic"] = get_semantic_index().stats()
    return base


@tool(
    name="compact_memory",
    description=(
        "Delete turns older than N days to keep memory.db from growing forever. "
        "Defaults to dry_run=true — preview what would be deleted without touching "
        "anything. Set dry_run=false to actually delete. ALWAYS keeps facts; only "
        "purges raw conversation turns + their semantic embeddings. The current "
        "conversation is never touched regardless of age."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "older_than_days": {"type": "integer", "default": 180, "minimum": 1},
            "dry_run": {"type": "boolean", "default": True},
        },
        "required": [],
    },
)
def compact_memory(older_than_days: int = 180, dry_run: bool = True) -> dict:
    mem = get_memory()
    cutoff = (datetime.utcnow() - timedelta(days=older_than_days)).isoformat() + "Z"

    cur = mem.conn.execute(
        "SELECT COUNT(*) FROM turns WHERE created_at < ? AND conversation_id != ?",
        (cutoff, mem.conversation_id),
    )
    n_turns = cur.fetchone()[0]

    cur = mem.conn.execute(
        "SELECT COUNT(*) FROM turn_embeddings te "
        "JOIN turns t ON t.id = te.turn_id "
        "WHERE t.created_at < ? AND t.conversation_id != ?",
        (cutoff, mem.conversation_id),
    )
    n_embeddings = cur.fetchone()[0]

    result = {
        "older_than_days": older_than_days,
        "cutoff": cutoff,
        "turns_matched": n_turns,
        "embeddings_matched": n_embeddings,
        "dry_run": dry_run,
        "deleted": False,
    }

    if dry_run or n_turns == 0:
        return result

    # Real delete: embeddings cascade via FK, turns trigger removes FTS entries
    mem.conn.execute(
        "DELETE FROM turn_embeddings WHERE turn_id IN ("
        "SELECT id FROM turns WHERE created_at < ? AND conversation_id != ?"
        ")",
        (cutoff, mem.conversation_id),
    )
    mem.conn.execute(
        "DELETE FROM turns WHERE created_at < ? AND conversation_id != ?",
        (cutoff, mem.conversation_id),
    )
    # Vacuum to reclaim disk
    mem.conn.commit()
    mem.conn.execute("VACUUM")
    result["deleted"] = True
    return result
