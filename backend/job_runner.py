"""
backend/job_runner.py — Background task executor for AI Video Moments Studio.
Handles audio transcription and Gemini virality analysis in background threads.
Provides SSE subscriber queues so frontend receives real-time progress without polling.
"""
from __future__ import annotations

import asyncio
import datetime
import json
import logging
import math
import os
import re
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Set

import timings
from backend import db
from format_detect import is_auto, pick_mode, suggest_mode
from constants import FilterMode, resolve_filter_mode
from core import (
    analyze_and_find_clips,
    app_config,
    transcribe_video,
    extend_to_payoff,
    validate_clips,
)
from ai_selector import (
    GeminiIncompleteError, GeminiQuotaError, GeminiUnavailableError, find_clips_in_range, find_stories,
    rerank_clips,
)
from bounds_refine import refine_bounds
from clip_refiner import clip_text, refine_clips, story_split
from start_check import mark_unclear
from languages import language_label

log = logging.getLogger("shorts_core")

UPLOADS_DIR = "web_uploads"
OUTPUT_DIR = "web_output"

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="MomentsWorker")
_subscribers_lock = threading.Lock()
_subscribers: Dict[str, Set[asyncio.Queue]] = {}
_loop: Optional[asyncio.AbstractEventLoop] = None


def set_event_loop(loop: asyncio.AbstractEventLoop):
    global _loop
    _loop = loop


def register_subscriber(job_id: str) -> asyncio.Queue:
    """Registers an SSE client queue for real-time updates of job_id in a thread-safe manner."""
    q: asyncio.Queue = asyncio.Queue()
    with _subscribers_lock:
        if job_id not in _subscribers:
            _subscribers[job_id] = set()
        _subscribers[job_id].add(q)
    return q


def unregister_subscriber(job_id: str, q: asyncio.Queue):
    """Unregisters an SSE client queue in a thread-safe manner."""
    with _subscribers_lock:
        if job_id in _subscribers and q in _subscribers[job_id]:
            _subscribers[job_id].remove(q)
            if not _subscribers[job_id]:
                del _subscribers[job_id]


class Cancelled(BaseException):
    """The user pressed «Скасувати». Raised from the next progress report of the cancelled work, so
    it stops between Whisper segments or download lines. A BaseException on purpose: the many
    «except Exception» fallbacks on the way (GPU → CPU, audio → video) must not swallow it."""


_cancelled_jobs: set = set()
_cancel_lock = threading.Lock()


def cancel_job(job_id: str) -> None:
    """Asks a running analysis to stop at its next progress report."""
    with _cancel_lock:
        _cancelled_jobs.add(job_id)


def broadcast_update(job_id: str, data: Dict[str, Any]):
    """Broadcasts update to SSE queues and updates database thread-safely.
    A progress report of a cancelled job raises Cancelled instead."""
    if data.get("status") == "running":
        with _cancel_lock:
            if job_id in _cancelled_jobs:
                raise Cancelled()
    db.update_job(
        job_id,
        status=data.get("status"),
        progress=data.get("progress"),
        message=data.get("message"),
        error=data.get("error"),
    )

    with _subscribers_lock:
        queues = list(_subscribers.get(job_id, []))

    if queues and _loop is not None:
        for q in queues:
            _loop.call_soon_threadsafe(q.put_nowait, data)


# ─── Worker Task ──────────────────────────────────────────────────────────────

# One analysis at a time: Whisper on the GPU and the Gemini quota do not like parallel videos.
_analyze_lock = threading.Lock()

# Jobs that stopped on the Gemini free limit or on Google overload (some windows unanswered):
# the queue reads these to pause instead of failing.
_quota_hits: Dict[str, Exception] = {}
_quota_lock = threading.Lock()


def pop_quota_hit(job_id: str) -> Optional[Exception]:
    """The limit / overload error a finished job stopped on, or None (read once).
    It has .daily and .retry_after; GeminiIncompleteError also .overloaded, .done and .total."""
    with _quota_lock:
        return _quota_hits.pop(job_id, None)


# Windows Gemini already answered for a project, kept until the analysis completes, so a pause
# or a studio restart only re-asks the missing ones.
_WINDOWS_FILE = "gemini_windows.json"


