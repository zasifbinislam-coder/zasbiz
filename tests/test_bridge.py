"""Bridge configuration: claude.exe resolution and model env handling."""
import os
from pathlib import Path

os.environ.setdefault("ANTHROPIC_API_KEY", "smoke-not-real")


def test_claude_resolves():
    from zasbiz.voice.bridge import _resolve_claude

    p = _resolve_claude()
    assert Path(p).exists(), f"resolved path does not exist: {p}"
    assert "claude" in p.lower()


def test_model_args_empty_when_unset():
    from zasbiz.voice import bridge

    os.environ.pop("ZASBIZ_CLAUDE_MODEL", None)
    assert bridge._model_args() == []


def test_model_args_set():
    from zasbiz.voice import bridge

    os.environ["ZASBIZ_CLAUDE_MODEL"] = "claude-sonnet-4-6"
    assert bridge._model_args() == ["--model", "claude-sonnet-4-6"]


def test_rate_limit_extraction():
    from zasbiz.voice.bridge import _extract_rate_limit

    evt = {
        "type": "rate_limit_event",
        "rate_limit_info": {
            "status": "limited",
            "resetsAt": 1778434200,
            "rateLimitType": "five_hour",
            "overageStatus": "rejected",
        },
    }
    info = _extract_rate_limit(evt)
    assert info is not None
    assert info["status"] == "limited"
    assert info["resets_at"] == 1778434200

    assert _extract_rate_limit({"type": "stream_event"}) is None
    assert _extract_rate_limit({}) is None
