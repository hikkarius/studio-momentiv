"""Which clips people take and which they reject: the author's database and friends' problem reports together. Only reads.

A report is the ZIP from «Зібрати звіт про проблему» (its `вибір.json` holds numbers only). When several reports speak of the
same video, the newest file wins.

usage: python scripts/choice_stats.py [studio_data.db | studio-report-*.zip | folder with reports] ...
"""
from __future__ import annotations

import json
import sqlite3
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import choice_archive  # noqa: E402
from backend.support_report import CHOICES_FILE  # noqa: E402

TAKEN = ("keep", "done")
NEAR_SEC = 0.5  # an edge this close was not really moved
MAX_BYTES = 50 * 1024 * 1024  # a report is somebody else's file: never unpack more than this
LENGTHS = (0, 15, 20, 30, 45, 60, 90, 10_000)
SCORES = (0, 75, 80, 85, 90, 101)
REASONS = {"boring": "нудно", "unclear": "незрозуміло", "start": "поганий початок", "cutoff": "обірвано", "repeat": "повтор", "": "без причини"}


def from_db(path: Path) -> list[dict]:
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        return choice_archive.numbers(conn)
    finally:
        conn.close()


def from_report(path: Path) -> list[dict]:
    """[] when the report has no choices (an older studio, or nothing was marked) or is broken."""
    try:
        with zipfile.ZipFile(path) as z:
            if CHOICES_FILE not in z.namelist() or z.getinfo(CHOICES_FILE).file_size > MAX_BYTES:
                return []
            videos = json.loads(z.read(CHOICES_FILE).decode("utf-8"))["videos"]
        for v in videos:
            v["id"], v["duration"] = str(v["id"]), float(v["duration"])
            for c in v["clips"]:
                c["start"], c["end"], c["score"], c["status"] = float(c["start"]), float(c["end"]), int(c["score"]), str(c["status"])
                for k in ("found_start", "found_end"):
                    c[k] = None if c.get(k) is None else float(c[k])
        return videos
    except (OSError, zipfile.BadZipFile, KeyError, TypeError, ValueError):
        return []


def gather(paths: list[Path]) -> tuple[list[dict], list[tuple[str, int]]]:
    files = [f for p in paths for f in (sorted(p.rglob("*.zip")) if p.is_dir() else [p])]
    files.sort(key=lambda f: f.stat().st_mtime)
    videos: dict[str, dict] = {}
    sources = []
    for f in files:
        got = from_report(f) if f.suffix.lower() == ".zip" else from_db(f)
        sources.append((f.name, len(got)))
        videos.update({v["id"]: v for v in got})
    return list(videos.values()), sources


def share(clips: list[dict], value, edges: tuple) -> list[tuple[str, int, int]]:
    """(range, taken, marked) for each range that has marked clips."""
    out = []
    for a, b in zip(edges, edges[1:]):
        group = [c for c in clips if a <= value(c) < b]
        if group:
            out.append((f"{a}–{b}" if b < 1000 else f"{a}+", sum(c["status"] in TAKEN for c in group), len(group)))
    return out


def collect(videos: list[dict]) -> dict:
    """Shares only over videos where something was rejected too: elsewhere «taken» says nothing about the rest."""
    fair = [v for v in videos if any(c["status"] == "drop" for c in v["clips"]) and any(c["status"] in TAKEN for c in v["clips"])]
    marked = [c for v in fair for c in v["clips"] if c["status"]]
    taken = [c for v in videos for c in v["clips"] if c["status"] in TAKEN]
    known = [c for c in taken if c.get("found_start") is not None and c.get("found_end") is not None]
    found = [c for c in marked if c.get("found_start") is not None and c.get("found_end") is not None]
    dropped = [c.get("why") if c.get("why") in REASONS else "" for v in videos for c in v["clips"] if c["status"] == "drop"]
    return {
        "why": {k: dropped.count(k) for k in REASONS if k in dropped},
        "videos": len(videos), "fair": len(fair), "marked": len(marked), "taken": sum(c["status"] in TAKEN for c in marked),
        "length": share(marked, lambda c: c["end"] - c["start"], LENGTHS),
        "found_length": share(found, lambda c: c["found_end"] - c["found_start"], LENGTHS),
        "score": share(marked, lambda c: c["score"], SCORES),
        "edges": {"clips": len(known),
                  "earlier": sum(c["start"] < c["found_start"] - NEAR_SEC for c in known),
                  "later": sum(c["start"] > c["found_start"] + NEAR_SEC for c in known),
                  "longer_end": sum(c["end"] > c["found_end"] + NEAR_SEC for c in known),
                  "shorter_end": sum(c["end"] < c["found_end"] - NEAR_SEC for c in known)},
    }


def main() -> None:
    paths = [Path(a) for a in sys.argv[1:]] or [ROOT / "studio_data.db"]
    videos, sources = gather(paths)
    for name, n in sources:
        print(f"{name}: {n} відео з вибором")
    r = collect(videos)
    print(f"\nРазом {r['videos']} відео; для часток узято {r['fair']}, де є і взяті, і відкинуті: {r['taken']} із {r['marked']} кліпів взято")
    for title, key in (("Довжина зараз, с", "length"), ("Довжина, яку дав ШІ, с", "found_length"), ("Оцінка ШІ", "score")):
        if r[key]:
            print(f"\n{title}")
            for label, a, n in r[key]:
                print(f"  {label:>7}  взято {a}/{n} ({100 * a / n:.0f}%)")
    if any(r["why"]):
        print("\nЧому не беру")
        for k, n in sorted(r["why"].items(), key=lambda x: -x[1]):
            print(f"  {REASONS[k]:>15}  {n} ({100 * n / sum(r['why'].values()):.0f}%)")
    e = r["edges"]
    print(f"\nВзяті кліпи з відомими межами ШІ: {e['clips']}. Початок раніше {e['earlier']}, пізніше {e['later']}; "
          f"кінець далі {e['longer_end']}, ближче {e['shorter_end']}")


if __name__ == "__main__":
    main()
