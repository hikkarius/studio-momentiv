"""
backend/server.py — High-performance FastAPI server for AI Video Moments Studio.
Serves modern REST API, SSE real-time job progress, safe media range streaming, and modern Web UI.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import asyncio
from contextlib import asynccontextmanager, contextmanager
import hashlib
import json
import logging
import mimetypes
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Callable, Dict, List, Literal, Optional
from urllib.parse import quote

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator

import ban_risk
import music
import name_fixer
import active_speaker
import chat_plate
import picture_chat
import pauses
import profanity
import subtitles_generator
import reactions
import stream_chat
import streamer
import subtitle_cleaner
import timings
import title_ideas
import translation
import vertical_render
import js_runtime
from backend import activity, backup, db, downloads, job_runner, media_routes, prepare, preview_proxy, queue_routes, queue_runner, recheck_routes, settings_routes, storage
from constants import resolve_filter_mode
from format_detect import normalize_filter
from state import app_state
from transcription import load_transcript_cache, save_name_fixes
from languages import is_supported
from utils import (
    download_from_url_with_title,
    probe_download_size,
    extract_clip_slice,
    find_duplicate_video,
    generate_video_thumbnail,
    get_video_duration,
    setup_console_encoding,
)

setup_console_encoding()
log = logging.getLogger("shorts_core")

# ─── Storage & Security Constants ─────────────────────────────────────────────

UPLOADS_DIR = Path("web_uploads")
OUTPUT_DIR = Path("web_output")

ALLOWED_VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"})
ALLOWED_MEDIA_EXTENSIONS = ALLOWED_VIDEO_EXTENSIONS | frozenset({".mp3", ".wav", ".jpg", ".jpeg", ".png", ".webp"})
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES", str(10 * 1024 * 1024 * 1024)))  # 10 GB default

_SAFE_PROJECT_ID_RE = re.compile(r"^[\w\-]{1,128}$", re.UNICODE)

_DEFAULT_CORS_ORIGINS = [
    "http://127.0.0.1:8000",
    "http://localhost:8000",
]
_env_cors = os.environ.get("CORS_ALLOWED_ORIGINS", "").strip()
ALLOWED_CORS_ORIGINS = [o.strip() for o in _env_cors.split(",") if o.strip()] if _env_cors else _DEFAULT_CORS_ORIGINS


def _validate_project_id(project_id: str) -> str:
    """Strictly validates project_id to block path traversal and control characters."""
    if not project_id or ".." in project_id or not _SAFE_PROJECT_ID_RE.fullmatch(project_id):
        raise HTTPException(status_code=400, detail="Некоректний ідентифікатор проєкту.")
    return project_id


def _safe_project_output_dir(project_id: str) -> Path:
    """Returns resolved web_output/{project_id} verified to reside strictly inside OUTPUT_DIR."""
    clean_id = _validate_project_id(project_id)
    base = OUTPUT_DIR.resolve()
    target = (base / clean_id).resolve()
    if not target.is_relative_to(base) or target == base:
        raise HTTPException(status_code=400, detail="Некоректний шлях проєкту.")
    return target


def _safe_temp_audio_path(project_id: str) -> Path:
    """Returns resolved temp audio path verified to reside strictly inside UPLOADS_DIR."""
    clean_id = _validate_project_id(project_id)
    base = UPLOADS_DIR.resolve()
    target = (base / f"audio_{clean_id}.mp3").resolve()
    if not target.is_relative_to(base):
        raise HTTPException(status_code=400, detail="Некоректний шлях тимчасового аудіо.")
    return target


def generate_readable_project_id(filename_or_title: str) -> str:
    """
    Generates human-readable, timestamped project ID, e.g.:
    '2026-11-17_1820_15_хв_a1b2'
    Ensures created folders in web_uploads/ and web_output/ are self-documenting and sorted by date.
    """
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    base_name = os.path.splitext(os.path.basename(filename_or_title))[0]
    slug = re.sub(r'[^\w]+', '_', base_name, flags=re.UNICODE)
    slug = re.sub(r'_+', '_', slug).strip('_')
    slug = slug[:24] if slug else "video"
    salt = uuid.uuid4().hex[:4]
    return f"{timestamp}_{slug}_{salt}"


def _start_whisper_housekeeping() -> None:
    """Loads Whisper in the background right away and unloads it after idle minutes (tests replace this)."""
    try:
        from state import app_state
        app_state.start_whisper_housekeeping()
    except Exception as e:
        log.warning(f"Не вдалося запустити фонове завантаження Whisper: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    job_runner.set_event_loop(asyncio.get_running_loop())
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    db.init_db()
    stale = db.fail_interrupted_jobs()
    if stale:
        log.warning(f"Позначено як перервані {stale} задач(і), що висіли після минулого запуску.")
    try:
        storage.auto_cleanup(UPLOADS_DIR, OUTPUT_DIR)
    except Exception as e:
        log.warning(f"Автоприбирання не вдалося: {e}")
    try:
        downloads.purge_temp(downloads.current_dir())
    except Exception as e:
        log.warning(f"Прибирання тимчасових завантажень не вдалося: {e}")
    queue_runner.start()
    backup.start()
    # the GPU check (NVENC, hardware decoding) once at start, off the request path
    threading.Thread(target=app_state.get_gpu_capabilities, name="GpuProbe", daemon=True).start()
    _start_whisper_housekeeping()
    js_runtime.add_to_path()
    if "pytest" not in sys.modules:  # tests must not download anything
        threading.Thread(target=js_runtime.ensure_deno, name="DenoSetup", daemon=True).start()  # YouTube needs a JS runtime for yt-dlp
    log.info("AI Video Moments Studio Backend started.")
    yield
    queue_runner.stop()
    backup.stop()


_slice_lock = threading.Lock()
_slice_path_locks: Dict[str, threading.Lock] = {}


def _get_slice_path_lock(output_path: str) -> threading.Lock:
    """Returns a per-clip mutex so unrelated clip slices can extract concurrently."""
    norm_key = os.path.normcase(os.path.abspath(output_path))
    with _slice_lock:
        lock = _slice_path_locks.get(norm_key)
        if lock is None:
            lock = threading.Lock()
            _slice_path_locks[norm_key] = lock
        return lock

app = FastAPI(title="AI Video Moments Studio", version="3.0.0", lifespan=lifespan)

# Restrict CORS strictly to local Studio origins (prevents cross-origin CSRF/SSRF against localhost)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Range", "Accept"],
    expose_headers=["Content-Disposition", "Content-Range", "Accept-Ranges", "Content-Length"],
)



_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "testserver"}   # "testserver" = FastAPI TestClient
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _host_name(host_header: str) -> str:
    host = (host_header or "").strip().lower()
    if host.startswith("["):                       # [::1]:8000
        return host[1:].split("]", 1)[0]
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


@app.middleware("http")
async def local_only_guard(request: Request, call_next):
    """Protects the local server from web pages open in the same browser:
    - Host must be localhost / 127.0.0.1 (blocks DNS rebinding: an evil site cannot read the studio's data);
    - a state-changing request that comes from another site (Origin / Sec-Fetch-Site) is refused (CSRF:
      CORS alone does not stop «simple» POSTs, the server would still run them)."""
    if _host_name(request.headers.get("host", "")) not in _LOCAL_HOSTS:
        return JSONResponse({"detail": "Недозволений Host."}, status_code=403)
    if request.method not in _SAFE_METHODS:
        origin = (request.headers.get("origin") or "").rstrip("/")
        site = request.headers.get("sec-fetch-site", "")
        # the page's own origin is fine on any port (run_studio.py --port N, tests): its host:port equals Host, which was checked above
        own = origin.startswith("http://") and origin[len("http://"):].lower() == request.headers.get("host", "").strip().lower()
        if (origin and not own and origin not in ALLOWED_CORS_ORIGINS) or site == "cross-site":
            return JSONResponse({"detail": "Запит з чужого сайту заборонено."}, status_code=403)
    return await call_next(request)


@app.middleware("http")
async def revalidate_interface_files(request, call_next):
    """Interface files (page, CSS, JS) are always re-checked by the browser, so after an update
    people see the new look without Ctrl+F5. Unchanged files still come back as a cheap 304."""
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.startswith(("/css/", "/js/", "/news/")):
        response.headers["Cache-Control"] = "no-cache"
    return response

# ─── Pydantic Models ──────────────────────────────────────────────────────────

class UrlUploadRequest(BaseModel):
    url: str

class AnalyzeRequest(BaseModel):
    clips_count: int = Field(default=5, ge=1, le=100)
    filter_mode: str = "Viral Hooks"
    engine: str = "whisper_local"
    language: str = ""   # '' = the language from the settings

    @field_validator("language")
    @classmethod
    def validate_language(cls, v: str) -> str:
        v = (v or "").strip().lower()
        if v and not is_supported(v):
            raise ValueError("Невідома мова відео.")
        return v

    @field_validator("engine")
    @classmethod
    def validate_engine(cls, v: str) -> str:
        # Standardized exclusively on local Faster-Whisper pipeline
        return "whisper_local"

    @field_validator("filter_mode")
    @classmethod
    def validate_filter_mode(cls, v: str) -> str:
        return normalize_filter(v)


class TrimClipRequest(BaseModel):
    start_sec: float = Field(ge=0.0)
    end_sec: float = Field(gt=0.0)

    @model_validator(mode="after")
    def validate_bounds(self) -> TrimClipRequest:
        if self.start_sec >= self.end_sec:
            raise ValueError("Початок кліпу (start_sec) має бути строго меншим за кінець (end_sec).")
        if self.end_sec - self.start_sec < 5.0:
            raise ValueError("Мінімальна тривалість кліпу становить 5.0 секунд.")
        return self


# ─── REST Endpoints ───────────────────────────────────────────────────────────

@app.get("/api/ping")
def ping():
    """Is the studio alive? (api.js asks before it says «Студія не відповідає»)."""
    return {"ok": True}


class ClientErrorRequest(BaseModel):
    text: str = Field(max_length=2000)


@app.post("/api/client-error")
def log_client_error(payload: ClientErrorRequest):
    """An error in the interface goes to the studio's log, so «Зібрати звіт про проблему» has it too."""
    log.warning("Interface: %s", " | ".join(payload.text.split("\n")))
    return {"ok": True}


@app.get("/api/health")
def get_health():
    caps = app_state.get_gpu_capabilities()
    return {
        "status": "ok",
        "has_nvenc": caps.has_nvenc,
        "has_cuda": caps.has_cuda,
        "gpu_name": caps.nvenc_device_name or caps.cuda_device_name or "CPU Mode",
        "nvenc_hint": caps.nvenc_hint,
    }


@app.post("/api/upload")
async def upload_file(request: Request, file: UploadFile = File(...)):
    """Handles video file upload with extension/size validation, automatic deduplication, and safe persistence."""
    if not file.filename:
        raise HTTPException(status_code=400, detail="Файл не вибрано.")
    try:
        storage.ensure_space(UPLOADS_DIR, int(request.headers.get("content-length") or 0))
    except storage.NotEnoughSpaceError as e:
        raise HTTPException(status_code=507, detail=str(e))

    raw_filename = os.path.basename(file.filename)
    safe_filename = re.sub(r'[\x00-\x1f\\/:*?"<>|]', '_', raw_filename).strip('. ')
    safe_filename = safe_filename or "video.mp4"

    ext = Path(safe_filename).suffix.lower()
    if ext not in ALLOWED_VIDEO_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Непідтримуваний формат файлу '{ext or 'без розширення'}'. Дозволені: {', '.join(sorted(ALLOWED_VIDEO_EXTENSIONS))}.",
        )

    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    project_id = generate_readable_project_id(safe_filename)
    staging_target = str(UPLOADS_DIR / f"staging_{project_id}_{safe_filename}")

    total_written = 0
    try:
        with open(staging_target, "wb") as buffer:
            while chunk := await file.read(1024 * 1024):
                total_written += len(chunk)
                if total_written > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="Файл перевищує максимально допустимий розмір.")
                buffer.write(chunk)
        if total_written == 0:
            raise HTTPException(status_code=400, detail="Завантажений файл порожній.")
    except HTTPException:
        if os.path.exists(staging_target):
            try:
                os.remove(staging_target)
            except OSError:
                pass
        raise
    except Exception:
        if os.path.exists(staging_target):
            try:
                os.remove(staging_target)
            except OSError:
                pass
        raise

    # Automatic deduplication: check asynchronously if identical video already exists in UPLOADS_DIR
    existing_duplicate = await asyncio.to_thread(find_duplicate_video, staging_target, str(UPLOADS_DIR))
    if existing_duplicate:
        log.info(f"Deduplication: Identical video already exists at '{existing_duplicate}'. Reusing existing file.")
        try:
            os.remove(staging_target)
        except OSError:
            pass
        final_video_path = existing_duplicate

        existing_project = db.get_project_by_source_path(final_video_path)
        if existing_project:
            log.info(f"Deduplication: Reusing existing project '{existing_project['id']}' for video '{final_video_path}'.")
            dur = existing_project.get("duration", 60.0)
            return {
                "status": "uploaded",
                "project": existing_project,
                "duration_formatted": f"{int(dur // 60)} хв {int(dur % 60)} с",
                "reused": True,
            }
    else:
        final_video_path = str(UPLOADS_DIR / f"{project_id}_{safe_filename}")
        if os.path.exists(final_video_path):
            try:
                os.remove(final_video_path)
            except OSError:
                pass
        os.rename(staging_target, final_video_path)

    try:
        duration = await asyncio.to_thread(get_video_duration, final_video_path)
    except Exception as e:
        log.warning(f"Could not probe duration with ffprobe: {e}")
        duration = 60.0

    project = db.create_project(
        project_id=project_id,
        title=safe_filename,
        source_path=final_video_path,
        duration=duration,
    )

    return {
        "status": "uploaded",
        "project": project,
        "duration_formatted": f"{int(duration // 60)} хв {int(duration % 60)} с",
    }


_fetch_chat = reactions.fetch_chat  # tests replace it: no network


class _ChatInBackground:
    """The chat replay is read while the video downloads: a long Twitch recording takes minutes of chat pages."""

    def __init__(self, url: str) -> None:
        self._dir = tempfile.mkdtemp(prefix="chat_")
        self._path = os.path.join(self._dir, "chat.json")
        self._count = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(url,), daemon=True)
        self._thread.start()

    def _run(self, url: str) -> None:
        try:  # best effort, ≤5 min
            self._count = _fetch_chat(url, self._path, stop=self._stop)
        except Exception as e:
            log.warning(f"Chat replay skipped: {e}")

    def wait(self, progress_cb=None, timeout: float = 330) -> None:
        """Until the chat is read. «Скасувати» in the queue works here too: it comes out of progress_cb."""
        until = time.monotonic() + timeout
        while self._thread.is_alive() and time.monotonic() < until:
            if progress_cb is not None:
                progress_cb(1.0, "Дочитую чат стріму…")
            self._thread.join(timeout=1)

    def save(self, dest: str) -> int:
        """Puts the chat at `dest`. Returns how many messages; 0 when there are none."""
        if self._thread.is_alive() or not os.path.exists(self._path):
            return 0
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.move(self._path, dest)
        return self._count

    def close(self) -> None:
        self._stop.set()
        shutil.rmtree(self._dir, ignore_errors=True)


def ingest_url(url: str, progress_cb=None, space_checked: bool = False, quality: Optional[str] = None) -> tuple[Dict[str, Any], bool]:
    """
    Downloads a video by URL into UPLOADS_DIR and creates its project.
    Returns (project, reused); reused=True when the same video was already in the studio.
    Raises ValueError for a bad link and other exceptions for download failures.
    space_checked=True: the caller already made sure the disk has room (skips the size probe).
    """
    url = url.strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        raise ValueError("Некоректний URL.")

    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    # Ask the site how big the video is and stop before downloading it onto a full disk
    if not space_checked:
        if progress_cb is not None:
            progress_cb(0.0, "Дізнаюсь розмір відео…")
        storage.ensure_space(UPLOADS_DIR, probe_download_size(url, **({"quality": quality} if quality else {})))
    staging_temp_id = uuid.uuid4().hex[:8]
    temp_dir = str(UPLOADS_DIR / f"temp_url_{staging_temp_id}")
    os.makedirs(temp_dir, exist_ok=True)
    chat = _ChatInBackground(url)  # a Twitch VOD / YouTube stream: its chat replay helps find the reactions

    try:
        dl_kw = {"quality": quality} if quality else {}
        if progress_cb is None:
            downloaded_raw_path, video_title = download_from_url_with_title(url, output_dir=temp_dir, **dl_kw)
        else:
            downloaded_raw_path, video_title = download_from_url_with_title(url, output_dir=temp_dir, progress_cb=progress_cb, **dl_kw)
        raw_filename = os.path.basename(downloaded_raw_path)
        safe_filename = re.sub(r'[\x00-\x1f\\/:*?"<>|]', '_', raw_filename).strip('. ') or "downloaded_video.mp4"
        project_id = generate_readable_project_id(video_title or safe_filename)

        # Automatic deduplication for URL download
        existing_duplicate = find_duplicate_video(downloaded_raw_path, str(UPLOADS_DIR))
        if existing_duplicate:
            log.info(f"Deduplication: Identical downloaded video already exists at '{existing_duplicate}'.")
            try:
                os.remove(downloaded_raw_path)
            except OSError:
                pass
            video_path = existing_duplicate

            existing_project = db.get_project_by_source_path(video_path)
            if existing_project:
                log.info(f"Deduplication: Reusing existing project '{existing_project['id']}' for URL video '{video_path}'.")
                return existing_project, True
        chat.wait(progress_cb)  # before the file and the project appear: a cancel here leaves nothing behind
        if not existing_duplicate:
            final_dest = str(UPLOADS_DIR / f"{project_id}_{safe_filename}")
            if os.path.exists(final_dest):
                try:
                    os.remove(final_dest)
                except OSError:
                    pass
            os.rename(downloaded_raw_path, final_dest)
            video_path = final_dest

        duration = get_video_duration(video_path)
        project = db.create_project(
            project_id=project_id,
            title=(video_title.strip()[:200] if video_title.strip() else safe_filename),
            source_path=video_path,
            duration=duration,
        )
        db.set_project_source_url(project["id"], url)
        try:
            n = chat.save(str(_safe_project_output_dir(project["id"]) / "chat.json"))
            if n:
                log.info(f"Chat replay for {project['id']}: {n} messages")
        except Exception as e:
            log.warning(f"Chat replay skipped: {e}")
        return project, False
    finally:
        chat.close()
        if os.path.exists(temp_dir):
            try:
                shutil.rmtree(temp_dir, ignore_errors=True)
            except Exception:
                pass


def _duration_formatted(project: Dict[str, Any]) -> str:
    dur = project.get("duration") or 60.0
    return f"{int(dur // 60)} хв {int(dur % 60)} с"


@app.post("/api/upload-url")
def upload_from_url(payload: UrlUploadRequest):
    """Downloads video from URL (YouTube/TikTok) with automatic deduplication and safe cleanup."""
    url = payload.url.strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        raise HTTPException(status_code=400, detail="Некоректний URL.")
    try:
        project, reused = ingest_url(url)
    except storage.NotEnoughSpaceError as e:
        raise HTTPException(status_code=507, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"Некоректне посилання: {e}")
    except Exception as e:
        log.exception(f"Download URL failed: {e}")
        raise HTTPException(status_code=500, detail=f"Помилка завантаження відео за посиланням: {e}")
    result = {"status": "uploaded", "project": project, "duration_formatted": _duration_formatted(project)}
    if reused:
        result["reused"] = True
    return result


@app.post("/api/projects/{project_id}/analyze")
def start_analyze(project_id: str, payload: AnalyzeRequest):
    """Enqueues video transcription and virality discovery job with chosen engine."""
    _validate_project_id(project_id)
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Проєкт не знайдено.")

    job_id = job_runner.enqueue_analyze_job(
        project_id=project_id,
        clips_count=payload.clips_count,
        filter_mode=payload.filter_mode,
        engine=payload.engine,
        language=payload.language or None,
    )
    return {"job_id": job_id, "project_id": project_id, "status": "queued"}


