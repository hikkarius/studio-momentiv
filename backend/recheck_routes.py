"""recheck_routes.py — /api routes of step 3 «Доперевірка» (the work is in recheck.py)."""
from __future__ import annotations

import os
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import pauses
import translation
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


class TranslateRequest(BaseModel):
    find_id: Optional[int] = None   # None = titles of all finds, else the text of this find


@router.post("/api/projects/{project_id}/recheck/translate")
def translate_finds(project_id: str, payload: TranslateRequest):
    """Ukrainian hint for the finds of a foreign-language video (title and spoken lines)."""
    proj = _project(project_id)
    lang, segments = server._project_lang(proj)
    if not translation.is_foreign(lang):
        raise HTTPException(status_code=400, detail="Відео вже українською, перекладати нічого.")
    try:
        recheck.translate(project_id, lang, segments, payload.find_id)
    except translation.TranslationError as e:
        raise HTTPException(status_code=503, detail=str(e))
    return {"finds": recheck.waiting_finds(project_id)}


def _hand_over_translation(project_id: str, find: Dict[str, Any], taken: bool) -> None:
    """The clip made of a find comes to step 1 with its translation; a clip taken back leaves none behind."""
    key, uk = str(find["clip_index"]), find.get("uk")
    saved = server._read_translation(project_id)
    if not (taken and uk) and not any(key in saved[k] for k in ("titles", "clips", "src")):
        return
    for k in ("titles", "clips", "src"):
        saved[k].pop(key, None)
    if taken and uk:
        if uk.get("title"):
            saved["titles"][key], saved["src"][key] = uk["title"], find.get("title")
        saved["clips"][key] = [ln for ln in uk.get("lines") or [] if ln["end"] > find["start_sec"] and ln["start"] < find["end_sec"]]
    server._write_translation(project_id, saved)


class TakeRequest(BaseModel):
    status: str = Field(default="keep", pattern=r"^(|keep|done)$")   # '' = «Нове»: opened on step 1 and not decided yet


@router.post("/api/projects/{project_id}/recheck/{find_id}/take")
def take_find(project_id: str, find_id: int, payload: Optional[TakeRequest] = None):
    """The find becomes an ordinary clip: «В роботі», «Виконано» or «Нове»."""
    _project(project_id)
    find = _found(recheck.take(project_id, find_id, payload.status if payload else "keep"))
    _hand_over_translation(project_id, find, True)
    return {"find": find}


@router.post("/api/projects/{project_id}/recheck/{find_id}/drop")
def drop_find(project_id: str, find_id: int):
    _project(project_id)
    return {"find": _found(recheck.drop(project_id, find_id))}


@router.post("/api/projects/{project_id}/recheck/{find_id}/undo")
def undo_find(project_id: str, find_id: int):
    _project(project_id)
    was = _found(recheck.get_find(project_id, find_id))
    find, undone = recheck.undo(project_id, find_id)
    if not undone:
        raise HTTPException(status_code=409, detail="Цей кліп уже змінено на кроці 1 або 2, тож він лишається серед кліпів.")
    if was["clip_index"] is not None:
        _hand_over_translation(project_id, was, False)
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
