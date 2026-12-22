"""
media_routes.py — «Музика» (built-in and own tracks) and the vertical look templates.
Split out of server.py; behaviour unchanged.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Dict, Literal

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator

import music
import vertical_render
from backend import db
from backend.lazy_server import server

router = APIRouter()


# ─── «Музика»: built-in tracks and the user's own (music.py) ──────────────────

@router.get("/api/music")
def list_music():
    return {"library": music.library(), "mine": music.mine(server._music_dir())}


@router.get("/api/music/file")
def get_music_file(id: str):
    """The track itself, for the preview player in the «Музика» tab."""
    path = music.resolve(id, server._music_dir())
    if not path:
        raise HTTPException(status_code=404, detail="Трек не знайдено.")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=3600"})


@router.post("/api/music/upload")
async def upload_music(file: UploadFile = File(...)):
    """Saves the user's own track (kept for all videos). Returns its id for opts.music.track."""
    ext = Path(file.filename or "").suffix.lower()
    if ext not in music.AUDIO_EXTS:
        raise HTTPException(status_code=400, detail="Потрібен звуковий файл: MP3, WAV, M4A, AAC, OGG або FLAC.")
    data = await file.read(music.MAX_UPLOAD + 1)
    if len(data) > music.MAX_UPLOAD:
        raise HTTPException(status_code=413, detail="Трек завеликий: до 40 МБ.")
    if len(data) < 1000:
        raise HTTPException(status_code=400, detail="Файл порожній.")
    stem = re.sub(r"[^\w .\-]", "", Path(file.filename or "track").stem).strip(" .")[:60] or "track"
    name = f"{hashlib.sha1(data).hexdigest()[:10]}_{stem}{ext}"
    d = server._music_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(data)
    return {"id": "up:" + name, "name": music.display_name(name)}


@router.delete("/api/music/{track_id:path}")
def delete_music(track_id: str):
    """Removes one of the user's own tracks (the built-in ones stay)."""
    if not track_id.startswith("up:"):
        raise HTTPException(status_code=400, detail="Вбудовані треки видалити не можна.")
    path = music.resolve(track_id, server._music_dir())
    if not path:
        raise HTTPException(status_code=404, detail="Трек не знайдено.")
    path.unlink()
    return {"mine": music.mine(server._music_dir())}


# ─── Vertical look templates ──────────────────────────────────────────────────

class TemplateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    opts: Dict[str, Any]

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v or any(ch in v for ch in '/\\?#%'):
            raise ValueError("Назва шаблону порожня або має символи / \\ ? # %.")
        return v


@router.get("/api/vertical-templates")
def get_vertical_templates():
    return {"templates": db.list_vertical_templates()}


@router.put("/api/vertical-templates")
def put_vertical_template(payload: TemplateRequest):
    """Saves the look (style, colours, title plate…) under a name; the same name overwrites."""
    db.save_vertical_template(payload.name, vertical_render.template_of(payload.opts))
    return {"templates": db.list_vertical_templates()}


@router.delete("/api/vertical-templates/{name}")
def remove_vertical_template(name: str):
    if not db.delete_vertical_template(name):
        raise HTTPException(status_code=404, detail="Шаблон не знайдено.")
    return {"templates": db.list_vertical_templates()}


class CopyTemplateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    move: bool = False  # True = rename (the old name goes away)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v or any(ch in v for ch in '/\\?#%'):
            raise ValueError("Назва шаблону порожня або має символи / \\ ? # %.")
        return v


@router.post("/api/vertical-templates/{name}/copy")
def copy_vertical_template(name: str, payload: CopyTemplateRequest):
    """Duplicates a template under a new name (or renames it with move=true), keeping its stored look as it is."""
    tpl = next((t for t in db.list_vertical_templates() if t["name"] == name), None)
    if not tpl:
        raise HTTPException(status_code=404, detail="Шаблон не знайдено.")
    if payload.name != name:
        db.save_vertical_template(payload.name, tpl["opts"])
        if payload.move:
            db.delete_vertical_template(name)
    return {"templates": db.list_vertical_templates()}


# ─── «Швидко»: the user's own look in place of a ready one ────────────────────

QuickMode = Literal["auto", "blur", "stream"]
QuickSlot = Literal["talk", "standup", "low", "classic", "duo", "stream", "clean"]  # the ids in frontend/js/vx/quick.js


class QuickLookRequest(BaseModel):
    opts: Dict[str, Any]


@router.get("/api/quick-looks")
def get_quick_looks():
    return {"looks": db.list_quick_looks()}


@router.put("/api/quick-looks/{mode}/{slot}")
def put_quick_look(mode: QuickMode, slot: QuickSlot, payload: QuickLookRequest):
    """Keeps the look of a clip; its framing, music, word edits and title text stay out of it."""
    look = {k: v for k, v in vertical_render.template_of(payload.opts).items() if k not in ("frame", "mode", "music")}
    db.save_quick_look(mode, slot, look)
    return get_quick_looks()


@router.delete("/api/quick-looks/{mode}/{slot}")
def remove_quick_look(mode: QuickMode, slot: QuickSlot):
    db.delete_quick_look(mode, slot)
    return get_quick_looks()
