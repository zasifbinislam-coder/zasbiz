"""All Zasbiz modules import cleanly under the venv interpreter."""
import importlib
import os

os.environ.setdefault("ANTHROPIC_API_KEY", "smoke-not-real")

MODULES = [
    "zasbiz.config",
    "zasbiz.memory",
    "zasbiz.semantic_memory",
    "zasbiz.scheduler",
    "zasbiz.watchers",
    "zasbiz.notifications",
    "zasbiz.autonomy",
    "zasbiz.mcp_server",
    "zasbiz.persona",
    "zasbiz.voice.bridge",
    "zasbiz.voice.streaming_tts",
    "zasbiz.voice.wake",
    "zasbiz.voice.wake_porcupine",
    "zasbiz.voice.ollama_bridge",
    "zasbiz.voice.tts",
    "zasbiz.voice.stt",
    "zasbiz.voice.audio",
    "zasbiz.voice.daemon",
    "zasbiz.ui.app",
    "zasbiz.ui.markdown_render",
    "zasbiz.ui.settings_dialog",
    "zasbiz.tools.registry",
    "zasbiz.tools.system_tools",
    "zasbiz.tools.file_tools",
    "zasbiz.tools.search_tools",
    "zasbiz.tools.code_tools",
    "zasbiz.tools.memory_tools",
    "zasbiz.tools.scheduler_tools",
    "zasbiz.tools.watcher_tools",
    "zasbiz.tools.notification_tools",
    "zasbiz.tools.process_tools",
    "zasbiz.tools.vision_tools",
    "zasbiz.tools.correction_tools",
    "zasbiz.tools.agent_tools",
]


def test_all_modules_import():
    for m in MODULES:
        importlib.import_module(m)
