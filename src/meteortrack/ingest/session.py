from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass

from meteortrack.contracts import ResolvedStream, StreamConfig
from meteortrack.ingest.resolver import resolve_stream

logger = logging.getLogger(__name__)

STATES = ("RESOLVING", "OPENING", "STREAMING", "BACKOFF", "STOPPED")


@dataclass
class SessionState:
    state: str = "STOPPED"
    attempt: int = 0
    last_error: str | None = None
    last_resolved_at: float | None = None
    last_healthy_at: float | None = None


class ReconnectSession:
    def __init__(
        self,
        config: StreamConfig,
        *,
        on_state_change: Callable[[str, dict[str, object]], None] | None = None,
        backoff_initial_s: float = 2.0,
        backoff_max_s: float = 60.0,
        healthy_reset_s: float = 60.0,
    ) -> None:
        self.config = config
        self.state = SessionState()
        self.on_state_change = on_state_change
        self.backoff_initial_s = backoff_initial_s
        self.backoff_max_s = backoff_max_s
        self.healthy_reset_s = healthy_reset_s
        self._stop = False

    def stop(self) -> None:
        self._stop = True
        self._set_state("STOPPED")

    def should_stop(self) -> bool:
        return self._stop

    def _set_state(self, state: str, **extra: object) -> None:
        self.state.state = state
        if state == "STREAMING":
            self.state.last_healthy_at = time.monotonic()
        payload = {
            "state": state,
            "attempt": self.state.attempt,
            "last_error": self.state.last_error,
        }
        payload.update(extra)
        logger.info("ingest_state=%s attempt=%s", state, self.state.attempt)
        if self.on_state_change:
            try:
                self.on_state_change(state, payload)
            except Exception:
                logger.warning("on_state_change callback failed", exc_info=True)

    def resolve(self) -> ResolvedStream:
        self._set_state("RESOLVING")
        resolved = resolve_stream(self.config)
        self.state.last_resolved_at = time.monotonic()
        return resolved

    def mark_opening(self) -> None:
        self._set_state("OPENING")

    def mark_streaming(self) -> None:
        # reset backoff after healthy streaming window
        now = time.monotonic()
        if self.state.last_healthy_at and (now - self.state.last_healthy_at) >= 0:
            # when called repeatedly, only reset attempt once we have been healthy long enough
            pass
        self._set_state("STREAMING")

    def note_healthy(self) -> None:
        now = time.monotonic()
        last = self.state.last_healthy_at
        self.state.last_healthy_at = now
        if last is None or (now - last) >= self.healthy_reset_s:
            self.state.attempt = 0

    def backoff(self, error: Exception | str) -> bool:
        """Sleep with bounded exponential backoff. Returns False if stopped."""
        if self._stop:
            self._set_state("STOPPED")
            return False
        self.state.last_error = str(error)
        self.state.attempt += 1
        delay = min(
            self.backoff_max_s, self.backoff_initial_s * (2 ** max(0, self.state.attempt - 1))
        )
        delay = delay * (0.8 + random.random() * 0.4)  # jitter
        self._set_state("BACKOFF", delay_s=round(delay, 2))
        end = time.monotonic() + delay
        while time.monotonic() < end:
            if self._stop:
                self._set_state("STOPPED")
                return False
            time.sleep(min(0.25, end - time.monotonic()))
        return not self._stop

    def should_reconnect(self, *, is_live: bool, error: Exception | str | None = None) -> bool:
        if self._stop:
            return False
        if not self.config.reconnect:
            return False
        if not is_live and error is None:
            # clean EOF for non-live file
            return False
        return True
