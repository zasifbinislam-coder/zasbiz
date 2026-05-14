"""Memory stack: SQLite + FTS + semantic index basic operations."""
import os
import shutil
import tempfile
from pathlib import Path

os.environ.setdefault("ANTHROPIC_API_KEY", "smoke-not-real")


def _isolated_memory_path():
    tmp = Path(tempfile.mkdtemp(prefix="zasbiz_test_"))
    return tmp, tmp / "mem.db"


def test_memory_log_and_search():
    tmp, db = _isolated_memory_path()
    os.environ["ZASBIZ_MEMORY_DB"] = str(db)
    try:
        # Re-import to pick up the env var
        import importlib

        import zasbiz.config as cfg
        importlib.reload(cfg)
        import zasbiz.memory as mem_mod
        importlib.reload(mem_mod)

        mem_mod._INSTANCE = None
        mem = mem_mod.get_memory()
        tid = mem.log_turn("user", "We talked about deployment pipelines.")
        assert tid > 0

        # FTS keyword search should find it (different conversation)
        from zasbiz import memory as mm

        mm._INSTANCE = None
        mem2 = mm.get_memory()
        hits = mem2.search("deployment pipelines", limit=3, exclude_current=True)
        assert len(hits) >= 1
        assert "deployment" in hits[0]["content"].lower()
        mem2.close()
    finally:
        try:
            mem.close()
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)
        os.environ.pop("ZASBIZ_MEMORY_DB", None)


def test_fact_round_trip():
    tmp, db = _isolated_memory_path()
    os.environ["ZASBIZ_MEMORY_DB"] = str(db)
    try:
        import importlib

        import zasbiz.config as cfg
        importlib.reload(cfg)
        import zasbiz.memory as mem_mod
        importlib.reload(mem_mod)
        mem_mod._INSTANCE = None

        mem = mem_mod.get_memory()
        mem.remember_fact("color", "blue")
        mem.remember_fact("color", "green")  # update
        facts = mem.all_facts()
        assert facts.get("color") == "green"

        removed = mem.forget_fact("color")
        assert removed is True
        assert "color" not in mem.all_facts()
        mem.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        os.environ.pop("ZASBIZ_MEMORY_DB", None)
