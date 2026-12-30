"""
backend/db.py — Lightweight, robust SQLite database for AI Video Moments Studio.
Stores projects, candidate clips, and background analyze jobs.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from typing import Any, Dict, List, Optional

from backend import choice_archive

log = logging.getLogger("shorts_core")

DB_PATH = "studio_data.db"
SKIP_MISSING_SOURCE_FILES = True


@contextmanager
def get_db():
    """Thread-safe context manager for SQLite database connection with foreign key enforcement."""
    conn = sqlite3.connect(DB_PATH, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# Finds of step 3 «Доперевірка» (code: recheck.py). A table of its own: they are not clips until the author takes them
RECHECK_SCHEMA = """
CREATE TABLE IF NOT EXISTS recheck_finds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    start_sec REAL NOT NULL,
    end_sec REAL NOT NULL,
    score INTEGER NOT NULL DEFAULT 80,
    data TEXT NOT NULL DEFAULT '{}',     -- JSON: title, hook_text, reason, caption, hashtags, signals
    state TEXT NOT NULL DEFAULT '',      -- '' = waits for the author, 'take' = became a clip, 'drop' = «Не беру»
    clip_index INTEGER,                  -- the clip a taken find became
    created_at REAL NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_recheck_proj ON recheck_finds(project_id);
"""


def init_db():
    """Initializes tables, indexes, and optimizes SQLite journal settings."""
    with get_db() as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            source_path TEXT NOT NULL,
            duration REAL NOT NULL DEFAULT 0.0,
            status TEXT NOT NULL DEFAULT 'uploaded', -- uploaded, analyzing, ready, failed
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS candidate_clips (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            clip_index INTEGER NOT NULL,
            start_sec REAL NOT NULL,
            end_sec REAL NOT NULL,
            duration REAL NOT NULL,
            virality_score INTEGER NOT NULL DEFAULT 80,
            title TEXT NOT NULL,
            hook_text TEXT NOT NULL,
            reason TEXT NOT NULL,
            caption TEXT NOT NULL DEFAULT '',
            hashtags TEXT NOT NULL DEFAULT '[]',
            is_selected INTEGER NOT NULL DEFAULT 1,
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            job_type TEXT NOT NULL, -- analyze, recheck (step 3)
            status TEXT NOT NULL DEFAULT 'queued', -- queued, running, completed, failed
            progress REAL NOT NULL DEFAULT 0.0,
            message TEXT NOT NULL DEFAULT '',
            error TEXT,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
        );

        -- Processing queue: links and uploaded videos waiting to be downloaded and analysed one by one
        CREATE TABLE IF NOT EXISTS queue_items (
            id TEXT PRIMARY KEY,
            source_url TEXT NOT NULL DEFAULT '',
            project_id TEXT,
            title TEXT NOT NULL DEFAULT '',
            clips_count INTEGER NOT NULL DEFAULT 0, -- 0 = auto (by video length)
            filter_mode TEXT NOT NULL DEFAULT 'Viral Hooks',
            language TEXT NOT NULL DEFAULT '', -- '' = the language from the settings, else uk/en/auto/...
            status TEXT NOT NULL DEFAULT 'waiting', -- waiting, downloading, analyzing, limit, done, failed
            progress REAL NOT NULL DEFAULT 0.0,
            message TEXT NOT NULL DEFAULT '',
            error TEXT,
            job_id TEXT,
            position REAL NOT NULL,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_candidates_proj ON candidate_clips(project_id);
        CREATE INDEX IF NOT EXISTS idx_jobs_proj ON jobs(project_id);
        """)

        # Migration safe-check: if older DB lacks caption or hashtags in candidate_clips
        cursor = conn.execute("PRAGMA table_info(candidate_clips);")
        columns = [row["name"] for row in cursor.fetchall()]
        if "caption" not in columns:
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN caption TEXT NOT NULL DEFAULT '';")
        if "hashtags" not in columns:
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN hashtags TEXT NOT NULL DEFAULT '[]';")
        if "review_status" not in columns:
            # '' = new, 'keep' = in work, 'done' = finished (files freed), 'drop' = rejected
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN review_status TEXT NOT NULL DEFAULT '';")
        if "vertical_opts" not in columns:
            # JSON: vertical 9:16 export settings of the clip (caption style, framing, word edits)
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN vertical_opts TEXT NOT NULL DEFAULT '{}';")

        if "cuts" not in columns:
            # JSON: pauses cut out of the clip («Прибрати паузи»), absolute seconds [[a, b], ...]
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN cuts TEXT NOT NULL DEFAULT '[]';")

        if "cuts_off" not in columns:
            # 1 = the pause cuts are switched off for this clip (they stay saved, nothing is cut)
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN cuts_off INTEGER NOT NULL DEFAULT 0;")

        if "splits" not in columns:
            # JSON: moments where the author cut the clip with S (absolute seconds). They cut nothing, only mark the pieces
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN splits TEXT NOT NULL DEFAULT '[]';")
        if "removed" not in columns:
            # JSON: pieces the author deleted from the clip, absolute seconds [[a, b], ...]; no pause setting touches them
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN removed TEXT NOT NULL DEFAULT '[]';")

        if "ban_risk" not in columns:
            # JSON: the AI's ban-risk score for the clip (see ban_risk.py), {} until asked
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN ban_risk TEXT NOT NULL DEFAULT '{}';")
        if "mutes" not in columns:
            # JSON: sound muted on swear / risky words, [[start, end, kind], ...] in absolute seconds
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN mutes TEXT NOT NULL DEFAULT '[]';")
        if "mutes_off" not in columns:
            # 1 = the mutes are switched off for this clip (they stay saved, nothing is muted)
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN mutes_off INTEGER NOT NULL DEFAULT 0;")

        if "reserve" not in columns:
            # 1 = «Запас»: a weaker clip, kept out of «Нові» so the shelf is not flooded
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN reserve INTEGER NOT NULL DEFAULT 0;")
            for (pid,) in conn.execute("SELECT DISTINCT project_id FROM candidate_clips").fetchall():
                _mark_reserve(conn, pid, only_new=True)

        queue_columns = [row["name"] for row in conn.execute("PRAGMA table_info(queue_items);").fetchall()]
        # per-video choices from the window «Налаштування для цього відео»: '' = not chosen
        if "framing" not in queue_columns:
            conn.execute("ALTER TABLE queue_items ADD COLUMN framing TEXT NOT NULL DEFAULT '';")
        if "quality" not in queue_columns:
            conn.execute("ALTER TABLE queue_items ADD COLUMN quality TEXT NOT NULL DEFAULT '';")
        project_columns = [row["name"] for row in conn.execute("PRAGMA table_info(projects);").fetchall()]
        if "default_framing" not in project_columns:  # auto | blur | stream; '' = the old behaviour
            conn.execute("ALTER TABLE projects ADD COLUMN default_framing TEXT NOT NULL DEFAULT '';")
        if "folder_id" not in project_columns:  # '' = not in any folder (home page «Без папки»)
            conn.execute("ALTER TABLE projects ADD COLUMN folder_id TEXT NOT NULL DEFAULT '';")
        conn.execute("""
        CREATE TABLE IF NOT EXISTS folders (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            created_at REAL NOT NULL
        );""")
        if "language" not in queue_columns:
            conn.execute("ALTER TABLE queue_items ADD COLUMN language TEXT NOT NULL DEFAULT '';")
        # status 'limit' = paused until the Gemini free limit resets: resume_at (unix time),
        # limit_daily (1 = the per-day limit), limit_hits (pauses in a row, for the back-off)
        if "resume_at" not in queue_columns:
            conn.execute("ALTER TABLE queue_items ADD COLUMN resume_at REAL NOT NULL DEFAULT 0;")
        if "limit_daily" not in queue_columns:
            conn.execute("ALTER TABLE queue_items ADD COLUMN limit_daily INTEGER NOT NULL DEFAULT 0;")
        if "limit_hits" not in queue_columns:
            conn.execute("ALTER TABLE queue_items ADD COLUMN limit_hits INTEGER NOT NULL DEFAULT 0;")
        # why it waits: '' = Gemini limit, 'overload' = Google's servers were overloaded
        if "limit_reason" not in queue_columns:
            conn.execute("ALTER TABLE queue_items ADD COLUMN limit_reason TEXT NOT NULL DEFAULT '';")

        if "title_variants" not in columns:
            # JSON: hook titles the AI offered for the 9:16 title, [{"text": ..., "kind": ...}, ...]
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN title_variants TEXT NOT NULL DEFAULT '[]';")
        if "title_chat" not in columns:
            # JSON: the author's wishes about the title and the answers, [{"wish": ..., "variants": [...]}, ...]
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN title_chat TEXT NOT NULL DEFAULT '[]';")

        # Named looks for 9:16 clips («Подкаст», «Стрім»): JSON of vertical_render.TEMPLATE_FIELDS
        conn.execute("""
        CREATE TABLE IF NOT EXISTS vertical_templates (
            name TEXT PRIMARY KEY,
            opts TEXT NOT NULL,
            updated_at REAL NOT NULL
        );""")

        # «Швидко»: the user's own look in place of a ready one, per framing (auto | blur | stream)
        conn.execute("""
        CREATE TABLE IF NOT EXISTS quick_looks (
            mode TEXT NOT NULL,
            slot TEXT NOT NULL,
            opts TEXT NOT NULL,
            updated_at REAL NOT NULL,
            PRIMARY KEY (mode, slot)
        );""")

        # Which offered title the author picked: the AI is shown these to learn the author's taste
        conn.execute("""
        CREATE TABLE IF NOT EXISTS title_choices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id TEXT NOT NULL,
            clip_index INTEGER NOT NULL,
            kind TEXT NOT NULL,
            text TEXT NOT NULL,
            created_at REAL NOT NULL
        );""")
        if "search_mode" not in queue_columns:
            # no longer used (the experimental search was removed); the column stays so old databases keep working
            conn.execute("ALTER TABLE queue_items ADD COLUMN search_mode TEXT NOT NULL DEFAULT '';")
        if "stories" not in queue_columns:
            # «Довгі історії»: '' = the default from the settings, 'on' / 'off'
            conn.execute("ALTER TABLE queue_items ADD COLUMN stories TEXT NOT NULL DEFAULT '';")

        project_columns = [row["name"] for row in conn.execute("PRAGMA table_info(projects);").fetchall()]
        if "search_mode" not in project_columns:
            # how the current clips were searched: a FilterMode value, "Auto: " before it when «Авто» picked it
            # (before 1.11: 'classic' / 'experimental' or empty, means unknown)
            conn.execute("ALTER TABLE projects ADD COLUMN search_mode TEXT NOT NULL DEFAULT '';")
        if "ai_model" not in project_columns:
            # the Gemini model that chose the current clips ('' = unknown, before this was saved)
            conn.execute("ALTER TABLE projects ADD COLUMN ai_model TEXT NOT NULL DEFAULT '';")
        if "search_note" not in project_columns:
            # why «Авто» picked that mode, in Ukrainian ('' = the mode was chosen by hand or an ordinary talk)
            conn.execute("ALTER TABLE projects ADD COLUMN search_note TEXT NOT NULL DEFAULT '';")
        if "source_url" not in project_columns:
            # the link the video was downloaded from ('' = a file from the computer)
            conn.execute("ALTER TABLE projects ADD COLUMN source_url TEXT NOT NULL DEFAULT '';")
        if "signals" not in columns:
            # JSON: why the audience liked the clip, ["loud" (laughter, applause), "chat"]
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN signals TEXT NOT NULL DEFAULT '[]';")
        if "unclear" not in columns:
            # JSON: the clip makes no sense without the talk before it (see start_check.py), {} = clear or not checked
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN unclear TEXT NOT NULL DEFAULT '{}';")
        if "found_start_sec" not in columns:
            # where the clip began when the AI found it; start_sec against it shows whether the author moved the start
            # (examples for start_check.py). NULL = found before this was saved, or a piece cut off another clip
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN found_start_sec REAL;")
        if "found_end_sec" not in columns:
            # the same for the end
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN found_end_sec REAL;")
        if "downloads" not in columns:
            # JSON: the last download of each format and the bounds it had, {"16x9": {"at", "start", "end"}, "9x16": …}
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN downloads TEXT NOT NULL DEFAULT '{}';")
        if "drop_reason" not in columns:
            # why the author rejected the clip, one of DROP_REASONS ('' = no reason given, or the clip is not «Не беру»)
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN drop_reason TEXT NOT NULL DEFAULT '';")
        conn.executescript(choice_archive.SCHEMA)
        conn.executescript(RECHECK_SCHEMA)
        if "refined" not in columns:
            # JSON from bounds_refine.py: {"was": [start, end], "now": [start, end]} or {"was": ..., "failed": true},
            # {} = not asked. Against start_sec/end_sec it shows whether the author agreed (scripts/bounds_stats.py)
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN refined TEXT NOT NULL DEFAULT '{}';")
        if "kind" not in columns:
            # '' = a short clip, 'story' = «Довга історія» (1–3 min), split_sec = where «Частина 2» starts,
            # story_view = 'whole' (one clip) or 'parts' (two clips)
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN kind TEXT NOT NULL DEFAULT '';")
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN split_sec REAL;")
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN story_view TEXT NOT NULL DEFAULT 'whole';")
        if "story_group" not in columns:
            # pieces of one clip that was cut into parts share this number (the first piece's clip_index); NULL = alone
            conn.execute("ALTER TABLE candidate_clips ADD COLUMN story_group INTEGER;")


