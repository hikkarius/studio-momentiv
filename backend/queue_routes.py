"""
queue_routes.py — the processing queue, free disk space and disk clean-up routes.
Split out of server.py; behaviour unchanged.
"""
from __future__ import annotations

import logging
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from ai_selector import forget_exhausted
from backend import activity, db, keep_awake, queue_runner, storage
from backend.lazy_server import server
from constants import resolve_filter_mode
from format_detect import normalize_filter
from languages import is_supported

log = logging.getLogger("shorts_core")
router = APIRouter()


class QueueAddRequest(BaseModel):
    urls: List[str] = Field(default_factory=list, max_length=50)
    project_ids: List[str] = Field(default_factory=list, max_length=50)
    clips_count: int = Field(default=0, ge=0, le=100)   # 0 = auto by video length
    filter_mode: str = "Viral Hooks"
    language: str = ""   # '' = the language from the settings
    stories: str = Field(default="", pattern=r"^(|on|off)$")  # «Довгі історії»: '' = the default from the settings
    framing: str = Field(default="", pattern=r"^(|auto|blur|stream)$")  # framing of vertical clips: '' = not chosen
    quality: str = Field(default="", pattern=r"^(|best|1080|720)$")     # source quality from a link: '' = the setting

    @field_validator("language")
    @classmethod
    def validate_language(cls, v: str) -> str:
        v = (v or "").strip().lower()
        if v and not is_supported(v):
            raise ValueError("Невідома мова відео.")
        return v

    @field_validator("filter_mode")
    @classmethod
    def validate_filter_mode(cls, v: str) -> str:
        return normalize_filter(v)


class QueueMoveRequest(BaseModel):
    direction: int = Field(ge=-1, le=1)


class StorageCleanupRequest(BaseModel):
    junk: bool = False
    clips: bool = False
    older_than_days: int = Field(default=0, ge=0, le=3650)
    project_ids: Optional[List[str]] = None


# ─── Processing queue ─────────────────────────────────────────────────────────

@router.get("/api/queue")
def get_queue():
    items = [queue_runner.public_item(i) for i in db.list_queue_items()]
    # clips of an earlier search: the card opens them while the new one is paused or after it failed
    found = db.candidate_clip_counts([i["project_id"] for i in items if i["project_id"]])
    for i in items:
        i["clips_found"] = found.get(i["project_id"], 0)
    active = any(i["status"] in db.QUEUE_ACTIVE or i["status"] in db.QUEUE_PENDING for i in items)
    paused = [i for i in items if i["status"] == "limit"]
    return {
        "items": items, "active": active, "disk": storage.disk_status(server.UPLOADS_DIR),
        # Gemini limit pause: when the queue goes on by itself, and whether it is the per-day limit
        "paused_until": db.queue_paused_until(),
        "limit_daily": bool(paused and paused[0].get("limit_daily")),
        # '' = Gemini limit, 'overload' = Google's servers were overloaded
        "limit_reason": (paused[0].get("limit_reason") or "") if paused else "",
        "keep_awake": keep_awake.is_active(),
        # what runs besides the queue (9:16 render, light copy, backup…): the line «Зараз: …»
        "activity": activity.snapshot(),
    }


@router.get("/api/disk")
def get_disk():
    """Free space for the home page notice and the check before sending files."""
    return {**storage.disk_status(server.UPLOADS_DIR), "reserve": storage.SPACE_RESERVE_BYTES}


@router.post("/api/queue")
def add_to_queue(payload: QueueAddRequest):
    """Adds links and/or already uploaded videos to the processing queue."""
    urls = [u.strip() for u in payload.urls if u and u.strip()]
    bad = [u for u in urls if not (u.startswith("http://") or u.startswith("https://"))]
    if bad:
        raise HTTPException(status_code=400, detail=f"Некоректне посилання: {bad[0][:120]}")
    if not urls and not payload.project_ids:
        raise HTTPException(status_code=400, detail="Додайте хоча б одне посилання або відео.")

    busy = {i["project_id"] for i in db.list_queue_items()
            if i["project_id"] and (i["status"] in db.QUEUE_PENDING or i["status"] in db.QUEUE_ACTIVE)}
    added = []
    for url in dict.fromkeys(urls):
        added.append(db.add_queue_item(queue_runner.new_item_id(), source_url=url, title=url,
                                       clips_count=payload.clips_count, filter_mode=payload.filter_mode,
                                       language=payload.language, stories=payload.stories,
                                       framing=payload.framing, quality=payload.quality))
    for pid in dict.fromkeys(payload.project_ids):
        server._validate_project_id(pid)
        proj = db.get_project(pid)
        if not proj:
            raise HTTPException(status_code=404, detail="Проєкт не знайдено.")
        if pid in busy:
            continue
        added.append(db.add_queue_item(queue_runner.new_item_id(), project_id=pid, title=proj.get("title") or pid,
                                       clips_count=payload.clips_count, filter_mode=payload.filter_mode,
                                       language=payload.language, stories=payload.stories,
                                       framing=payload.framing))
    queue_runner.notify()
    return {"added": added}


@router.delete("/api/queue/{item_id}")
def remove_from_queue(item_id: str):
    item = db.get_queue_item(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="У черзі такого немає.")
    if item["status"] in db.QUEUE_ACTIVE:
        raise HTTPException(status_code=409, detail="Це відео зараз обробляється: спершу натисни «Скасувати».")
    db.delete_queue_item(item_id)
    return {"status": "removed"}


