"""Cheap code-hygiene guards from CLAUDE.md: no silent `except Exception: pass`, every subprocess.run has timeout=."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".venv", "tests", "tools", "node_modules", "backups", "web_output", "web_uploads", "_bench"}

# Cleanup-only places where there is nothing useful to log (logging itself is not up yet, best-effort OS calls)
SILENT_OK = {
    ("logger.py", "setup_logging"),
    ("transcription.py", None),
    ("backend/server.py", None),
    ("run_studio.py", None),
    ("utils.py", None),
}


def _py_files():
    for p in ROOT.rglob("*.py"):
        rel = p.relative_to(ROOT)
        if rel.parts[0] in SKIP_DIRS or any(part.startswith(".") for part in rel.parts):
            continue
        yield p, rel.as_posix()


def _is_bare_pass(handler: ast.ExceptHandler) -> bool:
    t = handler.type
    return (isinstance(t, ast.Name) and t.id in ("Exception", "BaseException")
            and len(handler.body) == 1 and isinstance(handler.body[0], ast.Pass))


def test_no_new_silent_except_pass():
    """New code must log the exception (log.debug at least). Known best-effort cleanups are listed in SILENT_OK by file."""
    allowed_files = {f for f, _ in SILENT_OK}
    budget = {"logger.py": 1, "transcription.py": 1, "backend/server.py": 1, "run_studio.py": 1, "utils.py": 2}
    found: dict[str, int] = {}
    for p, rel in _py_files():
        tree = ast.parse(p.read_text(encoding="utf-8-sig"))
        n = sum(1 for node in ast.walk(tree) if isinstance(node, ast.ExceptHandler) and _is_bare_pass(node))
        if n:
            found[rel] = n
    for rel, n in found.items():
        assert rel in allowed_files, f"{rel}: {n} silent `except Exception: pass`: log it (log.debug/warning)"
        assert n <= budget[rel], f"{rel}: {n} silent excepts, only {budget[rel]} allowed: log the new ones"


def test_subprocess_run_has_timeout():
    bad = []
    for p, rel in _py_files():
        tree = ast.parse(p.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("run", "check_output", "check_call")
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess"):
                if not any(k.arg == "timeout" or k.arg is None for k in node.keywords):
                    bad.append(f"{rel}:{node.lineno}")
    assert not bad, "subprocess call without timeout=: " + ", ".join(bad)