def new_shelf_size(duration_sec: float) -> int:
    """How many of the best clips go to «Нові»: about one per 90 s of video, 5…15."""
    return max(5, min(15, int(round(float(duration_sec or 0) / 90))))


def _mark_reserve(conn: Any, project_id: str, only_new: bool = False) -> None:
    """
    Puts every clip outside the project's top N (by AI score) into «Запас».
    only_new: touch only clips nobody has reviewed yet (review_status '').
    """
    row = conn.execute("SELECT duration FROM projects WHERE id = ?", (project_id,)).fetchone()
    n = new_shelf_size(row["duration"] if row else 0)
    clips = conn.execute(
        "SELECT clip_index, virality_score, review_status FROM candidate_clips WHERE project_id = ? AND kind = ''",
        (project_id,),
    ).fetchall()
    ranked = sorted(clips, key=lambda r: (-int(r["virality_score"] or 0), r["clip_index"]))
    for pos, r in enumerate(ranked):
        if only_new and r["review_status"]:
            continue
        conn.execute(
            "UPDATE candidate_clips SET reserve = ? WHERE project_id = ? AND clip_index = ?",
            (1 if pos >= n else 0, project_id, r["clip_index"]),
        )


def with_ranks(clips: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Adds honest display scores: rank_score spreads the project's clips from 99 (best) to 40 (worst) by rank
    (equal AI scores share one), and tier is 'top' (best 20 %, at least 3), 'good' (next 30 %) or ''.
    The raw AI score (virality_score) is left as it is.
    """
    n = len(clips)
    scores = [int(c.get("virality_score") or 0) for c in clips]
    uniq = sorted(set(scores), reverse=True)
    pos = {s: i for i, s in enumerate(uniq)}
    n_top = min(n, max(3, math.ceil(n * 0.2)))
    n_good = math.ceil(n * 0.3)
    for c, s in zip(clips, scores):
        i = pos[s]
        c["rank_score"] = 99 if len(uniq) == 1 else round(99 - 59 * i / (len(uniq) - 1))
        better = sum(1 for x in scores if x > s)
        c["tier"] = "top" if better < n_top else "good" if better < n_top + n_good else ""
    return clips


def _parse_score(raw_score: Any, default: int = 85) -> int:
    """Defensively parses score values (int, float, '92/100', None) without raising ValueError."""
    if isinstance(raw_score, (int, float)):
        return int(raw_score)
    if isinstance(raw_score, str):
        m = re.search(r"\d+", raw_score)
        if m:
            return int(m.group(0))
    return default


def create_project(project_id: str, title: str, source_path: str, duration: float) -> Dict[str, Any]:
    now = time.time()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO projects (id, title, source_path, duration, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'uploaded', ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET "
            "title = excluded.title, source_path = excluded.source_path, "
            "duration = excluded.duration, status = excluded.status, updated_at = excluded.updated_at",
            (project_id, title, source_path, duration, now, now),
        )
    return get_project(project_id)


FRAMINGS = ("auto", "blur", "stream")


def set_project_framing(project_id: str, framing: str) -> None:
    """The framing for vertical clips picked when the video was added (auto | blur | stream)."""
    if framing not in FRAMINGS:
        return
    with get_db() as conn:
        conn.execute("UPDATE projects SET default_framing = ? WHERE id = ?", (framing, project_id))


def get_project(project_id: str) -> Optional[Dict[str, Any]]:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if not row:
            return None
        return dict(row)


# ─── Folders on the home page (one folder per video, no nesting) ─────────────

def list_folders() -> List[Dict[str, Any]]:
    with get_db() as conn:
        return [dict(r) for r in conn.execute("SELECT id, name, created_at FROM folders ORDER BY created_at, name").fetchall()]


def _clean_folder_name(name: str) -> str:
    name = re.sub(r"\s+", " ", (name or "").strip())
    if not name:
        raise ValueError("Напиши назву папки.")
    if len(name) > 60:
        raise ValueError("Назва папки задовга (до 60 символів).")
    return name


def _name_taken(conn, name: str, except_id: str = "") -> bool:
    for r in conn.execute("SELECT id, name FROM folders").fetchall():
        if r["id"] != except_id and r["name"].casefold() == name.casefold():
            return True
    return False


def create_folder(name: str, project_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    """Creates a folder (names are unique, case-insensitively) and puts the given videos into it."""
    import uuid
    name = _clean_folder_name(name)
    fid = "f_" + uuid.uuid4().hex[:10]
    with get_db() as conn:
        if _name_taken(conn, name):
            raise ValueError(f"Папка «{name}» вже є.")
        conn.execute("INSERT INTO folders (id, name, created_at) VALUES (?, ?, ?)", (fid, name, time.time()))
        for pid in project_ids or []:
            conn.execute("UPDATE projects SET folder_id = ? WHERE id = ?", (fid, pid))
    return {"id": fid, "name": name}


def rename_folder(folder_id: str, name: str) -> Optional[Dict[str, Any]]:
    name = _clean_folder_name(name)
    with get_db() as conn:
        if not conn.execute("SELECT 1 FROM folders WHERE id = ?", (folder_id,)).fetchone():
            return None
        if _name_taken(conn, name, folder_id):
            raise ValueError(f"Папка «{name}» вже є.")
        conn.execute("UPDATE folders SET name = ? WHERE id = ?", (name, folder_id))
    return {"id": folder_id, "name": name}


def delete_folder(folder_id: str) -> bool:
    """Removes the folder only: its videos stay and go back to «Без папки»."""
    with get_db() as conn:
        conn.execute("UPDATE projects SET folder_id = '' WHERE folder_id = ?", (folder_id,))
        return conn.execute("DELETE FROM folders WHERE id = ?", (folder_id,)).rowcount > 0


def set_project_folder(project_id: str, folder_id: str) -> bool:
    """Moves a video into a folder ('' = out of any folder). False if the video or the folder is unknown."""
    with get_db() as conn:
        if folder_id and not conn.execute("SELECT 1 FROM folders WHERE id = ?", (folder_id,)).fetchone():
            return False
        return conn.execute("UPDATE projects SET folder_id = ? WHERE id = ?", (folder_id or "", project_id)).rowcount > 0


def update_project_status(project_id: str, status: str):
    with get_db() as conn:
        conn.execute(
            "UPDATE projects SET status = ?, updated_at = ? WHERE id = ?",
            (status, time.time(), project_id),
        )


def set_project_source_url(project_id: str, url: str) -> None:
    with get_db() as conn:
        conn.execute("UPDATE projects SET source_url = ? WHERE id = ?", (url or "", project_id))


def get_project_source_url(project_id: str) -> str:
    """The video's link: saved on the project, or (videos added before that) the queue item that downloaded it."""
    with get_db() as conn:
        row = conn.execute("SELECT source_url FROM projects WHERE id = ?", (project_id,)).fetchone()
        if row and row["source_url"]:
            return row["source_url"]
        row = conn.execute(
            "SELECT source_url FROM queue_items WHERE project_id = ? AND source_url != '' ORDER BY created_at DESC LIMIT 1",
            (project_id,),
        ).fetchone()
        return row["source_url"] if row else ""


def set_project_ai_model(project_id: str, model: str) -> None:
    with get_db() as conn:
        conn.execute("UPDATE projects SET ai_model = ? WHERE id = ?", (model or "", project_id))


def set_project_search(project_id: str, mode: str, auto_note: Optional[str] = None) -> None:
    """Remembers how the clips were searched. auto_note: None = the mode was chosen by hand, else why «Авто» picked it."""
    with get_db() as conn:
        conn.execute("UPDATE projects SET search_mode = ?, search_note = ? WHERE id = ?",
                     (mode if auto_note is None else f"Auto: {mode}", auto_note or "", project_id))


def save_candidate_clips(project_id: str, clips: List[Dict[str, Any]], keep_reviewed: bool = False):
    """
    Replaces the project's clips with `clips`.
    keep_reviewed (a repeated search): clips the user already marked («В роботі», «Виконані», «Не беру»)
    stay as they are, and a new clip that mostly repeats one of them is skipped.
    """
    with get_db() as conn:
        kept: list = []
        if keep_reviewed:
            kept = conn.execute(
                "SELECT clip_index, start_sec, end_sec, kind FROM candidate_clips WHERE project_id = ? AND review_status != ''",
                (project_id,),
            ).fetchall()
            conn.execute("DELETE FROM candidate_clips WHERE project_id = ? AND review_status = ''", (project_id,))
        else:
            conn.execute("DELETE FROM candidate_clips WHERE project_id = ?", (project_id,))

        def repeats_kept(start: float, end: float, kind: str) -> bool:
            for k in kept:
                if (k["kind"] or "") != kind:
                    continue  # a story may hold a short clip the author kept: both stay
                inter = min(end, k["end_sec"]) - max(start, k["start_sec"])
                shorter = max(0.1, min(end - start, k["end_sec"] - k["start_sec"]))
                if inter / shorter > 0.5:
                    return True
            return False

        idx = max([k["clip_index"] for k in kept] + [0])
        for c in clips:
            start = float(c.get("start", 0.0))
            end = float(c.get("end", 0.0))
            kind = "story" if c.get("kind") == "story" else ""
            if kept and repeats_kept(start, end, kind):
                continue
            idx += 1
            clip_id = f"{project_id}_clip_{idx}"
            dur = max(0.0, end - start)
            raw_score = c.get("score") if c.get("score") is not None else c.get("virality_score")
            score = _parse_score(raw_score, default=85)
            title = str(c.get("title") or f"Кліп #{idx}")
            raw_hook = c.get("hook_text") or c.get("hook")
            hook = raw_hook if isinstance(raw_hook, str) and raw_hook.strip() else title
            reason = str(c.get("reason") or "Обрано алгоритмом вірусності")
            caption = str(c.get("caption") or "")
            tags = c.get("hashtags")
            tags_json = json.dumps(tags if isinstance(tags, list) else ["#shorts", "#відео"])
            sig = c.get("signals")
            sig_json = json.dumps([str(x) for x in sig] if isinstance(sig, list) else [])

            split = c.get("split") if kind else None
            conn.execute(
                "INSERT INTO candidate_clips (id, project_id, clip_index, start_sec, end_sec, duration, "
                "virality_score, title, hook_text, reason, caption, hashtags, signals, unclear, refined, is_selected, kind, split_sec, found_start_sec, found_end_sec) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)",
                (clip_id, project_id, idx, start, end, dur, score, title, hook, reason, caption, tags_json, sig_json,
                 json.dumps(c["unclear"] if isinstance(c.get("unclear"), dict) else {}, ensure_ascii=False),
                 json.dumps(c["refined"] if isinstance(c.get("refined"), dict) else {}),
                 kind, float(split) if isinstance(split, (int, float)) else None, start, end),
            )
        _mark_reserve(conn, project_id, only_new=keep_reviewed)


def _clip_row(row: Any) -> Dict[str, Any]:
    """sqlite row → clip dict with JSON columns decoded."""
    d = dict(row)
    try:
        d["hashtags"] = json.loads(d.get("hashtags") or "[]")
    except Exception:
        d["hashtags"] = []
    try:
        vo = json.loads(d.get("vertical_opts") or "{}")
        d["vertical_opts"] = vo if isinstance(vo, dict) else {}
    except Exception:
        d["vertical_opts"] = {}
    try:
        cuts = json.loads(d.get("cuts") or "[]")
        d["cuts"] = cuts if isinstance(cuts, list) else []
    except Exception:
        d["cuts"] = []
    for key in ("splits", "removed"):
        try:
            val = json.loads(d.get(key) or "[]")
            d[key] = val if isinstance(val, list) else []
        except Exception:
            d[key] = []
    try:
        mutes = json.loads(d.get("mutes") or "[]")
        d["mutes"] = mutes if isinstance(mutes, list) else []
    except Exception:
        d["mutes"] = []
    try:
        br = json.loads(d.get("ban_risk") or "{}")
        d["ban_risk"] = br if isinstance(br, dict) else {}
    except Exception:
        d["ban_risk"] = {}
    try:
        tv = json.loads(d.get("title_variants") or "[]")
        d["title_variants"] = tv if isinstance(tv, list) else []
    except Exception:
        d["title_variants"] = []
    try:
        tc = json.loads(d.get("title_chat") or "[]")
        d["title_chat"] = tc if isinstance(tc, list) else []
    except Exception:
        d["title_chat"] = []
    try:
        sig = json.loads(d.get("signals") or "[]")
        d["signals"] = sig if isinstance(sig, list) else []
    except Exception:
        d["signals"] = []
    try:
        un = json.loads(d.get("unclear") or "{}")
        d["unclear"] = un if isinstance(un, dict) else {}
    except Exception:
        d["unclear"] = {}
    try:
        dl = json.loads(d.get("downloads") or "{}")
        d["downloads"] = dl if isinstance(dl, dict) else {}
    except Exception:
        d["downloads"] = {}
    try:
        rf = json.loads(d.get("refined") or "{}")
        d["refined"] = rf if isinstance(rf, dict) else {}
    except Exception:
        d["refined"] = {}
    return d


def candidate_clip_counts(project_ids: List[str]) -> Dict[str, int]:
    """How many clips each of these videos has now (videos without clips are left out)."""
    if not project_ids:
        return {}
    with get_db() as conn:
        rows = conn.execute(
            f"SELECT project_id, COUNT(*) AS n FROM candidate_clips WHERE project_id IN ({', '.join('?' * len(project_ids))}) "
            "GROUP BY project_id", project_ids).fetchall()
    return {r["project_id"]: r["n"] for r in rows}


def get_candidate_clips(project_id: str) -> List[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM candidate_clips WHERE project_id = ? ORDER BY clip_index ASC",
            (project_id,),
        ).fetchall()
        return with_ranks([_clip_row(r) for r in rows])


def update_clip_bounds(
    project_id: str,
    clip_index: int,
    new_start: float,
    new_end: float,
) -> Optional[Dict[str, Any]]:
    """Updates start_sec, end_sec, and duration of a candidate clip in SQLite."""
    new_start = round(float(new_start), 2)
    new_end = round(float(new_end), 2)
    dur = round(max(0.0, new_end - new_start), 2)
    with get_db() as conn:
        cursor = conn.execute(
            "UPDATE candidate_clips SET start_sec = ?, end_sec = ?, duration = ? "
            "WHERE project_id = ? AND clip_index = ?",
            (new_start, new_end, dur, project_id, clip_index),
        )
        if cursor.rowcount == 0:
            return None
        row = conn.execute(
            "SELECT * FROM candidate_clips WHERE project_id = ? AND clip_index = ?",
            (project_id, clip_index),
        ).fetchone()
        if not row:
            return None
        return _clip_row(row)


MIN_PIECE = 5.0  # a piece the author cuts by hand is never shorter than this
STORY_KIND_MIN = 60.0  # a piece at least this long stays «Довга історія»; shorter ones become ordinary clips
MERGE_MAX_GAP = 10.0  # clips further apart than this (seconds of video between them) are not neighbours
MERGE_MAX_LEN = 240.0  # what a glued clip plays (without the cut-out gap) never gets longer than this
MERGE_MAX_SPAN = 1800.0  # clips further apart than this (first start .. last end) are not glued


def seam_cuts(clip: Dict[str, Any]) -> List[List[float]]:
    """The seams of a clip glued from far-apart clips: its saved cuts longer than MERGE_MAX_GAP (the video between the pieces).
    They are part of the clip's shape, not pauses: they stay cut while the pauses are switched off or all returned."""
    start, end = float(clip["start_sec"]), float(clip["end_sec"])
    return sorted([float(x), float(y)] for x, y in (clip.get("cuts") or [])
                  if start <= float(x) and float(y) <= end and float(y) - float(x) > MERGE_MAX_GAP)


def removed_pieces(clip: Dict[str, Any]) -> List[List[float]]:
    """The pieces the author deleted from the clip, inside its current bounds (one that sticks out is clamped)."""
    start, end = float(clip["start_sec"]), float(clip["end_sec"])
    out = [[max(float(a), start), min(float(b), end)] for a, b in (clip.get("removed") or [])]
    return sorted(p for p in out if p[1] > p[0])


def _own_cuts(clip: Dict[str, Any], pieces: List[tuple]) -> Dict[str, str]:
    """`splits` and `removed` of a clip as JSON columns, only what lies inside `pieces` [(a, b), ...]."""
    removed = [[max(x, a), min(y, b)] for a, b in pieces for x, y in removed_pieces(clip)]
    return {"splits": json.dumps([t for t in clip.get("splits") or [] if any(a < float(t) < b for a, b in pieces)]),
            "removed": json.dumps(sorted(p for p in removed if p[1] > p[0]))}


def drop_glued_piece(project_id: str, clip_index: int, piece: int) -> Optional[Dict[str, Any]]:
    """
    «Прибрати кліп N»: takes one piece (1-based, in time order) out of a glued clip; the rest stay glued.
    The clip keeps its number, state and settings. None when the clip is not glued or `piece` is out of range.
    """
    with get_db() as conn:
        row = conn.execute("SELECT * FROM candidate_clips WHERE project_id = ? AND clip_index = ?",
                           (project_id, clip_index)).fetchone()
        if not row:
            return None
        src = _clip_row(row)
        seams = seam_cuts(src)
        if not seams or not 1 <= piece <= len(seams) + 1:
            return None
        edges = [float(src["start_sec"]), *[x for sm in seams for x in sm], float(src["end_sec"])]
        pieces = [(a, b) for a, b in zip(edges[::2], edges[1::2])]
        del pieces[piece - 1]
        start, end = pieces[0][0], pieces[-1][1]
        inside = lambda x, y: any(a <= x and y <= b for a, b in pieces)  # noqa: E731
        cuts = [[float(x), float(y)] for x, y in (src["cuts"] or []) if inside(float(x), float(y))]
        cuts += [[pieces[k][1], pieces[k + 1][0]] for k in range(len(pieces) - 1)]  # the seams between what is left
        mutes = [m for m in (src["mutes"] or []) if inside(float(m[0]), float(m[1]))]
        dur = round(end - start, 2)
        played = sum(b - a for a, b in pieces)
        conn.execute("UPDATE candidate_clips SET start_sec = ?, end_sec = ?, duration = ?, kind = ?, split_sec = NULL, "
                     "story_view = 'whole', cuts = ?, mutes = ?, splits = ?, removed = ? WHERE project_id = ? AND clip_index = ?",
                     (start, end, dur, _kind_for(played, True), json.dumps(sorted(cuts)), json.dumps(mutes),
                      *_own_cuts(src, pieces).values(), project_id, clip_index))
        rows = conn.execute("SELECT * FROM candidate_clips WHERE project_id = ?", (project_id,)).fetchall()
    return next((c for c in with_ranks([_clip_row(r) for r in rows]) if c["clip_index"] == clip_index), None)


def _played_pieces(clip: Dict[str, Any]) -> List[tuple]:
    """The stretches of the video a clip really plays: the whole clip, or the pieces of a glued clip between its seams."""
    edges = [float(clip["start_sec"]), *[x for sm in seam_cuts(clip) for x in sm], float(clip["end_sec"])]
    return list(zip(edges[::2], edges[1::2]))


def glue_layout(a: Dict[str, Any], b: Dict[str, Any]) -> List[tuple]:
    """
    The pieces two clips (each maybe glued already) play once glued, in time order. Pieces that overlap or lie up to
    MERGE_MAX_GAP apart become one (the short gap plays); further apart they stay pieces with a seam between them.
    """
    out: List[list] = []
    for x, y in sorted(_played_pieces(a) + _played_pieces(b)):
        if out and x <= out[-1][1] + MERGE_MAX_GAP:
            out[-1][1] = max(out[-1][1], y)
        else:
            out.append([x, y])
    return [(x, y) for x, y in out]


def unglue_clip(project_id: str, clip_index: int, at: float) -> Optional[List[Dict[str, Any]]]:
    """
    Undoes one seam of a glued clip: the piece before the seam keeps the clip's number, the piece after it becomes a new
    clip of its own (same state, texts and 9:16 settings). `at` is any moment inside the seam. Returns both or None.
    """
    with get_db() as conn:
        row = conn.execute("SELECT * FROM candidate_clips WHERE project_id = ? AND clip_index = ?",
                           (project_id, clip_index)).fetchone()
        if not row:
            return None
        src = _clip_row(row)
        seam = next(([a, b] for a, b in seam_cuts(src) if a - 0.01 <= float(at) <= b + 0.01), None)
        if not seam:
            return None
        title = _part_suffix(src["title"]) or src["title"]
        idx = conn.execute("SELECT COALESCE(MAX(clip_index), 0) AS m FROM candidate_clips WHERE project_id = ?",
                           (project_id,)).fetchone()["m"] + 1
        out = []
        for k, (a, b) in enumerate(((float(src["start_sec"]), seam[0]), (seam[1], float(src["end_sec"])))):
            cuts = [[x, y] for x, y in (src["cuts"] or []) if a <= float(x) and float(y) <= b]
            mutes = [m for m in (src["mutes"] or []) if a <= float(m[0]) and float(m[1]) <= b]
            dur = round(b - a, 2)
            played = dur - sum(y - x for x, y in cuts if y - x > MERGE_MAX_GAP)
            vals = dict(start_sec=a, end_sec=b, duration=dur, title=title, kind=_kind_for(played, True), split_sec=None,
                        story_view="whole", cuts=json.dumps(cuts), mutes=json.dumps(mutes), **_own_cuts(src, [(a, b)]))
            if k == 0:
                sets = ", ".join(f"{c} = ?" for c in vals)
                conn.execute(f"UPDATE candidate_clips SET {sets} WHERE project_id = ? AND clip_index = ?",
                             (*vals.values(), project_id, clip_index))
                out.append(clip_index)
            else:
                data = dict(row)
                data.update(vals)
                data.update(id=f"{project_id}_clip_{idx}", clip_index=idx, story_group=None, found_start_sec=None, found_end_sec=None, downloads="{}", refined="{}")
                conn.execute(f"INSERT INTO candidate_clips ({', '.join(data)}) VALUES ({', '.join('?' * len(data))})",
                             tuple(data.values()))
                out.append(idx)
        rows = conn.execute("SELECT * FROM candidate_clips WHERE project_id = ?", (project_id,)).fetchall()
    return [c for c in with_ranks([_clip_row(r) for r in rows]) if c["clip_index"] in out]


def _part_suffix(title: str) -> str:
    return re.sub(r"\s*·\s*(?:Частина\s*)?\d+/\d+$", "", title or "").strip()


def _kind_for(duration: float, was_story: bool) -> str:
    return "story" if duration >= STORY_KIND_MIN else ""


def _renumber_group(conn: Any, project_id: str, group: Optional[int]) -> None:
    """Titles «… · 1/3» of a group's pieces by time; a group left with one piece is dissolved."""
    if not group:
        return
    rows = conn.execute("SELECT clip_index, title FROM candidate_clips WHERE project_id = ? AND story_group = ? "
                        "ORDER BY start_sec", (project_id, group)).fetchall()
    n = len(rows)
    for k, r in enumerate(rows, 1):
        base = _part_suffix(r["title"]) or r["title"]
        if n >= 2:
            conn.execute("UPDATE candidate_clips SET title = ? WHERE project_id = ? AND clip_index = ?",
                         (f"{base} · {k}/{n}", project_id, r["clip_index"]))
        else:
            conn.execute("UPDATE candidate_clips SET title = ?, story_group = NULL WHERE project_id = ? AND clip_index = ?",
                         (base, project_id, r["clip_index"]))


def split_clip(project_id: str, clip_index: int, cuts: List[float]) -> Optional[List[Dict[str, Any]]]:
    """
    Divides a clip at `cuts` (absolute seconds) into len(cuts)+1 clips. The first keeps the clip's number and state;
    the others get new numbers and copy its state, texts and 9:16 settings. Returns the new list of the pieces or None.
    """
    with get_db() as conn:
        row = conn.execute("SELECT * FROM candidate_clips WHERE project_id = ? AND clip_index = ?",
                           (project_id, clip_index)).fetchone()
        if not row:
            return None
        src = _clip_row(row)
        start, end = float(src["start_sec"]), float(src["end_sec"])
        edges = [start, *[round(float(c), 2) for c in cuts], end]
        n = len(edges) - 1
        title = _part_suffix(src["title"]) or src["title"]
        group = src.get("story_group") or clip_index
        idx = conn.execute("SELECT COALESCE(MAX(clip_index), 0) AS m FROM candidate_clips WHERE project_id = ?",
                           (project_id,)).fetchone()["m"]
        out_idx: List[int] = []
        for k in range(n):
            a, b = edges[k], edges[k + 1]
            dur = round(b - a, 2)
            pcuts = [[x, y] for x, y in (src["cuts"] or []) if a <= float(x) and float(y) <= b]
            pmutes = [m for m in (src["mutes"] or []) if a <= float(m[0]) and float(m[1]) <= b]
            vals = dict(start_sec=a, end_sec=b, duration=dur, title=f"{title} · {k + 1}/{n}",
                        kind=_kind_for(dur, src.get("kind") == "story"), split_sec=None, story_view="whole",
                        cuts=json.dumps(pcuts), mutes=json.dumps(pmutes), story_group=group, **_own_cuts(src, [(a, b)]))
            if k == 0:
                sets = ", ".join(f"{c} = ?" for c in vals)
                conn.execute(f"UPDATE candidate_clips SET {sets} WHERE project_id = ? AND clip_index = ?",
                             (*vals.values(), project_id, clip_index))
                out_idx.append(clip_index)
            else:
                idx += 1
                data = dict(row)
                data.update(vals)
                data["id"] = f"{project_id}_clip_{idx}"
                data["clip_index"] = idx
                data["found_start_sec"] = data["found_end_sec"] = None
                data["downloads"] = "{}"
                data["refined"] = "{}"
                cols = ", ".join(data)
                conn.execute(f"INSERT INTO candidate_clips ({cols}) VALUES ({', '.join('?' * len(data))})",
                             tuple(data.values()))
                out_idx.append(idx)
        _renumber_group(conn, project_id, group)
        rows = conn.execute("SELECT * FROM candidate_clips WHERE project_id = ?", (project_id,)).fetchall()
    ranked = with_ranks([_clip_row(r) for r in rows])
    return [c for c in ranked if c["clip_index"] in out_idx]


def move_seam(project_id: str, first_index: int, second_index: int, at: float) -> Optional[List[Dict[str, Any]]]:
    """Moves the border between two neighbouring pieces (first ends, second starts) to `at`; each stays ≥ MIN_PIECE long."""
    at = round(float(at), 2)
    with get_db() as conn:
        rows = {r["clip_index"]: _clip_row(r) for r in conn.execute(
            "SELECT * FROM candidate_clips WHERE project_id = ? AND clip_index IN (?, ?)",
            (project_id, first_index, second_index)).fetchall()}
        if len(rows) != 2:
            return None
        a, b = rows[first_index], rows[second_index]
        if at - a["start_sec"] < MIN_PIECE or b["end_sec"] - at < MIN_PIECE:
            return None
        # a deleted piece the border passes goes over to the other part, still deleted
        both = {"start_sec": a["start_sec"], "end_sec": b["end_sec"], "splits": sorted({*a["splits"], *b["splits"]}),
                "removed": removed_pieces(a) + removed_pieces(b)}
        for c, start, end in ((a, a["start_sec"], at), (b, at, b["end_sec"])):
            cuts = [[x, y] for x, y in (c["cuts"] or []) if start <= float(x) and float(y) <= end]
            mutes = [m for m in (c["mutes"] or []) if start <= float(m[0]) and float(m[1]) <= end]
            dur = round(end - start, 2)
            conn.execute("UPDATE candidate_clips SET start_sec = ?, end_sec = ?, duration = ?, kind = ?, cuts = ?, mutes = ?, "
                         "splits = ?, removed = ?, split_sec = NULL, story_view = 'whole' WHERE project_id = ? AND clip_index = ?",
                         (start, end, dur, _kind_for(dur, True), json.dumps(cuts), json.dumps(mutes),
                          *_own_cuts(both, [(start, end)]).values(), project_id, c["clip_index"]))
        out = conn.execute("SELECT * FROM candidate_clips WHERE project_id = ? AND clip_index IN (?, ?)",
                           (project_id, first_index, second_index)).fetchall()
    return with_ranks([_clip_row(r) for r in out])


def merge_neighbour(clips: List[Dict[str, Any]], clip: Dict[str, Any], forward: bool = True) -> Optional[Dict[str, Any]]:
    """The neighbouring clip (next by time when forward, else previous) that can be glued to `clip`, or None."""
    others = [c for c in clips if c["clip_index"] != clip["clip_index"]]
    if forward:
        cand = sorted((c for c in others if c["start_sec"] >= clip["start_sec"]), key=lambda c: c["start_sec"])
    else:
        cand = sorted((c for c in others if c["start_sec"] < clip["start_sec"]), key=lambda c: -c["start_sec"])
    if not cand:
        return None
    n = cand[0]
    a, b = (clip, n) if forward else (n, clip)
    if b["start_sec"] - a["end_sec"] > MERGE_MAX_GAP:
        return None
    if sum(y - x for x, y in glue_layout(a, b)) > MERGE_MAX_LEN:  # what plays, not the seams of a clip glued already
        return None
    return n


def merge_problem(a: Dict[str, Any], b: Dict[str, Any]) -> Optional[str]:
    """Why two clips (any two, not only neighbours) cannot be glued into one, in Ukrainian; None when they can."""
    pieces = glue_layout(a, b)
    span = pieces[-1][1] - pieces[0][0]
    if span > MERGE_MAX_SPAN:
        return f"Між кліпами забагато відео (разом понад {int(MERGE_MAX_SPAN // 60)} хв)."
    played = sum(y - x for x, y in pieces)  # the video cut out between the pieces does not count
    if played > MERGE_MAX_LEN:
        return f"Разом вийде понад {int(MERGE_MAX_LEN // 60)} хв."
    return None


def merge_clips(project_id: str, first_index: int, second_index: int) -> Optional[Dict[str, Any]]:
    """Glues two neighbouring clips into one (it keeps the earlier clip's number and state); the other one is removed."""
    with get_db() as conn:
        rows = {r["clip_index"]: _clip_row(r) for r in conn.execute(
            "SELECT * FROM candidate_clips WHERE project_id = ? AND clip_index IN (?, ?)",
            (project_id, first_index, second_index)).fetchall()}
        if first_index == second_index or len(rows) != 2:
            return None
        a, b = sorted(rows.values(), key=lambda c: c["start_sec"])
        pieces = glue_layout(a, b)  # clips far apart (or glued already): the video between the pieces is cut out
        start, end = pieces[0][0], pieces[-1][1]
        dur = round(end - start, 2)
        title = _part_suffix(a["title"]) or a["title"]
        inside = lambda x, y: any(p <= x and y <= q for p, q in pieces)  # noqa: E731
        pause_cuts = [[float(x), float(y)] for x, y in (a["cuts"] or []) + (b["cuts"] or [])
                      if float(y) - float(x) <= MERGE_MAX_GAP and inside(float(x), float(y))]
        seams = [[pieces[k][1], pieces[k + 1][0]] for k in range(len(pieces) - 1)]
        cuts = sorted(pause_cuts + seams)
        mutes = sorted((a["mutes"] or []) + (b["mutes"] or []), key=lambda m: m[0])
        gap_cut = sum(y - x for x, y in seams)
        own = _own_cuts({"start_sec": start, "end_sec": end, "splits": sorted({*a["splits"], *b["splits"]}),
                         "removed": removed_pieces(a) + removed_pieces(b)}, pieces)
        conn.execute(
            "UPDATE candidate_clips SET start_sec = ?, end_sec = ?, duration = ?, title = ?, kind = ?, split_sec = NULL, "
            "story_view = 'whole', cuts = ?, mutes = ?, splits = ?, removed = ? WHERE project_id = ? AND clip_index = ?",
            (start, end, dur, title, _kind_for(dur - gap_cut, True), json.dumps(cuts), json.dumps(mutes), *own.values(),
             project_id, a["clip_index"]))
        conn.execute("DELETE FROM candidate_clips WHERE project_id = ? AND clip_index = ?", (project_id, b["clip_index"]))
        group = a.get("story_group") or b.get("story_group")
        conn.execute("UPDATE candidate_clips SET story_group = ? WHERE project_id = ? AND clip_index = ?",
                     (group, project_id, a["clip_index"]))
        _renumber_group(conn, project_id, group)
        if b.get("story_group") and b.get("story_group") != group:
            _renumber_group(conn, project_id, b["story_group"])
        conn.execute("DELETE FROM title_choices WHERE project_id = ? AND clip_index = ?", (project_id, b["clip_index"]))
        rows2 = conn.execute("SELECT * FROM candidate_clips WHERE project_id = ?", (project_id,)).fetchall()
    return next((c for c in with_ranks([_clip_row(r) for r in rows2]) if c["clip_index"] == a["clip_index"]), None)


def dump_clip_rows(project_id: str) -> List[Dict[str, Any]]:
    """Every stored column of every clip of the video, as plain dicts (for «Повернути» after glue / split)."""
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM candidate_clips WHERE project_id = ? ORDER BY clip_index", (project_id,)).fetchall()
        return [dict(r) for r in rows]


def restore_clip_rows(project_id: str, rows: List[Dict[str, Any]]) -> List[int]:
    """
    Puts the video's clips back exactly as `rows` (from dump_clip_rows) say. Returns the clip numbers that changed or vanished
    or appeared, so the caller can drop their cached files.
    """
    with get_db() as conn:
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(candidate_clips)").fetchall()]
        old = {r["clip_index"]: dict(r) for r in conn.execute("SELECT * FROM candidate_clips WHERE project_id = ?", (project_id,)).fetchall()}
        clean = []
        for r in rows:
            row = {k: v for k, v in r.items() if k in cols}
            row["project_id"] = project_id
            if "clip_index" not in row or "id" not in row:
                raise ValueError("Некоректний знімок кліпів.")
            row["id"] = f"{project_id}_clip_{int(row['clip_index'])}"
            clean.append(row)
        new = {int(r["clip_index"]): r for r in clean}
        conn.execute("DELETE FROM candidate_clips WHERE project_id = ?", (project_id,))
        for r in clean:
            keys = list(r)
            conn.execute(f"INSERT INTO candidate_clips ({', '.join(keys)}) VALUES ({', '.join('?' * len(keys))})", [r[k] for k in keys])
        return sorted(i for i in set(old) | set(new) if old.get(i) != new.get(i))


REVIEW_STATUSES = ("", "keep", "done", "drop")
# Statuses whose rendered files are deleted to free disk space (bounds and texts stay).
FREED_STATUSES = ("done", "drop")
DROP_REASONS = ("boring", "unclear", "start", "cutoff", "repeat")  # twin of REASONS in frontend/js/drop_reason.js


def update_clip_fields(project_id: str, clip_index: int, **fields: Any) -> Optional[Dict[str, Any]]:
    """
    Updates editable clip fields: review_status ('', 'keep', 'done', 'drop'), title, caption, hashtags (list).
    drop_reason lives only as long as the clip is «Не беру»: any status change sets it anew.
    Unknown fields are ignored. Returns the updated clip or None when it does not exist.
    """
    sets: List[str] = []
    values: List[Any] = []
    if "review_status" in fields and fields["review_status"] is not None:
        st = str(fields["review_status"])
        if st not in REVIEW_STATUSES:
            raise ValueError(f"Невідомий статус: {st!r}")
        sets.append("review_status = ?")
        values.append(st)
        fields["drop_reason"] = (fields.get("drop_reason") or "") if st == "drop" else ""
    if fields.get("drop_reason") is not None:
        why = str(fields["drop_reason"])
        if why and why not in DROP_REASONS:
            raise ValueError(f"Невідома причина: {why!r}")
        sets.append("drop_reason = ?")
        values.append(why)
    for key in ("title", "caption"):
        if fields.get(key) is not None:
            sets.append(f"{key} = ?")
            values.append(str(fields[key]).strip())
    if fields.get("hashtags") is not None:
        tags = [str(t).strip() for t in fields["hashtags"] if str(t).strip()]
        sets.append("hashtags = ?")
        values.append(json.dumps(tags, ensure_ascii=False))
    if fields.get("cuts") is not None:
        sets.append("cuts = ?")
        values.append(json.dumps([[float(a), float(b)] for a, b in fields["cuts"]]))
    if fields.get("splits") is not None:
        sets.append("splits = ?")
        values.append(json.dumps([round(float(t), 2) for t in fields["splits"]]))
    if fields.get("removed") is not None:
        sets.append("removed = ?")
        values.append(json.dumps([[float(a), float(b)] for a, b in fields["removed"]]))
    if fields.get("ban_risk") is not None:
        sets.append("ban_risk = ?")
        values.append(json.dumps(fields["ban_risk"], ensure_ascii=False))
    if fields.get("mutes") is not None:
        sets.append("mutes = ?")
        values.append(json.dumps([[float(m[0]), float(m[1]), str(m[2]) if len(m) > 2 else "own"] for m in fields["mutes"]]))
    if fields.get("mutes_off") is not None:
        sets.append("mutes_off = ?")
        values.append(1 if fields["mutes_off"] else 0)
    if fields.get("cuts_off") is not None:
        sets.append("cuts_off = ?")
        values.append(1 if fields["cuts_off"] else 0)
    if fields.get("reserve") is not None:
        sets.append("reserve = ?")
        values.append(1 if fields["reserve"] else 0)
    if fields.get("title_variants") is not None:
        sets.append("title_variants = ?")
        values.append(json.dumps(fields["title_variants"], ensure_ascii=False))
    if fields.get("title_chat") is not None:
        sets.append("title_chat = ?")
        values.append(json.dumps(fields["title_chat"], ensure_ascii=False))
    if "split_sec" in fields:
        sp = fields["split_sec"]
        sets.append("split_sec = ?")
        values.append(None if sp is None else round(float(sp), 2))
    if fields.get("story_view") is not None:
        view = str(fields["story_view"])
        if view not in ("whole", "parts"):
            raise ValueError(f"Невідомий вигляд історії: {view!r}")
        sets.append("story_view = ?")
        values.append(view)
    if fields.get("vertical_opts") is not None:
        sets.append("vertical_opts = ?")
        values.append(json.dumps(fields["vertical_opts"], ensure_ascii=False))
    with get_db() as conn:
        if sets:
            cur = conn.execute(
                f"UPDATE candidate_clips SET {', '.join(sets)} WHERE project_id = ? AND clip_index = ?",
                (*values, project_id, clip_index),
            )
            if cur.rowcount == 0:
                return None
        rows = conn.execute("SELECT * FROM candidate_clips WHERE project_id = ?", (project_id,)).fetchall()
    clip = next((c for c in with_ranks([_clip_row(r) for r in rows]) if c["clip_index"] == clip_index), None)
    return clip


TITLE_KINDS = ("шок", "питання", "інтрига", "свій", "цифра")  # «цифра»: picks made before 2026-11-25


def add_title_choice(project_id: str, clip_index: int, kind: str, text: str) -> None:
    """Remembers the title the author put on a clip. One row per clip: a new pick replaces the old one."""
    kind = kind if kind in TITLE_KINDS else "свій"
    text = str(text).strip()[:200]
    if not text:
        return
    with get_db() as conn:
        conn.execute("DELETE FROM title_choices WHERE project_id = ? AND clip_index = ?", (project_id, clip_index))
        conn.execute(
            "INSERT INTO title_choices (project_id, clip_index, kind, text, created_at) VALUES (?, ?, ?, ?, ?)",
            (project_id, int(clip_index), kind, text, time.time()),
        )


def title_choices(limit: int = 12) -> Dict[str, Any]:
    """The author's latest title picks (newest first) and how often each kind was picked overall."""
    with get_db() as conn:
        recent = [dict(r) for r in conn.execute(
            "SELECT kind, text FROM title_choices ORDER BY created_at DESC, id DESC LIMIT ?", (int(limit),)
        ).fetchall()]
        counts = {r["kind"]: r["n"] for r in conn.execute(
            "SELECT kind, COUNT(*) AS n FROM title_choices GROUP BY kind"
        ).fetchall()}
    return {"recent": recent, "counts": counts, "total": sum(counts.values())}


def list_vertical_templates() -> List[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute("SELECT name, opts FROM vertical_templates ORDER BY name COLLATE NOCASE").fetchall()
    out = []
    for r in rows:
        try:
            opts = json.loads(r["opts"])
        except Exception:
            opts = {}
        out.append({"name": r["name"], "opts": opts if isinstance(opts, dict) else {}})
    return out


def save_vertical_template(name: str, opts: Dict[str, Any]) -> None:
    with get_db() as conn:
        conn.execute(
            "INSERT INTO vertical_templates (name, opts, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(name) DO UPDATE SET opts = excluded.opts, updated_at = excluded.updated_at",
            (name, json.dumps(opts, ensure_ascii=False), time.time()),
        )


def delete_vertical_template(name: str) -> bool:
    with get_db() as conn:
        return conn.execute("DELETE FROM vertical_templates WHERE name = ?", (name,)).rowcount > 0


def list_quick_looks() -> Dict[str, Dict[str, Any]]:
    """The user's own «Швидко» looks: {"blur:talk": {opts}}."""
    with get_db() as conn:
        rows = conn.execute("SELECT mode, slot, opts FROM quick_looks").fetchall()
    return {f"{r['mode']}:{r['slot']}": json.loads(r["opts"]) for r in rows}


def save_quick_look(mode: str, slot: str, opts: Dict[str, Any]) -> None:
    with get_db() as conn:
        conn.execute(
            "INSERT INTO quick_looks (mode, slot, opts, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(mode, slot) DO UPDATE SET opts = excluded.opts, updated_at = excluded.updated_at",
            (mode, slot, json.dumps(opts, ensure_ascii=False), time.time()),
        )


def delete_quick_look(mode: str, slot: str) -> None:
    with get_db() as conn:
        conn.execute("DELETE FROM quick_looks WHERE mode = ? AND slot = ?", (mode, slot))


def create_job(job_id: str, project_id: str, job_type: str) -> Dict[str, Any]:
    now = time.time()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO jobs (id, project_id, job_type, status, progress, message, created_at, updated_at) "
            "VALUES (?, ?, ?, 'queued', 0.0, 'Очікування в черзі...', ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET "
            "project_id = excluded.project_id, job_type = excluded.job_type, "
            "status = excluded.status, progress = excluded.progress, "
            "message = excluded.message, error = NULL, updated_at = excluded.updated_at",
            (job_id, project_id, job_type, now, now),
        )
    return get_job(job_id)


def update_job(
    job_id: str,
    status: Optional[str] = None,
    progress: Optional[float] = None,
    message: Optional[str] = None,
    error: Optional[str] = None,
):
    with get_db() as conn:
        fields = ["updated_at = ?"]
        params = [time.time()]
        if status is not None:
            fields.append("status = ?")
            params.append(status)
        if progress is not None:
            fields.append("progress = ?")
            params.append(float(progress))
        if message is not None:
            fields.append("message = ?")
            params.append(str(message))
        if error is not None:
            fields.append("error = ?")
            params.append(str(error))
        params.append(job_id)
        query = "UPDATE jobs SET " + ", ".join(fields) + " WHERE id = ?"
        conn.execute(query, params)


def fail_interrupted_jobs() -> int:
    """
    Marks jobs and projects left 'running'/'analyzing' by a previous server process as failed,
    so the UI offers a retry instead of a progress bar that never moves. Returns the number of jobs.
    """
    with get_db() as conn:
        cur = conn.execute(
            "UPDATE jobs SET status = 'failed', error = ?, message = ? "
            "WHERE status IN ('queued', 'running')",
            ("Перервано перезапуском студії", "Аналіз перервано перезапуском студії. Спробуйте ще раз."),
        )
        conn.execute("UPDATE projects SET status = 'failed' WHERE status = 'analyzing'")
        return cur.rowcount or 0


def get_job(job_id: str) -> Optional[Dict[str, Any]]:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return None
        return dict(row)


def busy_project_ids() -> List[str]:
    """Projects being analysed or waiting in the queue right now."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT project_id FROM jobs WHERE status IN ('queued', 'running') "
            "UNION SELECT project_id FROM queue_items WHERE project_id IS NOT NULL "
            "AND status IN ('waiting', 'limit', 'downloading', 'analyzing')"
        ).fetchall()
    return [r[0] for r in rows if r[0]]


def get_project_by_source_path(source_path: str) -> Optional[Dict[str, Any]]:
    """Returns an existing project matching source_path or identical file content on disk."""
    if not source_path:
        return None

    target_norm = os.path.normcase(os.path.abspath(source_path))
    target_size = os.path.getsize(source_path) if os.path.exists(source_path) else None

    with get_db() as conn:
        rows = conn.execute("SELECT * FROM projects ORDER BY created_at DESC").fetchall()
        for r in rows:
            p_src = r["source_path"]
            if not p_src:
                continue
            if os.path.normcase(os.path.abspath(p_src)) == target_norm:
                return dict(r)
            if target_size is not None and os.path.exists(p_src):
                try:
                    if os.path.getsize(p_src) == target_size and os.path.basename(p_src) == os.path.basename(source_path):
                        return dict(r)
                except OSError:
                    pass
    return None


def is_source_path_used_by_other_projects(source_path: str, exclude_project_id: str) -> bool:
    """Checks if any other active project still references this physical source_path."""
    if not source_path:
        return False
    target_norm = os.path.normcase(os.path.abspath(source_path))
    with get_db() as conn:
        rows = conn.execute("SELECT id, source_path FROM projects WHERE id != ?", (exclude_project_id,)).fetchall()
        for r in rows:
            p_src = r["source_path"]
            if p_src and os.path.normcase(os.path.abspath(p_src)) == target_norm:
                return True
    return False


def list_recent_projects(limit: int = 25, include_test: Optional[bool] = None) -> List[Dict[str, Any]]:
    """
    Returns unique, non-duplicated recent projects.
    In production (SKIP_MISSING_SOURCE_FILES=True), ensures physical video files still exist on disk.
    """
    should_skip_missing = SKIP_MISSING_SOURCE_FILES if include_test is None else (not include_test)
    with get_db() as conn:
        query = """
        SELECT p.*, COUNT(c.id) AS clips_count,
               SUM(CASE WHEN COALESCE(c.review_status, '') != '' THEN 1 ELSE 0 END) AS reviewed_count,
               SUM(CASE WHEN c.review_status = 'keep' THEN 1 ELSE 0 END) AS kept_count,
               SUM(CASE WHEN c.review_status = 'done' THEN 1 ELSE 0 END) AS done_count,
               SUM(CASE WHEN COALESCE(c.review_status, '') = '' AND c.reserve = 0 THEN 1 ELSE 0 END) AS new_count,
               SUM(CASE WHEN COALESCE(c.review_status, '') = '' AND c.reserve = 1 THEN 1 ELSE 0 END) AS reserve_count,
               (SELECT j.error FROM jobs j WHERE j.project_id = p.id AND j.status = 'failed' AND j.job_type != 'recheck'
                ORDER BY j.updated_at DESC LIMIT 1) AS last_error
        FROM projects p
        LEFT JOIN candidate_clips c ON p.id = c.project_id
        GROUP BY p.id
        ORDER BY (COUNT(c.id) > 0) DESC, p.created_at DESC
        """
        rows = conn.execute(query).fetchall()
        seen_keys = set()
        result = []

        for r in rows:
            d = dict(r)
            pid = d.get("id", "")
            src = d.get("source_path", "")

            if should_skip_missing:
                # In production, skip projects whose physical source video was deleted
                if not src or not os.path.exists(src):
                    continue

            # Deduplication: ensure one unique entry per physical video file
            if src:
                try:
                    norm_path = os.path.normcase(os.path.abspath(src))
                    file_size = os.path.getsize(src) if os.path.exists(src) else 0
                    dedup_key = (file_size, os.path.basename(norm_path))
                except OSError:
                    dedup_key = src
            else:
                dedup_key = pid

            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            s_m, s_s = divmod(int(d.get("duration", 0)), 60)
            d["duration_formatted"] = f"{s_m:02d}:{s_s:02d}"
            result.append(d)

            if len(result) >= limit:
                break

        return result


def mark_downloaded(project_id: str, clip_indexes: List[int], fmt: str) -> None:
    """Remembers that these clips were downloaded; fmt = "16x9" or "9x16"."""
    with get_db() as conn:
        for idx in clip_indexes:
            conn.execute("UPDATE candidate_clips SET downloads = json_set(downloads, ?, json_object('at', ?, 'start', start_sec, 'end', end_sec)) "
                         "WHERE project_id = ? AND clip_index = ?", (f'$."{fmt}"', round(time.time()), project_id, idx))


def delete_project(project_id: str, transcript: Optional[choice_archive.Transcript] = None) -> bool:
    """Deletes a project and its clips and jobs from database. The author's choices stay in the archive."""
    with get_db() as conn:
        try:
            choice_archive.save(conn, project_id, transcript)
        except Exception as e:  # noqa: BLE001 - a video must always be deletable
            log.warning(f"Не вдалося зберегти вибір кліпів перед видаленням {project_id}: {e}")
        conn.execute("DELETE FROM candidate_clips WHERE project_id = ?", (project_id,))
        conn.execute("DELETE FROM jobs WHERE project_id = ?", (project_id,))
        conn.execute("DELETE FROM queue_items WHERE project_id = ? AND status NOT IN ('downloading', 'analyzing')", (project_id,))
        cursor = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        return cursor.rowcount > 0


# ─── Processing queue ────────────────────────────────────────────────────────

QUEUE_ACTIVE = ("downloading", "analyzing")
QUEUE_PENDING = ("waiting", "limit")  # not started yet / paused until the Gemini limit resets
# Message of an active item whose «Скасувати» was pressed; the worker stops at its next progress report
CANCEL_MSG = "Скасовую…"


def add_queue_item(
    item_id: str,
    source_url: str = "",
    project_id: Optional[str] = None,
    title: str = "",
    clips_count: int = 0,
    filter_mode: str = "Viral Hooks",
    language: str = "",
    stories: str = "",
    framing: str = "",
    quality: str = "",
) -> Dict[str, Any]:
    now = time.time()
    with get_db() as conn:
        row = conn.execute("SELECT MAX(position) AS p FROM queue_items").fetchone()
        position = (row["p"] or 0) + 1
        conn.execute(
            "INSERT INTO queue_items (id, source_url, project_id, title, clips_count, filter_mode, language, "
            "stories, framing, quality, status, progress, message, position, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'waiting', 0.0, 'Чекає своєї черги', ?, ?, ?)",
            (item_id, source_url, project_id, title, int(clips_count), filter_mode, language or "",
             stories if stories in ("on", "off") else "",
             framing if framing in FRAMINGS else "", quality if quality in ("best", "1080", "720") else "",
             position, now, now),
        )
    return get_queue_item(item_id)


def get_queue_item(item_id: str) -> Optional[Dict[str, Any]]:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM queue_items WHERE id = ?", (item_id,)).fetchone()
        return dict(row) if row else None


def list_queue_items() -> List[Dict[str, Any]]:
    """Active first, then waiting in order, then finished (newest first)."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM queue_items ORDER BY "
            "CASE WHEN status IN ('downloading', 'analyzing') THEN 0 WHEN status = 'limit' THEN 1 "
            "WHEN status = 'waiting' THEN 2 ELSE 3 END, "
            "CASE WHEN status IN ('waiting', 'limit') THEN position ELSE -updated_at END"
        ).fetchall()
        return [dict(r) for r in rows]


def update_queue_item(item_id: str, **fields: Any) -> None:
    allowed = {"project_id", "title", "status", "progress", "message", "error", "job_id", "position"}
    sets = ["updated_at = ?"]
    params: List[Any] = [time.time()]
    for k, v in fields.items():
        if k not in allowed:
            raise ValueError(f"Unknown queue field {k}")
        sets.append(f"{k} = ?")
        params.append(v)
    params.append(item_id)
    with get_db() as conn:
        conn.execute("UPDATE queue_items SET " + ", ".join(sets) + " WHERE id = ?", params)


def mark_queue_cancelling(item_id: str) -> bool:
    """«Скасовую…» on an item that is still being processed. False when it has already finished."""
    with get_db() as conn:
        cur = conn.execute(
            f"UPDATE queue_items SET message = ?, updated_at = ? WHERE id = ? AND status IN ({', '.join('?' * len(QUEUE_ACTIVE))})",
            (CANCEL_MSG, time.time(), item_id, *QUEUE_ACTIVE))
        return cur.rowcount > 0


def claim_next_queue_item(due_limit_only: bool = False) -> Optional[Dict[str, Any]]:
    """Atomically takes the next item and marks it as started. None if nothing waits.
    A paused item ('limit') whose time has come goes first; due_limit_only = take only such an item."""
    now = time.time()
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM queue_items WHERE status = 'limit' AND resume_at <= ? ORDER BY position LIMIT 1", (now,)
        ).fetchone()
        if not row and not due_limit_only:
            row = conn.execute(
                "SELECT * FROM queue_items WHERE status = 'waiting' ORDER BY position LIMIT 1"
            ).fetchone()
        if not row:
            return None
        status = "downloading" if row["source_url"] and not row["project_id"] else "analyzing"
        cur = conn.execute(
            "UPDATE queue_items SET status = ?, progress = 0.0, error = NULL, updated_at = ? "
            "WHERE id = ? AND status = ?",
            (status, now, row["id"], row["status"]),
        )
        if not cur.rowcount:
            return None
    return get_queue_item(row["id"])


def queue_paused_until() -> float:
    """Unix time the queue waits for (the Gemini limit), or 0 when it is not paused."""
    with get_db() as conn:
        row = conn.execute("SELECT MAX(resume_at) AS r FROM queue_items WHERE status = 'limit'").fetchone()
    r = (row["r"] if row else 0) or 0
    return float(r) if r > time.time() else 0.0


def pause_queue_item(item_id: str, resume_at: float, daily: bool, message: str, hits: Optional[int] = None,
                     reason: Optional[str] = None) -> None:
    """Puts an item on «limit» and moves every other paused item to the same resume time,
    so after the pause they go one by one instead of hitting the limit again at once.
    reason: '' = Gemini limit, 'overload' = Google overloaded; None keeps the current one."""
    now = time.time()
    with get_db() as conn:
        conn.execute(
            "UPDATE queue_items SET status = 'limit', resume_at = ?, limit_daily = ?, message = ?, error = NULL, "
            "progress = 0.0, limit_hits = COALESCE(?, limit_hits), limit_reason = COALESCE(?, limit_reason), "
            "updated_at = ? WHERE id = ?",
            (resume_at, int(daily), message, hits, reason, now, item_id),
        )
        conn.execute(
            "UPDATE queue_items SET resume_at = ?, limit_daily = ?, limit_reason = COALESCE(?, limit_reason) "
            "WHERE status = 'limit' AND id != ?",
            (resume_at, int(daily), reason, item_id),
        )


def resume_queue_item_now(item_id: str) -> bool:
    """«Спробувати зараз»: the paused item is taken at once."""
    with get_db() as conn:
        cur = conn.execute(
            "UPDATE queue_items SET resume_at = 0, updated_at = ? WHERE id = ? AND status = 'limit'",
            (time.time(), item_id),
        )
        return cur.rowcount > 0


def queue_has_pending_work() -> bool:
    """Something is running, waiting or paused in the queue (the laptop should stay awake)."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT 1 FROM queue_items WHERE status IN ('waiting', 'limit', 'downloading', 'analyzing') LIMIT 1"
        ).fetchone()
    return row is not None


