"""
settings_routes.py — /api/settings, download folder, Gemini key and models, support report,
app info / self-update and database backups. Split out of server.py; behaviour unchanged.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from backend import app_update, backup, choice_archive, db, downloads, support_report, ui_zoom
from languages import is_supported, language_choices

log = logging.getLogger("shorts_core")
router = APIRouter()

# ─── Settings ─────────────────────────────────────────────────────────────────

WHISPER_MODEL_CHOICES = [
    {"value": "large-v3-turbo", "label": "Найкраща (large-v3-turbo) — рекомендовано"},
    {"value": "large-v3", "label": "Дуже точна, повільніша (large-v3)"},
    {"value": "medium", "label": "Середня (medium)"},
    {"value": "small", "label": "Швидка, менш точна (small)"},
]
LANGUAGE_CHOICES = language_choices()
FILTER_CHOICES = [
    {"value": "Auto", "label": "🪄 Авто (за відео)"},
    {"value": "Viral Hooks", "label": "🔥 Вірусні гачки"},
    {"value": "Actionable Advice", "label": "💡 Експертні поради"},
    {"value": "Storytelling", "label": "🎭 Емоційні історії"},
    {"value": "Comedy", "label": "🎤 Стендап і гумор"},
    {"value": "Show Round", "label": "🎬 Раунд шоу"},
    {"value": "Exposure", "label": "🕵️ Викриття"},
]
# Only these settings can be changed from the browser
_EDITABLE_SETTINGS = {
    "whisper": {"model", "language"},
    "clips": {"default_min_len", "default_max_len", "max_overlap_sec", "longer_auto", "merge_adjacent"},
    "gemini": {"rerank", "rerank_full_text", "refine_bounds"},
    "studio": {"default_clips", "default_filter", "cleanup_days", "daily_backup", "keep_awake", "notify_done",
               "wait_for_limit", "find_stories", "prepare_clips", "auto_pauses", "download_dir", "download_ask_daily", "download_asked_on", "download_quality", "ui_zoom"},
}


def _settings_view() -> Dict[str, Any]:
    from config_loader import app_config, ensure_gemini_api_key

    key = ensure_gemini_api_key() or ""
    cfg = app_config.model_dump()
    return {
        "values": {sec: {k: cfg[sec][k] for k in keys} for sec, keys in _EDITABLE_SETTINGS.items()},
        "gemini_key": {"set": bool(key), "hint": ("…" + key[-4:]) if len(key) >= 8 else ""},
        "choices": {"whisper_model": WHISPER_MODEL_CHOICES, "language": LANGUAGE_CHOICES, "filter": FILTER_CHOICES},
    }


@router.get("/api/settings")
def get_settings():
    return _settings_view()


@router.post("/api/settings")
def update_settings(payload: Dict[str, Any]):
    """Saves a partial change: {"clips": {"default_max_len": 45}, "gemini_api_key": "..."}."""
    from config_loader import app_config, save_gemini_api_key, save_user_settings
    from state import app_state

    patch: Dict[str, Any] = {}
    for sec, fields in payload.items():
        if sec == "gemini_api_key":
            continue
        if sec not in _EDITABLE_SETTINGS or not isinstance(fields, dict):
            raise HTTPException(status_code=400, detail=f"Невідоме налаштування: {sec}")
        for k, v in fields.items():
            if k not in _EDITABLE_SETTINGS[sec]:
                raise HTTPException(status_code=400, detail=f"Невідоме налаштування: {sec}.{k}")
        patch[sec] = fields
    if "studio" in patch and "default_filter" in patch["studio"]:
        if patch["studio"]["default_filter"] not in {c["value"] for c in FILTER_CHOICES}:
            raise HTTPException(status_code=400, detail="Невідомий стиль пошуку.")
    if "studio" in patch and "download_dir" in patch["studio"]:
        try:
            patch["studio"]["download_dir"] = downloads.validate_dir(str(patch["studio"]["download_dir"]))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    if "studio" in patch and "download_asked_on" in patch["studio"]:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}|", str(patch["studio"]["download_asked_on"])):
            raise HTTPException(status_code=400, detail="Невірна дата.")
    if "whisper" in patch and "language" in patch["whisper"]:
        if not is_supported(str(patch["whisper"]["language"])):
            raise HTTPException(status_code=400, detail="Невідома мова відео.")

    old_model = app_config.whisper.model
    if patch:
        try:
            save_user_settings(patch)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=_friendly_settings_error(str(e)))
    if app_config.whisper.model != old_model:
        app_state.reset_whisper()

    key = payload.get("gemini_api_key")
    if isinstance(key, str) and key.strip():
        if len(key.strip()) < 20 or any(c.isspace() for c in key.strip()):
            raise HTTPException(status_code=400, detail="Це не схоже на ключ Gemini (має бути довгий рядок без пробілів).")
        save_gemini_api_key(key)
    return _settings_view()


# ─── Download folder ──────────────────────────────────────────────────────────

class _DownloadSave(BaseModel):
    url: str


class _DownloadPath(BaseModel):
    path: str


@router.get("/api/downloads/info")
def downloads_info():
    from config_loader import app_config

    return {
        "folder": str(downloads.current_dir()),
        "is_default": not (app_config.studio.download_dir or "").strip(),
        "default_folder": str(downloads.default_dir()),
        "ask_daily": bool(app_config.studio.download_ask_daily),
        "asked_on": app_config.studio.download_asked_on,
    }


@router.get("/api/ui-zoom")
def ui_zoom_info():
    """available=false in a plain browser: it has its own Ctrl +/- zoom."""
    from config_loader import app_config

    return {"available": ui_zoom.available(), "percent": int(app_config.studio.ui_zoom)}


class _UiZoom(BaseModel):
    percent: int


@router.post("/api/ui-zoom")
def ui_zoom_apply(payload: _UiZoom):
    """Applies the zoom to the studio window (the page saves the value itself through /api/settings)."""
    if not ui_zoom.available():
        raise HTTPException(status_code=501, detail="Масштаб у браузері змінюється клавішами Ctrl і +/−.")
    return {"percent": ui_zoom.apply(payload.percent)}


@router.post("/api/downloads/pick-folder")
def downloads_pick_folder():
    """The native «choose a folder» window. Only returns the choice: the page saves it through /api/settings."""
    try:
        chosen = downloads.pick_folder(downloads.current_dir())
    except RuntimeError as e:
        raise HTTPException(status_code=501, detail=str(e))
    return {"folder": chosen}


@router.post("/api/downloads/save")
def downloads_save(payload: _DownloadSave, request: Request):
    """Saves a studio file (a link starting with /api/) into the download folder without asking."""
    import urllib.error

    root = downloads.current_dir()
    pid = downloads.project_id_of(payload.url)
    project = db.get_project(pid) if pid else None
    is_test = downloads.is_test_title((project or {}).get("title", ""))
    folder = downloads.target_folder(root, is_test)
    try:
        downloads.purge_temp(root)
    except Exception as e:  # cleaning must never stop a download
        log.warning("Temporary downloads cleanup failed: %s", e)
    try:
        target = downloads.save_from_studio(request.headers.get("host", ""), payload.url, folder)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode("utf-8")).get("detail")
        except Exception:
            detail = None
        raise HTTPException(status_code=e.code if e.code >= 400 else 502,
                            detail=detail if isinstance(detail, str) else "Студія не змогла підготувати файл.")
    except OSError as e:
        log.warning("Saving a download failed: %s", e)
        raise HTTPException(status_code=500, detail="Не вдалося зберегти файл у папку завантажень. Перевірте, що вона існує й є вільне місце.")
    return {"name": target.name, "path": str(target), "folder": str(target.parent)}


@router.post("/api/downloads/reveal")
def downloads_reveal(payload: _DownloadPath):
    """«Відкрити папку»: Explorer with the file selected. Only files inside the download folder."""
    target = Path(payload.path).resolve()
    if not target.is_relative_to(downloads.current_dir().resolve()):
        raise HTTPException(status_code=400, detail="Це не файл із папки завантажень.")
    try:
        downloads.reveal(target)
    except RuntimeError as e:
        raise HTTPException(status_code=501, detail=str(e))
    return {"status": "opened"}


class _KeyCheck(BaseModel):
    key: str
    save: bool = True


@router.get("/api/gemini/models")
def gemini_models_last():
    """The last «Перевірити зараз» result (null before the first check)."""
    from backend.gemini_models import last_check

    return {"check": last_check()}


@router.post("/api/gemini/models/check")
def gemini_models_check():
    """One tiny request to each model the studio may use: which ones this key can use right now."""
    from backend.gemini_models import check_models
    from config_loader import ensure_gemini_api_key

    if not (ensure_gemini_api_key() or "").strip():
        raise HTTPException(status_code=400, detail="Спершу додай ключ Gemini.")
    return {"check": check_models()}


@router.post("/api/settings/check-saved-key")
def check_saved_key():
    """«Налаштування»: asks Google whether the key saved in .env still works (free, no clips used)."""
    from config_loader import ensure_gemini_api_key

    key = (ensure_gemini_api_key() or "").strip()
    if not key:
        return {"ok": False, "message": "Ключа Gemini немає.", "settings": _settings_view()}
    return {**app_update.check_gemini_key(key), "settings": _settings_view()}


@router.post("/api/settings/check-key")
def check_key(payload: _KeyCheck):
    """First-run screen: really asks Google whether the key works, and saves it if it does."""
    from config_loader import save_gemini_api_key

    key = payload.key.strip()
    if len(key) < 20 or any(c.isspace() for c in key):
        raise HTTPException(status_code=400, detail="Це не схоже на ключ Gemini (має бути довгий рядок без пробілів).")
    result = app_update.check_gemini_key(key)
    if result["ok"] and payload.save:
        save_gemini_api_key(key)
    return {**result, "settings": _settings_view()}


def _log_file_path() -> Path:
    for h in logging.getLogger("shorts_core").handlers + logging.getLogger().handlers:
        name = getattr(h, "baseFilename", None)
        if name:
            return Path(name)
    return Path(os.environ.get("SHORTS_LOG_FILE") or (Path(__file__).resolve().parent.parent / "shorts_automator.log"))


@router.get("/api/support-report")
def get_support_report():
    """«Зібрати звіт про проблему»: a ZIP with version, system, settings, recent errors and logs, key removed."""
    from backend import server  # late import: server includes this router

    info: Dict[str, Any] = {}
    try:
        info["версія"] = app_update.app_info()
    except Exception as e:
        info["версія"] = f"помилка: {e}"
    try:
        info["відеокарта"] = server.get_health()
    except Exception as e:
        info["відеокарта"] = f"помилка: {e}"
    try:
        view = _settings_view()
        info["налаштування"] = {"values": view["values"], "ключ Gemini збережено": view["gemini_key"]["set"]}
    except Exception as e:
        info["налаштування"] = f"помилка: {e}"
    try:
        items = db.list_queue_items()[:15]
        info["черга (останні)"] = [
            {k: it.get(k) for k in ("title", "source_url", "status", "message", "error")} for it in items
        ]
    except Exception as e:
        info["черга (останні)"] = f"помилка: {e}"
    try:
        du = shutil.disk_usage(str(server.OUTPUT_DIR if Path(server.OUTPUT_DIR).exists() else "."))
        info["диск"] = {"вільно ГБ": round(du.free / 1e9, 1), "усього ГБ": round(du.total / 1e9, 1)}
    except Exception as e:
        info["диск"] = f"помилка: {e}"

    choices = None
    try:
        with db.get_db() as conn:
            choices = choice_archive.numbers(conn)
    except Exception as e:
        info["вибір кліпів"] = f"помилка: {e}"

    data = support_report.build_report(info, _log_file_path(), choices)
    name = f"studio-report-{datetime.now().strftime('%Y%m%d-%H%M')}.zip"
    return StreamingResponse(
        iter([data]),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.get("/api/app-info")
def get_app_info(refresh: bool = False):
    return app_update.app_info(force=refresh)


@router.post("/api/update")
def start_self_update():
    info = app_update.app_info()
    if info["dev_checkout"]:
        raise HTTPException(status_code=400, detail="Це робоча копія з git: оновлюй її через git pull.")
    if not info["can_self_update"]:
        raise HTTPException(status_code=400, detail="Оновлення з кнопки працює тільки у версії, встановленій інсталятором на Windows.")
    app_update.start_update()
    app_update.exit_soon(1.5)
    return {"ok": True, "message": "Студія закривається і оновлюється. Вона відкриється сама за кілька хвилин."}


# ─── Backups («Налаштування → Надійність») ───────────────────────────────────

@router.get("/api/backups")
def get_backups():
    items = backup.list_backups()
    return {"items": items, "keep": backup.KEEP, "total_size": sum(b["size"] for b in items)}


@router.post("/api/backups")
def make_backup():
    try:
        return {"item": backup.create_backup("manual")}
    except Exception as e:
        log.exception(f"Копія бази не вдалася: {e}")
        raise HTTPException(status_code=500, detail=f"Не вдалося зробити копію: {e}")


@router.post("/api/backups/{name}/restore")
def restore_backup(name: str):
    try:
        return backup.restore_backup(name)
    except backup.BackupError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.post("/api/settings/reset")
def reset_settings():
    from config_loader import app_config, reset_user_settings
    from state import app_state

    old_model = app_config.whisper.model
    reset_user_settings()
    if app_config.whisper.model != old_model:
        app_state.reset_whisper()
    return _settings_view()


def _friendly_settings_error(err: str) -> str:
    if "default_min_len" in err and "strictly less" in err:
        return "Мінімальна довжина кліпу має бути меншою за максимальну."
    if "greater than or equal" in err or "less than or equal" in err:
        return "Одне зі значень виходить за дозволені межі."
    return f"Налаштування не збережено: {err[:200]}"