def _windows_path(project_id: str) -> str:
    return os.path.join(OUTPUT_DIR, project_id, _WINDOWS_FILE)


def load_done_windows(project_id: str) -> Dict[str, Any]:
    try:
        with open(_windows_path(project_id), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_done_windows(project_id: str, done: Dict[str, Any]) -> None:
    path = _windows_path(project_id)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(done, f, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError as e:
        log.warning(f"Could not save finished Gemini windows for {project_id}: {e}")


def clear_done_windows(project_id: str) -> None:
    try:
        os.remove(_windows_path(project_id))
    except OSError:
        pass


def transcribe_only(project_id: str, language: Optional[str] = None,
                    progress_cb: Optional[Callable[[float, str], None]] = None) -> None:
    """Only the Whisper step (its result is cached): the queue uses it while Gemini's limit is
    exhausted, so the later analysis goes straight to Gemini."""
    proj = db.get_project(project_id)
    if not proj:
        raise ValueError(f"Проєкт {project_id} не знайдено.")

    def cb(*args):
        if progress_cb and len(args) >= 2 and isinstance(args[0], (int, float)):
            progress_cb(max(0.0, min(1.0, float(args[0]))), str(args[1]))

    with _analyze_lock, timings.clock(f"{project_id}, transcript only while the Gemini limit lasts"):
        segments, _words, _lang, _cached = transcribe_video(proj["source_path"], status_cb=cb, language=language)
    if not segments:
        raise RuntimeError("У відео не виявлено мовлення або транскрипція порожня.")


def auto_clips_count(duration: float) -> int:
    """How many clips to ask for when the user leaves the count on «Авто»: ~1 per 25 s, 5..100.
    With «Довші кліпи» (clips.longer_auto) ~1 per 40 s, so Gemini aims at ~30 s clips instead of ~20 s."""
    per = 40 if getattr(app_config.clips, "longer_auto", False) else 25
    return max(5, min(100, round((duration or 0) / per)))


def _run_analyze_worker(
    job_id: str,
    project_id: str,
    clips_count: int,
    filter_mode: str,
    engine: str = "whisper_local",
    language: Optional[str] = None,
    stories: Optional[bool] = None,
):
    if not _analyze_lock.acquire(blocking=False):
        broadcast_update(job_id, {"status": "queued", "progress": 0.0, "message": "Чекає, поки закінчиться обробка іншого відео..."})
        _analyze_lock.acquire()
    try:
        with _cancel_lock:
            cancelled = job_id in _cancelled_jobs
        if cancelled:
            broadcast_update(job_id, {"status": "cancelled", "progress": 0.0, "message": "Скасовано"})
            return
        with timings.clock():
            _run_analyze_worker_locked(job_id, project_id, clips_count, filter_mode, engine, language, stories)
    finally:
        _analyze_lock.release()
        with _cancel_lock:
            _cancelled_jobs.discard(job_id)


# search modes for host-led shows, pranks and stand-up (everything else is an ordinary talk)
_SHOW_MODES = (FilterMode.SHOW_ROUND, FilterMode.EXPOSE, FilterMode.COMEDY)


def is_ordinary_talk(filter_mode: str, canonical_filter: Any, segments: List[Dict[str, Any]], duration: float) -> bool:
    """An interview or podcast? Two extra passes run only there, on shows they did harm or noise (benches 2026-12-23,
    see start_check.py and bounds_refine.py). False without asking when both are off. «Авто» already knows the format,
    a mode chosen by hand does not tell it."""
    if not (app_config.gemini.check_start or app_config.gemini.refine_bounds) or canonical_filter in _SHOW_MODES:
        return False
    return is_auto(filter_mode) or pick_mode(segments, duration).mode not in _SHOW_MODES


def _new_job_id(project_id: str) -> str:
    clean_suffix = project_id[-8:] if len(project_id) >= 8 else project_id
    return f"job_analyze_{clean_suffix}_{int(time.time() * 1000) % 100000}"


def find_clips_for(
    project_id: str,
    proj: Dict[str, Any],
    segments: List[Dict[str, Any]],
    words: List[Dict[str, Any]],
    detected_lang: str,
    clips_count: int,
    canonical_filter: Any,
    progress: Callable[[float, str], None] = lambda p, m: None,
    stories: bool = False,
    is_talk: bool = False,
    webcam: Optional[Future] = None,
) -> List[Dict[str, Any]]:
    """
    is_talk: an interview or podcast, so the clips are also checked for «Без початку незрозуміло»
    and, with gemini.refine_bounds, the best ones get more exact bounds.
    webcam: the search already started by _webcam_ahead; without it the search runs here.
    Transcript → finished clips (not saved): reaction hints, Gemini, sentence boundaries, re-ranking.
    """
    video_path = proj["source_path"]

    # A stream recording (webcam found or a chat replay saved): reactions become hints for the AI.
    ai_segments = segments
    hints: Dict[str, Any] = {}
    progress(0.57, "Перевіряю, чи це запис стріму...")
    with timings.step("stream_check"):
        is_stream = (webcam.result() if webcam else _find_webcam_once(project_id, video_path)) or os.path.exists(_chat_path(project_id))
    if is_stream:
        progress(0.58, "Стрім: шукаю реакції (крик, сміх, чат)...")
        with timings.step("stream_reactions"):
            hints = _reaction_hints(project_id, video_path)
    if hints:
        ai_segments = _mark_hints(project_id, segments, hints)

    progress(0.60, "ШІ-пошук вірусних моментів (Google Gemini)...")

    # Gemini Virality Selection (raises GeminiUnavailableError with a user-facing message)
    min_len = app_config.clips.default_min_len
    max_len = app_config.clips.default_max_len
    # Ask for ~50% more candidates than needed: some get dropped as intros/ads, overlaps or too short
    request_count = min(app_config.clips.max_count, math.ceil(clips_count * 1.5))
    # Clips must not overlap, so the requested count limits their length: aim for ~80% coverage
    target_len = max(min_len + 3, min(45.0, proj["duration"] * 0.8 / max(1, clips_count)))
    done_windows = load_done_windows(project_id)
    try:
        with timings.step("gemini_windows", f"{request_count} clips asked"):
            raw_candidates = analyze_and_find_clips(
                client=None,
                segments=ai_segments,
                count=request_count,
                min_len=min_len,
                max_len=max_len,
                filter_mode=canonical_filter,
                detected_lang=detected_lang,
                target_len=target_len,
                done_windows=done_windows,
            )
    except GeminiIncompleteError as e:
        if e.done:
            save_done_windows(project_id, {**done_windows, **e.done})
        raise
    clear_done_windows(project_id)

    ai_model = _main_model(raw_candidates)
    progress(0.85, "Підганяємо межі кліпів під речення...")
    for c in raw_candidates:  # the reaction marks are for the AI only
        for k in ("hook_text", "title", "reason"):
            if isinstance(c.get(k), str) and "[реакція:" in c[k]:
                c[k] = re.sub(r"\[реакція:[^\]]*\]\s*", "", c[k]).strip()
    # Loose sanity check only: the refiner below snaps short clips out to full sentences
    with timings.step("refine"):
        rough = validate_clips(extend_to_payoff(raw_candidates, max_len), proj["duration"], min_len=8, max_len=max_len + 30, tolerance=0)
        valid_clips = refine_clips(
            rough,
            words,
            video_duration=proj["duration"],
            count=clips_count,
            min_len=min_len,
            max_len=max_len,
            max_overlap=app_config.clips.max_overlap_sec,
            segments=segments,
            merge=bool(getattr(app_config.clips, "merge_adjacent", False)),
        )
    if not valid_clips:
        raise RuntimeError(
            f"ШІ не повернув жодного коректного кліпу тривалістю {min_len}–{max_len} с. "
            "Транскрипцію збережено, спробуйте ще раз або змініть фільтр."
        )

    with timings.step("gap_fill"):
        valid_clips = _fill_gaps(valid_clips, proj, segments, words, detected_lang, canonical_filter,
                                 min_len, max_len, target_len, progress)

    start_check = None
    if is_talk and not is_stream and app_config.gemini.check_start:  # runs next to the second pass, which takes about as long, so nobody waits for both
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="start-check")
        start_check = pool.submit(mark_unclear, valid_clips, words, segments, app_config.gemini.parallel_windows)
        pool.shutdown(wait=False)

    if app_config.gemini.rerank and len(valid_clips) > 1:
        progress(0.92, "Другий прохід: порівнюємо кліпи між собою...")
        full = bool(getattr(app_config.gemini, "rerank_full_text", False))
        if full:
            progress(0.92, "Другий прохід: сильніша модель читає всі кліпи (1–3 хв)...")
            valid_clips = [{**c, "full_text": clip_text(c, words)} for c in valid_clips]
        with timings.step("rerank", f"{len(valid_clips)} clips, {'strong models' if full else 'fast models'}"):
            valid_clips = rerank_clips(valid_clips, filter_mode=canonical_filter, detected_lang=detected_lang,
                                       models=list(getattr(app_config.gemini, "rerank_models", []) or []) if full else None)
        for c in valid_clips:
            c.pop("full_text", None)
    if hints:
        valid_clips = _apply_signals(valid_clips, hints)
    if start_check:
        progress(0.94, "Перевіряю, чи зрозумілі початки кліпів...")
        with timings.step("start_check_wait"):
            notes = {(c["start"], c["end"]): c["unclear"] for c in start_check.result() if "unclear" in c}
        valid_clips = [{**c, "unclear": notes[k]} if (k := (c["start"], c["end"])) in notes else c for c in valid_clips]
    if is_talk and not is_stream and app_config.gemini.refine_bounds:  # after the scores: only the best clips are worth it
        progress(0.94, "Сильніша модель уточнює межі найкращих кліпів (1–3 хв)...")
        with timings.step("refine_bounds"):
            valid_clips = sorted(refine_bounds(valid_clips, words, segments, min_len, max_len, app_config.clips.max_overlap_sec),
                                 key=lambda c: c["start"])
    if stories:
        progress(0.95, "Шукаю довгі історії (1–3 хв)...")
        with timings.step("stories"):
            valid_clips = valid_clips + find_stories_for(
                proj, ai_segments, segments, words, detected_lang, canonical_filter)
    # which Gemini model chose the clips (shown on the video card); clip_ai_model() reads it back
    return [{**c, "_model": ai_model} for c in valid_clips] if ai_model else valid_clips


GAP_MIN_SEC = 480.0       # a stretch with no clips longer than this gets one more look
GAP_MAX_COUNT = 3         # at most this many extra requests per video
GAP_SEC_PER_CLIP = 180.0  # ask for about one clip per 3 minutes of gap
GAP_MAX_CLIPS = 5


def find_gaps(clips: List[Dict[str, Any]], duration: float, min_gap: float = GAP_MIN_SEC,
              max_gaps: int = GAP_MAX_COUNT) -> List[tuple]:
    """Stretches (start, end) longer than min_gap with no clip: between clips and from the last clip
    to the end of the video (the tail comes first). The beginning of the video is not a gap."""
    ordered = sorted(clips, key=lambda c: c["start"])
    gaps: List[tuple] = []
    for a, b in zip(ordered, ordered[1:]):
        if b["start"] - a["end"] > min_gap:
            gaps.append((float(a["end"]), float(b["start"])))
    tail = None
    if ordered and duration - ordered[-1]["end"] > min_gap:
        tail = (float(ordered[-1]["end"]), float(duration))
    gaps.sort(key=lambda g: g[0] - g[1])  # biggest first
    gaps = ([tail] if tail else []) + gaps
    return gaps[:max_gaps]


def _fill_gaps(valid_clips, proj, segments, words, detected_lang, canonical_filter,
               min_len, max_len, target_len, progress):
    """Safety net for long videos: ask Gemini again about stretches that got no clips. Never fails the job."""
    try:
        gaps = find_gaps(valid_clips, proj["duration"])
        added: List[Dict[str, Any]] = []
        for g_start, g_end in gaps:
            part = [s for s in segments if s["end"] > g_start and s["start"] < g_end]
            if not part:
                continue
            want = max(1, min(GAP_MAX_CLIPS, round((g_end - g_start) / GAP_SEC_PER_CLIP)))
            progress(0.88, f"Дивлюся ще раз ділянку {int(g_start // 60)}–{int(g_end // 60)} хв...")
            try:
                raw = find_clips_in_range(part, want, min_len, max_len, canonical_filter,
                                          detected_lang, target_len)
            except Exception as e:  # noqa: BLE001 - the main result stands without the extra clips
                log.warning(f"Gap {g_start:.0f}-{g_end:.0f}s: extra search failed ({e}); keeping what we have")
                continue
            raw = [c for c in raw if g_start - 5 <= float(c.get("start", -1)) and float(c.get("end", 0)) <= g_end + 5]
            rough = validate_clips(extend_to_payoff(raw, max_len), proj["duration"], min_len=8, max_len=max_len + 30, tolerance=0)
            added += refine_clips(
                rough, words, video_duration=proj["duration"], count=want, min_len=min_len, max_len=max_len,
                max_overlap=app_config.clips.max_overlap_sec, segments=part, merge=False)
        if not added:
            return valid_clips
        log.info(f"Gap-fill added {len(added)} clips in {len(gaps)} quiet stretch(es)")
        return sorted(valid_clips + added, key=lambda c: c["start"])
    except Exception as e:  # noqa: BLE001
        log.warning(f"Gap-fill skipped: {e}")
        return valid_clips


def find_stories_for(
    proj: Dict[str, Any],
    ai_segments: List[Dict[str, Any]],
    segments: List[Dict[str, Any]],
    words: List[Dict[str, Any]],
    detected_lang: str,
    canonical_filter: Any,
) -> List[Dict[str, Any]]:
    """
    «Довгі історії»: up to clips.max_stories whole stories (story_min_len…story_max_len s), snapped to
    sentences, each with a suggested cut for «Частина 1/2». Optional extra: when Gemini does not answer,
    the short clips are kept and the job goes on.
    """
    cfg = app_config.clips
    try:
        raw = find_stories(
            client=None, segments=ai_segments, count=cfg.max_stories, min_len=cfg.story_min_len,
            max_len=cfg.story_max_len, filter_mode=canonical_filter, detected_lang=detected_lang,
        )
    except GeminiUnavailableError as e:
        log.warning(f"Stories skipped for {proj.get('id')}: Gemini unavailable ({e})")
        return []
    except Exception as e:
        log.warning(f"Stories skipped for {proj.get('id')}: {e}")
        return []
    for c in raw:
        for k in ("hook_text", "title", "reason"):
            if isinstance(c.get(k), str) and "[реакція:" in c[k]:
                c[k] = re.sub(r"\[реакція:[^\]]*\]\s*", "", c[k]).strip()
    rough = validate_clips(raw, proj["duration"], min_len=cfg.story_min_len * 0.75,
                           max_len=cfg.story_max_len + 30, tolerance=0)
    found = refine_clips(
        rough, words, video_duration=proj["duration"], count=cfg.max_stories,
        min_len=cfg.story_min_len, max_len=cfg.story_max_len, max_overlap=0, segments=segments,
    )
    seg_ends = [float(sg["end"]) for sg in segments if isinstance(sg, dict) and "end" in sg]
    return [{**c, "kind": "story", "split": story_split(c["start"], c["end"], words, seg_ends)} for c in found]


def _main_model(clips: List[Dict[str, Any]]) -> str:
    """The model that answered for most of the clips ('' when unknown, e.g. windows saved earlier)."""
    names = [c.get("_model") for c in clips if isinstance(c.get("_model"), str) and c.get("_model")]
    return max(set(names), key=names.count) if names else ""


def clip_ai_model(clips: List[Dict[str, Any]]) -> str:
    return _main_model(clips)


def _run_analyze_worker_locked(
    job_id: str,
    project_id: str,
    clips_count: int,
    filter_mode: str,
    engine: str = "whisper_local",
    language: Optional[str] = None,
    stories: Optional[bool] = None,
):
    status_before = "uploaded"
    try:
        broadcast_update(job_id, {"status": "running", "progress": 0.05, "message": "Ініціалізація аналізу відео..."})
        proj = db.get_project(project_id)
        if not proj:
            raise ValueError(f"Проєкт {project_id} не знайдено.")

        video_path = proj["source_path"]
        status_before = proj.get("status") or "uploaded"
        db.update_project_status(project_id, "analyzing")
        clock = timings.current()
        if clock is not None:
            clock.label = f"{project_id}, {float(proj.get('duration') or 0) / 60:.1f} min video"

        canonical_filter = resolve_filter_mode(filter_mode)

        # Local Faster-Whisper GPU/CPU Transcription
        mapped_progress = 0.15

        def whisper_cb(*args):
            nonlocal mapped_progress
            if len(args) >= 2 and isinstance(args[0], (int, float)):
                pct = max(0.0, min(1.0, float(args[0])))
                mapped_progress = round(0.15 + 0.40 * pct, 2)
                msg = str(args[1])
            else:
                msg = str(args[0])  # a step without a share of its own: the bar stays where it is if args else "Транскрипція..."
            broadcast_update(job_id, {"status": "running", "progress": mapped_progress, "message": msg})

        webcam = _webcam_ahead(project_id, video_path)
        broadcast_update(job_id, {"status": "running", "progress": 0.10, "message": f"Розпізнавання мови (Whisper {app_config.whisper.model})..."})
        segments, words, detected_lang, from_cache = transcribe_video(video_path, status_cb=whisper_cb, language=language)
        if not segments:
            raise RuntimeError("У відео не виявлено мовлення або транскрипція порожня.")

        hint_text = picked = ""
        with timings.step("search_mode", "Gemini" if is_auto(filter_mode) else "text statistics"):
            if is_auto(filter_mode):
                auto = pick_mode(segments, proj["duration"])  # Gemini first, text statistics if it cannot answer
            else:
                hint = suggest_mode(segments, proj["duration"])
        if is_auto(filter_mode):  # «Авто»: the transcript tells which kind of show this is
            canonical_filter, picked = auto
            log.info("Auto search mode → %s", canonical_filter.value)
            name = canonical_filter.value.split(" (")[0]
            broadcast_update(job_id, {"status": "running", "progress": 0.56, "message": (
                f"Авто: {picked}, шукаю в режимі «{name}»." if picked else f"Авто: шукаю в режимі «{name}».")})
        elif hint and hint[0] != canonical_filter:
            hint_text = f" Підказка: {hint[1]}, спробуйте режим «{hint[0].value.split(' (')[0]}»."

        valid_clips = find_clips_for(
            project_id, proj, segments, words, detected_lang, clips_count, canonical_filter,
            progress=lambda p, m: broadcast_update(job_id, {"status": "running", "progress": p, "message": m}),
            stories=app_config.studio.find_stories if stories is None else bool(stories),
            is_talk=is_ordinary_talk(filter_mode, canonical_filter, segments, proj["duration"]),
            webcam=webcam,
        )

        # 3. Generate structured metadata files in OUTPUT_DIR/{project_id}
        out_dir = os.path.join(OUTPUT_DIR, project_id)
        os.makedirs(out_dir, exist_ok=True)
        txt_path = os.path.join(out_dir, "metadata.txt")
        json_path = os.path.join(out_dir, "metadata.json")

        with open(json_path, "w", encoding="utf-8") as jf:
            json.dump(valid_clips, jf, ensure_ascii=False, indent=2)

        with open(txt_path, "w", encoding="utf-8") as tf:
            tf.write("====================================================================\n")
            tf.write(f"  ВІРУСНІ МОМЕНТИ: {proj.get('title', 'Відео')}                     \n")
            tf.write(f"  Дата: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}      \n")
            tf.write(f"  Мова відео: {language_label(detected_lang)}\n")
            tf.write(f"  Всього знайдено моментів: {len(valid_clips)}                     \n")
            tf.write("====================================================================\n\n")

            for i, c in enumerate(valid_clips, 1):
                s_m, s_s = divmod(int(c.get("start", 0)), 60)
                e_m, e_s = divmod(int(c.get("end", 0)), 60)
                dur = int(c.get("end", 0) - c.get("start", 0))
                title = c.get("title", f"Кліп #{i}")
                score = c.get("score", 85)
                hook = c.get("hook_text") or (c.get("hook") if isinstance(c.get("hook"), str) else "")
                reason = c.get("reason", "")
                caption = c.get("caption", "")
                tags = " ".join(c.get("hashtags", []))

                tf.write(f"═══════════════════════════════════════════════════════════════════\n")
                tf.write(f"🎬 КЛІП #{i}: {title}\n")
                tf.write(f"═══════════════════════════════════════════════════════════════════\n")
                tf.write(f"⏱️ Таймкод:     {s_m:02d}:{s_s:02d} — {e_m:02d}:{e_s:02d}  ({dur} сек)\n")
                tf.write(f"🔥 Вірусний бал: {score}/100\n")
                if hook:
                    tf.write(f"🎯 Початковий хук: «{hook}»\n")
                if reason:
                    tf.write(f"💡 Чому це вірусно: {reason}\n")
                if caption:
                    tf.write(f"📝 Опис для посту: {caption}\n")
                if tags:
                    tf.write(f"🏷️ Хештеги:       {tags}\n")
                tf.write("\n")

        # 4. Save to DB
        with timings.step("save"):
            db.save_candidate_clips(project_id, valid_clips, keep_reviewed=True)
        broadcast_update(job_id, {"status": "running", "progress": 0.97, "message": "Прибираю паузи в нових кліпах..."})
        with timings.step("auto_pauses"):
            apply_auto_pauses(project_id, proj, words, app_config.studio.auto_pauses)
        db.set_project_ai_model(project_id, clip_ai_model(valid_clips))
        db.set_project_search(project_id, canonical_filter.value, picked if is_auto(filter_mode) else None)
        db.update_project_status(project_id, "ready")

        broadcast_update(job_id, {
            "status": "completed",
            "progress": 1.0,
            "message": f"Готово! Знайдено {len(valid_clips)} вірусних моментів.{hint_text}",
        })

    except Cancelled:
        log.info(f"Analyze job {job_id} cancelled by the user.")
        if db.get_project(project_id):
            db.update_project_status(project_id, status_before if status_before != "analyzing" else "uploaded")
        broadcast_update(job_id, {"status": "cancelled", "progress": 0.0, "message": "Скасовано"})
    except Exception as e:
        log.exception(f"Analyze job {job_id} failed: {e}")
        if isinstance(e, (GeminiQuotaError, GeminiIncompleteError)):
            with _quota_lock:
                _quota_hits[job_id] = e
        err_text = str(e)
        if isinstance(e, GeminiIncompleteError) and e.overloaded:
            err_text += " Натисни «Знайти моменти» ще раз через кілька хвилин: доробимо лише те, чого бракує."
        db.update_project_status(project_id, "failed")
        broadcast_update(job_id, {"status": "failed", "progress": 1.0, "error": err_text, "message": f"Помилка: {err_text}"})


def _clip_levels(project_id: str, source_path: str, lo: float, hi: float) -> List[float]:
    """Loudness of [lo, hi], cached where the editor looks for it (server._levels uses the same file name)."""
    import pauses
    path = os.path.join(OUTPUT_DIR, project_id, "audio", f"levels_{lo:.2f}_{hi:.2f}.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        pass
    if not os.path.exists(source_path):
        return []
    levels = pauses.audio_levels(source_path, lo, hi)
    if levels:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(levels, f)
        except OSError:
            pass
    return levels


LEVEL_WORKERS = 4


def apply_auto_pauses(project_id: str, proj: Dict[str, Any], words: List[Dict[str, Any]], mode: str) -> int:
    """Cuts the long pauses out of the NEW clips (studio.auto_pauses = tempo, "off" = nothing).
    Clips the user already reviewed keep what they have; stories are left whole. Never fails the analysis.
    Returns how many clips got cuts."""
    import pauses
    if mode not in pauses.TEMPOS:
        return 0
    gap, keep = pauses.TEMPOS[mode]
    done = 0

    def levels_of(c: Dict[str, Any]) -> Any:
        try:
            return _clip_levels(project_id, proj["source_path"], round(float(c["start_sec"]), 2), round(float(c["end_sec"]), 2))
        except Exception as e:  # one unreadable clip must not cost the others their cuts
            return e

    try:
        clips = [c for c in db.get_candidate_clips(project_id)
                 if not (c.get("review_status") or c.get("kind") == "story" or c.get("cuts"))]
        # reading the sound of a clip is a small ffmpeg run of its own: a few at a time (it took up to 50 s on an hour of video)
        with ThreadPoolExecutor(max_workers=LEVEL_WORKERS, thread_name_prefix="levels") as pool:
            read = list(pool.map(levels_of, clips))
        for c, levels in zip(clips, read):
            try:
                if isinstance(levels, Exception):
                    raise levels
                start, end = float(c["start_sec"]), float(c["end_sec"])
                cuts = pauses.find_pauses(start, end, levels=levels, words=words, min_gap=gap, keep=min(keep, gap - 0.1))
                if cuts:
                    db.update_clip_fields(project_id, c["clip_index"], cuts=cuts, cuts_off=False)
                    done += 1
            except Exception as e:
                log.warning(f"Auto pauses skipped for clip {c.get('clip_index')} of {project_id}: {e}")
    except Exception as e:
        log.warning(f"Auto pauses skipped for {project_id}: {e}")
    return done


def _chat_path(project_id: str) -> str:
    return os.path.join(OUTPUT_DIR, project_id, "chat.json")


def _reaction_segments(project_id: str, source_path: str, segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Transcript copies with «[реакція: ...]» at loud moments and chat spikes (hints for Gemini only)."""
    return _mark_hints(project_id, segments, _reaction_hints(project_id, source_path))


def _reaction_hints(project_id: str, source_path: str) -> Dict[str, Any]:
    """Loud moments and chat spikes of a stream recording. Never fails the job."""
    import reactions
    hints: Dict[str, Any] = {"loud": [], "chat": []}
    try:
        hints["loud"] = reactions.loudness_peaks(source_path)
        hints["chat"] = reactions.chat_spikes(reactions.load_chat(_chat_path(project_id)))
    except Exception as e:
        log.warning(f"Reaction hints skipped for {project_id}: {e}")
    return hints


def _mark_hints(project_id: str, segments: List[Dict[str, Any]], hints: Dict[str, Any]) -> List[Dict[str, Any]]:
    import reactions
    marked, n = reactions.mark_segments(segments, hints.get("loud", []), hints.get("chat", []))
    log.info(f"Reaction hints for {project_id}: {len(hints.get('loud', []))} loud, {len(hints.get('chat', []))} chat spikes "
             f"→ {n} marked lines")
    return marked


def _apply_signals(clips: List[Dict[str, Any]], hints: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Marks the clips where the audience reacted (shown in the editor as the reason the clip was liked)."""
    import reactions
    return [
        {**c, "signals": reactions.clip_signals(float(c["start"]), float(c["end"]), hints.get("loud", []),
                                                hints.get("chat", []))}
        for c in clips
    ]


def _webcam_ahead(project_id: str, source_path: str) -> Future:
    """_find_webcam_once in the background: it needs only the video, so it runs while Whisper listens."""
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="webcam")
    future = pool.submit(_find_webcam_once, project_id, source_path)
    pool.shutdown(wait=False)
    return future


def _find_webcam_once(project_id: str, source_path: str) -> bool:
    """Before the AI: is this a stream recording with a webcam? (~5-15 s, once per video; True if a webcam.)
    Step 2 then switches such videos to «Стрім: вебка + гра» by itself. Never fails the job."""
    try:
        path = os.path.join(OUTPUT_DIR, project_id, "stream.json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                return bool(json.load(f).get("cam"))
        if not source_path or not os.path.exists(source_path):
            return False
        import streamer
        found = streamer.detect_webcam(source_path)
        if not db.get_project(project_id):  # deleted meanwhile: do not bring its folder back
            return bool(found["cam"])
        info = {"cam": found["cam"], "face": found["face"], "w": found["w"], "h": found["h"], "note": found["note"],
                "auto": True, "v": streamer.DETECT_VERSION, "look": streamer.clean_look(None), "use": bool(found["cam"])}  # a webcam: «Стрім» on by itself
        streamer.save_info(path, info)
        log.info(f"Webcam search for {project_id}: {'found ' + str(found['cam']) if found['cam'] else 'none'}")
        return bool(found["cam"])
    except Exception as e:  # OpenCV missing, odd video, ...: step 2 can still search on demand
        log.warning(f"Webcam search before analysis failed for {project_id}: {e}")
        return False


def enqueue_analyze_job(
    project_id: str,
    clips_count: int = 5,
    filter_mode: str = "Viral Hooks",
    engine: str = "whisper_local",
    language: Optional[str] = None,
    stories: Optional[bool] = None,
) -> str:
    """Enqueues an analyze job for a project and returns the job ID. stories: None = the setting."""
    job_id = _new_job_id(project_id)
    db.create_job(job_id, project_id, "analyze")
    _executor.submit(_run_analyze_worker, job_id, project_id, clips_count, filter_mode, engine, language, stories)
    return job_id
