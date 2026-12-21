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
    ) -> None:
        self._supervisor = supervisor
        self._settings = settings
        self._now = now or (lambda: datetime.now(UTC))
        self._paused_config: StreamConfig | None = None
        self._paused_by_guard = False

    def user_started(self) -> None:
        self._paused_by_guard = False
        self._paused_config = None

    def user_stopped(self) -> None:
        self._paused_by_guard = False
        self._paused_config = None

    def tick(self) -> str | None:
        """Run one check. Returns 'paused', 'resumed', or None."""
        settings = self._settings() or {}
        lat, lon = settings.get("latitude"), settings.get("longitude")
        if not settings.get("auto_pause") or lat is None or lon is None:
            self._paused_by_guard = False
            self._paused_config = None
            return None
        sup = self._supervisor()
        if sup is None:
            return None
        status = sup.status()
        running = bool(status.get("running"))
        dark = is_astronomically_dark(self._now(), float(lat), float(lon))
        if not dark and running and not self._paused_by_guard:
            cfg = status.get("config")
            self._paused_config = StreamConfig.model_validate(cfg) if cfg else None
            sup.stop()
            self._paused_by_guard = True
            return "paused"
        if dark and self._paused_by_guard and not running:
            cfg = self._paused_config
            self._paused_by_guard = False
            self._paused_config = None
            if cfg is not None:
                sup.start(cfg)
                return "resumed"
        return None
