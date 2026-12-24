"""Specialized sub-agent delegation.

Each delegate tool spawns a focused `claude -p` subprocess with an
`--append-system-prompt` that pins it to a specific persona + scope. This is
NOT a custom swarm framework — it's a thin wrapper that lets the parent agent
hand off well-bounded sub-tasks (research, audit, data analysis) to a fresh
Claude session that won't be distracted by the parent's context.

All sub-agents inherit the operator's MCP tools (zasbiz tools available
globally) and run on the Max plan — zero per-call cost.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
from pathlib import Path

from .registry import tool

log = logging.getLogger("zasbiz.agents")


def _resolve_claude() -> str:
    on_path = shutil.which("claude")
    if on_path:
        return on_path
    fallback = (
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Microsoft"
        / "WinGet"
        / "Packages"
    )
    for sub in fallback.glob("Anthropic.ClaudeCode_*"):
        candidate = sub / "claude.exe"
        if candidate.exists():
            return str(candidate)
    raise FileNotFoundError("claude executable not found")


def _delegate(
    *,
    persona_prompt: str,
    user_question: str,
    label: str,
    timeout_s: int = 240,
) -> dict:
    """Run a focused sub-agent. Returns the reply + metadata."""
    if not user_question.strip():
        return {"error": "empty question"}
    try:
        claude = _resolve_claude()
    except FileNotFoundError as e:
        return {"error": str(e)}

    args = [
        claude,
        "-p",
        "--append-system-prompt",
        persona_prompt,
        # Only web search plus the zasbiz MCP tools, which go through the permission broker.
        "--tools",
        "WebSearch",
        "--allowedTools",
        "mcp__zasbiz,WebSearch",
        "--permission-mode",
        "dontAsk",
        user_question,
    ]
    log.info("delegating to %s | chars=%d", label, len(user_question))

    # Match bridge.py: strip stub ANTHROPIC_API_KEY (force OAuth/Max),
    # use DEVNULL stdin (avoid pythonw stdin-wait), no console window on Windows.
    sub_env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    creationflags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW

    try:
        result = subprocess.run(
            args,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            env=sub_env,
            creationflags=creationflags,
        )
    except subprocess.TimeoutExpired:
        return {"error": f"{label} timed out after {timeout_s}s"}

    return {
        "agent": label,
        "exit_code": result.returncode,
        "answer": result.stdout.strip(),
        "stderr_tail": (result.stderr or "")[-500:] if result.stderr else "",
    }


# ---------- Researcher ----------
RESEARCHER = (
    "You are operating as the Researcher sub-agent for Sir's assistant Zasbiz. "
    "Your job: gather facts and report findings. Use WebSearch and the zasbiz "
    "file-search tools freely. ALWAYS cite specific sources (URLs, file paths, line "
    "numbers) inline next to claims. Distinguish what you verified from what "
    "you inferred. End with a 1-2 sentence executive summary, then the "
    "supporting evidence. No personality — be professional, terse, factual."
)


@tool(
    name="delegate_to_researcher",
    description=(
        "Hand off a research question to a fresh Claude session pinned to a "
        "Researcher persona. Use for: 'find out X', 'how does the YYY library "
        "work', 'what changed in our codebase last week', 'compare alternatives "
        "to ZZZ'. The sub-agent has WebSearch and "
        "all zasbiz MCP tools. Returns its final report. Costs nothing extra "
        "(Max plan) but each call takes 30-180s — don't over-use."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "question": {"type": "string", "description": "The research question. Be specific."},
            "timeout_seconds": {"type": "integer", "default": 240},
        },
        "required": ["question"],
    },
)
def delegate_to_researcher(question: str, timeout_seconds: int = 240) -> dict:
    return _delegate(
        persona_prompt=RESEARCHER,
        user_question=question,
        label="researcher",
        timeout_s=timeout_seconds,
    )


# ---------- Auditor ----------
AUDITOR = (
    "You are operating as the Auditor sub-agent for Sir's assistant Zasbiz. "
    "Your job: review code or configuration for correctness, security, and "
    "quality. Use the zasbiz file-read and search tools aggressively to ground every claim in "
    "actual file contents. Report findings as: SEVERITY (critical | high | "
    "medium | low) | LOCATION (file:line) | ISSUE (one sentence) | EVIDENCE "
    "(quoted snippet) | FIX (concrete change). Be skeptical. Don't invent "
    "issues — if the code is fine, say so plainly. Don't make changes; you "
    "only report."
)


@tool(
    name="delegate_to_auditor",
    description=(
        "Hand off a code/config audit task to a fresh Claude session pinned to "
        "an Auditor persona. Use for: security review, bug hunt in a specific "
        "file, code-quality check, 'is this PR safe to merge'. The sub-agent "
        "reads code but does NOT modify it — its output is a structured report. "
        "Costs nothing extra; each call takes 60-240s."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "target": {
                "type": "string",
                "description": "What to audit. Be specific: file paths, areas of concern, what kind of bug to look for.",
            },
            "timeout_seconds": {"type": "integer", "default": 300},
        },
        "required": ["target"],
    },
)
def delegate_to_auditor(target: str, timeout_seconds: int = 300) -> dict:
    return _delegate(
        persona_prompt=AUDITOR,
        user_question=target,
        label="auditor",
        timeout_s=timeout_seconds,
    )


# ---------- Data Analyst ----------
DATA_ANALYST = (
    "You are operating as the Data Analyst sub-agent for Sir's assistant "
    "Zasbiz. Your job: explore datasets, compute statistics, surface patterns. "
    "Use run_python_snippet aggressively (pandas/numpy are available in the "
    "operator's venv). Show your work — for any number you report, include "
    "the code that produced it. Be honest about data quality issues "
    "(missing values, outliers, sample-size limits). End with: 1-3 specific "
    "findings, then any recommended next analyses."
)


@tool(
    name="delegate_to_data_analyst",
    description=(
        "Hand off a data exploration / analysis task to a fresh Claude session "
        "pinned to a Data Analyst persona. Use for: 'summarize this CSV', 'find "
        "anomalies in this log file', 'plot X vs Y'. The sub-agent uses "
        "run_python_snippet for actual computation and shows its working. "
        "Costs nothing extra; each call takes 60-300s depending on data size."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "task": {
                "type": "string",
                "description": "The analysis task. Reference data sources by path.",
            },
            "timeout_seconds": {"type": "integer", "default": 300},
        },
        "required": ["task"],
    },
)
def delegate_to_data_analyst(task: str, timeout_seconds: int = 300) -> dict:
    return _delegate(
        persona_prompt=DATA_ANALYST,
        user_question=task,
        label="data_analyst",
        timeout_s=timeout_seconds,
    )
