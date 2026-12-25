"""
config_schema.py — Pydantic schema validation for application configuration (R-4).
"""
from __future__ import annotations

from typing import List, Optional
from pydantic import BaseModel, Field, model_validator


class WhisperConfig(BaseModel):
    model: str = Field(default="small", min_length=1)
    language: str = Field(default="auto")
    device: str = Field(default="auto", pattern=r"^(auto|cpu|cuda)$")
    compute_type: str = Field(default="int8", pattern=r"^(int8|float16|float32)$")
    cpu_threads: int = Field(default=8, ge=1, le=64)
    faster_whisper: bool = True
    beam_size: int = Field(default=5, ge=1, le=10)
    batch_size: int = Field(default=8, ge=0, le=64)
    idle_unload_min: int = Field(default=10, ge=0, le=1440)
    fix_with_gemini: bool = True  # Spanish: Gemini fixes misheard words and names after Whisper
    fix_names: str = ""           # known names, spelled as they must be (e.g. "Lizbeth, Tavo")


class ClipsConfig(BaseModel):
    interval_sec: int = Field(default=28, ge=5, le=3600)
    default_min_len: int = Field(default=15, ge=5, le=300)
    default_max_len: int = Field(default=60, ge=10, le=600)
    max_count: int = Field(default=100, ge=1, le=1000)
    max_overlap_sec: float = Field(default=2.0, ge=0, le=600)
    # «Довгі історії»: whole stories longer than a usual clip (Shorts and TikTok take up to 3 min)
    story_min_len: int = Field(default=60, ge=30, le=600)
    story_max_len: int = Field(default=180, ge=60, le=600)
    max_stories: int = Field(default=3, ge=1, le=10)
    # «Довші кліпи»: «Авто» asks ~1 clip per 40 s instead of 25 s (Gemini aims at ~30 s instead of ~20 s)
    longer_auto: bool = False
    # «Склеювати сусідні»: clips that follow each other within 2 s become one (up to default_max_len)
    merge_adjacent: bool = False

    @model_validator(mode="after")
    def validate_lengths(self) -> ClipsConfig:
        if self.default_min_len >= self.default_max_len:
            raise ValueError(
                f"default_min_len ({self.default_min_len}) must be strictly less than "
                f"default_max_len ({self.default_max_len})"
            )
        return self


class GeminiConfig(BaseModel):
    candidate_models: List[str] = Field(
        default_factory=lambda: [
            "gemini-3.1-flash-lite",
            "gemini-3.5-flash-lite",
        ],
        min_length=1,
    )
    # asked once only when every candidate answers «overloaded» (503); another family, so a busy Lite does not stop the search
    fallback_models: List[str] = Field(default_factory=lambda: ["gemini-3.6-flash"])
    rerank: bool = True
    # the re-ranking pass reads each clip's whole text and prefers whole thoughts (not only the opening)
    rerank_full_text: bool = False
    # with rerank_full_text the re-ranking call goes to these stronger models first (busy → next → usual ones)
    rerank_models: List[str] = Field(default_factory=lambda: ["gemini-4-hydrogen", "gemini-3.6-flash"])
    # interviews and podcasts: mark the clips that make no sense without the talk before them (start_check.py)
    check_start: bool = True
    # interviews and podcasts: a stronger model picks again where the 15 best clips start and end (bounds_refine.py)
    refine_bounds: bool = False
    bounds_models: List[str] = Field(default_factory=lambda: ["gemini-4-helium"])
    parallel_windows: int = Field(default=3, ge=1, le=8)
    thinking_level: str = Field(default="minimal", pattern=r"^(|minimal|low|medium|high)$")
    max_rpm_per_model: int = Field(default=12, ge=0, le=1000)


class CacheConfig(BaseModel):
    enabled: bool = True
    dir: str = Field(default=".transcript_cache", min_length=1)


class LoggingConfig(BaseModel):
    level: str = Field(default="INFO", pattern=r"^(DEBUG|INFO|WARNING|ERROR|CRITICAL)$")
    format: str = Field(default="text", pattern=r"^(text|json)$")
    file: Optional[str] = "shorts_automator.log"


class StudioConfig(BaseModel):
    """Studio defaults changed from the «Налаштування» screen."""
    default_clips: int = Field(default=0, ge=0, le=100)         # 0 = auto (by video length)
    default_filter: str = Field(default="Viral Hooks")
    cleanup_days: int = Field(default=0, ge=0, le=3650)         # delete re-creatable clip files older than N days; 0 = never
    download_quality: str = Field(default="1080", pattern=r"^(best|1080|720)$")  # quality of the source video downloaded from a link
    daily_backup: bool = True       # copy the database and transcripts to backups/ once a day, keep 7
    keep_awake: bool = True         # Windows: do not let the laptop sleep while the queue has work
    notify_done: bool = True        # Windows notification when the queue has finished (only from the studio's own window)
    wait_for_limit: bool = True     # Gemini limit exhausted: pause the queue and resume, instead of failing
    download_dir: str = ""          # where downloaded clips / ZIP / SRT are saved; "" = Downloads\Студія моментів
    download_ask_daily: bool = True   # on the first download of each day ask «Куди зберігати?» once
    download_asked_on: str = ""     # YYYY-MM-DD of the last such question
    ui_zoom: int = Field(default=100, ge=50, le=200)  # window zoom in %, like the browser Ctrl +/-
    auto_pauses: str = Field(default="dense", pattern=r"^(off|calm|normal|dense)$")  # new clips come with their pauses already cut (tempo as in pauses.TEMPOS); off = leave them
    prepare_clips: bool = True      # make the 9:16 of the clips «В роботі» in advance, while the author works on
    find_stories: bool = True       # also look for 1–3 whole long stories (1–3 min) besides the short clips


class AppConfig(BaseModel):
    whisper: WhisperConfig = Field(default_factory=WhisperConfig)
    clips: ClipsConfig = Field(default_factory=ClipsConfig)
    gemini: GeminiConfig = Field(default_factory=GeminiConfig)
    cache: CacheConfig = Field(default_factory=CacheConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    studio: StudioConfig = Field(default_factory=StudioConfig)

