"""MCP tool registry has the expected tools with well-formed schemas."""
import os

os.environ.setdefault("ANTHROPIC_API_KEY", "smoke-not-real")

from zasbiz.tools import REGISTRY

CRITICAL_TOOLS = [
    "get_system_status",
    "list_directory",
    "read_text_file",
    "write_text_file",
    "edit_text_file",
    "run_shell",
    "run_python_snippet",
    "run_node_snippet",
    "open_application",
    "list_processes",
    "kill_process",
    "find_files",
    "grep_in_files",
    "recall_memories",
    "recall_semantic",
    "remember_fact",
    "list_facts",
    "forget_fact",
    "memory_stats",
    "compact_memory",
    "schedule_reminder",
    "schedule_tool_call",
    "schedule_shell_command",
    "list_scheduled_tasks",
    "cancel_scheduled_task",
    "watch_directory",
    "list_watchers",
    "unwatch",
    "notify_operator",
    "see_my_screen",
    "run_with_self_correction",
    "delegate_to_researcher",
    "delegate_to_auditor",
    "delegate_to_data_analyst",
]


def test_tool_count_at_least_36():
    # 35 from Phase 7 + 1 new compact_memory from tonight
    assert len(REGISTRY.all()) >= 36, f"got {len(REGISTRY.all())}"


def test_critical_tools_present():
    names = {t.name for t in REGISTRY.all()}
    missing = [t for t in CRITICAL_TOOLS if t not in names]
    assert not missing, f"missing tools: {missing}"


def test_each_tool_has_valid_schema():
    for t in REGISTRY.all():
        assert t.name, "tool with empty name"
        assert t.description, f"{t.name}: empty description"
        assert isinstance(t.input_schema, dict), f"{t.name}: input_schema not a dict"
        assert t.input_schema.get("type") == "object", f"{t.name}: schema not 'object' type"
        assert "properties" in t.input_schema, f"{t.name}: schema missing 'properties'"
