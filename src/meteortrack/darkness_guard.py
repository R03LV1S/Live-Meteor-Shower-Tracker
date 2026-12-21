from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from meteortrack.astronomy import is_astronomically_dark
from meteortrack.contracts import StreamConfig


class DarknessGuard:
    """Pause a running stream outside astronomical darkness and resume at dusk.

    It only acts when auto-pause is enabled with a saved location, and only
    resumes a stream it paused itself - a manual Stop always wins.
    """

    def __init__(
        self,
        *,
        supervisor: Callable[[], Any],
        settings: Callable[[], dict[str, Any]],
        now: Callable[[], datetime] | None = None,
        sky: Callable[[], dict[str, Any]] | None = None,
        cloud_retry_s: float = 900.0,
    ) -> None:
        self._supervisor = supervisor
        self._settings = settings
        self._now = now or (lambda: datetime.now(UTC))
        self._sky = sky
        self._cloud_retry_s = float(cloud_retry_s)
        self._paused_config: StreamConfig | None = None
        self._paused_by_guard = False
        self._paused_at: datetime | None = None
        self._cloudy_ticks = 0

    def _reset(self) -> None:
        self._paused_by_guard = False
        self._paused_config = None
        self._paused_at = None
        self._cloudy_ticks = 0

    def user_started(self) -> None:
        self._reset()

    def user_stopped(self) -> None:
        self._reset()

    def tick(self) -> str | None:
        """Run one check. Returns 'paused', 'resumed', or None."""
        settings = self._settings() or {}
        lat, lon = settings.get("latitude"), settings.get("longitude")
        if not settings.get("auto_pause") or lat is None or lon is None:
            self._reset()
            return None
        sup = self._supervisor()
        if sup is None:
            return None
        status = sup.status()
        running = bool(status.get("running"))
        now = self._now()
        dark = is_astronomically_dark(now, float(lat), float(lon))
        sky = self._sky() if self._sky is not None else {}
        cloudy = bool(settings.get("pause_on_clouds")) and str(sky.get("status") or "") == "cloudy"
        self._cloudy_ticks = self._cloudy_ticks + 1 if cloudy else 0
        cloud_hold = self._cloudy_ticks >= 3
        retry = (
            self._paused_by_guard
            and self._paused_at is not None
            and (now - self._paused_at).total_seconds() >= self._cloud_retry_s
        )
        should_run = dark and (not cloud_hold or retry)
        if not should_run and running and not self._paused_by_guard:
            cfg = status.get("config")
            self._paused_config = StreamConfig.model_validate(cfg) if cfg else None
            sup.stop()
            self._paused_by_guard = True
            self._paused_at = now
            return "paused"
        if should_run and self._paused_by_guard and not running:
            cfg = self._paused_config
            self._paused_by_guard = False
            self._paused_config = None
            self._paused_at = None
            self._cloudy_ticks = 0
            if cfg is not None:
                sup.start(cfg)
                return "resumed"
        return None
