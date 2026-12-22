"""The text friends read in a release is written by hand: docs/releases/v<version>.md must exist for the current version."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_current_version_has_hand_written_notes():
    version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))["version"]
    notes = ROOT / "docs" / "releases" / f"v{version}.md"
    assert notes.is_file(), f"write docs/releases/v{version}.md: friends see it in the release"
    text = notes.read_text(encoding="utf-8")
    assert len(text.strip()) > 50
    assert not re.search(r"ліценз|licen[sc]e|CONTRIBUTING|COMMERCIAL|What's Changed", text, re.I)
