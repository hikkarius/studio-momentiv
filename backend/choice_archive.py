"""
backend/choice_archive.py — «Архів вибору»: what the author chose in a video outlives the video.

Deleting a video removes its files, clips and marks. Before that one row goes to the table `choice_archive`
of the same database: the video's facts, every clip as it was stored (what the AI offered, the marks, moved
bounds, cuts, titles, downloads) and the transcript, packed. It is meant for statistics and for measuring the
search on real choices, so a video nobody touched is not kept. The archive never leaves the computer; only `numbers()`
(no titles, no words of the talk) goes into the problem report a friend sends on purpose.
"""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import time
import zlib
from typing import Any, Dict, List, Optional, Tuple

log = logging.getLogger("shorts_core")

Transcript = Tuple[list, list, str]  # (segments, words, lang), as transcription.load_transcript_cache gives it

SCHEMA = """
CREATE TABLE IF NOT EXISTS choice_archive (
    project_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    duration REAL NOT NULL DEFAULT 0.0,
    deleted_at REAL NOT NULL,
    project TEXT NOT NULL,   -- JSON: the row of `projects`
    clips TEXT NOT NULL,     -- JSON: the rows of `candidate_clips`, all columns
    transcript BLOB          -- zlib JSON {lang, segments, words}; NULL when there was none
);"""


def _moved(clip: Dict[str, Any], found: str, now: str) -> bool:
    return clip.get(found) is not None and abs(float(clip[found]) - float(clip[now])) > 0.05


def touched(clips: List[Dict[str, Any]]) -> bool:
    """Did the author do anything with these clips (raw rows): a mark, a download, a moved edge?"""
    return any(c.get("review_status") or (c.get("downloads") or "{}") != "{}"
               or _moved(c, "found_start_sec", "start_sec") or _moved(c, "found_end_sec", "end_sec") for c in clips)


def pack_transcript(transcript: Optional[Transcript]) -> Optional[bytes]:
    if not transcript:
        return None
    segments, words, lang = transcript
    data = {"lang": lang, "segments": segments, "words": words}
    return zlib.compress(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9)


def unpack_transcript(blob: Optional[bytes]) -> Optional[Dict[str, Any]]:
    return json.loads(zlib.decompress(blob).decode("utf-8")) if blob else None


def save(conn: sqlite3.Connection, project_id: str, transcript: Optional[Transcript] = None,
         deleted_at: Optional[float] = None) -> bool:
    """Copies the video's choices into the archive, on the caller's connection. False = nothing worth keeping."""
    project = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    clips = [dict(r) for r in conn.execute(
        "SELECT * FROM candidate_clips WHERE project_id = ? ORDER BY clip_index", (project_id,)).fetchall()]
    if not project or not touched(clips):
        return False
    conn.execute(
        "INSERT OR REPLACE INTO choice_archive (project_id, title, duration, deleted_at, project, clips, transcript) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (project_id, project["title"], project["duration"], deleted_at or time.time(),
         json.dumps(dict(project), ensure_ascii=False), json.dumps(clips, ensure_ascii=False), pack_transcript(transcript)))
    return True


def load(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    """Every archived video with its clips and transcript, newest first. A video that is back in the studio
    (restored from a daily copy) is left out, so it is not counted twice."""
    rows = conn.execute("SELECT * FROM choice_archive WHERE project_id NOT IN (SELECT id FROM projects) "
                        "ORDER BY deleted_at DESC").fetchall()
    return [{**dict(r), "project": json.loads(r["project"]), "clips": json.loads(r["clips"]),
             "transcript": unpack_transcript(r["transcript"])} for r in rows]


def raw_rows(conn: sqlite3.Connection) -> List[tuple]:
    """The archive as it is stored, to carry it over «Відновити» (see backup.py)."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'choice_archive'").fetchone():
        return []
    return [tuple(r) for r in conn.execute(
        "SELECT project_id, title, duration, deleted_at, project, clips, transcript FROM choice_archive").fetchall()]


def add_rows(conn: sqlite3.Connection, rows: List[tuple]) -> None:
    conn.executemany("INSERT OR REPLACE INTO choice_archive (project_id, title, duration, deleted_at, project, clips, transcript) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)", rows)


def _clip_numbers(c: Dict[str, Any]) -> Dict[str, Any]:
    def js(key: str, empty: str) -> Any:
        try:
            return json.loads(c.get(key) or empty)
        except (TypeError, ValueError):
            return json.loads(empty)

    cuts = [] if c.get("cuts_off") else js("cuts", "[]")
    removed = js("removed", "[]")
    return {"start": c["start_sec"], "end": c["end_sec"], "found_start": c.get("found_start_sec"), "found_end": c.get("found_end_sec"),
            "score": c["virality_score"], "status": c.get("review_status") or "",
            "why": c.get("drop_reason") or "", "reserve": bool(c.get("reserve")),
            "story": c.get("kind") == "story", "cuts": len(cuts), "cut_sec": round(sum(float(b) - float(a) for a, b in cuts), 1),
            "removed": len(removed), "removed_sec": round(sum(float(b) - float(a) for a, b in removed), 1),
            "downloads": sorted(js("downloads", "{}")), "refined": js("refined", "{}"), "unclear": bool(js("unclear", "{}"))}


def numbers(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    """The choices of every touched video, present or deleted, as bare numbers for statistics (scripts/choice_stats.py).
    The id is a hash: it only tells that two reports speak of the same video."""
    videos = [(dict(p), [dict(r) for r in conn.execute("SELECT * FROM candidate_clips WHERE project_id = ? ORDER BY clip_index",
                                                       (p["id"],)).fetchall()], False)
              for p in conn.execute("SELECT * FROM projects").fetchall()]
    videos += [(json.loads(r["project"]), json.loads(r["clips"]), True) for r in conn.execute(
        "SELECT project, clips FROM choice_archive WHERE project_id NOT IN (SELECT id FROM projects)").fetchall()]
    return [{"id": hashlib.sha256(str(p["id"]).encode("utf-8")).hexdigest()[:16], "duration": p.get("duration") or 0,
             "search_mode": p.get("search_mode") or "", "ai_model": p.get("ai_model") or "", "deleted": deleted,
             "clips": [_clip_numbers(c) for c in clips]} for p, clips, deleted in videos if touched(clips)]
