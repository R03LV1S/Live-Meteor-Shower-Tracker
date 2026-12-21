from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


def utc_now() -> datetime:
    return datetime.now(UTC)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StreamConfig(StrictModel):
    source_type: Literal["file", "network", "platform", "device"]
    source: str
    headers: dict[str, str] = Field(default_factory=dict)
    quality: str = "720p,1080p,best"
    reconnect: bool = True
    mask_path: str | None = None
    config_path: str = "vendor/MetDetPy/config/m3det_normal.json"
    provider: str = "default"
    live_mode: bool = True
    # Device capture options (used when source_type == "device")
    device_format: str | None = None  # e.g. dshow / avfoundation / v4l2
    device_options: dict[str, str] = Field(default_factory=dict)
    # Network/stream options
    read_timeout_us: int = 15_000_000
    connect_timeout_us: int = 10_000_000
    # Optional browser-cookie auth for platform resolvers (e.g. YouTube "not a bot" checks).
    # Browser-agnostic: any browser name yt-dlp supports (chrome, firefox, edge, brave,
    # chromium, opera, opera_gx, vivaldi, safari, whales, ...), or a Netscape cookies.txt path.
    # Values are never logged or persisted; passed straight to the resolver in-memory only.
    cookies_from_browser: str | None = None
    cookies_file: str | None = None
    # Processing
    confidence_threshold: float = 0.5
    cooldown_seconds: float = 2.0
    # Clip quality tier. "low" = working-resolution clips (cheap, for verifying
    # counts); "2k"/"4k" = source-resolution frames capped at 1440p/2160p
    # (never upscaled) for highlight editing. Higher tiers cost more disk/CPU.
    clip_quality: Literal["low", "2k", "4k"] = "low"
    # Save raw frames around each detection as FITS (astrometry/photometry).
    save_fits: bool = False
    # Align each frame to the previous one before detection (translation-only).
    stabilize: bool = False
    # Derived from the camera calibration; enables degrees in event physics.
    plate_scale_px_per_deg: float | None = None
    # Camera motion guard: suppresses false "meteors" while the camera itself
    # moves (pan/tilt/zoom/shake turn every star into an apparent streak).
    camera_motion_guard: bool = True
    camera_motion_shift_px: float = 6.0


class ResolvedStream(StrictModel):
    original_source: str
    playable_url: str
    headers: dict[str, str] = Field(default_factory=dict)
    resolver_used: Literal["direct", "streamlink", "yt_dlp", "device"]
    resolved_at_utc: datetime = Field(default_factory=utc_now)
    is_live: bool = True
    format: str | None = None  # ffmpeg format override for devices (dshow/avfoundation/v4l2)
    options: dict[str, str] = Field(default_factory=dict)


class NormalizedRect(StrictModel):
    """Exclusion rectangle in normalized [0.0, 1.0] coordinates."""

    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    w: float = Field(ge=0.0, le=1.0)
    h: float = Field(ge=0.0, le=1.0)


class MaskConfig(StrictModel):
    schema_version: Literal["1"] = "1"
    base_width: int | None = None
    base_height: int | None = None
    exclusion_rects: list[NormalizedRect] = Field(default_factory=list)
    # Convention: white=keep (255), black=exclude (0) in exported PNG.
    convention: Literal["white_keep_black_exclude"] = "white_keep_black_exclude"


class MaskArtifact(StrictModel):
    canonical_json_path: str | None = None
    derived_mask_png_path: str | None = None
    effective_area_ratio: float = 1.0
    width: int | None = None
    height: int | None = None


class MeteorEvent(StrictModel):
    event_id: str
    occurred_at_utc: datetime = Field(default_factory=utc_now)
    t_ms: int | None = None
    frame_index: int | None = None
    confidence: float = Field(ge=0.0)
    bbox_or_line: list[int] | list[list[int]] | None = None
    track_id: str | None = None
    source: str
    snapshot_path: str | None = None
    clip_path: str | None = None
    status: Literal["detected", "confirmed", "rejected"] = "detected"
    dedup_key: str | None = None
    category: str | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class CounterState(StrictModel):
    base_offset: int = 0
    auto_confirmed_count: int = 0
    manual_delta: int = 0
    display_count: int = 0
    counting_mode: Literal["auto_with_undo", "confirm_required"] = "auto_with_undo"
    format_template: str = "Meteor#{count}"
    updated_at_utc: datetime = Field(default_factory=utc_now)

    def recompute_display(self) -> CounterState:
        self.display_count = self.base_offset + self.auto_confirmed_count + self.manual_delta
        self.updated_at_utc = utc_now()
        return self


class ProviderStatus(StrictModel):
    requested: str = "default"
    selected: str = "cpu"
    available: list[str] = Field(default_factory=list)
    fallback_reason: str | None = None
    onnxruntime_version: str | None = None


class HealthStatus(StrictModel):
    status: Literal["ok", "degraded", "error"] = "ok"
    ingest_state: str = "STOPPED"
    provider: ProviderStatus = Field(default_factory=ProviderStatus)
    source: str | None = None
    last_error: str | None = None
    last_event_at_utc: datetime | None = None
    uptime_s: float = 0.0


class WSEnvelope(StrictModel):
    type: Literal[
        "hello", "meteor_event", "counter_state", "overlay_style", "stats", "health", "heartbeat"
    ]
    payload: dict[str, Any] = Field(default_factory=dict)
    ts_utc: datetime = Field(default_factory=utc_now)
