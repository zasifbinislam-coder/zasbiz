"""Tiny markdown -> tkinter Text segments renderer.

Takes a markdown string and yields (text, tag_name) tuples ready to insert
into a Tk Text / CTkTextbox. Handles the patterns Claude actually emits:

  - ```fenced code blocks```  → tag "code_block"
  - `inline code`             → tag "code_inline"
  - **bold**                  → tag "bold"
  - *italic* / _italic_       → tag "italic"
  - # / ## / ### headings     → tag "h1" / "h2" / "h3"
  - - / * / 1. lists          → tag "bullet"  (prefix added)
  - plain text                → tag None

Doesn't try to be a full CommonMark parser — just enough to make Claude's
replies look readable instead of raw text.
"""
from __future__ import annotations

import re
from collections.abc import Iterator

# Order matters: code fences first (they preempt everything inside)
_FENCE = re.compile(r"```([a-zA-Z0-9_+-]*)\n(.*?)```", re.DOTALL)
_INLINE_PATTERNS = [
    (re.compile(r"`([^`\n]+?)`"), "code_inline"),
    (re.compile(r"\*\*(.+?)\*\*"), "bold"),
    (re.compile(r"(?<![*\w])\*(?!\s)(.+?)(?<!\s)\*(?!\w)"), "italic"),
    (re.compile(r"(?<![_\w])_(?!\s)(.+?)(?<!\s)_(?!\w)"), "italic"),
]
_LIST_LINE = re.compile(r"^(\s*)([-*]|\d+\.)\s+(.*)$")
_HEADING = re.compile(r"^(#{1,3})\s+(.*)$")


def _emit_inline(text: str) -> Iterator[tuple[str, str | None]]:
    """Walk through inline patterns and yield (text, tag) segments."""
    if not text:
        return

    # Find the first match across all inline patterns; emit prefix as plain,
    # match as tagged, then recurse on the remainder.
    earliest: tuple[int, int, str, str] | None = None  # (start, end, content, tag)
    for pattern, tag in _INLINE_PATTERNS:
        m = pattern.search(text)
        if m and (earliest is None or m.start() < earliest[0]):
            earliest = (m.start(), m.end(), m.group(1), tag)

    if earliest is None:
        yield text, None
        return

    start, end, content, tag = earliest
    if start > 0:
        yield text[:start], None
    yield content, tag
    yield from _emit_inline(text[end:])


def render(md: str) -> Iterator[tuple[str, str | None]]:
    """Yield (text, tag) tuples to insert sequentially into a Text widget."""
    if not md:
        return

    # 1. Pull code fences out first so their internals aren't re-parsed.
    pos = 0
    for m in _FENCE.finditer(md):
        if m.start() > pos:
            yield from _render_non_code(md[pos:m.start()])
        lang = m.group(1)
        code = m.group(2).rstrip("\n")
        if lang:
            yield f"\n[{lang}]\n", "code_block_label"
        yield code + "\n", "code_block"
        pos = m.end()
    if pos < len(md):
        yield from _render_non_code(md[pos:])


def _render_non_code(text: str) -> Iterator[tuple[str, str | None]]:
    for line in text.split("\n"):
        # Heading?
        h = _HEADING.match(line)
        if h:
            level = len(h.group(1))
            tag = f"h{min(level, 3)}"
            yield h.group(2), tag
            yield "\n", None
            continue
        # List?
        l = _LIST_LINE.match(line)
        if l:
            indent_spaces = len(l.group(1))
            indent = "  " * (indent_spaces // 2)
            bullet = "•" if l.group(2) in ("-", "*") else l.group(2)
            yield f"{indent}{bullet} ", "bullet"
            yield from _emit_inline(l.group(3))
            yield "\n", None
            continue
        # Plain line with possible inline formatting
        yield from _emit_inline(line)
        yield "\n", None
