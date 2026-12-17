"""The updater script keeps yt-dlp fresh: YouTube changes every few weeks and an old yt-dlp stops downloading."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_update_script_upgrades_ytdlp():
    text = (ROOT / "installer" / "update.ps1").read_text(encoding="utf-8-sig")
    assert '"--upgrade", "yt-dlp"' in text