@router.post("/api/queue/{item_id}/cancel")
def cancel_queue_item(item_id: str):
    """«Скасувати» on a card: a waiting video leaves the queue, a running one stops at its next
    progress report (seconds, or up to a minute on a slow graphics card) and can be started again."""
    item = db.get_queue_item(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="У черзі такого немає.")
    if item["status"] in db.QUEUE_PENDING:
        db.delete_queue_item(item_id)
        return {"status": "removed"}
    if not queue_runner.request_cancel(item_id):
        raise HTTPException(status_code=409, detail="Це відео вже не обробляється.")
    return {"status": "cancelling"}


@router.post("/api/queue/{item_id}/retry")
def retry_queue_item(item_id: str):
    item = db.get_queue_item(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="У черзі такого немає.")
    if item["status"] not in ("failed", "cancelled"):
        raise HTTPException(status_code=409, detail="Повторити можна лише те, що не вдалося або скасоване.")
    db.delete_queue_item(item_id)
    new = db.add_queue_item(queue_runner.new_item_id(), source_url=item["source_url"], project_id=item["project_id"],
                            title=item["title"], clips_count=item["clips_count"], filter_mode=item["filter_mode"],
                            language="",  # «Ще раз» uses the language set now, not the one of the failed try
                            stories=item.get("stories") or "", framing=item.get("framing") or "",
                            quality=item.get("quality") or "")
    forget_exhausted()
    queue_runner.notify()
    return {"item": new}


@router.post("/api/queue/{item_id}/resume")
def resume_queue_item(item_id: str):
    """«Спробувати зараз» on an item paused by the Gemini limit."""
    if not db.resume_queue_item_now(item_id):
        raise HTTPException(status_code=409, detail="Це відео не чекає ліміт Gemini.")
    forget_exhausted()  # the person asked to try, so ask Google and not our note
    queue_runner.notify()
    return {"item": db.get_queue_item(item_id)}


@router.post("/api/queue/{item_id}/move")
def move_queue_item(item_id: str, payload: QueueMoveRequest):
    if not db.move_queue_item(item_id, payload.direction):
        raise HTTPException(status_code=409, detail="Пересунути не вийшло.")
    return {"status": "moved"}


@router.post("/api/queue/clear-finished")
def clear_finished_queue():
    return {"removed": db.clear_finished_queue_items()}


# ─── Disk space ───────────────────────────────────────────────────────────────

@router.get("/api/storage")
def get_storage():
    return storage.scan(server.UPLOADS_DIR, server.OUTPUT_DIR)


@router.post("/api/storage/cleanup")
def cleanup_storage(payload: StorageCleanupRequest):
    if not payload.junk and not payload.clips:
        raise HTTPException(status_code=400, detail="Нічого не вибрано для прибирання.")
    for pid in payload.project_ids or []:
        server._validate_project_id(pid)
    result = storage.cleanup(server.UPLOADS_DIR, server.OUTPUT_DIR, junk=payload.junk, clips=payload.clips,
                             older_than_days=payload.older_than_days, project_ids=payload.project_ids)
    return {**result, "storage": storage.scan(server.UPLOADS_DIR, server.OUTPUT_DIR)}


@router.get("/api/storage/safe-cleanup")
def safe_cleanup_preview(days: int = Query(storage.SAFE_DEFAULT_DAYS, ge=1, le=3650)):
    """«Очистити непотрібне»: what would go and how much space it frees (deletes nothing)."""
    plan = storage.plan_safe_cleanup(server.UPLOADS_DIR, server.OUTPUT_DIR, days, busy=db.busy_project_ids())
    return storage.public_plan(plan)


class SafeCleanupRequest(BaseModel):
    days: int = Field(default=storage.SAFE_DEFAULT_DAYS, ge=1, le=3650)


@router.post("/api/storage/safe-cleanup")
def safe_cleanup_run(payload: SafeCleanupRequest):
    result = storage.safe_cleanup(server.UPLOADS_DIR, server.OUTPUT_DIR, payload.days, busy=db.busy_project_ids())
    return {**result, "storage": storage.scan(server.UPLOADS_DIR, server.OUTPUT_DIR)}


class RemoveSourcesRequest(BaseModel):
    project_ids: List[str] = Field(min_length=1, max_length=500)


@router.post("/api/storage/delete-finished")
def delete_finished_videos(payload: RemoveSourcesRequest):
    """«Видалити відео, з якими закінчив»: deletes whole finished projects, the same way as «Видалити відео»."""
    for pid in payload.project_ids:
        server._validate_project_id(pid)
    try:
        ids = storage.check_finished(server.UPLOADS_DIR, payload.project_ids, busy=db.busy_project_ids())
    except storage.NotRemovable as e:
        raise HTTPException(status_code=400, detail=str(e))
    before = storage.scan(server.UPLOADS_DIR, server.OUTPUT_DIR)
    sizes = {p["id"]: p["total_bytes"] for p in before["projects"]}
    for pid in ids:
        server._purge_project(pid)
        log.info(f"Видалено відео, з яким закінчили: {pid}")
    after = storage.scan(server.UPLOADS_DIR, server.OUTPUT_DIR)
    return {"deleted": len(ids), "freed_bytes": sum(sizes.get(pid, 0) for pid in ids), "storage": after}
