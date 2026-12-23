"""Rebuilds requirements-lock.txt: the exact library versions for friends, the laptop and CI.

requirements-base.txt and requirements-gpu.txt say which libraries the studio needs; the lock says which
exact version of each (and of everything they pull in) is installed. Both files point at the lock with «-c»,
so the installer, «Оновити» and CI all obey it. yt-dlp stays out: it must always be the newest one.

    python scripts/update_lock.py                      -> add new libraries, keep the other versions
    python scripts/update_lock.py --upgrade            -> move everything to the newest allowed versions
    python scripts/update_lock.py -P google-genai      -> move one library

Needs uv. After --upgrade check a real video on a PC with an NVIDIA card: CI has none.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / "requirements-lock.txt"
SOURCES = ("requirements-base.txt", "requirements-gpu.txt")
HEADER = """\
# Точні версії всіх бібліотек, однакові в друзів, на ноутбуці й у перевірках GitHub.
# Не редагуй руками: python scripts/update_lock.py. yt-dlp тут немає навмисно, він завжди найновіший.
"""


def main() -> None:
    lines = [line for name in SOURCES for line in (ROOT / name).read_text(encoding="utf-8").splitlines()]
    wanted = "\n".join(line for line in lines if not line.startswith("-c "))  # the lock must not limit itself
    subprocess.run(
        ["uv", "pip", "compile", "-", "--universal", "--python-version", "3.12", "--no-header", "--no-annotate",
         "--no-emit-package", "yt-dlp", "-o", str(LOCK), "-q", *sys.argv[1:]],
        input=wanted, text=True, encoding="utf-8", cwd=ROOT, timeout=600, check=True, stdout=subprocess.DEVNULL,
    )
    body = [line for line in LOCK.read_text(encoding="utf-8").splitlines() if not line.startswith("#")]
    LOCK.write_text(HEADER + "\n".join(body) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
