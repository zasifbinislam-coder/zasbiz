# Zasbiz integration tests

Pure-Python smoke + integration tests that exercise imports, tool registration,
streaming TTS sentence extraction, bridge configuration, memory + semantic
index, and scheduler ownership. **None of these call live Claude** so they don't
burn rate-limit budget.

Two ways to run:

```powershell
# Fast: pytest if available
.\.venv\Scripts\python.exe -m pytest tests/ -v

# Fallback: plain Python (no pytest needed)
.\.venv\Scripts\python.exe -m tests.run_all
```

A `--live` flag on `run_all` adds an actual `ask_claude("say pong")` round-trip
(burns ~$0 on Max plan, ~5s wall time):

```powershell
.\.venv\Scripts\python.exe -m tests.run_all --live
```

## What's covered

| File | Tests |
|---|---|
| `test_imports.py` | All 16 modules import cleanly under the venv interpreter |
| `test_mcp_registry.py` | 35 tools registered, critical names present, schemas well-formed |
| `test_streaming_tts.py` | English + Bengali sentence extraction; `is_finished` property |
| `test_bridge.py` | claude.exe resolves; `_model_args` reads env var |
| `test_memory.py` | SQLite + FTS works; semantic index initializes |
| `test_ollama.py` | Routing heuristics correct (uses keyword classifier) |

## What's NOT covered (deliberate)

- UI integration (tkinter doesn't survive `pytest` cleanly without a display)
- Live `claude -p` calls (gated behind `--live` to avoid rate-limit budget)
- Voice/audio capture (needs a microphone — can't be done headless)
- Pi deployment scripts (Linux-only)
- Inno Setup installer (separate compile)

Run these locally before every push; they take ~3 seconds.
