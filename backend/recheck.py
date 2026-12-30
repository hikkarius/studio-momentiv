"""
recheck.py — step 3 «Доперевірка»: one more Gemini look at the parts of the talk that have no clip.

The finds live in their own table (`recheck_finds`) and never touch the clips of steps 1 and 2 until the author
gives them a status («В роботі», «Виконано») or opens them on the table: only then a find becomes an ordinary clip.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import timings
import translation
from ai_selector import GeminiIncompleteError, analyze_and_find_clips, extend_to_payoff, validate_clips
from backend import db, job_runner
from clip_refiner import refine_clips
from config_loader import app_config
from constants import resolve_filter_mode
from core import transcribe_video
from transcription import load_transcript_cache

log = logging.getLogger("shorts_core")

MIN_FREE_SEC = 30.0       # a shorter hole between two clips has no room for a clip
MIN_SPEECH_CHARS = 120    # nor does a hole with almost no words
SEC_PER_FIND = 240.0      # ask for about one find per 4 free minutes
MIN_FINDS, MAX_FINDS = 3, 12
MAX_OVERLAP = 0.15        # a find may touch an existing clip by at most this share of the shorter one
TR_PAD = 8.0              # seconds around a find that are translated too: what was said just before and after
TR_BATCH = 80             # lines and titles translated in one request
_WINDOWS_FILE = "gemini_recheck.json"

_write_lock = threading.Lock()
Span = Tuple[float, float]


# ─── Where there is no clip ───────────────────────────────────────────────────

def free_spans(taken: List[Span], duration: float, min_len: Optional[float] = None) -> List[Span]:
    """Stretches of the video not covered by `taken`, each at least min_len (MIN_FREE_SEC) long."""
    min_len = MIN_FREE_SEC if min_len is None else min_len
    out: List[Span] = []
    at = 0.0
    for a, b in sorted(taken):
        if a - at >= min_len:
            out.append((at, a))
        at = max(at, b)
    if duration - at >= min_len:
        out.append((at, float(duration)))
    return out


def free_segments(segments: List[Dict[str, Any]], spans: List[Span]) -> List[Dict[str, Any]]:
    """The transcript lines whose middle lies in a free stretch with enough speech in it."""
    out: List[Dict[str, Any]] = []
    for a, b in spans:
        part = [s for s in segments if a <= (float(s["start"]) + float(s["end"])) / 2 < b]
        if sum(len(str(s.get("text") or "")) for s in part) >= MIN_SPEECH_CHARS:
            out += part
    return out


def overlaps(start: float, end: float, taken: List[Span]) -> bool:
    for a, b in taken:
        inter = min(end, b) - max(start, a)
        if inter > MAX_OVERLAP * max(0.1, min(end - start, b - a)):
            return True
    return False


def finds_count(free_sec: float) -> int:
    return max(MIN_FINDS, min(MAX_FINDS, round(free_sec / SEC_PER_FIND)))


# ─── Database ─────────────────────────────────────────────────────────────────

def _row(r: Any) -> Dict[str, Any]:
    d = dict(r)
    try:
        data = json.loads(d.pop("data") or "{}")
    except ValueError:
        data = {}
    return {**(data if isinstance(data, dict) else {}), **d}


def all_finds(project_id: str) -> List[Dict[str, Any]]:
    with db.get_db() as conn:
        rows = conn.execute("SELECT * FROM recheck_finds WHERE project_id = ? ORDER BY start_sec", (project_id,)).fetchall()
    return [_row(r) for r in rows]


def get_find(project_id: str, find_id: int) -> Optional[Dict[str, Any]]:
    with db.get_db() as conn:
        r = conn.execute("SELECT * FROM recheck_finds WHERE project_id = ? AND id = ?", (project_id, find_id)).fetchone()
    return _row(r) if r else None


def _clip_spans(project_id: str) -> List[Span]:
    return [(float(c["start_sec"]), float(c["end_sec"])) for c in db.get_candidate_clips(project_id)]


def waiting_finds(project_id: str) -> List[Dict[str, Any]]:
    """What step 3 shows: finds without an answer, unless a clip made since then covers the place. Best first."""
    clips = _clip_spans(project_id)
    # by the place Gemini found: a find whose edges the author pulled onto a neighbouring clip must not vanish
    found = [f for f in all_finds(project_id) if not f["state"] and not overlaps(*f.get("found", (f["start_sec"], f["end_sec"])), clips)]
    return sorted(found, key=lambda f: (-int(f["score"]), f["start_sec"]))


def _add_finds(project_id: str, clips: List[Dict[str, Any]]) -> None:
    now = time.time()
    with db.get_db() as conn:
        for c in clips:
            title = str(c.get("title") or "").strip() or "Момент без назви"
            hook = c.get("hook_text") or c.get("hook")
            data = {
                "title": title,
                "hook_text": hook.strip() if isinstance(hook, str) and hook.strip() else title,
                "reason": str(c.get("reason") or ""),
                "caption": str(c.get("caption") or ""),
                "hashtags": c.get("hashtags") if isinstance(c.get("hashtags"), list) else [],
                "signals": c.get("signals") if isinstance(c.get("signals"), list) else [],
            }
            conn.execute(
                "INSERT INTO recheck_finds (project_id, start_sec, end_sec, score, data, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (project_id, round(float(c["start"]), 2), round(float(c["end"]), 2), int(c.get("score") or 0),
                 json.dumps(data, ensure_ascii=False), now))


def set_bounds(project_id: str, find_id: int, start: float, end: float) -> Optional[Dict[str, Any]]:
    with _write_lock, db.get_db() as conn:
        r = conn.execute("SELECT * FROM recheck_finds WHERE project_id = ? AND id = ?", (project_id, find_id)).fetchone()
        if r and "found" not in _row(r):
            _set_data(conn, r, found=[r["start_sec"], r["end_sec"]])
        conn.execute("UPDATE recheck_finds SET start_sec = ?, end_sec = ? WHERE project_id = ? AND id = ? AND state = ''",
                     (round(start, 2), round(end, 2), project_id, find_id))
    return get_find(project_id, find_id)


def drop(project_id: str, find_id: int) -> Optional[Dict[str, Any]]:
    with db.get_db() as conn:
        conn.execute("UPDATE recheck_finds SET state = 'drop' WHERE project_id = ? AND id = ? AND state = ''", (project_id, find_id))
    return get_find(project_id, find_id)


def _set_data(conn: Any, row: Any, **fields: Any) -> None:
    try:
        data = json.loads(row["data"] or "{}")
    except ValueError:
        data = {}
    conn.execute("UPDATE recheck_finds SET data = ? WHERE id = ?", (json.dumps({**data, **fields}, ensure_ascii=False), row["id"]))


def translate(project_id: str, lang: str, segments: List[Dict[str, Any]], find_id: Optional[int] = None) -> None:
    """
    Ukrainian hint for the finds: `uk` = {title, lines: [{start, end, text, uk}]}. All finds without one go together,
    so a whole search costs one or two requests; find_id = this find again (its edges were moved past the translated lines).
    """
    todo = [f for f in waiting_finds(project_id) if (f["id"] == find_id if find_id is not None else not f.get("uk"))]
    batches: List[List[Tuple[Dict[str, Any], List[Dict[str, Any]]]]] = []
    size = TR_BATCH
    for f in todo:
        lines = translation.clip_lines(segments, float(f["start_sec"]) - TR_PAD, float(f["end_sec"]) + TR_PAD)
        if size + 1 + len(lines) > TR_BATCH:
            batches.append([])
            size = 0
        batches[-1].append((f, lines))
        size += 1 + len(lines)
    for batch in batches:
        texts = [t for f, lines in batch for t in (str(f.get("title") or ""), *(ln["text"] for ln in lines))]
        got = iter(translation.translate_texts(texts, lang, "назви моментів відео й репліки з них (кожен пункт — окрема назва або репліка)"))
        with _write_lock, db.get_db() as conn:
            for f, lines in batch:
                uk = {"title": next(got), "lines": [{**ln, "uk": next(got)} for ln in lines]}
                row = conn.execute("SELECT id, data FROM recheck_finds WHERE id = ?", (f["id"],)).fetchone()
                if row:
                    _set_data(conn, row, uk=uk)


def take(project_id: str, find_id: int, status: str = "keep") -> Optional[Dict[str, Any]]:
    """The find becomes an ordinary clip with this status ('' = «Нове»). Pressed twice, it stays one clip."""
    with _write_lock, db.get_db() as conn:
        r = conn.execute("SELECT * FROM recheck_finds WHERE project_id = ? AND id = ?", (project_id, find_id)).fetchone()
        if not r:
            return None
        f = _row(r)
        if f["state"] == "take":
            return f
        idx = conn.execute("SELECT COALESCE(MAX(clip_index), 0) + 1 FROM candidate_clips WHERE project_id = ?", (project_id,)).fetchone()[0]
        start, end = float(f["start_sec"]), float(f["end_sec"])
        conn.execute(
            "INSERT INTO candidate_clips (id, project_id, clip_index, start_sec, end_sec, duration, virality_score, title, "
            "hook_text, reason, caption, hashtags, signals, is_selected, review_status, reserve, found_start_sec, found_end_sec) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 0, ?, ?)",
            (f"{project_id}_clip_{idx}", project_id, idx, start, end, round(end - start, 2), int(f["score"]), f.get("title") or "",
             f.get("hook_text") or "", f.get("reason") or "", f.get("caption") or "",
             json.dumps(f.get("hashtags") or [], ensure_ascii=False), json.dumps(f.get("signals") or []), status, start, end))
        _set_data(conn, r, taken_as=status)
        conn.execute("UPDATE recheck_finds SET state = 'take', clip_index = ? WHERE id = ?", (idx, find_id))
    return get_find(project_id, find_id)


def undo(project_id: str, find_id: int) -> Tuple[Optional[Dict[str, Any]], bool]:
    """
    «Повернути»: the find waits for an answer again. The clip a taken find became goes away only while the author
    has not worked on it; a changed clip stays and the find stays taken. Returns (find, undone).
    """
    with _write_lock, db.get_db() as conn:
        r = conn.execute("SELECT * FROM recheck_finds WHERE project_id = ? AND id = ?", (project_id, find_id)).fetchone()
        if not r:
            return None, False
        if r["state"] == "take":
            c = conn.execute("SELECT * FROM candidate_clips WHERE project_id = ? AND clip_index = ?",
                             (project_id, r["clip_index"])).fetchone()
            if c is not None:
                untouched = (c["review_status"] == _row(r).get("taken_as", "keep") and c["start_sec"] == r["start_sec"] and c["end_sec"] == r["end_sec"]
                             and all((c[k] or empty) == empty for k, empty in (
                                 ("vertical_opts", "{}"), ("cuts", "[]"), ("splits", "[]"), ("removed", "[]"),
                                 ("mutes", "[]"), ("downloads", "{}")))
                             and c["title"] == _row(r).get("title"))
                if not untouched:
                    return _row(r), False
                conn.execute("DELETE FROM candidate_clips WHERE project_id = ? AND clip_index = ?", (project_id, r["clip_index"]))
        conn.execute("UPDATE recheck_finds SET state = '', clip_index = NULL WHERE id = ?", (find_id,))
    return get_find(project_id, find_id), True


# ─── Search ───────────────────────────────────────────────────────────────────

def _windows_path(project_id: str) -> str:
    return os.path.join(job_runner.OUTPUT_DIR, project_id, _WINDOWS_FILE)


def _load_windows(project_id: str) -> Dict[str, Any]:
    try:
        with open(_windows_path(project_id), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_windows(project_id: str, done: Optional[Dict[str, Any]]) -> None:
    """Windows Gemini already answered: after a limit the next try asks only for the rest. None = forget them."""
    path = _windows_path(project_id)
    try:
        if done is None:
            os.remove(path)
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(done, f, ensure_ascii=False)
        os.replace(path + ".tmp", path)
    except OSError as e:
        if done is not None:
            log.warning(f"Could not save finished recheck windows for {project_id}: {e}")


def search(project_id: str, proj: Dict[str, Any], progress: Callable[[float, str], None]) -> int:
    """Asks Gemini about the places without a clip and saves what it found. Returns how many; 0 is an honest answer."""
    progress(0.05, "Читаю розмову...")
    cached = load_transcript_cache(proj["source_path"], any_model=True)
    if cached:
        segments, words, lang = cached
    else:  # the cache was cleaned: the talk has to be heard again
        def heard(*args):
            if len(args) >= 2 and isinstance(args[0], (int, float)):
                progress(0.05 + 0.4 * max(0.0, min(1.0, float(args[0]))), str(args[1]))
        segments, words, lang, _ = transcribe_video(proj["source_path"], status_cb=heard)
    if not segments:
        raise RuntimeError("У відео не виявлено мовлення або транскрипція порожня.")

    duration = float(proj.get("duration") or 0) or float(segments[-1]["end"])
    # finds already shown are taken places too, so «Шукати ще» brings new ones and never a rejected one
    taken = _clip_spans(project_id) + [(float(f["start_sec"]), float(f["end_sec"])) for f in all_finds(project_id)]
    part = free_segments(segments, free_spans(taken, duration))
    if not part:
        return 0
    free_sec = sum(float(s["end"]) - float(s["start"]) for s in part)

    if os.path.exists(job_runner._chat_path(project_id)) or job_runner._find_webcam_once(project_id, proj["source_path"]):
        progress(0.45, "Стрім: шукаю реакції (крик, сміх, чат)...")
        hints = job_runner._reaction_hints(project_id, proj["source_path"])
        asked = job_runner._mark_hints(project_id, part, hints)
    else:
        hints, asked = {}, part

    cfg = app_config.clips
    min_len, max_len = cfg.default_min_len, cfg.default_max_len
    want = finds_count(free_sec)
    mode = resolve_filter_mode(str(proj.get("search_mode") or "").removeprefix("Auto: "))
    progress(0.5, f"Gemini переглядає місця без кліпів ({max(1, round(free_sec / 60))} хв розмови)...")
    done = _load_windows(project_id)
    try:
        raw = analyze_and_find_clips(client=None, segments=asked, count=min(MAX_FINDS * 2, want * 2), min_len=min_len, max_len=max_len,
                                     filter_mode=mode, detected_lang=lang, target_len=min(45.0, max(min_len + 3, 30.0)),
                                     done_windows=done)
    except GeminiIncompleteError as e:
        if e.done:
            _save_windows(project_id, {**done, **e.done})
        raise
    _save_windows(project_id, None)

    progress(0.9, "Підганяю межі під речення...")
    for c in raw:
        for k in ("hook_text", "title", "reason"):
            if isinstance(c.get(k), str) and "[реакція:" in c[k]:
                c[k] = re.sub(r"\[реакція:[^\]]*\]\s*", "", c[k]).strip()
    rough = validate_clips(extend_to_payoff(raw, max_len), duration, min_len=8, max_len=max_len + 30, tolerance=0)
    # refined one by one against the clips afterwards: Gemini sees only the free lines and may jump over a clip between two of them
    found = refine_clips(rough, words, video_duration=duration, count=len(rough) or 1, min_len=min_len, max_len=max_len,
                         max_overlap=cfg.max_overlap_sec, segments=segments, merge=False)
    taken = _clip_spans(project_id) + [(float(f["start_sec"]), float(f["end_sec"])) for f in all_finds(project_id)]
    found = [c for c in found if not overlaps(float(c["start"]), float(c["end"]), taken)]
    found = sorted(found, key=lambda c: -int(c.get("score") or 0))[:want]
    if hints:
        found = job_runner._apply_signals(found, hints)
    if found:
        _add_finds(project_id, found)
    log.info(f"Recheck of {project_id}: {free_sec / 60:.0f} free min, {len(raw)} proposed → {len(found)} new finds")
    return len(found)


# ─── Background job ───────────────────────────────────────────────────────────

JOB_TYPE = "recheck"
_start_lock = threading.Lock()


def last_job(project_id: str) -> Optional[Dict[str, Any]]:
    with db.get_db() as conn:
        r = conn.execute("SELECT * FROM jobs WHERE project_id = ? AND job_type = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                         (project_id, JOB_TYPE)).fetchone()
    return dict(r) if r else None


def _run(job_id: str, project_id: str) -> None:
    say = job_runner.broadcast_update
    locked = False
    try:
        if not job_runner._analyze_lock.acquire(blocking=False):
            say(job_id, {"status": "running", "progress": 0.0, "message": "Чекаю, поки закінчиться обробка іншого відео..."})
            while not job_runner._analyze_lock.acquire(timeout=1.0):
                say(job_id, {"status": "running"})  # «Скасувати» works while waiting
        locked = True
        proj = db.get_project(project_id)
        if not proj:
            raise ValueError("Відео не знайдено.")
        with timings.clock(f"{project_id}, recheck"):
            n = search(project_id, proj, lambda p, m: say(job_id, {"status": "running", "progress": round(p, 2), "message": m}))
        say(job_id, {"status": "completed", "progress": 1.0, "message": f"Знайдено: {n}" if n else "Нового не знайшлось"})
    except job_runner.Cancelled:
        say(job_id, {"status": "cancelled", "progress": 0.0, "message": "Скасовано"})
    except Exception as e:  # noqa: BLE001 - every failure is shown to the author in plain words
        log.exception(f"Recheck {job_id} failed: {e}")
        text = str(e)
        if isinstance(e, GeminiIncompleteError) and e.done:
            text += " Натисни ще раз пізніше: перевірене не загубиться."
        say(job_id, {"status": "failed", "progress": 1.0, "error": text, "message": text})
    finally:
        if locked:
            job_runner._analyze_lock.release()
        with job_runner._cancel_lock:
            job_runner._cancelled_jobs.discard(job_id)


def start(project_id: str) -> Dict[str, Any]:
    """Starts the search; a second press while it runs returns the same job."""
    with _start_lock:
        job = last_job(project_id)
        if job and job["status"] in ("queued", "running"):
            return job
        job_id = f"job_recheck_{project_id[-8:]}_{time.time_ns() // 1000}"
        job = db.create_job(job_id, project_id, JOB_TYPE)
    # a thread of its own: the two analysis workers may be busy for hours, and «Скасувати» must still answer
    threading.Thread(target=_run, args=(job_id, project_id), name="Recheck", daemon=True).start()
    return job


def cancel(project_id: str) -> bool:
    job = last_job(project_id)
    if not job or job["status"] not in ("queued", "running"):
        return False
    job_runner.cancel_job(job["id"])
    return True
