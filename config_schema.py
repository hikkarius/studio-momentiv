"""
config_schema.py — Pydantic schema validation for application configuration (R-4).
"""
from __future__ import annotations

from typing import List, Optional
from pydantic import BaseModel, Field, model_validator


class WhisperConfig(BaseModel):
    model: str = Field(default="small", min_length=1)
    language: str = Field(default="uk")
    device: str = Field(default="auto", pattern=r"^(auto|cpu|cuda)$")
    compute_type: str = Field(default="int8", pattern=r"^(int8|float16|float32)$")
    cpu_threads: int = Field(default=8, ge=1, le=64)
    faster_whisper: bool = True
    beam_size: int = Field(default=5, ge=1, le=10)
    batch_size: int = Field(default=8, ge=0, le=64)
    idle_unload_min: int = Field(default=10, ge=0, le=1440)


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
    parallel_windows: int = Field(default=3, ge=1, le=8)
    thinking_level: str = Field(default="minimal", pattern=r"^(|minimal|low|medium|high)$")
    max_rpm_per_model: int = Field(default=12, ge=0, le=1000)
    # «🧪 Експериментальний» search: auto = the strongest free model that answers (strong_models in order),
    # a model id = that model first (a few tries), fast = the candidate models like the classic search
    experimental_model: str = Field(default="auto", pattern=r"^(auto|fast|gemini-[a-z0-9.\-]+)$")
    strong_models: List[str] = Field(default_factory=lambda: ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash"])
    strong_thinking_level: str = Field(default="low", pattern=r"^(|minimal|low|medium|high)$")
    strong_timeout_sec: int = Field(default=480, ge=30, le=1800)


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
    default_search: str = Field(default="classic", pattern=r"^(classic|experimental)$")  # how AI looks for moments
    cleanup_days: int = Field(default=0, ge=0, le=3650)         # delete re-creatable clip files older than N days; 0 = never
    download_quality: str = Field(default="best", pattern=r"^(best|1080|720)$")  # quality of the source video downloaded from a link
    daily_backup: bool = True       # copy the database and transcripts to backups/ once a day, keep 7
    keep_awake: bool = True         # Windows: do not let the laptop sleep while the queue has work
    wait_for_limit: bool = True     # Gemini limit exhausted: pause the queue and resume, instead of failing
    find_stories: bool = True       # also look for 1–3 whole long stories (1–3 min) besides the short clips


class AppConfig(BaseModel):
    whisper: WhisperConfig = Field(default_factory=WhisperConfig)
    clips: ClipsConfig = Field(default_factory=ClipsConfig)
    gemini: GeminiConfig = Field(default_factory=GeminiConfig)
    cache: CacheConfig = Field(default_factory=CacheConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    studio: StudioConfig = Field(default_factory=StudioConfig)

