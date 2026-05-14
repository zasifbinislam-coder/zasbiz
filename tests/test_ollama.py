"""Ollama routing heuristics — classification of prompts as local-safe vs tool-needing."""
import os

os.environ.setdefault("ANTHROPIC_API_KEY", "smoke-not-real")

from zasbiz.voice import ollama_bridge

# Routing must be enabled for should_route_local() to ever return True.
# We don't want to actually hit a live Ollama — patch is_available.
ollama_bridge.ROUTING_ENABLED = True
ollama_bridge.is_available = lambda: True


def test_tool_words_route_to_claude():
    tool_prompts = [
        "open chrome",
        "remind me at 9am tomorrow",
        "what's my system status",
        "remember that I like pistachio",
        "watch my downloads folder",
        "see my screen and tell me what's wrong",
        "find files containing TODO",
        "delegate this audit to the researcher",
        "schedule a daily backup",
        "kill process 12345",
    ]
    for p in tool_prompts:
        assert not ollama_bridge.should_route_local(p), f"should NOT route local: {p!r}"


def test_neutral_prompts_route_local():
    neutral_prompts = [
        "what is 2+2",
        "translate hello to bengali",
        "summarize this paragraph: bengals are good cats",
        "who wrote hamlet",
        "explain quantum entanglement briefly",
    ]
    for p in neutral_prompts:
        assert ollama_bridge.should_route_local(p), f"SHOULD route local: {p!r}"


def test_long_prompts_route_to_claude():
    # Over 280 chars → claude regardless of keywords
    long_prompt = "Tell me about " + "the universe " * 25
    assert len(long_prompt) > 280
    assert not ollama_bridge.should_route_local(long_prompt)


def test_routing_disabled_always_returns_false():
    ollama_bridge.ROUTING_ENABLED = False
    assert not ollama_bridge.should_route_local("what is 2+2")
    # Restore
    ollama_bridge.ROUTING_ENABLED = True
