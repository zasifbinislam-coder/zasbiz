"""pytest-free runner: collects every test_*() in tests/ and runs them.

Useful so anyone cloning the repo can verify the install without needing
pytest pre-installed. Pytest is preferred; this is a fallback.
"""
import importlib
import sys
import time
import traceback
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent


def discover():
    for f in sorted(TESTS_DIR.glob("test_*.py")):
        modname = f"tests.{f.stem}"
        try:
            mod = importlib.import_module(modname)
        except Exception as e:
            yield modname, "<import>", False, f"{type(e).__name__}: {e}", 0.0
            continue
        for name in dir(mod):
            if not name.startswith("test_"):
                continue
            fn = getattr(mod, name)
            if not callable(fn):
                continue
            yield modname, name, fn, None, None


def main() -> int:
    passed = 0
    failed = 0
    total = 0
    failures: list[tuple[str, str, str]] = []
    for entry in discover():
        if len(entry) == 5 and not callable(entry[2]):
            # import error
            modname, name, ok, msg, _ = entry
            total += 1
            failed += 1
            failures.append((modname, name, msg))
            print(f"  [ERR ] {modname}: {msg}")
            continue
        modname, name, fn, _, _ = entry
        total += 1
        t0 = time.time()
        try:
            # support pytest-style setup_function(fn)
            mod = importlib.import_module(modname)
            setup = getattr(mod, "setup_function", None)
            if setup:
                setup(fn)
            fn()
            dt = (time.time() - t0) * 1000
            passed += 1
            print(f"  [PASS] {modname}.{name}  ({dt:.0f}ms)")
        except AssertionError as e:
            dt = (time.time() - t0) * 1000
            failed += 1
            msg = f"assert: {e}"
            failures.append((modname, name, msg))
            print(f"  [FAIL] {modname}.{name}  ({dt:.0f}ms)  {msg}")
        except Exception as e:
            dt = (time.time() - t0) * 1000
            failed += 1
            msg = f"{type(e).__name__}: {e}"
            failures.append((modname, name, msg))
            print(f"  [FAIL] {modname}.{name}  ({dt:.0f}ms)  {msg}")
            if "--verbose" in sys.argv:
                traceback.print_exc()

    print()
    print(f"RESULTS: {passed}/{total} passed, {failed} failed")
    if failed and "--live" in sys.argv:
        # Don't run live test if regular suite is broken
        print("(skipping --live because suite already has failures)")
        return 1
    if "--live" in sys.argv:
        print()
        print("=== LIVE claude -p round-trip ===")
        try:
            from zasbiz.voice.bridge import ask_claude

            t0 = time.time()
            reply = ask_claude("Reply with exactly one word: pong", timeout_s=30)
            dt = time.time() - t0
            ok = "pong" in reply.lower()
            print(f"  {'[PASS]' if ok else '[FAIL]'} live ask_claude  ({dt:.1f}s)  reply={reply[:80]!r}")
            if not ok:
                return 1
        except Exception as e:
            print(f"  [FAIL] live ask_claude  {type(e).__name__}: {e}")
            return 1
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
