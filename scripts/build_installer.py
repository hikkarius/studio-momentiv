"""Builds the Windows installer (Studio-Momentiv-Setup.exe) with Inno Setup.

Same file selection as the release zip (git ls-files minus dev-only folders), so friends get
exactly what «Оновити» would give them. Needs Inno Setup 6 (winget install JRSoftware.InnoSetup).

    python scripts/build_installer.py            -> dist/Studio-Momentiv-Setup.exe
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE = re.compile(
    r"^(tests/|\.github/|\.agents/|\.antigravity/|\.claude/|scripts/|CLAUDE\.md$|\.mcp\.json$|"
    r"pytest\.ini$|\.coveragerc$|requirements-dev\.txt$)"
)


def find_iscc() -> Path:
    candidates = [os.environ.get("ISCC", ""), shutil.which("ISCC") or ""]
    for var in ("LOCALAPPDATA", "ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(var, "")
        if base:
            candidates.append(str(Path(base) / "Programs" / "Inno Setup 6" / "ISCC.exe"))
            candidates.append(str(Path(base) / "Inno Setup 6" / "ISCC.exe"))
    for c in candidates:
        if c and Path(c).is_file():
            return Path(c)
    sys.exit("ISCC.exe not found. Install Inno Setup 6: winget install JRSoftware.InnoSetup")


def tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, timeout=60, check=True).stdout
    names = [n.decode("utf-8") for n in out.split(b"\0") if n]
    return [n for n in names if not EXCLUDE.match(n)]


def main() -> None:
    version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))["version"]
    dist = ROOT / "dist"
    stage = dist / "installer-stage"
    if stage.exists():
        shutil.rmtree(stage)
    for name in tracked_files():
        src = ROOT / name
        if not src.is_file():  # tracked but removed in the working tree
            continue
        dest = stage / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
    subprocess.run(
        [str(find_iscc()), f"/DAppVersion={version}", f"/DSourceDir={stage}", f"/DOutputDir={dist}",
         str(ROOT / "installer" / "studio.iss")],
        check=True, timeout=600,
    )
    shutil.rmtree(stage)
    print(f"Built {dist / 'Studio-Momentiv-Setup.exe'} (version {version})")


if __name__ == "__main__":
    main()
