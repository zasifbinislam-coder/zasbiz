"""Local LLM bridge via Ollama HTTP API.

Skeleton wired but routing is OFF BY DEFAULT. When enabled (env
`ZASBIZ_USE_OLLAMA_ROUTING=true`), short tool-free queries can be answered by
a local model on Sir's GTX 1660 SUPER instead of `claude -p` — instant, free,
no rate limits.

When you want to flip it on:
  1. Pull a chat model:    ollama pull llama3.2:3b
                            (or qwen2.5:3b, gemma2:2b — anything under 6GB)
  2. In .env:               ZASBIZ_USE_OLLAMA_ROUTING=true
                            OLLAMA_MODEL=llama3.2:3b
  3. Restart Zasbiz UI

Anything the router classifies as "needs tools / memory / autonomy" still
goes to claude -p. Only generic chat ("what is X", "translate Y", "summarize
this paragraph") gets routed local.

Routing today is keyword-based — see should_route_local() below. Easy to
swap for a small classifier later.
"""
from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request

# Load .env BEFORE reading env vars, so this module works standalone (e.g. from
# test scripts) without relying on zasbiz.config having been imported first.
try:
    from dotenv import load_dotenv

    _proj_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    load_dotenv(os.path.join(_proj_root, ".env"))
except ImportError:
    pass

log = logging.getLogger("zasbiz.voice.ollama")

OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2:3b")
ROUTING_ENABLED = os.environ.get("ZASBIZ_USE_OLLAMA_ROUTING", "").lower() in (
    "true", "1", "yes",
)

# First call to a freshly-pulled model needs to load it into VRAM — ~15-30s
# cold start. After that, calls are sub-second. We track whether we've made a
# successful call yet to use a generous timeout the first time only.
_warmed_up = False

# Words/patterns that indicate the prompt NEEDS Zasbiz MCP tools — route to claude -p.
# Anything not matching these heuristics CAN be answered by local LLM if routing is on.
_NEEDS_CLAUDE = re.compile(
    r"\b(?:open|launch|start|run|kill|terminate|schedule|remind|"
    r"remember|recall|forget|fact|memory|"
    r"watch|unwatch|notify|toast|"
    r"see\s+(?:my\s+)?screen|screenshot|look\s+at|"
    r"file|directory|folder|read|write|edit|append|grep|find|"
    r"system\s+status|process|disk|cpu|ram|memory\s+usage|"
    r"shell|command|git|"
    r"delegate|researcher|auditor|analyst|"
    r"correct|debug|fix)",
    re.IGNORECASE,
)

# Banglish content words — if any of these appear, the prompt is almost
# certainly Bengali written in Roman script. Local 3B models don't
# understand Banglish, so route to Claude.
_BANGLISH_WORDS = re.compile(
    r"\b(?:ami|amar|amake|amader|tumi|tomar|tomader|apni|apnar|"
    r"ki|kemon|kotha|koyta|baje|akhon|ajke|kalke|gotokal|"
    r"ache|ase|achi|acho|achen|"
    r"korbo|koro|kore|korle|korte|korta|korlam|korbe|"
    r"bole|bolo|bolba|bolba|bolbe|bolun|"
    r"na|ha|hae|jate|jeno|ato|kichu|kichui|kothai|kothao|"
    r"sob|baki|ekta|akta|du(?:i|to)|tin|char|"
    r"sundor|valo|kharap|"
    r"gaan|porashuna|porashona|"
    r"oitai|aita|aitar|aitai|oita|oitar|"
    r"bondhu|bhai|bon|baba|ma|"
    r"jabo|ascho|asbe|jate|"
    r"kor|den|nai|naki|"
    r"kibhabe|kibhae|keno|kano|kibo|"
    r"reminder|status|system\s+ki|"
    r"khichu|kichui|kichuto|kichuna|"
    r"jamon|jokhon|tokhon|"
    r"basi|basa|sojhe|sotti|"
    r"sahajjo|sahajya|"
    r"valoi|kothao|onek|aro|aktu|aktuk|"
    r"chaitaci|chai|chao|chaite|"
    r"dorkar|dorkari|bondho|chalu|"
    r"hote|hobe|hocche|hoyeche|"
    r"agroho|jonno)\b",
    re.IGNORECASE,
)