def analysis_running() -> bool:
    """A video is being downloaded or analysed right now (queue or a single «Знайти моменти»)."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT 1 FROM jobs WHERE status IN ('queued', 'running') "
            "UNION SELECT 1 FROM queue_items WHERE status IN ('downloading', 'analyzing') LIMIT 1"
        ).fetchone()
    return row is not None


def requeue_interrupted_items() -> int:
    """Items cut off by a studio restart go back to the front of the queue
    (except those the user was cancelling: they stay cancelled)."""
    with get_db() as conn:
        conn.execute(
            "UPDATE queue_items SET status = 'cancelled', progress = 0.0, message = 'Скасовано' "
            "WHERE status IN ('downloading', 'analyzing') AND message = ?", (CANCEL_MSG,)
        )
        cur = conn.execute(
            "UPDATE queue_items SET status = 'waiting', progress = 0.0, "
            "message = 'Продовжимо після перезапуску студії', position = position - 1000000 "
            "WHERE status IN ('downloading', 'analyzing')"
        )
        return cur.rowcount or 0


def delete_queue_item(item_id: str) -> bool:
    with get_db() as conn:
        cur = conn.execute("DELETE FROM queue_items WHERE id = ?", (item_id,))
        return cur.rowcount > 0


def clear_finished_queue_items() -> int:
    with get_db() as conn:
        cur = conn.execute("DELETE FROM queue_items WHERE status IN ('done', 'failed', 'cancelled')")
        return cur.rowcount or 0


def move_queue_item(item_id: str, direction: int) -> bool:
    """Swaps a waiting item with its waiting neighbour (direction -1 = earlier, +1 = later)."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, position FROM queue_items WHERE status = 'waiting' ORDER BY position"
        ).fetchall()
        ids = [r["id"] for r in rows]
        if item_id not in ids:
            return False
        i = ids.index(item_id)
        j = i + (1 if direction > 0 else -1)
        if j < 0 or j >= len(ids):
            return False
        a, b = rows[i], rows[j]
        conn.execute("UPDATE queue_items SET position = ? WHERE id = ?", (b["position"], a["id"]))
        conn.execute("UPDATE queue_items SET position = ? WHERE id = ?", (a["position"], b["id"]))
        return True


def list_all_projects() -> List[Dict[str, Any]]:
    """Every project row (no dedup / missing-file filtering), for disk accounting."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT p.*, SUM(CASE WHEN c.review_status = 'keep' THEN 1 ELSE 0 END) AS kept_count, "
            "COUNT(c.id) AS clips_count, "
            "SUM(CASE WHEN c.review_status = '' AND c.reserve = 0 THEN 1 ELSE 0 END) AS new_count, "
            "SUM(CASE WHEN c.review_status = 'done' THEN 1 ELSE 0 END) AS done_count, "
            "SUM(CASE WHEN c.review_status = 'drop' THEN 1 ELSE 0 END) AS drop_count, "
            "SUM(CASE WHEN c.review_status = '' AND c.reserve = 1 THEN 1 ELSE 0 END) AS reserve_count "
            "FROM projects p LEFT JOIN candidate_clips c ON p.id = c.project_id GROUP BY p.id"
        ).fetchall()
        return [dict(r) for r in rows]
