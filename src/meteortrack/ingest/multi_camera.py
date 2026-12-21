from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from meteortrack.contracts import HealthStatus, StreamConfig


@dataclass
class CameraSource:
    source_id: str
    supervisor: Any
    run: tuple[str, str]
    config: StreamConfig
    health: HealthStatus = field(default_factory=HealthStatus)
    error: str | None = None


class MultiCameraManager:
    """Runs extra camera streams beside the main one.

    Every source gets its own history run folder and its own supervisor, but
    they share the event store, so the global counter and detection map merge
    all cameras. Per-source counts are derived from each run's events.
    """

    def __init__(
        self,
        *,
        store: Any,
        supervisor_factory: Callable[[], Any],
        max_sources: int = 4,
    ) -> None:
        self._store = store
        self._factory = supervisor_factory
        self._max = int(max_sources)
        self._lock = threading.RLock()
        self._sources: dict[str, CameraSource] = {}

    @staticmethod
    def _running(src: CameraSource) -> bool:
        try:
            return bool(src.supervisor.status().get("running"))
        except Exception:
            return False

    def _set_health(self, source_id: str, health: HealthStatus) -> None:
        with self._lock:
            src = self._sources.get(source_id)
            if src is not None:
                src.health = health

    def start(self, source_id: str, config: StreamConfig) -> dict[str, Any]:
        sid = source_id.strip()[:32] or "camera"
        with self._lock:
            existing = self._sources.get(sid)
            if existing is not None and self._running(existing):
                raise ValueError(f"{sid} is already running")
            running = sum(1 for s in self._sources.values() if self._running(s))
            if running >= self._max:
                raise ValueError(f"at most {self._max} extra cameras")
            run = self._store.new_run()
            sup = self._factory()
            run_dir = Path(self._store.data_dir) / "history" / run[0] / run[1]
            sup.snapshots_dir = str(run_dir / "snapshots")
            sup.clips_dir = str(run_dir / "clips")
            sup.on_event = lambda ev, run=run: self._store.add_event(ev, run=run)
            sup.on_health = lambda h, sid=sid: self._set_health(sid, h)
            src = CameraSource(source_id=sid, supervisor=sup, run=run, config=config)
            self._sources[sid] = src
        try:
            sup.start(config)
        except Exception as e:  # keep the entry so the error is visible
            src.error = str(e)
            raise
        return self._describe(src)

    def stop(self, source_id: str) -> bool:
        with self._lock:
            src = self._sources.get(source_id)
        if src is None:
            return False
        try:
            src.supervisor.stop()
        except Exception:
            pass
        return True

    def stop_all(self) -> None:
        with self._lock:
            sources = list(self._sources.values())
        for src in sources:
            try:
                src.supervisor.stop()
            except Exception:
                pass

    def _describe(self, src: CameraSource) -> dict[str, Any]:
        try:
            status = src.supervisor.status() or {}
        except Exception:
            status = {}
        health = status.get("health") or {}
        records = self._store.run_records(src.run)
        counted = sum(1 for r in records if r.get("status") in ("detected", "confirmed"))
        return {
            "id": src.source_id,
            "running": bool(status.get("running")),
            "date": src.run[0],
            "run_id": src.run[1],
            "source": src.config.source,
            "source_type": src.config.source_type,
            "counted": counted,
            "total": len(records),
            "ingest_state": health.get("ingest_state"),
            "error": src.error or health.get("last_error"),
        }

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            sources = list(self._sources.values())
        return [self._describe(s) for s in sources]
