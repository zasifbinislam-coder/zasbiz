from __future__ import annotations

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
