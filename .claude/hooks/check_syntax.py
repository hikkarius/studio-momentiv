"""PostToolUse hook: after Claude edits a .py or .js file, check that it still parses.

A syntax error goes back to Claude (exit code 2) right away, instead of showing up only when the studio
fails to start or a page goes blank. Standard library only; JS is checked with `node --check` when Node is
installed. Never blocks on its own problems: anything unexpected exits 0.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path


def main() -> int:
    try:
        sys.stderr.reconfigure(encoding="utf-8")  # Windows console code page would garble Ukrainian text
    except (AttributeError, ValueError):
        pass
    try:
        data = json.load(sys.stdin)
        path = Path(data.get("tool_input", {}).get("file_path") or "")
    except (ValueError, AttributeError):
        return 0
    if not path.is_file():
        return 0

    if path.suffix == ".py":
        try:
            compile(path.read_bytes(), str(path), "exec")
        except SyntaxError as e:
            print(f"Синтаксична помилка в {path.name}, рядок {e.lineno}: {e.msg}", file=sys.stderr)
            return 2
        except (OSError, ValueError):
            return 0
        return 0

    if path.suffix == ".js" and (node := shutil.which("node")):
        try:
            r = subprocess.run([node, "--check", str(path)], capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            return 0
        if r.returncode != 0:
            print(f"Синтаксична помилка в {path.name}:\n{r.stderr.strip()[-1500:]}", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
