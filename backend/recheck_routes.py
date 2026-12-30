"""recheck_routes.py — /api routes of step 3 «Доперевірка» (the work is in recheck.py)."""
from __future__ import annotations

import os
from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import pauses
from ai_selector import forget_exhausted
from backend import db, recheck
from backend.lazy_server import server
from transcription import load_transcript_cache

router = APIRouter()
MIN_LEN, MAX_LEN = 3.0, 240.0


def _project(project_id: str) -> Dict[str, Any]:
    server._validate_project_id(project_id)
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Проєкт не знайдено.")
    return proj


def _found(find: Any) -> Dict[str, Any]:
    if not find:
        raise HTTPException(status_code=404, detail="Знахідку не знайдено.")
    return find


@router.get("/api/projects/{project_id}/recheck")
def get_recheck(project_id: str):
    """Finds that wait for an answer and how the last search went (job = null: never searched)."""
    _project(project_id)
    job = recheck.last_job(project_id)
    return {
        "finds": recheck.waiting_finds(project_id),
        "job": {k: job[k] for k in ("id", "status", "progress", "message", "error", "updated_at")} if job else None,
    }


@router.post("/api/projects/{project_id}/recheck")
def start_recheck(project_id: str):
    proj = _project(project_id)
    if proj.get("status") == "analyzing":
        raise HTTPException(status_code=409, detail="Відео ще аналізується. Доперевірка запрацює, щойно кліпи будуть готові.")
    forget_exhausted()  # the person asked to try, so ask Google and not our note
    job = recheck.start(project_id)
    return {"job_id": job["id"], "status": job["status"]}


@router.delete("/api/projects/{project_id}/recheck")
def cancel_recheck(project_id: str):
    _project(project_id)
    return {"cancelled": recheck.cancel(project_id)}


class BoundsRequest(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)


@router.put("/api/projects/{project_id}/recheck/{find_id}")
def move_find(project_id: str, find_id: int, payload: BoundsRequest):
    proj = _project(project_id)
    end = min(payload.end, float(proj.get("duration") or payload.end))
    if not MIN_LEN <= end - payload.start <= MAX_LEN:
        raise HTTPException(status_code=400, detail=f"Момент має тривати від {MIN_LEN:.0f} до {MAX_LEN:.0f} с.")
    return {"find": _found(recheck.set_bounds(project_id, find_id, payload.start, end))}


@router.post("/api/projects/{project_id}/recheck/{find_id}/take")
def take_find(project_id: str, find_id: int):
    """«В роботі»: the find becomes an ordinary clip."""
    _project(project_id)
    return {"find": _found(recheck.take(project_id, find_id))}


@router.post("/api/projects/{project_id}/recheck/{find_id}/drop")
def drop_find(project_id: str, find_id: int):
    _project(project_id)
    return {"find": _found(recheck.drop(project_id, find_id))}


@router.post("/api/projects/{project_id}/recheck/{find_id}/undo")
def undo_find(project_id: str, find_id: int):
    _project(project_id)
    find, undone = recheck.undo(project_id, find_id)
    _found(find)
    if not undone:
        raise HTTPException(status_code=409, detail="Цей кліп уже змінено на кроці 1 або 2, тож він лишається в роботі.")
    return {"find": find}


@router.get("/api/projects/{project_id}/recheck/{find_id}/words")
def find_words(project_id: str, find_id: int, lo: float = Query(ge=0), hi: float = Query(ge=0)):
    """The words said around a find."""
    proj = _project(project_id)
    _found(recheck.get_find(project_id, find_id))
    cached = load_transcript_cache(proj["source_path"], any_model=True)
    hi = min(hi, lo + 600.0)
    return {"words": [
        {"start": round(float(w["start"]), 2), "end": round(float(w["end"]), 2), "word": str(w.get("word", "")).strip()}
        for w in (cached[1] if cached else []) if lo <= float(w.get("start", -1)) <= hi]}


@router.get("/api/projects/{project_id}/recheck/{find_id}/levels")
def find_levels(project_id: str, find_id: int, lo: float = Query(ge=0), hi: float = Query(ge=0)):
    """Loudness around a find, for the wave under the video."""
    proj = _project(project_id)
    _found(recheck.get_find(project_id, find_id))
    lo = round(lo, 2)
    hi = round(min(float(proj.get("duration") or hi), hi, lo + 600.0), 2)
    return {"start": lo, "rate": pauses.LEVEL_RATE, "db": server._levels(project_id, proj, lo, hi) if hi > lo else []}


@router.get("/api/projects/{project_id}/recheck/{find_id}/thumbnail")
def find_thumbnail(project_id: str, find_id: int):
    proj = _project(project_id)
    find = _found(recheck.get_find(project_id, find_id))
    start, end = float(find["start_sec"]), float(find["end_sec"])
    path = server._safe_project_output_dir(project_id) / "clip_thumbs" / f"find_{int(find_id)}_{round(start * 10)}.jpg"
    if not path.exists() and os.path.exists(proj.get("source_path") or ""):
        server.generate_video_thumbnail(proj["source_path"], str(path), at_sec=start + min(2.0, (end - start) / 3))
    if not path.exists():
        raise HTTPException(status_code=404, detail="Прев'ю недоступне.")
    return FileResponse(str(path), media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})