@app.get("/api/jobs/{job_id}/stream")
async def stream_job_progress(job_id: str):
    """Server-Sent Events (SSE) endpoint for real-time progress updates."""
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Завдання не знайдено.")

    q = job_runner.register_subscriber(job_id)

    async def event_generator():
        try:
            # Yield initial status
            init_data = json.dumps({
                "status": job["status"],
                "progress": job["progress"],
                "message": job["message"],
                "error": job.get("error"),
            })
            yield f"data: {init_data}\n\n"

            if job["status"] in ("completed", "failed"):
                return

            while True:
                data = await q.get()
                yield f"data: {json.dumps(data)}\n\n"
                if data.get("status") in ("completed", "failed"):
                    break
        except (asyncio.CancelledError, GeneratorExit):
            pass
        finally:
            job_runner.unregister_subscriber(job_id, q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/projects")
def list_projects():
    """Lists recent projects."""
    projects = db.list_recent_projects(limit=500)  # the home page searches and sorts them itself
    return {"projects": projects}


@app.get("/api/projects/{project_id}")
def get_project_details(project_id: str):
    """Returns project details, original video path, and candidate clips."""
    _validate_project_id(project_id)
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Проєкт не знайдено.")

    clips = db.get_candidate_clips(project_id)

    # Format timecodes for frontend convenience
    formatted_clips = []
    for c in clips:
        s_m, s_s = divmod(int(c["start_sec"]), 60)
        e_m, e_s = divmod(int(c["end_sec"]), 60)
        dur = int(c["duration"])
        formatted_clips.append({
            **c,
            "timecode_formatted": f"{s_m:02d}:{s_s:02d} — {e_m:02d}:{e_s:02d}",
            "duration_formatted": f"{dur} сек",
        })

    # a 4K source plays from its light 720p copy once it is made (the original is still used for every file)
    proj = dict(proj)
    pdir = OUTPUT_DIR / project_id
    light = preview_proxy.ready(pdir)
    proj["preview_path"] = str(light) if light else proj.get("source_path")
    if not light:
        preview_proxy.request(proj.get("source_path") or "", pdir)
    proj["preview_building"] = bool(not light and preview_proxy.building(pdir))
    return {
        "project": proj,
        "clips": formatted_clips,
        "count": len(formatted_clips),
    }


@app.get("/api/projects/{project_id}/preview-state")
def get_preview_state(project_id: str):
    """For the editor chip: is the light 720p copy of a 4K video ready, or still being made."""
    _validate_project_id(project_id)
    pdir = OUTPUT_DIR / project_id
    light = preview_proxy.ready(pdir)
    return {"ready": bool(light), "building": bool(not light and preview_proxy.building(pdir)),
            "preview_path": str(light) if light else None}


@app.get("/api/projects/{project_id}/export-txt")
def export_metadata_txt(project_id: str):
    """Downloads structured metadata.txt file."""
    out_dir = _safe_project_output_dir(project_id)
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Проєкт не знайдено.")

    txt_path = out_dir / "metadata.txt"
    if not txt_path.exists():
        raise HTTPException(status_code=404, detail="Файл метаданих ще не сформовано.")

    return FileResponse(
        str(txt_path),
        media_type="text/plain; charset=utf-8",
        filename=f"moments_{project_id}.txt",
    )


@app.get("/api/projects/{project_id}/export-json")
def export_metadata_json(project_id: str):
    """Downloads structured metadata.json file."""
    out_dir = _safe_project_output_dir(project_id)
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Проєкт не знайдено.")

    json_path = out_dir / "metadata.json"
    if not json_path.exists():
        raise HTTPException(status_code=404, detail="Файл JSON ще не сформовано.")

    return FileResponse(
        str(json_path),
        media_type="application/json; charset=utf-8",
        filename=f"moments_{project_id}.json",
    )


@app.get("/api/projects/{project_id}/thumbnail")
def get_project_thumbnail(project_id: str):
    """Returns project thumbnail image, generating it fast via FFmpeg on-the-fly if needed."""
    thumb_dir = _safe_project_output_dir(project_id)
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Проєкт не знайдено.")

    thumb_path = thumb_dir / "thumbnail.jpg"

    if not thumb_path.exists():
        source_path = proj.get("source_path", "")
        if source_path and os.path.exists(source_path):
            seek_sec = min(5.0, max(0.5, proj.get("duration", 10.0) / 4))
            generate_video_thumbnail(source_path, str(thumb_path), at_sec=seek_sec)

    if thumb_path.exists():
        return FileResponse(str(thumb_path), media_type="image/jpeg")

    raise HTTPException(status_code=404, detail="Прев'ю недоступне.")


class FolderRequest(BaseModel):
    name: str = ""
    project_ids: List[str] = []


class ProjectFolderRequest(BaseModel):
    folder_id: str = ""


@app.get("/api/folders")
def list_folders_endpoint():
    return {"folders": db.list_folders()}


@app.post("/api/folders")
def create_folder_endpoint(req: FolderRequest):
    ids = [_validate_project_id(p) for p in req.project_ids]
    try:
        return db.create_folder(req.name, ids)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.patch("/api/folders/{folder_id}")
def rename_folder_endpoint(folder_id: str, req: FolderRequest):
    try:
        res = db.rename_folder(folder_id, req.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not res:
        raise HTTPException(status_code=404, detail="Папку не знайдено.")
    return res


@app.delete("/api/folders/{folder_id}")
def delete_folder_endpoint(folder_id: str):
    if not db.delete_folder(folder_id):
        raise HTTPException(status_code=404, detail="Папку не знайдено.")
    return {"status": "deleted", "folder_id": folder_id}


@app.put("/api/projects/{project_id}/folder")
def set_project_folder_endpoint(project_id: str, req: ProjectFolderRequest):
    _validate_project_id(project_id)
    if not db.set_project_folder(project_id, req.folder_id):
        raise HTTPException(status_code=404, detail="Відео або папку не знайдено.")
    return {"project_id": project_id, "folder_id": req.folder_id}


@app.delete("/api/projects/{project_id}")
def delete_project_endpoint(project_id: str):
    """Deletes a project and cleanly purges all its physical files from disk and database."""
    _purge_project(project_id)
    return {"status": "deleted", "project_id": project_id}


def _purge_project(project_id: str) -> None:
    """Removes a project with its output folder, temporary audio, source video (if no other project uses it) and DB rows."""
    output_dir = _safe_project_output_dir(project_id)
    temp_audio = _safe_temp_audio_path(project_id)
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Проєкт не знайдено.")
    prepare.stop(project_id)

    source_path = proj.get("source_path")
    # read first: the transcript is found by the source file, which goes away below
    transcript = load_transcript_cache(source_path, any_model=True) if source_path and os.path.exists(source_path) else None

    # 1. Purge output directory (OUTPUT_DIR/{project_id} containing metadata, thumbnails, and slices)
    if output_dir.exists():
        try:
            shutil.rmtree(str(output_dir), ignore_errors=True)
            log.info(f"Purged project output directory: {output_dir}")
        except Exception as e:
            log.warning(f"Could not purge output dir {output_dir}: {e}")

    # 2. Purge temp audio if present
    if temp_audio.exists():
        try:
            temp_audio.unlink()
        except OSError:
            pass

    # 3. Purge physical source video if no other project references it
    if source_path and not db.is_source_path_used_by_other_projects(source_path, project_id):
        if os.path.exists(source_path):
            try:
                os.remove(source_path)
                log.info(f"Purged unreferenced source video: {source_path}")
            except Exception as e:
                log.warning(f"Could not remove source video {source_path}: {e}")

    # 4. Remove all records from database
    success = db.delete_project(project_id, transcript)
    if not success:
        raise HTTPException(status_code=404, detail="Помилка видалення з бази даних.")


def _clip_file_stem(clip: Dict[str, Any]) -> str:
    safe_title = "".join(c for c in clip["title"] if c.isalnum() or c in (" ", "_", "-")).strip()
    safe_title = safe_title[:40].replace(" ", "_") or f"clip_{clip['clip_index']}"
    return f"{_file_prefix(clip)}_{int(clip['start_sec'])}s_{safe_title}"


def _file_prefix(clip: Dict[str, Any]) -> str:
    """«clip_4», or «clip_4p1» for «Частина 1» of a long story (so the parts never replace each other's files)."""
    return f"clip_{clip['clip_index']}" + (f"p{clip['part']}" if clip.get("part") else "")


# ─── «Довгі історії»: a story as one clip or as «Частина 1» + «Частина 2» ──────

def _story_split(proj: Dict[str, Any], clip: Dict[str, Any]) -> float:
    """Where «Частина 2» starts: the saved cut while it still fits the bounds, else a sentence end near the middle."""
    from clip_refiner import clamp_split, story_split

    start, end = float(clip["start_sec"]), float(clip["end_sec"])
    saved = clamp_split(clip.get("split_sec"), start, end)
    if saved is not None:
        return saved
    words: List[Dict[str, Any]] = []
    try:
        cached = load_transcript_cache(proj["source_path"], any_model=True)
        if cached:
            words = cached[1]
    except Exception as e:
        log.warning(f"Story cut without words: {e}")
    return story_split(start, end, words)


def _story_parts(proj: Dict[str, Any], clip: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The clip as it is handed out: [clip], or its two parts when it is a story shown «2 частини»."""
    if clip.get("kind") != "story" or clip.get("story_view") != "parts":
        return [clip]
    return [_part_clip(proj, clip, 1), _part_clip(proj, clip, 2)]


def _part_clip(proj: Dict[str, Any], clip: Dict[str, Any], part: int) -> Dict[str, Any]:
    """«Частина 1» (start…cut) or «Частина 2» (cut…end) of a story as a clip of its own; part 0 = the whole clip."""
    if not part:
        return clip
    if part not in (1, 2) or clip.get("kind") != "story":
        raise HTTPException(status_code=400, detail="Частини бувають лише в довгої історії: 1 або 2.")
    cut = _story_split(proj, clip)
    start, end = (float(clip["start_sec"]), cut) if part == 1 else (cut, float(clip["end_sec"]))
    return {**clip, "start_sec": start, "end_sec": end, "duration": round(end - start, 2), "part": part,
            "part_label": f"Частина {part}/2", "title": f"{clip.get('title') or 'Історія'} · Частина {part}",
            "cuts": [c for c in (db.seam_cuts(clip) if clip.get("cuts_off") else clip.get("cuts") or []) if start <= float(c[0]) and float(c[1]) <= end],
            "removed": [[max(a, start), min(b, end)] for a, b in db.removed_pieces(clip) if a < end and b > start]}


def _clip_number(project_id: str, clip: Dict[str, Any]) -> int:
    """The clip's number as the studio shows it (№1, №2…): its place by start time among the video's clips."""
    clips = db.get_candidate_clips(project_id)
    order = sorted(range(len(clips)), key=lambda i: clips[i]["start_sec"])  # stable, like the editor's sort
    for num, i in enumerate(order, 1):
        if clips[i]["clip_index"] == clip["clip_index"]:
            return num
    return int(clip["clip_index"]) + 1


def _file_title(project_id: str, title: Any) -> str:
    """A title of the video or of its clip as it goes into the name of a downloaded file: without swearing."""
    text = str(title or "")
    proj = db.get_project(project_id) or {}
    cached = load_transcript_cache(proj["source_path"], any_model=True) if proj.get("source_path") else None
    lang = profanity.short_lang(cached[2]) if cached else ""
    if re.search("[а-яіїєґ]", text, re.I) and lang not in ("uk", "ru"):
        lang = "uk"  # a Ukrainian title over a video in another language
    return profanity.mask_file_name(text, lang)


def _download_name(project_id: str, clip: Dict[str, Any], tag: str = "", ext: str = "mp4") -> str:
    """Name of a file the user downloads: «06 Скільки грошей треба для щастя 9x16.mp4», number as in the studio."""
    title = re.sub(r'[\x00-\x1f\\/:*?"<>|]', "", _file_title(project_id, clip.get("title")))
    title = re.sub(r"\s+", " ", title).strip(" .")[:60].rstrip(" .") or "кліп"
    return f"{_clip_number(project_id, clip):02d} {title}{' ' + tag if tag else ''}.{ext}"


def _ensure_clip_slice(project_id: str, proj: Dict[str, Any], clip: Dict[str, Any]) -> tuple[str, str]:
    """Cuts (once, cached on disk) the MP4 for a clip. Returns (path, filename)."""
    project_out_dir = _safe_project_output_dir(project_id)
    source_path = proj["source_path"]
    if not os.path.exists(source_path):
        raise HTTPException(status_code=404, detail="Вихідне відео не знайдено на диску.")

    slices_dir = project_out_dir / "slices"
    slices_dir.mkdir(parents=True, exist_ok=True)
    slice_filename = f"{_clip_file_stem(clip)}.mp4"
    output_slice_path = str(slices_dir / slice_filename)

    path_lock = _get_slice_path_lock(output_slice_path)
    with path_lock:
        if not os.path.exists(output_slice_path):
            temp_slice_path = str(slices_dir / f"tmp_{uuid.uuid4().hex[:6]}_{slice_filename}")
            try:
                with timings.step("slice_16x9", f"clip {clip['clip_index']}, {clip['end_sec'] - clip['start_sec']:.0f} s"):
                    extract_clip_slice(
                        source_path=source_path,
                        start_sec=clip["start_sec"],
                        end_sec=clip["end_sec"],
                        output_path=temp_slice_path,
                    )
                if os.path.exists(temp_slice_path):
                    os.replace(temp_slice_path, output_slice_path)
            finally:
                if os.path.exists(temp_slice_path):
                    try:
                        os.remove(temp_slice_path)
                    except OSError:
                        pass
    return output_slice_path, _download_name(project_id, clip)


def _get_project_or_404(project_id: str) -> Dict[str, Any]:
    _validate_project_id(project_id)
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Проєкт не знайдено.")
    return proj


def _get_project_and_clip(project_id: str, clip_index: int) -> tuple[Dict[str, Any], Dict[str, Any]]:
    proj = _get_project_or_404(project_id)
    clip = next((c for c in db.get_candidate_clips(project_id) if c["clip_index"] == clip_index), None)
    if not clip:
        raise HTTPException(status_code=404, detail="Кліп не знайдено.")
    return proj, clip


def _clip_cuts(clip: Dict[str, Any]) -> List[tuple]:
    """All that is cut out of the clip, cleaned against its current bounds: its pauses (while they are switched off only the
    seams of a glued clip) and the pieces the author deleted (always)."""
    cuts = db.seam_cuts(clip) if clip.get("cuts_off") else clip.get("cuts")
    return pauses.with_removed(cuts, clip.get("removed"), float(clip["start_sec"]), float(clip["end_sec"]))


def _clip_mutes(clip: Dict[str, Any]) -> List[tuple]:
    """The clip's muted words (swear / risky), cleaned against its bounds; none while the user has switched them off."""
    if clip.get("mutes_off"):
        return []
    return profanity.normalize_mutes(clip.get("mutes"), float(clip["start_sec"]), float(clip["end_sec"]))


def _mute_filter(clip: Dict[str, Any], cuts: List[tuple]) -> str:
    """ffmpeg audio filter that silences the clip's muted words on the finished (cut) timeline."""
    mutes = _clip_mutes(clip)
    start = float(clip["start_sec"])
    return profanity.volume_filter(profanity.on_output_timeline(mutes, start, pauses.relative(cuts, start) or None))


def _ensure_clip_file(project_id: str, proj: Dict[str, Any], clip: Dict[str, Any], raw: bool = False,
                      job: Optional["prepare.Job"] = None) -> tuple[str, str]:
    """The 16:9 clip to hand out: exactly from its start to its end, without its cut pauses and muted words when it has any.
    Re-encoded: a stream copy can only begin at a key frame, up to several seconds before the chosen start, and the SRT would
    run ahead of the voice. Copied as it is: a clip from the very start of the video, and raw («Без вирізів · оригінал»).
    job: «Скасувати» stops the re-encoding."""
    # raw = no pauses cut, no pieces deleted and no words muted; the seams of a glued clip are still cut (the video between its pieces is not the clip)
    cuts = pauses.normalize_cuts(db.seam_cuts(clip), float(clip["start_sec"]), float(clip["end_sec"])) if raw else _clip_cuts(clip)
    mutes = [] if raw else _clip_mutes(clip)
    if not cuts and not mutes and (raw or float(clip["start_sec"]) < 0.02):
        return _ensure_clip_slice(project_id, proj, clip)
    source_path = proj["source_path"]
    if not os.path.exists(source_path):
        raise HTTPException(status_code=404, detail="Вихідне відео не знайдено на диску.")
    slices_dir = _safe_project_output_dir(project_id) / "slices"
    slices_dir.mkdir(parents=True, exist_ok=True)
    stem = _clip_file_stem(clip)
    path = slices_dir / f"{stem}_cut{pauses.cuts_key(cuts) if cuts else 'x'}{profanity.mutes_key(mutes)}.mp4"
    lock = _get_slice_path_lock(str(path))
    with (job.holding(lock) if job else lock):
        if not path.exists():
            for old in slices_dir.glob(f"{_file_prefix(clip)}_*_cut*.mp4"):
                try:
                    old.unlink()
                except OSError:
                    pass
            with activity.running("cut", f"Збираю 16:9 «{clip.get('title') or 'кліп'}»", project_id=project_id,
                                  clip_index=clip["clip_index"]) as task:
                pauses.render_with_cuts(source_path, float(clip["start_sec"]), float(clip["end_sec"]), cuts, str(path),
                                        has_nvenc=app_state.get_gpu_capabilities().has_nvenc,
                                        mute_filter=_mute_filter(clip, cuts), task=task, job=job)
    if not cuts:
        return str(path), _download_name(project_id, clip, "заглушено" if mutes else "")
    return str(path), _download_name(project_id, clip, "без пауз" if clip.get("cuts") and not clip.get("cuts_off") else "без вирізаного")


JobName = Query(default="", pattern=r"^\w{0,40}$")  # how the page calls this download, to be able to stop it


@contextmanager
def _asked_render(job: str, project_id: str, clip_index: int):
    """A render the author waits for. Stopped with «Скасувати»: 409, the page that stopped it knows why."""
    try:
        with prepare.asked(job, project_id, clip_index) as one:
            yield one
    except prepare.Cancelled:
        raise HTTPException(status_code=409, detail="Збірку скасовано.")


@app.post("/api/renders/{job}/cancel")
def cancel_render(job: str):
    """«Скасувати» while a clip is being made: ffmpeg stops at once, the half-made file is removed."""
    prepare.stop_asked(job[:40])
    return {"status": "cancelled"}


@app.get("/api/projects/{project_id}/clips/{clip_index}/download")
def download_clip_slice(project_id: str, clip_index: int, raw: bool = False, part: int = 0, job: str = JobName):
    """The 16:9 clip, exactly within its bounds, without its cut pauses (raw=1: with them, a stream copy).
    part=1/2: that part of a long story."""
    _safe_project_output_dir(project_id)
    proj, target_clip = _get_project_and_clip(project_id, clip_index)
    target_clip = _part_clip(proj, target_clip, part)
    with _asked_render(job, project_id, clip_index) as one:
        output_slice_path, slice_filename = _ensure_clip_file(project_id, proj, target_clip, raw=raw, job=one)
    db.mark_downloaded(project_id, [clip_index], "16x9")
    return FileResponse(
        output_slice_path,
        media_type="video/mp4",
        filename=slice_filename,
    )


@app.get("/api/projects/{project_id}/clips/{clip_index}/thumbnail")
def get_clip_thumbnail(project_id: str, clip_index: int, at: Optional[float] = None):
    """A small picture of the clip for the clip strip: a frame from its first seconds, made once per bounds.
    `at` (seconds of the video) gives the picture of a later piece of a glued clip."""
    thumb_dir = _safe_project_output_dir(project_id) / "clip_thumbs"
    proj, target_clip = _get_project_and_clip(project_id, clip_index)
    start = float(target_clip.get("start_sec") or 0.0)
    end = float(target_clip.get("end_sec") or start)
    piece = at if at is not None and start <= at < end else None
    thumb_path = thumb_dir / (f"{int(clip_index)}_{int(round(start * 10))}.jpg" if piece is None
                              else f"{int(clip_index)}_{int(round(start * 10))}_{int(round(piece * 10))}.jpg")
    if not thumb_path.exists():
        source_path = proj.get("source_path", "")
        if source_path and os.path.exists(source_path):
            first = start if piece is None else piece
            frame_at = first + min(2.0, max(0.0, (end - first) / 3))
            generate_video_thumbnail(source_path, str(thumb_path), at_sec=frame_at)
    if thumb_path.exists():
        return FileResponse(str(thumb_path), media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})
    raise HTTPException(status_code=404, detail="Прев'ю недоступне.")


class ClipUpdateRequest(BaseModel):
    review_status: Optional[str] = Field(default=None, pattern=r"^(|keep|done|drop)$")
    drop_reason: Optional[str] = Field(default=None, pattern=rf"^(|{'|'.join(db.DROP_REASONS)})$")  # why «Не беру»
    title: Optional[str] = Field(default=None, max_length=200)
    caption: Optional[str] = Field(default=None, max_length=2000)
    hashtags: Optional[List[str]] = Field(default=None, max_length=30)
    vertical_opts: Optional[Dict[str, Any]] = None
    cuts: Optional[List[List[float]]] = Field(default=None, max_length=300)
    cuts_off: Optional[bool] = None  # True = keep the cuts saved but cut nothing
    splits: Optional[List[float]] = Field(default=None, max_length=300)  # moments of the author's cuts (S), nothing is taken out
    removed: Optional[List[List[float]]] = Field(default=None, max_length=300)  # pieces deleted from the clip, [[start, end], ...]
    mutes: Optional[List[List[Any]]] = Field(default=None, max_length=300)  # [[start, end, kind], ...]
    mutes_off: Optional[bool] = None  # True = keep the mutes saved but mute nothing
    reserve: Optional[bool] = None  # False = «⬆ Перенести в Нові»


@app.patch("/api/projects/{project_id}/clips/{clip_index}")
def update_clip(project_id: str, clip_index: int, payload: ClipUpdateRequest):
    """Marks a clip as kept/rejected and edits its title, caption and hashtags."""
    proj, current = _get_project_and_clip(project_id, clip_index)
    fields = payload.model_dump(exclude_none=True)
    if "cuts" in fields:  # pauses never take away a seam of a glued clip (only «Розʼєднати» does)
        fields["cuts"] = pauses.normalize_cuts(fields["cuts"] + db.seam_cuts(current), float(current["start_sec"]), float(current["end_sec"]))
    if "removed" in fields:
        a, b = float(current["start_sec"]), float(current["end_sec"])
        # what sticks out of the bounds stays saved, like the pauses do: a clip made longer again gets it back
        fields["removed"] = pauses.normalize_cuts(fields["removed"], -1.0, float("inf"))
        if b - a - pauses.removed(pauses.with_removed(db.seam_cuts(current), fields["removed"], a, b)) < 1:
            raise HTTPException(status_code=400, detail="Не можна видалити весь кліп. Щоб прибрати його, натисни «Не беру».")
    if "splits" in fields:
        fields["splits"] = sorted({round(t, 2) for t in fields["splits"] if t >= 0})
    if "mutes" in fields:
        fields["mutes"] = profanity.normalize_mutes(fields["mutes"], float(current["start_sec"]), float(current["end_sec"]))
    if "vertical_opts" in fields:
        fields["vertical_opts"] = vertical_render.normalize_opts(fields["vertical_opts"])
    if fields.get("review_status"):
        fields["reserve"] = False  # a reviewed clip leaves «Запас» for good
    if "review_status" not in fields and current.get("review_status") != "drop":
        fields.pop("drop_reason", None)  # only a rejected clip has a reason
    if "title" in fields and not fields["title"].strip():
        raise HTTPException(status_code=400, detail="Заголовок не може бути порожнім.")
    clip = db.update_clip_fields(project_id, clip_index, **fields)
    if not clip:
        raise HTTPException(status_code=404, detail="Кліп не знайдено.")
    freed = 0
    if fields.get("review_status") in db.FREED_STATUSES:
        # Finished or rejected: the rendered files are not needed any more. Bounds, texts and
        # vertical settings stay in the DB, so «Скачати» simply renders the clip again.
        freed = _drop_clip_files(project_id, clip_index, vertical=True)
    return {"status": "updated", "clip": clip, "freed_bytes": freed}


class ClipStateRow(BaseModel):
    clip_index: int
    review_status: str = Field(pattern=r"^(|keep|done|drop)$")
    drop_reason: str = Field(default="", pattern=rf"^(|{'|'.join(db.DROP_REASONS)})$")
    reserve: bool = False  # True only when «Повернути» puts a clip back to «Запас»


class ClipStatesRequest(BaseModel):
    clips: List[ClipStateRow] = Field(min_length=1, max_length=500)


@app.post("/api/projects/{project_id}/clip-states")
def update_clip_states(project_id: str, payload: ClipStatesRequest):
    """«Вибрати кілька»: the state of many clips at once; each row has its own state, so «Повернути» is the same call."""
    _validate_project_id(project_id)
    known = {c["clip_index"] for c in db.get_candidate_clips(project_id)}
    if any(r.clip_index not in known for r in payload.clips):
        raise HTTPException(status_code=404, detail="Кліп не знайдено. Онови сторінку.")
    freed = 0
    for r in payload.clips:
        db.update_clip_fields(project_id, r.clip_index, review_status=r.review_status, drop_reason=r.drop_reason,
                              reserve=r.reserve and not r.review_status)
        if r.review_status in db.FREED_STATUSES:
            freed += _drop_clip_files(project_id, r.clip_index, vertical=True)
    return {"status": "updated", "freed_bytes": freed}


def _drop_clip_files(project_id: str, clip_index: int, vertical: bool = False) -> int:
    """Deletes cached 16:9 slices and SRTs of a clip (and its 9:16 renders when vertical=True). Returns freed bytes."""
    out_dir = _safe_project_output_dir(project_id)
    groups = [("slices", f"clip_{clip_index}_*"), ("subtitles", f"clip_{clip_index}_*"),
              ("slices", f"clip_{clip_index}p*"), ("subtitles", f"clip_{clip_index}p*")]  # story parts too
    if vertical:
        groups += [("vertical", f"clip_{clip_index}_*.mp4"), ("vertical", f"clip_{clip_index}p*.mp4")]
    freed = 0
    for sub, pattern in groups:
        d = out_dir / sub
        if not d.is_dir():
            continue
        for f in d.glob(pattern):
            if not f.is_file() or not f.resolve().is_relative_to(out_dir):
                continue
            try:
                size = f.stat().st_size
                f.unlink()
                freed += size
            except OSError:
                pass
    if freed:
        log.info(f"Кліп {clip_index} ({project_id}): звільнено {freed / 1e6:.1f} МБ.")
    return freed


def _levels(project_id: str, proj: Dict[str, Any], lo: float, hi: float) -> List[float]:
    """Loudness of [lo, hi] (50 values a second), cached on disk."""
    adir = _safe_project_output_dir(project_id) / "audio"
    adir.mkdir(parents=True, exist_ok=True)
    path = adir / f"levels_{lo:.2f}_{hi:.2f}.json"
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            log.warning("Кеш рівнів гучності пошкоджений, перерахуємо: %s", exc)
    if not os.path.exists(proj["source_path"]):
        raise HTTPException(status_code=404, detail="Вихідне відео не знайдено на диску.")
    levels = pauses.audio_levels(proj["source_path"], lo, hi)
    if levels:
        aged = []
        for f in adir.glob("levels_*.json"):
            try:
                aged.append((f.stat().st_mtime, f))
            except OSError:  # a request running beside this one has just removed it
                pass
        for _, old in sorted(aged)[:-40]:  # keep the cache small
            try:
                old.unlink()
            except OSError:
                pass
        path.write_text(json.dumps(levels), encoding="utf-8")
    return levels


@app.get("/api/projects/{project_id}/clips/{clip_index}/levels")
def get_clip_levels(project_id: str, clip_index: int, pad: float = 10.0, lo: float | None = None, hi: float | None = None):
    """Audio loudness around a clip (clip ± pad) for the waveform on the word track."""
    proj, clip = _get_project_and_clip(project_id, clip_index)
    pad = max(0.0, min(float(pad), 30.0))
    dur = float(proj.get("duration") or 0.0) or float(clip["end_sec"]) + pad
    if lo is None or hi is None:
        lo = round(max(0.0, float(clip["start_sec"]) - pad), 2)
        hi = round(min(dur, float(clip["end_sec"]) + pad), 2)
    else:
        lo = round(max(0.0, float(lo)), 2)
        hi = round(min(dur, float(hi), lo + 600.0), 2)
    levels = _levels(project_id, proj, lo, hi)
    return {"start": lo, "rate": pauses.LEVEL_RATE, "db": levels,
            "threshold": round(pauses.silence_threshold(levels), 1) if levels else None}


class PausesRequest(BaseModel):
    min_gap: float = Field(default=pauses.DEFAULT_MIN_GAP, ge=0.3, le=3.0)
    keep: float = Field(default=pauses.KEEP, ge=0.05, le=0.5)  # silence left in place of each cut pause


def _clip_sound(project_id: str, clip_index: int):
    """The clip, its loudness levels and the transcript words, for finding pauses."""
    proj, clip = _get_project_and_clip(project_id, clip_index)
    start, end = float(clip["start_sec"]), float(clip["end_sec"])
    levels = _levels(project_id, proj, round(start, 2), round(end, 2))
    cached = load_transcript_cache(proj["source_path"], any_model=True)
    words = cached[1] if cached else []
    if not levels and not words:
        raise HTTPException(status_code=409, detail="Не вдалося прочитати звук і немає транскрипції, тож паузи не видно.")
    return start, end, levels, words


def _find_clip_pauses(project_id: str, clip_index: int, start: float, end: float, levels, words,
                      min_gap: float, keep: float) -> List[tuple]:
    """Pauses inside the clip; a glued clip is searched piece by piece (never in the video cut out between its pieces)."""
    clip = next((c for c in db.get_candidate_clips(project_id) if c["clip_index"] == clip_index), None)
    seams = db.seam_cuts(clip) if clip else []
    gone = db.removed_pieces(clip) if clip else []  # pieces the author deleted: no pauses to cut there
    edges = [start, *[x for s in seams for x in s], end]
    out: List[tuple] = []
    if not seams:
        return pauses.outside(pauses.find_pauses(start, end, levels=levels, words=words, min_gap=min_gap, keep=keep), gone)
    for a, b in zip(edges[::2], edges[1::2]):
        lv = levels[int((a - start) * pauses.LEVEL_RATE):int((b - start) * pauses.LEVEL_RATE)] if levels else levels  # levels count from `start`
        out += pauses.find_pauses(a, b, levels=lv, words=words, min_gap=min_gap, keep=keep)
    return pauses.outside(out, gone)


@app.post("/api/projects/{project_id}/clips/{clip_index}/pauses")
def cut_clip_pauses(project_id: str, clip_index: int, payload: PausesRequest):
    """«Прибрати паузи»: finds pauses longer than min_gap inside the clip and saves them as cuts (the seams of a glued clip stay)."""
    start, end, levels, words = _clip_sound(project_id, clip_index)
    keep = min(payload.keep, payload.min_gap - 0.1)
    cuts = _find_clip_pauses(project_id, clip_index, start, end, levels, words, payload.min_gap, keep)
    _, clip = _get_project_and_clip(project_id, clip_index)
    updated = db.update_clip_fields(project_id, clip_index, cuts=pauses.normalize_cuts(cuts + db.seam_cuts(clip), start, end), cuts_off=False)
    return {"cuts": [list(c) for c in cuts], "count": len(cuts), "removed_sec": pauses.removed(cuts),
            "clip": updated, "by": "audio" if levels else "words"}


class MutesDetectRequest(BaseModel):
    include_risky: bool = True  # also mute the delicate topics, not only swearing
    topics: Optional[List[str]] = Field(default=None, max_length=20)  # which ones (swear_lists.TOPICS); None = the usual set


@app.post("/api/projects/{project_id}/clips/{clip_index}/mutes/detect")
def detect_clip_mutes(project_id: str, clip_index: int, payload: MutesDetectRequest):
    """«Заглушити мат»: finds swear and risky words in the clip's transcript and saves them as mutes (own marks stay).
    known = False: there is no word list for the language of the video, so «nothing found» says nothing."""
    proj, clip = _get_project_and_clip(project_id, clip_index)
    start, end = float(clip["start_sec"]), float(clip["end_sec"])
    cached = load_transcript_cache(proj["source_path"], any_model=True)
    if not cached or not cached[1]:
        raise HTTPException(status_code=409, detail="Немає транскрипції зі словами, тож мат не знайти.")
    found = profanity.find_flagged(cached[1], start, end, cached[2], payload.topics if payload.include_risky else [])
    own = [m for m in profanity.normalize_mutes(clip.get("mutes"), start, end) if m[2] == "own"]
    mutes = profanity.normalize_mutes([*found, *own], start, end)
    updated = db.update_clip_fields(project_id, clip_index, mutes=mutes, mutes_off=False)
    return {"mutes": [list(m) for m in mutes], "swear": sum(1 for m in found if m[2] == "swear"),
            "risky": sum(1 for m in found if m[2] == "risky"), "known": profanity.knows(cached[2]), "clip": updated}


class SwearTextRequest(BaseModel):
    text: str = Field(default="", max_length=300)
    lang: str = Field(default="", max_length=12)
    topics: Optional[List[str]] = Field(default=None, max_length=20)


@app.post("/api/swear-text")
def star_out_text(payload: SwearTextRequest):
    """The title on the video: its swear and delicate words, and the same text with them starred out. Changes nothing."""
    text, words = profanity.mask_text(payload.text, payload.lang, payload.topics)
    return {"text": text, "words": words}


class BanRiskRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=300)  # the title on the video now, "" = not shown; None = what is saved
    state: str = Field(default="", max_length=64)  # the page's fingerprint of the clip: it tells an old score from a current one


def _clip_as_published(proj: Dict[str, Any], clip: Dict[str, Any], words: List[Dict[str, Any]], lang: str) -> Dict[str, Any]:
    """What the viewer hears and reads in the clip now: without the cut pieces, silenced words marked, subtitles with the edits."""
    start, end = float(clip["start_sec"]), float(clip["end_sec"])
    cuts, mutes = _clip_cuts(clip), _clip_mutes(clip)

    def stays(a: float, b: float) -> bool:
        mid = (a + b) / 2
        return start <= mid <= end and not any(x <= mid <= y for x, y in cuts)
    kept = [w for w in words if str(w.get("word", "")).strip() and stays(float(w.get("start", -1)), float(w.get("end", -1)))]
    heard, loud, silent = [], [], 0
    for w in profanity.mask_caption_words(kept, mutes):
        text = str(w["word"]).strip()
        if w.get("muted"):
            silent += 1
            heard.append(ban_risk.HIDDEN)
            continue
        heard.append(text)
        hit = profanity.find(text, lang)
        if hit:
            loud.append((text, hit[0]))
    shown = [ban_risk.hide_starred(w["word"]) if "*" in str(w["word"]) else str(w["word"]) for w in _clip_caption_words(proj, clip, clip.get("vertical_opts") or {}) if stays(start + w["start"], start + w["end"])]
    kinds = [kind for _, kind in loud]
    return {"heard": " ".join(heard), "subtitles": "" if shown == heard else " ".join(shown),
            "found": {"swear": kinds.count("swear"), "risky": kinds.count("risky"), "words": [t for t, _ in loud][:20], "muted": silent}}


@app.post("/api/projects/{project_id}/clips/{clip_index}/ban-risk")
def clip_ban_risk(project_id: str, clip_index: int, payload: BanRiskRequest = BanRiskRequest()):
    """AI score (0–100) of how likely the clip, as it is now, is to be limited or banned, with short reasons; stored on the clip."""
    proj, clip = _get_project_and_clip(project_id, clip_index)
    cached = load_transcript_cache(proj["source_path"], any_model=True)
    lang = (cached[2] if cached else "") or "uk"
    now = _clip_as_published(proj, clip, cached[1] if cached else [], lang)
    title = payload.title
    if title is None:
        opts = clip.get("vertical_opts") or {}
        title = str(opts.get("hook_text") or clip.get("title") or "") if opts.get("hook") else ""
    try:
        result = ban_risk.assess(now["heard"], title, str(clip.get("caption") or ""), clip.get("hashtags") or [], lang, now["found"],
                                 subtitles=now["subtitles"])
    except ban_risk.BanRiskError as e:
        raise HTTPException(status_code=503, detail=str(e))
    before = (clip.get("ban_risk") or {}).get("score")
    result.update(found=now["found"], state=payload.state, **({"before": before} if before is not None else {}))
    updated = db.update_clip_fields(project_id, clip_index, ban_risk=result)
    return {"risk": result, "clip": updated}


@app.get("/api/projects/{project_id}/clips/{clip_index}/pauses/preview")
def preview_clip_pauses(project_id: str, clip_index: int):
    """What each tempo (Спокійний / Звичайний / Щільний) would cut, without saving anything."""
    start, end, levels, words = _clip_sound(project_id, clip_index)
    out = {}
    for name, (gap, keep) in pauses.TEMPOS.items():
        cuts = _find_clip_pauses(project_id, clip_index, start, end, levels, words, gap, keep)
        out[name] = {"min_gap": gap, "keep": keep, "count": len(cuts), "removed_sec": pauses.removed(cuts)}
    return {"tempos": out}


class CleanWord(BaseModel):
    id: str = Field(max_length=20)
    start: float
    end: float
    word: str = Field(max_length=120)


class CleanSubtitlesRequest(BaseModel):
    words: List[CleanWord] = Field(max_length=3000)


@app.post("/api/projects/{project_id}/clips/{clip_index}/clean-subtitles")
def clean_subtitles(project_id: str, clip_index: int, req: CleanSubtitlesRequest):
    """«Почистити субтитри»: Gemini listens to the clip and corrects its words; nothing is saved here —
    the page shows «Було → Буде» and applies the result as the author's own word edits (Ctrl+Z works)."""
    proj, clip = _get_project_and_clip(project_id, clip_index)
    source = proj.get("source_path") or ""
    if not source or not Path(source).exists():
        raise HTTPException(status_code=404, detail="Файл відео не знайдено, тому звук кліпу недоступний.")
    lang, _ = _project_lang(proj)
    from languages import language_name
    try:
        return subtitle_cleaner.clean_clip(source, float(clip["start_sec"]), float(clip["end_sec"]),
                                           [w.model_dump() for w in req.words], language_name(lang),
                                           cuts=_clip_cuts(clip))
    except subtitle_cleaner.CleanError as e:
        raise HTTPException(status_code=503, detail=str(e))


class TitleIdeasRequest(BaseModel):
    wish: str = Field(default="", max_length=title_ideas.MAX_WISH)  # «зроби акцент на зраді»; empty = just three more
    step: Optional[int] = Field(default=None, ge=0)  # the step on the screen; None = the last one


@app.post("/api/projects/{project_id}/clips/{clip_index}/title-ideas")
def make_title_ideas(project_id: str, clip_index: int, req: Optional[TitleIdeasRequest] = None):
    """
    Three hook titles (шок / питання / інтрига) for the 9:16 title plate, from Gemini; stored on the clip.
    A wish adds a step to the clip's conversation after the step on the screen (later steps go, like after an undo);
    without a wish the step on the screen gets three other titles.
    """
    wish = " ".join((req.wish if req else "").split())
    proj, clip = _get_project_and_clip(project_id, clip_index)
    cached = load_transcript_cache(proj["source_path"], any_model=True)
    words = cached[1] if cached else []
    lang = (cached[2] if cached else "") or "uk"
    gone = db.seam_cuts(clip) + db.removed_pieces(clip)  # not the words cut out between glued pieces, nor of deleted pieces
    words = [w for w in words if not any(a <= float(w.get("start", 0)) < b for a, b in gone)]
    text = title_ideas.clip_text_from_words(words, float(clip["start_sec"]), float(clip["end_sec"]))
    chat = clip.get("title_chat") or []
    if not chat and clip.get("title_variants"):
        chat = [{"wish": "", "variants": clip["title_variants"]}]
    step = len(chat) - 1 if not req or req.step is None else min(req.step, len(chat) - 1)
    until = chat[:step + 1]  # what the author sees as the conversation so far
    try:
        variants = title_ideas.suggest_titles(text, str(clip.get("title") or ""), lang, taste=db.title_choices(),
                                              why=str(clip.get("reason") or "")[:300],
                                              chat=[*until, {"wish": wish, "variants": []}] if wish else until)
    except title_ideas.TitleIdeasError as e:
        raise HTTPException(status_code=503, detail=str(e))
    if wish or not chat:
        chat = title_ideas.add_step(until, wish, variants)
        step = len(chat) - 1
    else:
        chat = [*until[:-1], {"wish": until[-1]["wish"], "variants": variants}, *chat[step + 1:]]
    updated = db.update_clip_fields(project_id, clip_index, title_variants=chat[-1]["variants"], title_chat=chat)
    return {"variants": variants, "chat": chat, "step": step, "clip": updated, "taste": db.title_choices()["total"]}


def _translation_path(project_id: str) -> Path:
    return _safe_project_output_dir(project_id) / "translation_uk.json"


def _read_translation(project_id: str) -> Dict[str, Any]:
    try:
        data = json.loads(_translation_path(project_id).read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {"titles": data.get("titles") or {}, "clips": data.get("clips") or {}, "src": data.get("src") or {}}
    except (OSError, ValueError):
        pass
    return {"titles": {}, "clips": {}, "src": {}}


def _fits_clips(saved: Dict[str, Any], clips: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Only what still belongs to the clips: after a repeated search the same number is another clip."""
    titles, lines = {}, {}
    for c in clips:
        key = str(c["clip_index"])
        if key in saved["titles"] and saved["src"].get(key, c.get("title")) == c.get("title"):
            titles[key] = saved["titles"][key]
        inside = [ln for ln in saved["clips"].get(key, []) if ln["end"] > c["start_sec"] and ln["start"] < c["end_sec"]]
        if inside:
            lines[key] = inside
    return {"titles": titles, "clips": lines}


def _write_translation(project_id: str, data: Dict[str, Any]) -> None:
    path = _translation_path(project_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _project_lang(proj: Dict[str, Any]) -> tuple[str, list]:
    cached = load_transcript_cache(proj["source_path"], any_model=True)
    return ((cached[2] if cached else "") or "uk"), (cached[0] if cached else [])


@app.get("/api/projects/{project_id}/translation")
def get_translation(project_id: str):
    """Saved Ukrainian helper translations (titles of all clips, text of the clips opened so far)."""
    _validate_project_id(project_id)
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Проєкт не знайдено.")
    lang, _ = _project_lang(proj)
    saved = _fits_clips(_read_translation(project_id), db.get_candidate_clips(project_id))
    return {"foreign": translation.is_foreign(lang), "lang": lang, **saved}


class TranslateRequest(BaseModel):
    clip_index: Optional[int] = None   # None = titles of all clips, else the text of this clip
    force: bool = False


@app.post("/api/projects/{project_id}/translate")
def translate_to_ukrainian(project_id: str, payload: TranslateRequest):
    """
    Ukrainian helper translation for a foreign-language video, one Gemini call per request:
    all clip titles together, or the spoken lines of one clip (plus its title).
    """
    _validate_project_id(project_id)
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Проєкт не знайдено.")
    lang, segments = _project_lang(proj)
    if not translation.is_foreign(lang):
        raise HTTPException(status_code=400, detail="Відео вже українською, перекладати нічого.")
    clips = db.get_candidate_clips(project_id)
    saved = _read_translation(project_id)
    try:
        if payload.clip_index is None:
            todo = {c["clip_index"]: str(c.get("title") or "") for c in clips
                    if payload.force or str(c["clip_index"]) not in _fits_clips(saved, clips)["titles"]}
            if todo:
                got = translation.translate_titles(todo, lang)
                saved = _read_translation(project_id)  # another translation may have been saved meanwhile
                saved["titles"].update({str(i): t for i, t in got.items()})
                saved["src"].update({str(i): todo[i] for i in got})
        else:
            clip = next((c for c in clips if c["clip_index"] == payload.clip_index), None)
            if not clip:
                raise HTTPException(status_code=404, detail="Кліп не знайдено.")
            lines = translation.clip_lines(segments, float(clip["start_sec"]), float(clip["end_sec"]))
            if not lines:
                raise HTTPException(status_code=409, detail="У кліпі немає розпізнаного тексту.")
            key = str(payload.clip_index)
            old = saved["clips"].get(key)
            if payload.force or not old or [x["text"] for x in old] != [x["text"] for x in lines]:
                done = translation.translate_lines(lines, lang)
                saved = _read_translation(project_id)
                saved["clips"][key] = done
    except translation.TranslationError as e:
        raise HTTPException(status_code=503, detail=str(e))
    _write_translation(project_id, saved)
    return {"foreign": True, "lang": lang, **_fits_clips(saved, clips)}


class TitleChoiceRequest(BaseModel):
    kind: str = Field(max_length=20)
    text: str = Field(min_length=1, max_length=200)


@app.post("/api/projects/{project_id}/clips/{clip_index}/title-choice")
def save_title_choice(project_id: str, clip_index: int, payload: TitleChoiceRequest):
    """Remembers which title the author put on the clip, so later suggestions follow their taste."""
    _get_project_and_clip(project_id, clip_index)
    db.add_title_choice(project_id, clip_index, payload.kind, payload.text)
    return {"ok": True, "taste": db.title_choices()["total"]}


@app.get("/api/projects/{project_id}/clips/{clip_index}/words")
def get_clip_words(project_id: str, clip_index: int, pad: float = 6.0, lo: float | None = None, hi: float | None = None):
    """Word-level transcript around a clip (clip ± pad seconds) for click-to-trim in the editor."""
    proj, clip = _get_project_and_clip(project_id, clip_index)
    pad = max(0.0, min(float(pad), 30.0))
    cached = load_transcript_cache(proj["source_path"], any_model=True)
    if not cached:
        return {"words": [], "available": False}
    _, words, lang = cached
    if lo is None or hi is None:  # the editor asks for an explicit window while a bound is dragged past the loaded text
        lo, hi = clip["start_sec"] - pad, clip["end_sec"] + pad
    else:
        lo, hi = max(0.0, float(lo)), min(float(hi), float(lo) + 600.0)
    out = [
        {"start": round(float(w["start"]), 2), "end": round(float(w["end"]), 2), "word": str(w.get("word", "")).strip()}
        for w in words
        if lo <= float(w.get("start", -1)) <= hi
    ]
    lang = (lang or "").lower()[:2]
    for w in out:  # swear and risky words for the tab «Перевірка»
        hit = profanity.find(w["word"], lang)
        if hit:
            w["flag"], w["topic"] = hit
    return {"words": out, "available": True, "lo": lo, "hi": hi, "lang": lang, "lang_known": profanity.knows(lang)}


# ─── «Виправити імʼя в усьому відео» (word menu, step 1) ─────────────────────

Spelling = Annotated[str, Field(min_length=1, max_length=60)]


class NameLookalikesRequest(BaseModel):
    was: Spelling  # the clicked word
    now: Spelling  # how the author spells it


class NameFixesRequest(BaseModel):
    names: Dict[Spelling, Spelling] = Field(max_length=500)


def _one_name(text: str) -> str:
    """The typed name without punctuation around it; one word only, because one word is replaced by one word."""
    name = name_fixer.letters(text)
    if not name or re.search(r"\s", name):
        raise HTTPException(status_code=400, detail="Напиши одне слово: імʼя або прізвище.")
    return name


@app.post("/api/projects/{project_id}/names/lookalikes")
def name_lookalikes(project_id: str, payload: NameLookalikesRequest):
    """Every word of the video that may be the same name spelled wrong; the author ticks the right ones."""
    was, now = _one_name(payload.was), _one_name(payload.now)
    cached = load_transcript_cache(_get_project_or_404(project_id)["source_path"], any_model=True)
    if not cached or not cached[1]:
        raise HTTPException(status_code=409, detail="Немає транскрипції зі словами, тож схожих слів не знайти.")
    return {"found": name_fixer.find_lookalikes(cached[1], was, now)}


def _change_names(project_id: str, change) -> Dict[str, Any]:
    try:
        before, after = save_name_fixes(_get_project_or_404(project_id)["source_path"], change)
    except (OSError, ValueError) as e:
        log.warning(f"Name corrections not saved: {e}")
        raise HTTPException(status_code=409, detail="Не вдалося зберегти: транскрипції цього відео немає або файл зайнятий.")
    return {"before": before, "after": after}


@app.post("/api/projects/{project_id}/names")
def add_name_fixes(project_id: str, payload: NameFixesRequest):
    """Corrects the ticked spellings in the whole video. `before` / `after` are all its corrections, for Ctrl+Z."""
    new = {_one_name(was): _one_name(now) for was, now in payload.names.items()}
    return _change_names(project_id, lambda saved: name_fixer.merge(saved, new))


@app.put("/api/projects/{project_id}/names")
def set_name_fixes(project_id: str, payload: NameFixesRequest):
    """Ctrl+Z / Ctrl+Y: puts back the whole set of corrections the video had."""
    names = {_one_name(was): _one_name(now) for was, now in payload.names.items()}
    return _change_names(project_id, lambda _saved: names)


@app.get("/api/projects/{project_id}/clips/{clip_index}/export-srt")
def export_clip_srt(project_id: str, clip_index: int, part: int = 0):
    """Generates and downloads a clean, relative zero-based .SRT subtitle file for a clip."""
    _validate_project_id(project_id)
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Проєкт не знайдено.")

    clips = db.get_candidate_clips(project_id)
    target_clip = next((c for c in clips if c["clip_index"] == clip_index), None)
    if not target_clip:
        raise HTTPException(status_code=404, detail="Кліп не знайдено.")
    target_clip = _part_clip(proj, target_clip, part)

    source_path = proj["source_path"]
    project_out_dir = _safe_project_output_dir(project_id)
    subs_dir = project_out_dir / "subtitles"
    subs_dir.mkdir(parents=True, exist_ok=True)

    safe_title = "".join(c for c in target_clip["title"] if c.isalnum() or c in (" ", "_", "-")).strip()
    safe_title = safe_title[:40].replace(" ", "_") or f"clip_{clip_index}"
    srt_filename = f"{_file_prefix(target_clip)}_{int(target_clip['start_sec'])}s_{safe_title}.srt"
    output_srt_path = str(subs_dir / srt_filename)

    subtitles_generator.write_clip_srt_file(
        video_path=source_path,
        start_sec=target_clip["start_sec"],
        end_sec=target_clip["end_sec"],
        output_path=output_srt_path,
        target_words_per_cue=3,
        cuts=_clip_cuts(target_clip),
        mutes=_clip_mutes(target_clip),
        star_ids=_star_ids(target_clip),
    )

    return FileResponse(
        output_srt_path,
        media_type="text/plain; charset=utf-8",
        filename=_download_name(project_id, target_clip, ext="srt"),
    )


@app.get("/api/projects/{project_id}/clips/{clip_index}/post.txt")
def export_clip_post(project_id: str, clip_index: int):
    """The post under the clip (caption, hashtags) as a text file; the file's name has the title."""
    _, clip = _get_project_and_clip(project_id, clip_index)
    parts = [clip.get("caption"), " ".join(clip.get("hashtags") or [])]
    text = "\r\n\r\n".join(t for t in (str(p or "").strip().replace("\r\n", "\n").replace("\n", "\r\n") for p in parts) if t)
    name = _download_name(project_id, clip, ext="txt")
    # utf-8-sig: Notepad and Word open the emoji and the Cyrillic letters right
    return Response(text.encode("utf-8-sig"), media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@app.get("/api/projects/{project_id}/export-all-subtitles")
def export_all_subtitles(project_id: str):
    """Exports all clips' .SRT subtitles as a single downloadable ZIP archive."""
    _validate_project_id(project_id)
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Проєкт не знайдено.")

    clips = db.get_candidate_clips(project_id)
    if not clips:
        raise HTTPException(status_code=404, detail="У проєкті немає збережених кліпів.")

    project_out_dir = _safe_project_output_dir(project_id)
    zip_path = str(project_out_dir / f"{project_id}_subtitles.zip")

    subtitles_generator.create_all_subtitles_zip(
        project_id=project_id,
        project_title=proj.get("title", "video"),
        source_path=proj["source_path"],
        clips=[{**c, "title": _file_title(project_id, c.get("title"))} for c in clips],
        output_zip_path=zip_path,
    )

    safe_proj_title = "".join(c for c in _file_title(project_id, proj.get("title") or "video") if c.isalnum() or c in (" ", "_", "-")).strip()
    safe_proj_title = safe_proj_title[:30].replace(" ", "_") or "video"
    download_filename = f"{safe_proj_title}_subtitles.zip"

    return FileResponse(
        zip_path,
        media_type="application/zip",
        filename=download_filename,
    )


# ─── Vertical 9:16 clips with burned-in subtitles ─────────────────────────────

def _vertical_dir(project_id: str) -> Path:
    d = _safe_project_output_dir(project_id) / "vertical"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _bg_dir(project_id: str) -> Path:
    """The user's own backgrounds for «Весь кадр»: next to stream.json, because «Прибрати диск» clears vertical/."""
    return _safe_project_output_dir(project_id) / "bg"


@app.post("/api/projects/{project_id}/vertical-bg")
async def upload_vertical_bg(project_id: str, file: UploadFile = File(...)):
    """A picture for the «Весь кадр» background. Returns its name for opts.bg.image."""
    if not db.get_project(project_id):
        raise HTTPException(status_code=404, detail="Відео не знайдено")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in vertical_render.BG_IMAGE_EXTS:
        raise HTTPException(status_code=400, detail="Потрібна картинка JPG, PNG або WEBP.")
    data = await file.read(12 * 1024 * 1024 + 1)
    if len(data) > 12 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Картинка завелика (більше 12 МБ).")
    if len(data) < 100:
        raise HTTPException(status_code=400, detail="Файл порожній.")
    name = hashlib.sha1(data).hexdigest()[:10] + (".jpg" if ext == ".jpeg" else ext)
    d = _bg_dir(project_id)
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(data)
    return {"name": name}


# ─── «Музика»: built-in tracks and the user's own (music.py) ──────────────────

def _music_dir() -> Path:
    return UPLOADS_DIR / "music"


@app.get("/api/projects/{project_id}/vertical-bg/{name}")
def get_vertical_bg(project_id: str, name: str):
    if not re.fullmatch(r"[0-9a-f]{10}\.(jpg|png|webp)", name):
        raise HTTPException(status_code=404, detail="Не знайдено")
    d = _bg_dir(project_id).resolve()
    path = (d / name).resolve()
    if not path.is_relative_to(d) or not path.is_file():
        raise HTTPException(status_code=404, detail="Не знайдено")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})


FACES_TRIM_PAD = 5.0  # after a trim the new scan reaches this far past the clip, so the next drags reuse it


# Bumped when vertical_render._people changes who counts as a person: a file scored for the older people is
# scored again once (only a file with three or more people in a shot costs time), the faces themselves are kept.
ASD_PEOPLE_VERSION = 2


def _slice_faces(faces: Dict[str, Any], offset: float, dur: float) -> Dict[str, Any]:
    """Face samples of a wider scan → the clip's own part; times stay relative to the clip's start."""
    lo, hi = offset - 0.01, offset + dur + 0.01
    samples = [[round(t - offset, 3), fs] for t, fs in faces.get("samples", []) if lo <= t <= hi]
    cuts = [round(t - offset, 3) for t in faces.get("cuts", []) if offset + 0.1 < t < offset + dur - 0.1]
    return {**faces, "samples": samples, "cuts": cuts}


def _faces_of_pieces(source_path: str, s0: float, e0: float, seams: List[List[float]], asd: bool, idx: Any,
                     workers: int = 3) -> Dict[str, Any]:
    """Faces of [s0, e0] for a clip that may be glued: only its pieces are decoded, never the video between them
    (a 3-piece clip of one minute spans ~14 min of 4K). Times are relative to s0 like detect_faces' own;
    the seam edges are added as cuts. Without seams it is one detect_faces + score_faces run."""
    edges = [s0, *[x for sm in seams for x in sm], e0]
    parts = [(a, b) for a, b in zip(edges[::2], edges[1::2]) if b - a > 0.05] or [(s0, e0)]
    out: Optional[Dict[str, Any]] = None
    last_b = s0
    def scan(ab):
        a, b = ab
        f = vertical_render.detect_faces(source_path, a, b)
        if asd:
            try:
                f = active_speaker.score_faces(source_path, a, b, f)
                f["many"] = ASD_PEOPLE_VERSION  # scored for every shot with two or more people (not only two)
            except Exception as e:  # the mouth movement still tells who talks, only less surely
                log.warning(f"Light-ASD failed for clip {idx}: {e}")
                f["speaker"] = "mouth"
        return f

    # the pieces are independent: their decoding and scoring run side by side (same result, less waiting)
    if len(parts) > 1 and workers > 1:
        with ThreadPoolExecutor(max_workers=min(workers, len(parts))) as pool:
            found = list(pool.map(scan, parts))
    else:
        found = [scan(ab) for ab in parts]
    for (a, b), f in zip(parts, found):
        off = a - s0
        samples = [[round(t + off, 3), fs] for t, fs in f.get("samples", [])]
        cuts = [round(t + off, 3) for t in f.get("cuts", [])]
        if out is None:
            out = {**f, "samples": samples, "cuts": cuts}
        else:
            out["samples"] += samples
            out["cuts"] = sorted(set(out["cuts"] + [round(last_b - s0, 3), round(off, 3)] + cuts))
            if f.get("speaker") != out.get("speaker"):
                out["speaker"] = "mouth"
            out["many"] = ASD_PEOPLE_VERSION if out.get("many") == ASD_PEOPLE_VERSION and f.get("many") == ASD_PEOPLE_VERSION else False
        last_b = b
    if len(parts) > 1:
        out["pieces"] = True  # a scan of the pieces only; an older file of the whole span is made again
    return out


def _clip_faces(project_id: str, proj: Dict[str, Any], clip: Dict[str, Any]) -> Dict[str, Any]:
    """Face samples for the clip's current bounds (cached on disk, ~3-10 s on first call).
    A file faces4_<clip>_<from>_<to>.json may cover more than the clip: after a trim the scan is padded,
    so dragging an edge back and forth reuses it instead of decoding the source again each time."""
    source_path = proj["source_path"]
    if not os.path.exists(source_path):
        raise HTTPException(status_code=404, detail="Вихідне відео не знайдено на диску.")
    vdir = _vertical_dir(project_id)
    idx, start, end = clip["clip_index"], float(clip["start_sec"]), float(clip["end_sec"])
    # faces4: mouth movement (who talks) + the weaker camera cuts; older files are found again once.
    # Who talks comes from Light-ASD (lips + sound) when it can run; a file made without it is made again.
    asd = active_speaker.available()
    seams = db.seam_cuts(clip)  # a glued clip is scanned piece by piece

    def _score_many(f: Path, faces: Dict[str, Any], s0: float, e0: float) -> Dict[str, Any]:
        """A file scored when Light-ASD looked only at shots with exactly two people: shots with three or four
        get their scores now (the faces themselves are kept), once, and the file is marked."""
        if any(len(fs) >= 3 for _, fs in vertical_render.people_by_time(faces)):
            try:
                faces = active_speaker.score_faces(source_path, s0, e0, faces)
            except Exception as e:
                log.warning(f"Light-ASD (3+ people) failed for clip {idx}: {e}")
                return faces
        faces["many"] = ASD_PEOPLE_VERSION
        try:
            f.write_text(json.dumps(faces), encoding="utf-8")
        except OSError:
            pass
        return faces

    def covering() -> Optional[Dict[str, Any]]:
        for f in vdir.glob(f"faces4_{idx}_*.json"):
            try:
                s0, e0 = (float(v) for v in f.stem.split("_")[2:4])
            except ValueError:
                continue
            if s0 > start + 0.01 or e0 < end - 0.01:
                continue
            try:
                faces = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            if asd and faces.get("speaker") not in ("light-asd", "mouth"):
                continue
            if seams and not faces.get("pieces"):
                continue  # scanned over the whole span, with the video between the pieces
            if asd and faces.get("speaker") == "light-asd" and faces.get("many") != ASD_PEOPLE_VERSION:
                faces = _score_many(f, faces, s0, e0)
            return faces if abs(s0 - start) < 0.01 and abs(e0 - end) < 0.01 else _slice_faces(faces, start - s0, end - start)
        return None

    if (faces := covering()) is not None:
        return faces
    lock = _get_slice_path_lock(str(vdir / f"faces4_{idx}"))
    with lock:
        if (faces := covering()) is not None:
            return faces
        olds = [p for v in ("faces", "faces2", "faces3", "faces4") for p in vdir.glob(f"{v}_{idx}_*.json")]
        # the first look scans just the clip; once it was trimmed, scan a little around it
        pad = FACES_TRIM_PAD if any(p.name.startswith("faces4_") for p in olds) else 0.0
        s0 = max(0.0, start - pad)
        e0 = min(float(proj.get("duration") or end + pad), end + pad) if pad else end
        e0 = max(e0, end)
        try:
            with timings.step("faces", f"clip {idx}, {e0 - s0:.0f} s{', Light-ASD' if asd else ''}"), \
                    activity.running("faces", f"Шукаю обличчя в «{clip.get('title') or 'кліпі'}»", project_id=project_id, clip_index=idx):
                faces = _faces_of_pieces(source_path, s0, e0, seams, asd, idx)
        except ImportError:
            raise HTTPException(status_code=500, detail="Не встановлено OpenCV. Виконай: pip install opencv-python")
        except Exception as e:
            log.warning(f"Face detection failed for clip {idx}: {e}")
            raise HTTPException(status_code=500, detail=f"Не вдалося знайти обличчя: {e}")
        for old in olds:
            try:
                old.unlink()
            except OSError:
                pass
        (vdir / f"faces4_{idx}_{s0:.2f}_{e0:.2f}.json").write_text(json.dumps(faces), encoding="utf-8")
        return faces if (s0, e0) == (start, end) else _slice_faces(faces, start - s0, end - start)


FRAMES_WITHOUT_FACES = ("blur", "center")  # «Весь кадр» and the plain centre crop
_SIZE_CACHE: Dict[str, Any] = {}


def _source_size(path: str) -> tuple:
    """Width and height of the source video (ffprobe once per file version)."""
    try:
        key = f"{path}|{os.path.getmtime(path)}"
    except OSError:
        key = path
    if key not in _SIZE_CACHE:
        try:
            _SIZE_CACHE[key] = vertical_render.probe_size(path)
        except Exception:  # unreadable size: the picture is only needed for the crop width, take 16:9
            return (1920, 1080)
    return _SIZE_CACHE[key]


def _auto_frame_faces(project_id: str, proj: Dict[str, Any], clip: Dict[str, Any], opts: Dict[str, Any]) -> Dict[str, Any]:
    """Face samples plus what «Авто» weighs with them: when someone speaks (from the transcript) and the
    user's «Кого показувати» choices. Clip-relative times.
    «Весь кадр» needs no faces: only the picture size, so opening such a clip searches for nothing."""
    crop = opts.get("crop")
    if opts.get("frame") in FRAMES_WITHOUT_FACES:
        w, h = _source_size(proj["source_path"])
        if crop:
            _, _, w, h = vertical_render.crop_px(crop, w, h)
        return {"w": w, "h": h, "samples": [], "cuts": [], "focus": [], "seg_frames": opts.get("seg_frames") or []}
    faces = dict(_clip_faces(project_id, proj, clip))
    if crop:  # the cached faces are of the whole frame: move them into the trimmed one
        faces = vertical_render.crop_faces(faces, crop, faces["w"], faces["h"])
    cached = load_transcript_cache(proj["source_path"], any_model=True)
    if cached:
        words = vertical_render.clip_words(cached[1], clip["start_sec"], clip["end_sec"])
        faces["speech"] = vertical_render.speech_spans(words)
    faces["focus"] = opts.get("focus") or []
    faces["solo"] = bool(opts.get("solo"))
    faces["seg_frames"] = opts.get("seg_frames") or []
    return faces


def _star_ids(clip: Dict[str, Any]) -> List[str]:
    """Words the user marked «Це мат · лише субтитри» (starred out in captions and SRT, sound kept)."""
    edits = vertical_render.normalize_opts(clip.get("vertical_opts") or {}).get("edits") or {}
    return [k for k, e in edits.items() if e.get("s")]


def _clip_caption_words(proj: Dict[str, Any], clip: Dict[str, Any], opts: Dict[str, Any]) -> List[Dict[str, Any]]:
    cached = load_transcript_cache(proj["source_path"], any_model=True)
    if not cached:
        return []
    _, words, _ = cached
    words = vertical_render.clip_words(words, clip["start_sec"], clip["end_sec"], opts.get("edits"), clip.get("title", ""))
    # Swear words are starred out in the captions («с**а»): the ones muted in the sound and the ones marked «лише субтитри».
    # `raw` keeps the real text for the word editor; `muted` tells the sound is silenced too.
    mutes = _clip_mutes(clip)
    start = float(clip["start_sec"])
    out = []
    for w in (profanity.mask_caption_words(words, mutes, start) if mutes else words):
        if w.get("star") and not w.get("muted"):
            w = {**w, "raw": w["word"], "word": profanity.mask_word(w["word"])}
        out.append(w)
    return out


def _clip_vertical_opts(project_id: str, clip: Dict[str, Any]) -> Dict[str, Any]:
    """The clip's settings; a clip nobody touched on a stream recording («Стрім» on for the video) gets «Стрім»."""
    raw = clip.get("vertical_opts") or {}
    opts = vertical_render.normalize_opts(raw)
    if (opts.get("chat") or {}).get("off"):  # hidden with the eye: its settings are kept only for the editor
        opts.pop("chat")
    if "frame" not in raw:
        whole = (db.get_project(project_id) or {}).get("default_framing") == "blur"  # chosen when the video was added
        path = _stream_path(project_id)
        if path.exists():
            try:
                info = json.loads(path.read_text(encoding="utf-8"))
                # «Весь кадр» chosen for the video beats a webcam from an old search, which may be a false one
                if info.get("use") and not (whole and streamer.stale(info)):
                    opts["frame"] = "stream"
            except Exception as exc:
                log.warning("Не вдалося прочитати stream.json: %s", exc)
        if opts["frame"] == "auto" and whole:
            opts["frame"] = "blur"
    return opts


def _text_kind(opts: Dict[str, Any], subs: bool, title_only: bool) -> tuple[bool, bool]:
    """(subs, title_only) of a 9:16 file. «Без субтитрів» has no subtitles to draw, but the title and the plate seen on the
    phone stay: «Вибрати кілька», the archive and «Підготувати» always ask for the clip with subtitles, and the title was lost."""
    if subs and opts["style"] == "none":
        plate = opts["fx"].get("plate") or {}
        return False, bool(opts["hook"] or plate.get("on"))
    return subs, title_only and not subs  # «лише заголовок»: the title and the plate stay, the subtitles go


def _vertical_target(project_id: str, clip: Dict[str, Any], subs: bool,
                     proj: Optional[Dict[str, Any]] = None, title_only: bool = False) -> Path:
    """Where the 9:16 file for the clip's current settings lives (it may not be rendered yet)."""
    opts = _clip_vertical_opts(project_id, clip)
    subs, title_only = _text_kind(opts, subs, title_only)
    cuts = _clip_cuts(clip)
    key = vertical_render.cache_key(clip["start_sec"], clip["end_sec"], opts, subs, clip.get("title", ""), title_only) + pauses.cuts_key(cuts)
    key += profanity.mutes_key(_clip_mutes(clip))
    if opts["frame"] == "stream":
        proj = proj or db.get_project(project_id)
        if proj:
            key += _stream_key(_stream_info(project_id, proj))
        if opts.get("chat"):
            shown = _chat_items(project_id, clip, opts) if opts["chat"]["mode"] != "pic" else _pic_chat_state(project_id, clip, opts)
            key += "c" + hashlib.sha1(json.dumps([CHAT_LOOK, shown], sort_keys=True).encode()).hexdigest()[:6]
    return _vertical_dir(project_id) / f"{_file_prefix(clip)}_{key}_{'s' if subs else 't' if title_only else 'n'}.mp4"


def _vertical_name(project_id: str, clip: Dict[str, Any], subs: bool, title_only: bool = False) -> str:
    """The name the 9:16 file is downloaded with."""
    subs, title_only = _text_kind(_clip_vertical_opts(project_id, clip), subs, title_only)
    return _download_name(project_id, clip, "9x16" if subs else "9x16 із заголовком без субтитрів" if title_only else "9x16 без субтитрів")


def _face_layout(project_id: str, clip: Dict[str, Any], opts: Dict[str, Any], faces: Dict[str, Any],
                 cuts_rel: List[tuple]) -> "vertical_render.Layout":
    """
    The crop plan of every frame but «Стрім», for the render and the phone preview alike. With pauses taken out, the camera
    is planned on the cut timeline itself: each join is a shot boundary (moving a finished plan's keyframes made them pile
    up on the joins and the crop drift).
    """
    duration = float(clip["end_sec"]) - float(clip["start_sec"]) - sum(b - a for a, b in cuts_rel)
    layout = vertical_render.plan_layout(vertical_render.faces_on_cut_timeline(faces, cuts_rel), opts["frame"], duration)
    return vertical_render.finish_layout(layout, opts, _bg_dir(project_id))


def _ensure_vertical(project_id: str, proj: Dict[str, Any], clip: Dict[str, Any], subs: bool, title_only: bool = False,
                     job: Optional["prepare.Job"] = None) -> tuple[str, str]:
    """Renders (once, cached by settings) the vertical MP4 of a clip. Returns (path, filename).
    job: this render can be stopped (backend/prepare.py); one made in advance is stopped by any download."""
    path, filename = _vertical_target(project_id, clip, subs, proj, title_only), _vertical_name(project_id, clip, subs, title_only)
    if path.exists():
        return str(path), filename
    if job and job.ahead:
        return _make_vertical(project_id, proj, clip, subs, title_only, job)
    with prepare.author(path):
        return _make_vertical(project_id, proj, clip, subs, title_only, job)


def _make_vertical(project_id: str, proj: Dict[str, Any], clip: Dict[str, Any], subs: bool, title_only: bool,
                   job: Optional["prepare.Job"]) -> tuple[str, str]:
    opts = _clip_vertical_opts(project_id, clip)
    subs, title_only = _text_kind(opts, subs, title_only)
    if opts["frame"] == "stream" and opts.get("chat"):
        if opts["chat"]["mode"] == "pic":
            _watch_pic_chat(project_id, proj, clip, opts)
        elif opts["chat"].get("src") != "pic":
            _read_chat(project_id, clip)  # the clip may have been stretched past what was read
    cuts = _clip_cuts(clip)
    cuts_rel = pauses.relative(cuts, float(clip["start_sec"]))
    mutes_now = _clip_mutes(clip)
    stream_info = _stream_info(project_id, proj) if opts["frame"] == "stream" else None
    idx = clip["clip_index"]
    vdir = _vertical_dir(project_id)
    path, filename = _vertical_target(project_id, clip, subs, proj, title_only), _vertical_name(project_id, clip, subs, title_only)
    duration = clip["end_sec"] - clip["start_sec"]
    if stream_info:
        layout = _stream_layout(stream_info, opts, _stream_clip_faces(project_id, proj, clip, stream_info))
    else:
        faces = _auto_frame_faces(project_id, proj, clip, opts)
        layout = _face_layout(project_id, clip, opts, faces, cuts_rel)
    if cuts_rel:
        # the scenes and the captions move to the timeline without the pauses
        if layout.kind == "stream" and layout.stream.get("scenes"):
            moved = []
            for sc in layout.stream["scenes"]:
                a, b = pauses.map_time_clamped(sc["start"], cuts_rel), pauses.map_time_clamped(sc["end"], cuts_rel)
                if b - a > 0.3:
                    moved.append({**sc, "start": round(a, 3), "end": round(b, 3)})
            layout.stream = {**layout.stream, "scenes": moved}
        duration -= pauses.removed(cuts)
    fx = dict(opts["fx"])
    if layout.kind == "stream":
        fx["mirror"] = False  # a mirrored game screen would turn its texts around
    plate_pic, plate_ass = None, None
    plate = fx.get("plate") if (subs or title_only) else None  # a plate is a title: «Чисті відео» have none
    if plate and plate.get("on"):
        a, b = 0.0, duration
        if not plate["all"]:
            a, b = plate["from"], plate["to"]
            if cuts_rel:
                a, b = pauses.map_time_clamped(a, cuts_rel), pauses.map_time_clamped(b, cuts_rel)
            a, b = max(0.0, a), min(duration, max(b, a + 0.3))
        picture = _plate_file(project_id, plate["img"]) if plate.get("img") else None
        if picture:
            plate_pic = {**plate, "start": a, "end": b, "path": str(picture)}
        else:
            color = plate["color"]
            plate_ass = {"text": plate.get("text") or opts.get("hook_text") or clip.get("title") or "", "bg": color,
                         "fg": "111111" if color in vertical_render.LIGHT_PLATES else "FFFFFF",
                         "scale": 0.6 + plate["size"] / 100 * 1.2, "round": plate["round"] / 100,
                         "x": plate["x"], "y": plate["y"], "start": a, "end": b}
    ass = None
    if subs or title_only:
        words = [] if title_only else _clip_caption_words(proj, clip, opts)
        if cuts_rel and words:
            words = pauses.remap_words(words, cuts_rel)
        pos = vertical_render.caption_pos(opts, layout)
        ass = vertical_render.build_ass(
            words, duration, opts["style"], pos,
            hook=(opts["hook_text"] or clip.get("title")) if opts["hook"] else None,
            hook_sec=None if opts["hook_full"] else float(opts.get("hook_sec") or 3),
            size=opts["size"], accent=opts["color"], text_color=opts["text"],
            hook_style=opts["hook_style"], hook_size=opts["hook_size"],
            round_plates=opts["round"], stroke=opts["stroke"],
            hook_round=opts["hook_round"], hook_stroke=opts["hook_stroke"], hook_lh=opts.get("hook_lh"), hook_color=opts.get("hook_color"), hook_fg=opts.get("hook_fg"), plate_bg=opts.get("plate_bg"), hook_plate=opts.get("hook_plate"),
            hook_pos=opts["hook_pos"] if opts["hook_pos"] is not None else layout.stream.get("hook_pos"),
            part_label=clip.get("part_label"), plate=plate_ass,
            font=opts.get("font"), hook_font=opts.get("hook_font"),
            caps=opts.get("caps"), italic=bool(opts.get("ital")), underline=bool(opts.get("under")), light=bool(opts.get("light")),
            hook_caps=opts.get("hook_caps"), preset=opts.get("preset"), hook_preset=opts.get("hook_preset"), hook_light=bool(opts.get("hook_light")),
            hook_italic=bool(opts.get("hook_ital")), hook_underline=bool(opts.get("hook_under")),
            safe=opts.get("safe"),
        )
    elif clip.get("part_label"):
        ass = vertical_render.build_ass([], duration, "none", part_label=clip["part_label"])
    if layout.kind == "stream":
        ass = streamer.nick_ass(ass, layout.stream)  # the streamer's nick is drawn even without subtitles
    chat_now = None
    if layout.kind == "stream" and opts.get("chat"):
        hook_at = (opts["hook_pos"] if opts["hook_pos"] is not None else layout.stream.get("hook_pos") or 9.9) if opts["hook"] else None
        cap_at = vertical_render.caption_pos(opts, layout) if opts["style"] != "none" else None
        mode = opts["chat"]["mode"]
        if mode == "pic":
            layout.stream = {**layout.stream, "pic_chat": _pic_chat_plan(project_id, clip, opts, stream_info, layout.stream, cap_at, hook_at, cuts_rel)}
        else:
            x, w, k = chat_plate.spot(opts["chat"].get("size"), opts["chat"].get("x"))
            chat_now = {"mode": mode, "items": _chat_items(project_id, clip, opts), "x": x, "w": w,
                        "y": chat_plate.place(mode, layout.stream, cap_at, hook_at, opts["chat"].get("y"), k=k)}
    music_now = None
    if music.active(opts.get("music")):
        track = music.resolve(opts["music"]["track"], _music_dir())
        if not track:
            raise HTTPException(status_code=400, detail="Трек для фонової музики не знайдено. Обери інший на вкладці «Музика».")
        music_now = {**opts["music"], "path": str(track)}
    caps = app_state.get_gpu_capabilities()
    t_wait = time.perf_counter()
    ahead = bool(job and job.ahead)
    with (job.holding(vertical_render.RENDER_LOCK) if job else vertical_render.RENDER_LOCK):
        if not path.exists():
            waited = time.perf_counter() - t_wait
            detail = (f"clip {idx}, {layout.kind}, {float(clip['end_sec']) - float(clip['start_sec']):.0f} s, "
                      f"{'NVENC' if caps.has_nvenc else 'CPU'}" + (f", waited {waited:.0f} s for another render" if waited >= 1 else ""))
            with timings.step("render_9x16", detail), activity.running(
                    "ahead" if ahead else "render", f"{'Готую наперед' if ahead else 'Збираю 9:16'} «{clip.get('title') or 'кліп'}»", project_id=project_id, clip_index=idx) as task:
                vertical_render.render_vertical(proj["source_path"], clip["start_sec"], clip["end_sec"], str(path), layout, ass,
                                                has_nvenc=caps.has_nvenc, cuts_rel=cuts_rel or None, fx=fx, plate_pic=plate_pic,
                                                mute_filter=_mute_filter(clip, cuts), music=music_now, crop=opts.get("crop"),
                                                seams_rel=[(x - clip["start_sec"], y - clip["start_sec"]) for x, y in db.seam_cuts(clip)] or None,
                                                task=task, job=job, chat=chat_now)
    # Old renders of this clip with other settings are no longer reachable.
    for old in vdir.glob(f"{_file_prefix(clip)}_*_{'s' if subs else 't' if title_only else 'n'}.mp4"):
        if old != path:
            try:
                old.unlink()
            except OSError:
                pass
    return str(path), filename


# ─── «Стрім: вебка + гра» (streamer.py) ───────────────────────────────────────

def _get_project(project_id: str) -> Dict[str, Any]:
    _validate_project_id(project_id)
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Проєкт не знайдено.")
    return proj


def _stream_path(project_id: str) -> Path:
    """Next to the project's folders, not inside vertical/: «Прибрати диск» clears renders but keeps the user's frame."""
    d = _safe_project_output_dir(project_id)
    d.mkdir(parents=True, exist_ok=True)
    return d / "stream.json"


def _stream_info(project_id: str, proj: Dict[str, Any], redetect: bool = False) -> Dict[str, Any]:
    """The video's webcam rectangle: found once (~5-10 s), then kept in stream.json; the user can move it."""
    path = _stream_path(project_id)
    if path.exists() and not redetect:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            log.warning("Не вдалося прочитати stream.json, шукаємо рамку заново: %s", exc)
    source_path = proj["source_path"]
    if not os.path.exists(source_path):
        raise HTTPException(status_code=404, detail="Вихідне відео не знайдено на диску.")
    with _get_slice_path_lock(str(path)):
        if path.exists() and not redetect:
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:  # unreadable even under the lock: search again, keeping nothing
                log.warning("stream.json нечитний навіть під замком: %s", exc)
        old = {}
        if path.exists():
            try:
                old = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                old = {}
        try:
            found = streamer.detect_webcam(source_path)
        except ImportError:
            raise HTTPException(status_code=500, detail="Не встановлено OpenCV. Виконай: pip install opencv-python")
        except Exception as e:
            log.warning(f"Webcam detection failed for {project_id}: {e}")
            raise HTTPException(status_code=500, detail=f"Не вдалося знайти вебку: {e}")
        info = {"cam": found["cam"], "face": found["face"], "w": found["w"], "h": found["h"], "note": found["note"],
                "auto": True, "v": streamer.DETECT_VERSION, "look": _stream_look(old), "use": old.get("use")}
        streamer.save_info(str(path), info)
        return info


def _stale_stream(proj: Dict[str, Any], info: Dict[str, Any]) -> bool:
    return streamer.stale(info) and os.path.exists(proj["source_path"])


def _recheck_stream(project_id: str, proj: Dict[str, Any]) -> None:
    """A webcam from an old search is looked for once more. Still there, or the user already works with it in a clip:
    the old box stays as it is (finished renders too). Not there: the video is no stream, «Стрім» goes off for it."""
    info = _stream_info(project_id, proj)
    if not _stale_stream(proj, info):
        return
    in_use = any((c.get("vertical_opts") or {}).get("frame") == "stream" for c in db.get_candidate_clips(project_id))
    try:
        found = info if in_use else streamer.detect_webcam(proj["source_path"])
    except Exception as exc:  # odd video, no OpenCV: what was known stays
        log.warning(f"Second webcam check failed for {project_id}: {exc}")
        return
    path = _stream_path(project_id)
    with _get_slice_path_lock(str(path)):
        info = json.loads(path.read_text(encoding="utf-8"))
        if not streamer.stale(info):  # moved by hand or checked meanwhile
            return
        info["v"] = streamer.DETECT_VERSION
        if not found["cam"]:
            info.update(cam=None, face=None, note=found["note"], use=False)
        streamer.save_info(str(path), info)


def _stream_look(info: Dict[str, Any]) -> Dict[str, Any]:
    """The video's look (older files kept only game_x at the top level)."""
    base = {"game_x": info["game_x"]} if "game_x" in info else {}
    return streamer.clean_look(info.get("look") or {}, base)


def _clip_stream_info(info: Dict[str, Any], opts: Dict[str, Any]) -> Dict[str, Any]:
    """The video's webcam frame, unless this clip has its own (opts «stream_cam»; False = no webcam in this clip)."""
    own = opts.get("stream_cam")
    if own is None:
        return info
    cam = own or None
    face = info.get("face")
    if cam and face and not (cam[0] <= face[0] <= cam[0] + cam[2] and cam[1] <= face[1] <= cam[1] + cam[3]):
        face = None  # the face found in the video's frame is not in this one: centre on the frame
    return {**info, "cam": cam, "face": face if cam else None}


def _crop_stream_info(info: Dict[str, Any], crop: Optional[List[float]]) -> Dict[str, Any]:
    """The webcam frame (kept in whole-frame fractions) as it lies in the trimmed frame («Обрізка джерела»)."""
    if not crop:
        return info
    w, h = int(info["w"]), int(info["h"])
    cam = vertical_render.crop_box(info.get("cam"), crop, w, h)
    face = vertical_render.crop_point(info.get("face"), crop, w, h) if cam else None
    _, _, cw, ch = vertical_render.crop_px(crop, w, h)
    return {**info, "cam": cam, "face": face, "w": cw, "h": ch}


def _stream_layout(info: Dict[str, Any], opts: Dict[str, Any], faces: Optional[Dict[str, Any]] = None) -> "vertical_render.Layout":
    look = opts.get("stream_look") or _stream_look(info)
    info = _clip_stream_info(info, opts)
    if opts.get("crop"):
        full_w, full_h = int(info["w"]), int(info["h"])
        look = vertical_render.crop_look(look, opts["crop"], full_w, full_h)
        info = _crop_stream_info(info, opts["crop"])
        if faces:
            faces = vertical_render.crop_faces(faces, opts["crop"], full_w, full_h)
    w, h = int(info["w"]), int(info["h"])
    sp = streamer.plan(info.get("cam"), info.get("face"), w, h, look)
    if faces and info.get("cam"):
        # parts of the clip where the streamer fills the screen or the webcam moved get their own picture
        sp = streamer.with_scenes(sp, streamer.scenes(faces.get("samples") or [], info["cam"], info.get("face")), w, h)
    if not info.get("cam"):
        note = info.get("note") or "Вебки немає."
        note += " Показую лише гру. Щоб додати вебку, натисни «Позначити вебку»."
    else:
        note = "" if info.get("auto") is False else (info.get("note") or "")
    kinds = {sc["kind"] for sc in sp.get("scenes") or []}
    if kinds:
        parts = (["стрімер на весь екран: там показую його крупно"] if "chat" in kinds else []) + \
                (["вебка переїхала: там беру її з нового місця"] if "cam" in kinds else [])
        note = (note + " " if note else "") + "У цьому кліпі змінюється сцена (" + "; ".join(parts) + ")."
    return vertical_render.Layout("stream", note=note, stream=sp)


def _stream_clip_faces(project_id: str, proj: Dict[str, Any], clip: Dict[str, Any], info: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Face samples for the scene switches; a stream without a webcam or a failed search simply has none."""
    if not info.get("cam"):
        return None
    try:
        return _clip_faces(project_id, proj, clip)
    except HTTPException as e:
        log.warning(f"Stream scenes skipped for clip {clip.get('clip_index')}: {e.detail}")
        return None


def _stream_key(info: Dict[str, Any]) -> str:
    return hashlib.sha1(json.dumps([info.get("cam"), info.get("face"), _stream_look(info)], sort_keys=True).encode()).hexdigest()[:6]


class StreamCamRequest(BaseModel):
    cam: Optional[List[float]] = None
    keep_cam: bool = False  # only change the look
    use: Optional[bool] = None  # «Стрім» on/off for this video (clips nobody touched follow it)
    look: Optional[Dict[str, Any]] = None  # partial: merged over the video's look


@app.get("/api/projects/{project_id}/stream")
def get_stream_info(project_id: str, detect: bool = True):
    """Where the webcam is in this stream recording (found automatically the first time).
    detect=false: only what is already known ({"known": false} if the video was never searched)."""
    proj = _get_project(project_id)
    if not detect and (not _stream_path(project_id).exists() or _stale_stream(proj, _stream_info(project_id, proj))):
        return {"known": False}
    if detect:
        _recheck_stream(project_id, proj)
    return {**_stream_public(_stream_info(project_id, proj)), "known": True}


@app.post("/api/projects/{project_id}/stream/redetect")
def redetect_stream(project_id: str):
    proj = _get_project(project_id)
    return _stream_public(_stream_info(project_id, proj, redetect=True))


def _stream_public(info: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: v for k, v in info.items() if k != "game_x"}
    out["look"] = _stream_look(info)
    return out


@app.put("/api/projects/{project_id}/stream")
def set_stream_info(project_id: str, payload: StreamCamRequest):
    """The user moved the webcam frame (or switched it off with cam=null) or changed the look (sizes, zoom, styling)."""
    proj = _get_project(project_id)
    first = _stream_info(project_id, proj)  # searched once before the first change
    path = _stream_path(project_id)
    with _get_slice_path_lock(str(path)):  # quick clicks: one change at a time, each over the last one
        try:
            info = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            info = dict(first)
        return _change_stream_info(project_id, info, payload)


def _change_stream_info(project_id: str, info: Dict[str, Any], payload: StreamCamRequest) -> Dict[str, Any]:
    info["look"] = _stream_look(info)
    if not payload.keep_cam:
        cam = streamer.clean_cam(payload.cam)
        info["cam"] = cam
        info["auto"] = False
        info["note"] = ""
        if cam and info.get("face"):
            fx, fy = info["face"]
            if not (cam[0] <= fx <= cam[0] + cam[2] and cam[1] <= fy <= cam[1] + cam[3]):
                info["face"] = None  # the face we found is not in the new frame: centre on the frame
    info["look"] = streamer.clean_look(payload.look or {}, _stream_look(info))
    info.pop("game_x", None)
    if payload.use is not None:
        info["use"] = payload.use
    streamer.save_info(str(_stream_path(project_id)), info)
    return info


# ─── The stream's chat on a clip (stream_chat.py, chat_plate.py) ──────────────

CHAT_LOOK = 1        # the look of the chat in the finished file: a new number makes new files for clips with a chat
CHAT_BEFORE = 20.0   # «Стрічка» starts with the last rows from before the clip
CHAT_MARGIN = 60.0   # read a bit more than the clip, so that moving its edges needs no new reading


def _chat_path(project_id: str) -> Path:
    return _stream_path(project_id).with_name("stream_chat.json")


def _chat_window(data: Dict[str, Any], clip: Dict[str, Any]) -> tuple[float, float]:
    shift = float(data.get("shift") or 0)
    return max(0.0, shift + float(clip["start_sec"]) - CHAT_BEFORE), max(1.0, shift + float(clip["end_sec"]))


def _read_chat(project_id: str, clip: Dict[str, Any]) -> Dict[str, Any]:
    """The kept chat with this clip's part in it, read from the site when it is not there yet."""
    path = _chat_path(project_id)
    with _get_slice_path_lock(str(path)):
        data = stream_chat.load(path)
        if not data.get("link"):
            return data
        a, b = _chat_window(data, clip)
        if stream_chat.messages_between(data, a, b) is None:
            try:
                messages, span = stream_chat.read_window(data["link"], a - CHAT_MARGIN, b + CHAT_MARGIN)
            except stream_chat.ChatError as e:
                raise HTTPException(status_code=502, detail=str(e))
            stream_chat.add(data, messages, span)
            stream_chat.save(path, data)
        return data


def _chat_messages(project_id: str, clip: Dict[str, Any], data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What the clip may show: {"id", "t" (second of the clip), "at" (of the finished one, pauses out), "nick", "text",
    "strip", "reply"}; the rows before the clip have a negative time."""
    a, b = _chat_window(data, clip)
    return _lay_out_chat(clip, stream_chat.clean(stream_chat.messages_between(data, a, b) or [], data.get("lang")), float(data.get("shift") or 0))


def _lay_out_chat(clip: Dict[str, Any], messages: List[Dict[str, Any]], shift: float, picture: bool = False) -> List[Dict[str, Any]]:
    """picture: the messages were read from the video itself. What stood there when the clip began is a part of it («t» 0),
    and one that came during a cut-out pause is seen right after it."""
    start = float(clip["start_sec"])
    cuts_rel = pauses.relative(_clip_cuts(clip), start)
    out = []
    for m in messages:
        t = round(m["t"] - shift - start, 2)
        at = t if t < 0 else (pauses.map_time_clamped if picture else pauses.map_time)(t, cuts_rel)
        look = chat_plate.layout(m) if at is not None else None
        if look:
            out.append({"id": m["id"], "t": max(0.0, t) if picture else t, "at": round(at, 3), "nick": m["nick"], "text": m["text"], **look})
    return out


def _chat_items(project_id: str, clip: Dict[str, Any], opts: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The messages the clip's mode draws: a thinned «Стрічка», or the ticked «Репліки»."""
    chat = opts["chat"]
    if chat.get("src") == "pic":
        found = _pic_messages(project_id, clip, stream_chat.load_cached(_pic_chat_path(project_id))) or []
    else:
        found = _chat_messages(project_id, clip, stream_chat.load_cached(_chat_path(project_id)))
    if chat["mode"] == "strip":
        return [{"id": m["id"], "at": m["at"], "strip": m["strip"]} for m in chat_plate.thin(found)]
    picks = chat.get("picks")
    if picks is None:
        picks = _chat_picks(clip, found)
    return [{"id": m["id"], "at": m["at"], "reply": m["reply"]} for m in found if m["id"] in set(picks) and m["t"] >= 0]


def _chat_picks(clip: Dict[str, Any], found: List[Dict[str, Any]]) -> List[str]:
    length = float(clip["end_sec"]) - float(clip["start_sec"]) - pauses.removed(_clip_cuts(clip))
    return stream_chat.pick_replies([{**m, "t": m["at"]} for m in found if m["t"] >= 0], length)


def _chat_public(project_id: str, clip: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
    if not data.get("link"):
        own = db.get_project_source_url(project_id)  # downloaded by a link: its chat needs no other one
        return {"link": "", "suggest": own if stream_chat.parse_link(own) else "", "messages": [], "picks": []}
    found = _chat_messages(project_id, clip, data)
    in_strip = {m["id"] for m in chat_plate.thin(found)}
    return {"link": data.get("url") or "", "suggest": "", "messages": [{**m, "thin": m["id"] in in_strip} for m in found], "picks": _chat_picks(clip, found),
            "read": stream_chat.messages_between(data, *_chat_window(data, clip)) is not None}


class StreamChatRequest(BaseModel):
    url: str = Field(default="", max_length=500)


@app.get("/api/projects/{project_id}/clips/{clip_index}/stream-chat")
def get_stream_chat(project_id: str, clip_index: int, part: int = 0):
    """Messages of the stream during this clip, laid out for the phone."""
    proj, clip = _get_project_and_clip(project_id, clip_index)
    clip = _part_clip(proj, clip, part)
    return _chat_public(project_id, clip, _read_chat(project_id, clip))


@app.put("/api/projects/{project_id}/clips/{clip_index}/stream-chat")
def set_stream_chat(project_id: str, clip_index: int, payload: StreamChatRequest):
    """The recording the video was cut from. Its chat goes on the clips of the whole video."""
    proj, clip = _get_project_and_clip(project_id, clip_index)
    link = stream_chat.parse_link(payload.url)
    if not link:
        raise HTTPException(status_code=400, detail="Потрібне посилання на запис стріму: twitch.tv/videos/… або відео на YouTube.")
    with activity.running("chat", "Шукаю чат стріму", project_id=project_id):
        try:
            data: Dict[str, Any] = {"url": payload.url.strip(), "link": link, "shift": _chat_shift(project_id, proj, link), "ranges": [], "messages": []}
            a, b = _chat_window(data, clip)
            messages, span = stream_chat.read_window(link, a - CHAT_MARGIN, b + CHAT_MARGIN)
        except stream_chat.ChatError as e:
            raise HTTPException(status_code=422, detail=str(e))
    if not messages:
        near = " у цій частині" if link["kind"] == "twitch" else ""
        raise HTTPException(status_code=422, detail=f"У записі{near} немає повідомлень чату.")
    stream_chat.add(data, messages, span)
    cached = load_transcript_cache(proj["source_path"], any_model=True)
    data["lang"] = cached[2] if cached else ""  # whose swear words are left out of the chat
    path = _chat_path(project_id)
    with _get_slice_path_lock(str(path)):
        stream_chat.save(path, data)
    return _chat_public(project_id, clip, data)


def _chat_shift(project_id: str, proj: Dict[str, Any], link: Dict[str, Any]) -> float:
    """Which second of the recording is second 0 of the file."""
    own = stream_chat.parse_link(db.get_project_source_url(project_id))
    if own and (own["kind"], own["id"]) == (link["kind"], link["id"]):
        return 0.0
    length = float(proj.get("duration") or 0)
    info = stream_chat.source_info(link)
    if info.get("duration") and length and abs(info["duration"] - length) <= max(3.0, 0.002 * length):
        return 0.0  # the whole recording
    if link["at"]:
        return float(link["at"])  # «t=» of the link: the author says where the file starts
    if not info:
        raise stream_chat.ChatError("Запис стріму не відкривається. Можливо, його вже видалено.")
    if not os.path.exists(proj["source_path"]):
        raise stream_chat.ChatError("Вихідне відео не знайдено на диску.")
    return stream_chat.find_shift(proj["source_path"], length, info)


# ─── The chat that is a part of the picture (picture_chat.py) ─────────────────

def _pic_chat_path(project_id: str) -> Path:
    return _stream_path(project_id).with_name("picture_chat.json")


def _change_pic_chat(project_id: str, change: Any) -> Dict[str, Any]:
    """The kept file with `change(data)` done to it; one change at a time."""
    path = _pic_chat_path(project_id)
    with _get_slice_path_lock(str(path)):
        data = stream_chat.load(path)
        change(data)
        stream_chat.save(path, data)
        return data


def _pic_messages(project_id: str, clip: Dict[str, Any], data: Dict[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """The messages Gemini read from the picture of this clip, laid out; None = not read yet."""
    got = picture_chat.reading(data, float(clip["start_sec"]), float(clip["end_sec"]))
    if not got:
        return None
    cached = load_transcript_cache((db.get_project(project_id) or {}).get("source_path") or "", any_model=True)
    end = float(clip["end_sec"])
    return _lay_out_chat(clip, [m for m in stream_chat.clean(got["messages"], cached[2] if cached else "") if m["t"] < end], 0.0, picture=True)


def _pic_pieces(clip: Dict[str, Any]) -> List[tuple]:
    """The pieces of a clip glued from far-apart ones (minutes between them are not looked at); one piece otherwise."""
    return subtitle_cleaner.kept_spans(float(clip["start_sec"]), float(clip["end_sec"]), db.seam_cuts(clip))


def _pic_shown(data: Dict[str, Any], clip: Dict[str, Any]) -> Optional[List[List[float]]]:
    """Where the chat on the picture can be read, seconds from the clip's start; None = not looked at yet."""
    start, out = float(clip["start_sec"]), []
    marks = [picture_chat.measured(data, a, b) for a, b in _pic_pieces(clip)]
    if any(m is None for m in marks):
        return None
    for (a, b), m in zip(_pic_pieces(clip), marks):
        out += [[round(x - start, 2), round(y - start, 2)] for x, y in picture_chat.shown(m, a, b)]
    return out


def _watch_pic_chat(project_id: str, proj: Dict[str, Any], clip: Dict[str, Any], opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Measures where the chat can be read, once for a clip and a box."""
    data = stream_chat.load(_pic_chat_path(project_id))
    box = data.get("box")
    if not box or (opts and opts["chat"].get("all")):
        return data
    for a, b in _pic_pieces(clip):
        if picture_chat.measured(data, a, b) is not None:
            continue
        a, b = max(0.0, a - 3), b + 3  # moving the edges a bit needs no new look
        try:
            marks = picture_chat.watch(proj["source_path"], box, a, b)
        except (picture_chat.PictureChatError, OSError) as e:
            log.warning(f"Picture chat of {project_id} not measured: {e}")
            marks = []  # shown everywhere rather than nowhere
        data = _change_pic_chat(project_id, lambda d: picture_chat.keep(d, "seen", {"box": box, "a": a, "b": b, "marks": marks}))
    return data


def _pic_chat_state(project_id: str, clip: Dict[str, Any], opts: Dict[str, Any]) -> List[Any]:
    data = stream_chat.load_cached(_pic_chat_path(project_id))
    return ["pic", data.get("box"), None if opts["chat"].get("all") else _pic_shown(data, clip)]


def _pic_chat_plan(project_id: str, clip: Dict[str, Any], opts: Dict[str, Any], info: Dict[str, Any], sp: Dict[str, Any],
                   cap: Optional[float], hook: Optional[float], cuts_rel: List[tuple]) -> Optional[Dict[str, Any]]:
    """The piece of the picture with the chat for the render (streamer.video_filter)."""
    data = stream_chat.load(_pic_chat_path(project_id))
    box = data.get("box")
    if not box:
        return None
    box = picture_chat.tail(box, int(info["w"]), int(info["h"]))
    x, w, h = picture_chat.rect(box, int(info["w"]), int(info["h"]), opts["chat"].get("size"), opts["chat"].get("x"))
    if opts.get("crop"):
        box = vertical_render.crop_box(box, opts["crop"], int(info["w"]), int(info["h"]))
        if not box:
            return None  # trimmed away together with the edges
    times = None if opts["chat"].get("all") else _pic_shown(data, clip)
    if times is None:
        times = [[0.0, float(clip["end_sec"]) - float(clip["start_sec"])]]
    times = [[round(pauses.map_time_clamped(t, cuts_rel), 3) for t in span] for span in times]
    return {"src": box, "x": x, "w": w, "h": h, "y": chat_plate.place("pic", sp, cap, hook, opts["chat"].get("y"), h) // 2 * 2,
            "radius": picture_chat.RADIUS, "times": [s for s in times if s[1] - s[0] > 0.05]}


def _pic_chat_public(project_id: str, clip: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
    """box: null = there is no chat on the picture; missing = nobody looked yet. read: Gemini has read this clip."""
    found = _pic_messages(project_id, clip, data)
    in_strip = {m["id"] for m in chat_plate.thin(found or [])}
    out = {"read": found is not None, "messages": [{**m, "thin": m["id"] in in_strip} for m in found or []], "picks": _chat_picks(clip, found or []),
           "shown": _pic_shown(data, clip) if data.get("box") else None}
    return {**out, "box": data["box"], "auto": bool(data.get("auto"))} if "box" in data else out


class PictureChatRequest(BaseModel):
    do: str = Field(pattern="^(find|read|watch)$")


class PictureChatBox(BaseModel):
    box: List[float] = Field(min_length=4, max_length=4)


@app.get("/api/projects/{project_id}/clips/{clip_index}/picture-chat")
def get_picture_chat(project_id: str, clip_index: int, part: int = 0):
    """What is known about the chat on this video's picture (nothing is asked or measured here)."""
    proj, clip = _get_project_and_clip(project_id, clip_index)
    clip = _part_clip(proj, clip, part)
    return _pic_chat_public(project_id, clip, stream_chat.load(_pic_chat_path(project_id)))


@app.put("/api/projects/{project_id}/clips/{clip_index}/picture-chat")
def set_picture_chat_box(project_id: str, clip_index: int, payload: PictureChatBox):
    """The author's own frame around the chat; one for the whole video."""
    proj, clip = _get_project_and_clip(project_id, clip_index)
    box = picture_chat.clean_box(payload.box)
    if not box:
        raise HTTPException(status_code=400, detail="Такої рамки чату не буває.")
    return _pic_chat_public(project_id, clip, _change_pic_chat(project_id, lambda d: d.update(box=box, auto=False)))


@app.post("/api/projects/{project_id}/clips/{clip_index}/picture-chat")
def run_picture_chat(project_id: str, clip_index: int, payload: PictureChatRequest):
    """find: Gemini looks for the chat on the picture (once per video). read: Gemini reads the messages of this one clip.
    watch: the studio itself measures where the chat can be read."""
    proj, clip = _get_project_and_clip(project_id, clip_index)
    if not os.path.exists(proj["source_path"]):
        raise HTTPException(status_code=404, detail="Вихідне відео не знайдено на диску.")
    if payload.do == "watch":
        return _pic_chat_public(project_id, clip, _watch_pic_chat(project_id, proj, clip))
    spans = subtitle_cleaner.kept_spans(float(clip["start_sec"]), float(clip["end_sec"]), _clip_cuts(clip))
    data = stream_chat.load(_pic_chat_path(project_id))
    with activity.running("chat", "Читаю чат з картинки" if payload.do == "read" else "Шукаю чат на кадрі", project_id=project_id):
        try:
            if payload.do == "find" or "box" not in data:
                box = picture_chat.find_box(proj["source_path"], spans)
                data = _change_pic_chat(project_id, lambda d: d.update(box=box, auto=True))
            if payload.do == "read":
                if not data.get("box"):
                    raise HTTPException(status_code=422, detail="Чату на кадрі не видно. Натисни «Рамка» і обведи його.")
                messages = picture_chat.read(proj["source_path"], data["box"], spans)
                data = _change_pic_chat(project_id, lambda d: picture_chat.keep(
                    d, "reads", {"a": float(clip["start_sec"]), "b": float(clip["end_sec"]), "messages": messages}))
        except picture_chat.PictureChatError as e:
            raise HTTPException(status_code=503, detail=str(e))
    return _pic_chat_public(project_id, clip, data)


def _people_samples(faces: Dict[str, Any]) -> List[Any]:
    """Who is on screen over time, for the «Кадр по секундах» view: [[t, [[cx, cy, w, h], ...]], ...] (fractions of the
    frame, clip-relative). Only the people «Авто» plans with (see vertical_render.people_by_time)."""
    return vertical_render.people_by_time(faces)


class HookLinesRequest(BaseModel):
    text: str = Field(default="", max_length=400)
    opts: Dict[str, Any] = Field(default_factory=dict)
    hook_pos: Optional[float] = None


@app.post("/api/vertical-hook-lines")
def post_hook_lines(payload: HookLinesRequest):
    """Where the render breaks the title into lines (words per line); the phone preview breaks it in the same places."""
    return vertical_render.hook_fit(payload.text, payload.opts, payload.hook_pos)  # {"lines": [...], "scale": size at which the title fits, "plate_h"}


@app.get("/api/projects/{project_id}/clips/{clip_index}/vertical-plan")
def get_vertical_plan(project_id: str, clip_index: int, frame: Optional[str] = None, part: int = 0,
                      focus: Optional[str] = None, halves: Optional[str] = None, seg_frames: Optional[str] = None,
                      crop: Optional[str] = None, swap: Optional[int] = None, solo: Optional[int] = None):
    """What the vertical clip will look like: crop plan + caption words (for the live preview)."""
    proj, clip = _get_project_and_clip(project_id, clip_index)
    clip = _part_clip(proj, clip, part)
    opts = _clip_vertical_opts(project_id, clip)
    if crop is not None:  # «Обрізка джерела» the user just changed (its save may still be on the way)
        try:
            new = vertical_render.normalize_crop(json.loads(crop))
        except ValueError:
            new = opts.get("crop") or []
        opts.pop("crop", None)
        if new:
            opts["crop"] = new
    if frame:
        opts["frame"] = frame if frame in vertical_render.FRAME_MODES else "auto"
    if swap is not None:  # «Поміняти місцями» the user just pressed
        opts["swap"] = bool(swap)
    if solo is not None:  # «Не ділити екран на двох», the same
        opts.pop("solo", None)
        if solo:
            opts["solo"] = True
    if opts["frame"] == "stream":
        info = _stream_info(project_id, proj)
        layout = _stream_layout(info, opts, _stream_clip_faces(project_id, proj, clip, info))
        src = {"w": info["w"], "h": info["h"]}
        if opts.get("crop"):
            _, _, src["w"], src["h"] = vertical_render.crop_px(opts["crop"], info["w"], info["h"])
        people = []
    else:
        if focus is not None:  # the choice the user just made (its save may still be on the way)
            try:
                opts["focus"] = vertical_render.normalize_opts({"focus": json.loads(focus)})["focus"]
            except ValueError:
                pass
        if seg_frames is not None:  # and for the frames of single stretches
            try:
                opts["seg_frames"] = vertical_render.normalize_seg_frames(json.loads(seg_frames))
            except ValueError:
                pass
        if halves is not None:  # the same for the halves the user just moved
            try:
                opts["halves"] = vertical_render.normalize_halves(json.loads(halves))
            except ValueError:
                pass
        faces = _auto_frame_faces(project_id, proj, clip, opts)
        cuts_rel = pauses.relative(_clip_cuts(clip), float(clip["start_sec"]))
        layout = _face_layout(project_id, clip, opts, faces, cuts_rel)
        vertical_render.on_source_timeline(layout, faces, cuts_rel)
        src = {"w": faces["w"], "h": faces["h"]}
        people = _people_samples(faces)
    words = _clip_caption_words(proj, clip, opts)
    return {"opts": opts, "layout": layout.to_dict(), "src": src, "words": words, "people": people,
            "part": {"n": clip["part"], "label": clip["part_label"], "start": clip["start_sec"], "end": clip["end_sec"]}
            if clip.get("part") else None}


def _plates_dir(project_id: str) -> Path:
    """The pictures chosen as «Плашка»: next to the project's folders (disk cleanup clears vertical/ only)."""
    d = _safe_project_output_dir(project_id) / "plates"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _plate_file(project_id: str, name: str) -> Optional[Path]:
    base = _plates_dir(project_id).resolve()
    path = (base / name).resolve()
    return path if path.is_relative_to(base) and path.is_file() else None


@app.get("/api/projects/{project_id}/plates/{name}")
def get_plate_image(project_id: str, name: str):
    path = _plate_file(project_id, name)
    if not path:
        raise HTTPException(status_code=404, detail="Картинку плашки не знайдено.")
    return FileResponse(path)


@app.post("/api/projects/{project_id}/plate-image")
async def upload_plate_image(project_id: str, file: UploadFile = File(...)):
    """Saves a picture or short video for «Плашка» («Унікалізація»); the clip's options keep the returned name."""
    ext = Path(file.filename or "").suffix.lower()
    if ext not in vertical_render.PLATE_EXTS:
        raise HTTPException(status_code=400, detail="Потрібна картинка (PNG, JPG, WEBP, GIF) або коротке відео (MP4, MOV, WEBM).")
    data = await file.read(25 * 1024 * 1024 + 1)
    if len(data) > 25 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Файл завеликий для плашки: до 25 МБ.")
    name = f"{hashlib.sha1(data).hexdigest()[:10]}{ext}"
    (_plates_dir(project_id) / name).write_bytes(data)
    return {"img": name}


@app.post("/api/projects/{project_id}/clips/{clip_index}/vertical")
def render_vertical_clip(project_id: str, clip_index: int, subs: bool = True, part: int = 0, title: bool = False, job: str = JobName):
    """Renders the vertical clip (waits until done) so the download afterwards is instant."""
    proj, clip = _get_project_and_clip(project_id, clip_index)
    clip = _part_clip(proj, clip, part)
    try:
        with _asked_render(job, project_id, clip_index) as one:
            _, filename = _ensure_vertical(project_id, proj, clip, subs, title, job=one)
    except HTTPException:
        raise
    except Exception as e:
        log.error(f"Vertical render failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    return {"status": "ready", "filename": filename}


@app.get("/api/projects/{project_id}/clips/{clip_index}/vertical")
def download_vertical_clip(project_id: str, clip_index: int, subs: bool = True, part: int = 0, title: bool = False, job: str = JobName):
    proj, clip = _get_project_and_clip(project_id, clip_index)
    clip = _part_clip(proj, clip, part)
    try:
        with _asked_render(job, project_id, clip_index) as one:
            path, filename = _ensure_vertical(project_id, proj, clip, subs, title, job=one)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    db.mark_downloaded(project_id, [clip_index], "9x16")
    # same URL, new settings = new file: never let the browser reuse an earlier download of this URL
    return FileResponse(path, media_type="video/mp4", filename=filename, headers={"Cache-Control": "no-store"})


class VerticalZipRequest(BaseModel):
    clips: List[int] = Field(default_factory=list, max_length=200)
    subs: bool = True


_vjobs: Dict[str, Dict[str, Any]] = {}
_vjobs_lock = threading.Lock()


def _job_view(job: Dict[str, Any]) -> Dict[str, Any]:
    """A background job as the page sees it; percent = finished clips plus the part of the clip being made right now."""
    part = 0
    if job["status"] == "running" and job.get("current_index") is not None:
        part = next((t["percent"] or 0 for t in activity.snapshot() if t["kind"] in ("render", "ahead", "cut")
                     and t.get("project_id") == job["project_id"] and t.get("clip_index") == job["current_index"]), 0)
    percent = 100 if job["status"] == "completed" else min(99, int((job["done"] * 100 + part) / max(1, job["total"])))
    return {**{k: v for k, v in job.items() if k not in ("file", "render")}, "percent": percent}


def _clip_failure(c: Dict[str, Any], e: BaseException) -> Dict[str, Any]:
    """One clip a batch could not make: shown to the author at the end, the other clips go on."""
    detail = e.detail if isinstance(e, HTTPException) else str(e)
    log.error(f"Vertical clip {c.get('clip_index')} failed in a batch: {detail}")
    return {"clip_index": c.get("clip_index"), "title": c.get("title") or "", "error": str(detail)[:300]}


def _batch_error(failed: List[Dict[str, Any]]) -> str:
    """Why every clip failed (they usually fail for one reason): the first reason."""
    return failed[0]["error"] if failed else ""


def _vertical_zip_entries(project_id: str, proj: Dict[str, Any], c: Dict[str, Any], subs: bool, job: "prepare.Job") -> List[tuple]:
    """What one clip puts into the 9:16 archive: (name, file path)."""
    return [(name, Path(path)) for path, name in (_ensure_vertical(project_id, proj, one, subs, job=job) for one in _story_parts(proj, c))]


def _clean_zip_entries(project_id: str, proj: Dict[str, Any], c: Dict[str, Any], job: "prepare.Job") -> List[tuple]:
    """What one clip puts into the clean 16:9 archive: the video (a path) and its SRT (text)."""
    path, name = _ensure_clip_file(project_id, proj, c, job=job)
    srt = subtitles_generator.generate_srt_for_clip(
        video_path=proj["source_path"], start_sec=c["start_sec"], end_sec=c["end_sec"], target_words_per_cue=3,
        cuts=_clip_cuts(c), mutes=_clip_mutes(c), star_ids=_star_ids(c),
    )
    return [(name, Path(path)), (name[:-4] + ".srt", srt)]


def _posts_text(project_id: str, proj: Dict[str, Any], clips: List[Dict[str, Any]]) -> str:
    """posts.txt of the clean archive: titles, captions and hashtags of its clips."""
    posts = []
    for c in clips:
        s_m, s_s = divmod(int(c["start_sec"]), 60)
        posts.append(
            f"№{_clip_number(project_id, c)}. {c['title']}  (оцінка {c.get('virality_score', '')}, {s_m:02d}:{s_s:02d}, {int(c['duration'])} с)\n"
            f"{c.get('caption', '')}\n{' '.join(c.get('hashtags') or [])}\n"
        )
    return f"{proj.get('title', '')}\n\n" + "\n".join(posts)


def _run_zip(job_id: str, project_id: str, chosen: List[Dict[str, Any]], kind: str,
             entries: Callable[[Dict[str, Any]], List[tuple]], closing: Optional[Callable[[List[Dict[str, Any]]], List[tuple]]] = None) -> None:
    """The archive of the chosen clips; a clip that fails is left out and listed in job["failed"].
    entries(clip) and closing(clips that made it) give (name in the archive, file path or text)."""
    import zipfile
    job = _vjobs[job_id]
    out_dir = _safe_project_output_dir(project_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / f"{project_id}_{kind}.zip"
    tmp_zip = out_dir / f"tmp_{uuid.uuid4().hex[:6]}_{kind}.zip"

    def add(zf, items: List[tuple]) -> None:
        for name, what in items:
            if isinstance(what, Path):
                zf.write(what, arcname=name)
            else:
                zf.writestr(name, what)

    try:
        written: List[Dict[str, Any]] = []
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_STORED) as zf:
            for rank, c in enumerate(chosen, 1):
                if job.get("cancel"):
                    break
                job["current"] = c.get("title", "")
                job["current_index"] = c["clip_index"]
                try:
                    items = entries(c)
                except prepare.Cancelled:
                    break
                except Exception as e:  # noqa: BLE001 - the archive goes on without this clip
                    job["failed"].append(_clip_failure(c, e))
                else:
                    add(zf, items)
                    written.append(c)
                job["done"] = rank
            if written and closing:
                add(zf, closing(written))
        if job.get("cancel"):
            job["status"] = "cancelled"
            return
        if not written:
            job["status"] = "failed"
            job["error"] = _batch_error(job["failed"]) or "Жоден кліп не вдалося зробити."
            return
        os.replace(tmp_zip, zip_path)
        job["file"] = str(zip_path)
        job["made"] = [c["clip_index"] for c in written]
        job["format"] = "9x16" if kind == "vertical" else "16x9"
        job["status"] = "completed"
    except Exception as e:
        detail = e.detail if isinstance(e, HTTPException) else str(e)
        log.error(f"ZIP ({kind}) failed: {detail}")
        job["status"] = "failed"
        job["error"] = str(detail)
    finally:
        job["current_index"] = None
        if tmp_zip.exists():
            try:
                tmp_zip.unlink()
            except OSError:
                pass


def _start_zip(project_id: str, clips: List[int], kind: str, name_end: str, entries: Callable, closing: Optional[Callable] = None) -> Dict[str, Any]:
    """Starts an archive of the clips (none given = every clip «В роботі») in the background; poll /api/vertical-jobs/{id}."""
    _validate_project_id(project_id)
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Проєкт не знайдено.")
    wanted = set(clips)
    chosen = [c for c in db.get_candidate_clips(project_id)
              if (c["clip_index"] in wanted if wanted else c.get("review_status") == "keep")]
    if not chosen:
        raise HTTPException(status_code=400, detail="Жодного кліпу «В роботі». Познач їх на кроці 1.")
    chosen.sort(key=lambda c: c.get("virality_score", 0), reverse=True)
    job_id = uuid.uuid4().hex[:12]
    title = re.sub(r"\.(mp4|mov|mkv|webm|avi|m4v)$", "", proj.get("title") or "video", flags=re.I)  # own file: «відео 1.mp4»
    safe = "".join(ch for ch in _file_title(project_id, title) if ch.isalnum() or ch in (" ", "_", "-")).strip()
    with _vjobs_lock:
        _vjobs[job_id] = {"id": job_id, "project_id": project_id, "status": "running", "done": 0, "total": len(chosen),
                          "current": "", "current_index": None, "error": "", "file": "", "failed": [],
                          "render": prepare.Job(project_id, None, [], ahead=False),
                          "filename": f"{(safe[:40].replace(' ', '_') or 'video')}_{len(chosen)}_{name_end}.zip"}
    threading.Thread(target=_run_zip, daemon=True, kwargs={
        "job_id": job_id, "project_id": project_id, "chosen": chosen, "kind": kind,
        "entries": lambda c: entries(proj, c, _vjobs[job_id]["render"]), "closing": (lambda made: closing(proj, made)) if closing else None}).start()
    return _job_view(_vjobs[job_id])


@app.post("/api/projects/{project_id}/export-vertical-zip")
def start_vertical_zip(project_id: str, payload: VerticalZipRequest):
    """One archive of 9:16 videos, rendered when they are not ready yet."""
    return _start_zip(project_id, payload.clips, "vertical", "vertical",
                      lambda proj, c, job: _vertical_zip_entries(project_id, proj, c, payload.subs, job))


class CleanZipRequest(BaseModel):
    clips: List[int] = Field(default_factory=list, max_length=200)


@app.post("/api/projects/{project_id}/export-zip")
def start_clean_zip(project_id: str, payload: CleanZipRequest):
    """One archive for editing: a clean 16:9 MP4 + SRT per clip and posts.txt with titles, captions and hashtags."""
    return _start_zip(project_id, payload.clips, "selected", "clips",
                      lambda proj, c, job: _clean_zip_entries(project_id, proj, c, job),
                      lambda proj, made: [("posts.txt", _posts_text(project_id, proj, made))])


def _kept_clips(project_id: str, wanted: Optional[List[int]] = None) -> tuple[Dict[str, Any], List[Dict[str, Any]]]:
    _validate_project_id(project_id)
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Проєкт не знайдено.")
    clips = [c for c in db.get_candidate_clips(project_id) if c.get("review_status") == "keep"]
    if wanted:
        clips = [c for c in clips if c["clip_index"] in set(wanted)]
    return proj, clips


class PrepareRequest(BaseModel):
    clips: List[int] = Field(min_length=1, max_length=200)


def _ready_vertical(project_id: str, proj: Dict[str, Any], clip: Dict[str, Any]) -> bool:
    return all(_vertical_target(project_id, one, True, proj).exists() for one in _story_parts(proj, clip))


@app.get("/api/projects/{project_id}/prepare")
def get_prepared(project_id: str):
    """Which clips have their 9:16 with subtitles made, and how the ones marked with «Підготувати» are going."""
    proj, clips = _kept_clips(project_id)
    s = prepare.state(project_id)
    s["percent"] = next((t["percent"] for t in activity.snapshot()
                         if t["kind"] == "ahead" and t.get("project_id") == project_id and t.get("clip_index") == s["now"]), None)
    return {**s, "ready": [c["clip_index"] for c in clips if _ready_vertical(project_id, proj, c)]}


@app.post("/api/projects/{project_id}/prepare")
def prepare_clips(project_id: str, payload: PrepareRequest):
    """«Підготувати»: the marked clips are made one by one in the background, to be downloaded at once later."""
    proj, clips = _kept_clips(project_id, payload.clips)
    todo = {c["clip_index"] for c in clips if not _ready_vertical(project_id, proj, c)}

    def free() -> bool:
        return not any(j["status"] == "running" for j in list(_vjobs.values()))  # an archive goes first

    def make(idx: int, job: prepare.Job) -> None:
        now, kept = _kept_clips(project_id, [idx])  # as it is at this moment: it may have been edited or put away
        for clip in kept:
            parts = _story_parts(now, clip)
            job.paths = [str(_vertical_target(project_id, one, True, now)) for one in parts]
            for one in parts:
                _ensure_vertical(project_id, now, one, True, job=job)

    prepare.add(project_id, [i for i in payload.clips if i in todo], make, free)  # in the order they were sent
    return get_prepared(project_id)


@app.delete("/api/projects/{project_id}/prepare")
def stop_preparing(project_id: str):
    _validate_project_id(project_id)
    prepare.stop(project_id)
    return {"status": "stopped"}


class ApplyTemplateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    clips: List[int] = Field(default_factory=list, max_length=200)  # empty = every clip «В роботі»
    frames: Dict[str, str] = Field(default_factory=dict, max_length=200)  # clip index -> its framing now (clips with no saved options yet)


@app.post("/api/projects/{project_id}/apply-template")
def apply_vertical_template(project_id: str, payload: ApplyTemplateRequest):
    """Puts a template's look on clips; each clip keeps its own word edits and title text."""
    tpl = next((t for t in db.list_vertical_templates() if t["name"] == payload.name), None)
    if not tpl:
        raise HTTPException(status_code=404, detail="Шаблон не знайдено.")
    _, clips = _kept_clips(project_id, payload.clips)
    if not clips:
        raise HTTPException(status_code=400, detail="Жодного кліпу «В роботі». Познач їх на кроці 1.")
    updated = [db.update_clip_fields(project_id, c["clip_index"],
                                     vertical_opts=vertical_render.apply_template(c.get("vertical_opts"), tpl["opts"],
                                                                                  payload.frames.get(str(c["clip_index"]))))
               for c in clips]
    return {"clips": updated}


@app.get("/api/vertical-jobs/{job_id}")
def get_vertical_job(job_id: str):
    job = _vjobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Задачу не знайдено (сервер перезапускався?).")
    return _job_view(job)


@app.post("/api/vertical-jobs/{job_id}/cancel")
def cancel_vertical_job(job_id: str):
    """«Зупинити» while an archive is being made: the clip in work stops at once, the ones already made stay ready, the archive is dropped."""
    job = _vjobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Задачу не знайдено (сервер перезапускався?).")
    job["cancel"] = True
    job["render"].cancel()
    return _job_view(job)


@app.get("/api/vertical-jobs/{job_id}/file")
def download_vertical_job(job_id: str):
    job = _vjobs.get(job_id)
    if not job or job.get("status") != "completed" or not os.path.exists(job.get("file", "")):
        raise HTTPException(status_code=404, detail="Архів ще не готовий.")
    if job.get("made"):
        db.mark_downloaded(job["project_id"], job["made"], job["format"])
    return FileResponse(job["file"], media_type=job.get("media_type") or "application/zip", filename=job["filename"])


class StoryRequest(BaseModel):
    view: Optional[str] = Field(default=None, pattern=r"^(whole|parts)$")  # «Ціла» / «2 частини»
    split_sec: Optional[float] = None  # where «Частина 2» starts (absolute seconds)


@app.put("/api/projects/{project_id}/clips/{clip_index}/story")
def set_story(project_id: str, clip_index: int, payload: StoryRequest):
    """A long story: one clip («Ціла») or two («2 частини»), and where the cut between the parts is."""
    from clip_refiner import STORY_PART_MIN, clamp_split

    proj, clip = _get_project_and_clip(project_id, clip_index)
    if clip.get("kind") != "story":
        raise HTTPException(status_code=400, detail="Це не довга історія.")
    fields: Dict[str, Any] = {}
    if payload.view:
        fields["story_view"] = payload.view
    if payload.split_sec is not None:
        cut = clamp_split(payload.split_sec, float(clip["start_sec"]), float(clip["end_sec"]))
        if cut is None:
            raise HTTPException(status_code=400,
                                detail=f"Кожна частина має бути не коротша за {int(STORY_PART_MIN)} с.")
        fields["split_sec"] = cut
    elif clip.get("split_sec") is None:
        fields["split_sec"] = _story_split(proj, clip)
    updated = db.update_clip_fields(project_id, clip_index, **fields)
    if not updated:
        raise HTTPException(status_code=404, detail="Кліп не знайдено.")
    return {"status": "updated", "clip": updated}


class SplitClipRequest(BaseModel):
    parts: Optional[int] = Field(default=None, ge=2, le=3)  # N equal pieces, cut at pauses between sentences
    at: Optional[List[float]] = None  # or exact cut moments (absolute seconds)


def _transcript_words(proj: Dict[str, Any]) -> List[Dict[str, Any]]:
    try:
        cached = load_transcript_cache(proj["source_path"], any_model=True)
        return cached[1] if cached else []
    except Exception as e:
        log.warning(f"Split without words: {e}")
        return []


@app.post("/api/projects/{project_id}/clips/{clip_index}/split")
def split_clip(project_id: str, clip_index: int, payload: SplitClipRequest):
    """Divides a clip (usually a long story) into 2–3 clips, by N or at the given moments. «Склеїти» is the way back."""
    from clip_refiner import STORY_PART_MIN, split_points, valid_cuts

    proj, clip = _get_project_and_clip(project_id, clip_index)
    start, end = float(clip["start_sec"]), float(clip["end_sec"])
    min_len = STORY_PART_MIN
    if payload.at:  # the author's own cut: pieces may be short (not under MIN_PIECE)
        cuts = sorted(round(float(x), 2) for x in payload.at)
        min_len = db.MIN_PIECE
        if len(cuts) > 2:
            raise HTTPException(status_code=400, detail="За раз можна розрізати щонайбільше на 3 частини.")
    elif payload.parts:
        cuts = split_points(start, end, _transcript_words(proj), payload.parts)
    else:
        raise HTTPException(status_code=400, detail="Вкажи, на скільки частин ділити.")
    if not cuts or not valid_cuts(cuts, start, end, min_len):
        raise HTTPException(status_code=400, detail=f"Кожна частина має бути не коротша за {int(min_len)} с.")
    edges = [start, *cuts, end]
    gone = pauses.with_removed(db.seam_cuts(clip), clip.get("removed"), start, end)
    for a, b in zip(edges, edges[1:]):
        if b - a - sum(max(0.0, min(b, y) - max(a, x)) for x, y in gone) < 1:
            raise HTTPException(status_code=400, detail="Одна з частин вийде порожня: там майже все видалено.")
    pieces = db.split_clip(project_id, clip_index, cuts)
    if not pieces:
        raise HTTPException(status_code=404, detail="Кліп не знайдено.")
    _drop_clip_files(project_id, clip_index, vertical=True)
    _sync_metadata_json(project_id)
    return {"status": "split", "clips": pieces}


class SeamRequest(BaseModel):
    next_index: int  # the piece that starts where this one ends
    at: float  # the new border (absolute seconds)


@app.post("/api/projects/{project_id}/clips/{clip_index}/seam")
def move_clip_seam(project_id: str, clip_index: int, payload: SeamRequest):
    """Moves the border between a clip and the piece after it (both change; each stays at least 5 s)."""
    _get_project_and_clip(project_id, clip_index)
    _get_project_and_clip(project_id, payload.next_index)
    pieces = db.move_seam(project_id, clip_index, payload.next_index, payload.at)
    if not pieces:
        raise HTTPException(status_code=400, detail=f"Кожна частина має бути не коротша за {int(db.MIN_PIECE)} с.")
    for i in (clip_index, payload.next_index):
        _drop_clip_files(project_id, i, vertical=True)
    _sync_metadata_json(project_id)
    return {"status": "moved", "clips": pieces}


class DropPieceRequest(BaseModel):
    piece: int = Field(ge=1, le=20)  # which piece of the glued clip, 1 = the first in time


@app.post("/api/projects/{project_id}/clips/{clip_index}/drop-piece")
def drop_glued_piece(project_id: str, clip_index: int, payload: DropPieceRequest):
    """«Прибрати кліп N»: a glued clip loses one of its pieces; the others stay glued."""
    _get_project_and_clip(project_id, clip_index)
    clip = db.drop_glued_piece(project_id, clip_index, payload.piece)
    if not clip:
        raise HTTPException(status_code=400, detail="У цьому кліпі немає такого шматка.")
    _drop_clip_files(project_id, clip_index, vertical=True)
    _sync_metadata_json(project_id)
    return {"status": "dropped", "clip": clip}


class UnglueRequest(BaseModel):
    at: float  # any moment inside the seam (absolute seconds)


@app.post("/api/projects/{project_id}/clips/{clip_index}/unglue")
def unglue_clip(project_id: str, clip_index: int, payload: UnglueRequest):
    """«Розʼєднати»: a clip glued from far-apart clips falls apart at one seam into two clips again."""
    _get_project_and_clip(project_id, clip_index)
    pieces = db.unglue_clip(project_id, clip_index, payload.at)
    if not pieces:
        raise HTTPException(status_code=400, detail="Тут немає стику склеєних кліпів.")
    _drop_clip_files(project_id, clip_index, vertical=True)
    _sync_metadata_json(project_id)
    return {"status": "unglued", "clips": pieces}


class MergeClipRequest(BaseModel):
    with_index: Optional[int] = None  # any other clip of the video to glue; default: the next clip in time


@app.post("/api/projects/{project_id}/clips/{clip_index}/merge")
def merge_clip(project_id: str, clip_index: int, payload: MergeClipRequest):
    """Glues the clip to the next one in time, or to any clip `with_index`, into one longer clip."""
    _, clip = _get_project_and_clip(project_id, clip_index)
    clips = db.get_candidate_clips(project_id)
    if payload.with_index is not None:
        other = next((c for c in clips if c["clip_index"] == payload.with_index), None)
        if not other:
            raise HTTPException(status_code=404, detail="Сусідній кліп не знайдено.")
        if other["clip_index"] == clip["clip_index"]:
            raise HTTPException(status_code=400, detail="Не можна склеїти кліп із ним самим.")
        problem = db.merge_problem(clip, other)
        if problem:
            raise HTTPException(status_code=400, detail=problem)
    else:
        other = db.merge_neighbour(clips, clip, True)
    if not other:
        raise HTTPException(status_code=400, detail="Поруч немає кліпу, який можна склеїти (до 10 с між ними, разом до 4 хв).")
    first, second = sorted((clip, other), key=lambda c: c["start_sec"])
    merged = db.merge_clips(project_id, first["clip_index"], second["clip_index"])
    if not merged:
        raise HTTPException(status_code=404, detail="Кліп не знайдено.")
    for i in (first["clip_index"], second["clip_index"]):
        _drop_clip_files(project_id, i, vertical=True)
    _sync_metadata_json(project_id)
    return {"status": "merged", "clip": merged, "removed": second["clip_index"]}


def _require_project(project_id: str) -> None:
    _validate_project_id(project_id)
    if not db.get_project(project_id):
        raise HTTPException(status_code=404, detail="Проєкт не знайдено.")


@app.get("/api/projects/{project_id}/clip-rows")
def get_clip_rows(project_id: str):
    """A snapshot of all the video's clips; the editor keeps it to undo a glue / split."""
    _require_project(project_id)
    return {"rows": db.dump_clip_rows(project_id)}


class ClipRowsRequest(BaseModel):
    rows: List[Dict[str, Any]]


@app.post("/api/projects/{project_id}/clip-rows")
def restore_clip_rows(project_id: str, payload: ClipRowsRequest):
    """Puts the clips back as a snapshot says (Ctrl+Z / Ctrl+Y after glue, split, moving a seam)."""
    _require_project(project_id)
    try:
        changed = db.restore_clip_rows(project_id, payload.rows)
    except (ValueError, KeyError, TypeError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    for i in changed:
        _drop_clip_files(project_id, i, vertical=True)
    _sync_metadata_json(project_id)
    return {"status": "restored", "changed": changed}


def _sync_metadata_json(project_id: str) -> None:
    json_path = _safe_project_output_dir(project_id) / "metadata.json"
    if json_path.exists():
        try:
            json_path.write_text(json.dumps(db.get_candidate_clips(project_id), ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as ex:
            log.warning(f"Could not update metadata.json: {ex}")


@app.put("/api/projects/{project_id}/clips/{clip_index}/trim")
def trim_clip(project_id: str, clip_index: int, payload: TrimClipRequest):
    """Adjusts start_sec and end_sec of a clip, persists to DB, and invalidates old slices."""
    _validate_project_id(project_id)
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Проєкт не знайдено.")

    duration = float(proj.get("duration", 0.0) or 0.0)
    if duration > 0 and payload.end_sec > duration:
        raise HTTPException(
            status_code=400,
            detail=f"Кінець кліпу ({payload.end_sec}с) перевищує тривалість відео ({duration:.1f}с)."
        )

    updated_clip = db.update_clip_bounds(
        project_id=project_id,
        clip_index=clip_index,
        new_start=payload.start_sec,
        new_end=payload.end_sec,
    )
    if not updated_clip:
        raise HTTPException(status_code=404, detail="Кліп не знайдено.")

    return {"status": "updated", "clip": _after_bounds_change(project_id, clip_index, updated_clip)}


def _after_bounds_change(project_id: str, clip_index: int, updated_clip: Dict[str, Any]) -> Dict[str, Any]:
    """Drops stale slices/SRTs of a clip, syncs metadata.json and adds formatted fields for the UI."""
    _drop_clip_files(project_id, clip_index)
    if updated_clip.get("kind") == "story":
        from clip_refiner import clamp_split
        start, end = float(updated_clip["start_sec"]), float(updated_clip["end_sec"])
        if clamp_split(updated_clip.get("split_sec"), start, end) is None:  # the cut fell out: a new one inside
            proj = db.get_project(project_id)
            cut = _story_split(proj, {**updated_clip, "split_sec": None}) if proj else round((start + end) / 2, 2)
            updated_clip = db.update_clip_fields(project_id, clip_index, split_sec=cut) or updated_clip
    project_out_dir = _safe_project_output_dir(project_id)

    # Format fields for API response
    s = updated_clip["start_sec"]
    e = updated_clip["end_sec"]
    dur = updated_clip["duration"]
    s_m, s_s = divmod(int(s), 60)
    e_m, e_s = divmod(int(e), 60)
    updated_clip["timecode_formatted"] = f"{s_m:02d}:{s_s:02d} - {e_m:02d}:{e_s:02d}"
    updated_clip["duration_formatted"] = f"{int(dur)} сек"

    # Also sync metadata.json
    all_clips = db.get_candidate_clips(project_id)
    json_path = project_out_dir / "metadata.json"
    if json_path.exists():
        try:
            json_path.write_text(json.dumps(all_clips, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as ex:
            log.warning(f"Could not update metadata.json after trim: {ex}")
    return updated_clip


# ─── Safe Media Streaming (HTTP 206 Range Requests) ───────────────────────────

@app.get("/api/media")
def stream_media(path: str, request: Request):
    """Streams safe media files with HTTP Range support, strict path containment, and anti-XSS headers."""
    allowed_dirs = [
        UPLOADS_DIR.resolve(),
        OUTPUT_DIR.resolve(),
    ]
    target_path = Path(path).resolve()

    if not any(target_path.is_relative_to(d) and target_path != d for d in allowed_dirs):
        raise HTTPException(status_code=403, detail="Доступ заборонено.")

    if target_path.suffix.lower() not in ALLOWED_MEDIA_EXTENSIONS:
        raise HTTPException(status_code=403, detail="Непідтримуваний тип медіафайлу.")

    if not target_path.exists() or not target_path.is_file():
        raise HTTPException(status_code=404, detail="Файл не знайдено.")

    abs_path = str(target_path)
    file_size = os.path.getsize(abs_path)
    guessed_type, _ = mimetypes.guess_type(abs_path)
    if guessed_type and guessed_type.startswith(("video/", "audio/", "image/")):
        content_type = guessed_type
    else:
        content_type = "application/octet-stream"

    security_headers = {
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "sandbox",
    }

    range_header = request.headers.get("range")
    if not range_header:
        # Full content response
        def iter_file():
            with open(abs_path, "rb") as f:
                while chunk := f.read(1024 * 1024):
                    yield chunk

        return StreamingResponse(
            iter_file(),
            status_code=200,
            headers={
                "Content-Type": content_type,
                "Content-Length": str(file_size),
                "Accept-Ranges": "bytes",
                **security_headers,
            },
        )

    # Parse Range: bytes=start-end
    match = re.match(r"^bytes=(\d+)-(\d*)$", range_header)
    if not match:
        raise HTTPException(status_code=416, detail="Requested Range Not Satisfiable")

    start = int(match.group(1))
    end = int(match.group(2)) if match.group(2) else file_size - 1

    if start >= file_size or end >= file_size or start > end:
        raise HTTPException(status_code=416, detail="Requested Range Not Satisfiable")

    content_length = end - start + 1

    def iter_range(offset: int, length: int):
        bytes_left = length
        with open(abs_path, "rb") as f:
            f.seek(offset)
            while bytes_left > 0:
                chunk_size = min(bytes_left, 1024 * 512)
                data = f.read(chunk_size)
                if not data:
                    break
                bytes_left -= len(data)
                try:
                    yield data
                except (ConnectionResetError, asyncio.CancelledError, GeneratorExit, Exception):
                    break

    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(content_length),
        "Content-Type": content_type,
        **security_headers,
    }

    return StreamingResponse(iter_range(start, content_length), status_code=206, headers=headers)


# ─── Static Files & SPA Mounting ──────────────────────────────────────────────

app.include_router(settings_routes.router)
app.include_router(queue_routes.router)
app.include_router(media_routes.router)
app.include_router(recheck_routes.router)

static_dir = os.path.abspath("frontend")
if os.path.exists(static_dir):
    app.mount("/css", StaticFiles(directory=os.path.join(static_dir, "css")), name="css")
    app.mount("/js", StaticFiles(directory=os.path.join(static_dir, "js")), name="js")
    if os.path.isdir(os.path.join(static_dir, "news")):
        app.mount("/news", StaticFiles(directory=os.path.join(static_dir, "news")), name="news")
    if os.path.isdir(os.path.join(static_dir, "emoji")):
        app.mount("/emoji", StaticFiles(directory=os.path.join(static_dir, "emoji")), name="emoji")
    if os.path.isdir(os.path.join(static_dir, "fonts")):
        app.mount("/fonts", StaticFiles(directory=os.path.join(static_dir, "fonts")), name="fonts")

    @app.get("/favicon.svg", include_in_schema=False)
    @app.get("/favicon.ico", include_in_schema=False)
    def serve_favicon():
        return FileResponse(os.path.join(static_dir, "favicon.svg"), media_type="image/svg+xml",
                            headers={"Cache-Control": "max-age=86400"})

    @app.get("/")
    def serve_index():
        return FileResponse(os.path.join(static_dir, "index.html"))
