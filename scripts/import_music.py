"""Prepares the CC0 tracks for assets/music: the first 2.5 minutes, the loudness of the other built-in tracks, 112 kbit/s.

Usage: python scripts/import_music.py <folder with the original mp3 files>
The list of tracks is in assets/music/tracks.json (the entries with a "source"). The originals come from the FreePD
mirror github.com/0lhi/FreePD (CC0 1.0); their sha256 is checked, so a different file is never taken by mistake.
"""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parent.parent / "assets" / "music"
SECONDS, FADE, LUFS, PEAK = 150, 3, -16.0, -1.5


def _ffmpeg(*args: str) -> str:
    return subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-y", *args], capture_output=True, text=True, timeout=300, check=True).stderr


def prepare(src: Path, dst: Path) -> None:
    log = _ffmpeg("-t", str(SECONDS), "-i", str(src), "-af", "ebur128=peak=true", "-f", "null", "-")
    loud = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", log)[-1])
    peak = float(re.findall(r"Peak:\s+(-?[\d.]+) dBFS", log)[-1])
    gain = min(LUFS - loud, PEAK - peak)  # only a volume change: the music itself is not squeezed
    length = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(src)],
                                  capture_output=True, text=True, timeout=30, check=True).stdout)
    af = f"volume={gain:.2f}dB" + (f",afade=t=out:st={SECONDS - FADE}:d={FADE}" if length > SECONDS else "")
    _ffmpeg("-t", str(SECONDS), "-i", str(src), "-map", "0:a", "-map_metadata", "-1", "-af", af, "-ar", "44100", "-b:a", "112k", str(dst))


def main() -> None:
    folder = Path(sys.argv[1])
    for t in json.loads((LIB / "tracks.json").read_text(encoding="utf-8")):
        if not t.get("source"):
            continue
        src = folder / Path(t["source"]).name
        if hashlib.sha256(src.read_bytes()).hexdigest() != t["sha256"]:
            sys.exit(f"{src.name}: not the file from the list")
        prepare(src, LIB / t["file"])
        print(t["file"], (LIB / t["file"]).stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