def is_available() -> bool:
    """True if the Ollama daemon is up AND the configured model is pulled."""
    try:
        req = urllib.request.Request(f"{OLLAMA_URL}/api/tags")
        with urllib.request.urlopen(req, timeout=2) as r:
            data = json.loads(r.read())
            tags = [m.get("name", "") for m in data.get("models", [])]
            return OLLAMA_MODEL in tags or any(m.startswith(OLLAMA_MODEL.split(":")[0]) for m in tags)
    except (urllib.error.URLError, OSError, json.JSONDecodeError, TimeoutError):
        return False


def should_route_local(prompt: str) -> bool:
    """Decide whether `prompt` can be served by local Ollama (True) or needs claude -p (False).

    Conservative heuristic — when in doubt, return False so we keep Zasbiz's
    tool-using behavior. Easy to override per-prompt later via a UI toggle.
    """
    if not ROUTING_ENABLED or not is_available():
        return False
    # Non-ASCII (Bengali, Hindi, Arabic, CJK, etc.) → claude. The small local
    # models (llama3.2:3b, qwen2.5:3b) hallucinate badly outside English.
    if any(ord(c) > 127 for c in prompt):
        return False
    # Banglish (Bengali written in Roman script) → claude. Looks like ASCII
    # English to a regex but the small local models don't understand it.
    if _BANGLISH_WORDS.search(prompt):
        return False
    # Anything with tool-words → claude
    if _NEEDS_CLAUDE.search(prompt):
        return False
    # Long prompts often want tools / structured reasoning → claude
    if len(prompt) > 280:
        return False
    return True


def ask_local(prompt: str, *, system: str | None = None, timeout_s: int = 30) -> str:
    """Single-shot prompt to local Ollama. Returns the text reply or empty on failure."""
    global _warmed_up
    if not _warmed_up:
        timeout_s = max(timeout_s, 90)  # cold start needs ~30s to load model into VRAM

    body: dict = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
    }
    if system:
        body["system"] = system

    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/generate",
        data=data,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as r:
            payload = json.loads(r.read())
            _warmed_up = True
            return payload.get("response", "").strip()
    except (urllib.error.URLError, OSError, json.JSONDecodeError, TimeoutError) as e:
        log.warning("ollama call failed: %s", e)
        return ""


def stream_local(prompt: str, on_chunk, *, system: str | None = None, timeout_s: int = 60) -> str:
    """Stream prompt response from local Ollama. Calls on_chunk(delta) for each token.

    Returns the accumulated full reply.
    """
    body: dict = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": True,
    }
    if system:
        body["system"] = system

    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/generate",
        data=data,
        headers={"Content-Type": "application/json"},
    )
    global _warmed_up
    if not _warmed_up:
        timeout_s = max(timeout_s, 90)  # cold start needs ~30s

    accumulated: list[str] = []
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as r:
            for raw_line in r:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    evt = json.loads(line)
                except json.JSONDecodeError:
                    continue
                delta = evt.get("response", "")
                if delta:
                    accumulated.append(delta)
                    try:
                        on_chunk(delta)
                    except Exception:  # noqa: BLE001
                        log.exception("on_chunk raised")
                if evt.get("done"):
                    break
        _warmed_up = True
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        log.warning("ollama stream failed: %s", e)
    return "".join(accumulated).strip()


def status() -> dict:
    """One-shot diagnostic for UI / smoke tests."""
    return {
        "routing_enabled": ROUTING_ENABLED,
        "model": OLLAMA_MODEL,
        "base_url": OLLAMA_URL,
        "available": is_available(),
    }
