from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from meteortrack.contracts import HealthStatus, MeteorEvent, ProviderStatus, StreamConfig
from meteortrack.detector.metdet_adapter import DetectorAdapter
from meteortrack.ingest.session import ReconnectSession
from meteortrack.redaction import redact_url
from meteortrack.runtime.providers import resolve_provider

logger = logging.getLogger(__name__)


class StreamSupervisor:
    def __init__(
        self,
        *,
        on_event: Callable[[MeteorEvent], None] | None = None,
        on_health: Callable[[HealthStatus], None] | None = None,
        on_state: Callable[[str, dict[str, Any]], None] | None = None,
        data_dir: str = "data",
        snapshots_dir: str = "snapshots",
        clips_dir: str = "clips",
        adapter: DetectorAdapter | None = None,
        resolver: Callable[[StreamConfig], Any] | None = None,
    ) -> None:
        self.on_event = on_event
        self.on_health = on_health
        self.on_state = on_state
        self.data_dir = data_dir
        self.snapshots_dir = snapshots_dir
        self.clips_dir = clips_dir
        self._resolver = resolver

        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._adapter = adapter or DetectorAdapter()
        self._config: StreamConfig | None = None
        self._session: ReconnectSession | None = None
        self._health = HealthStatus(status="ok", ingest_state="STOPPED", provider=ProviderStatus())
        self._run_id = 0
        self._active_run_id = 0

    @property
    def health(self) -> HealthStatus:
        with self._lock:
            return self._health.model_copy(deep=True)

    def _is_active(self, run_id: int) -> bool:
        with self._lock:
            return run_id == self._active_run_id and not self._stop.is_set()

    def _emit_health(self, run_id: int, **updates: Any) -> None:
        with self._lock:
            if run_id != self._active_run_id:
                return
            data = self._health.model_dump(mode="json")
            data.update(updates)
            self._health = HealthStatus.model_validate(data)
            snap = self._health.model_copy(deep=True)
        if self.on_health:
            try:
                self.on_health(snap)
            except Exception:
                logger.warning("on_health callback failed", exc_info=True)

    def _emit_state(self, run_id: int, state: str, payload: dict[str, Any] | None = None) -> None:
        p = {"state": state, **(payload or {})}
        self._emit_health(run_id, ingest_state=state)
        if self.on_state and self._is_active(run_id):
            try:
                self.on_state(state, p)
            except Exception:
                logger.warning("on_state callback failed", exc_info=True)

    def start(self, config: StreamConfig) -> None:
        # Stop any previous run cleanly (safe to call from threadpool).
        self.stop()
        with self._lock:
            self._stop.clear()
            self._run_id += 1
            run_id = self._run_id
            self._active_run_id = run_id
            self._config = config
        provider = resolve_provider(config.provider)
        self._emit_health(
            run_id,
            status="ok",
            ingest_state="RESOLVING",
            provider=provider,
            source=redact_url(config.source),
            last_error=None,
        )
        t = threading.Thread(
            target=self._run, args=(run_id,), name=f"meteortrack-supervisor-{run_id}", daemon=True
        )
        with self._lock:
            # Only attach if still the active run (a concurrent stop/start could have changed it).
            if self._active_run_id == run_id:
                self._thread = t
        t.start()

    def stop(self) -> None:
        with self._lock:
            self._active_run_id = -1
            self._stop.set()
            t = self._thread
            self._thread = None
        try:
            self._adapter.stop()
        except Exception:
            pass
        if t and t.is_alive():
            t.join(timeout=5.0)
        with self._lock:
            if self._active_run_id == -1:
                data = self._health.model_dump(mode="json")
                data["ingest_state"] = "STOPPED"
                self._health = HealthStatus.model_validate(data)

    def status(self) -> dict[str, Any]:
        with self._lock:
            running = bool(self._thread and self._thread.is_alive() and not self._stop.is_set())
            cfg = self._config.model_dump(mode="json") if self._config else None
            health = self._health.model_copy(deep=True).model_dump(mode="json")
        return {"running": running, "health": health, "config": cfg}

    def _run(self, run_id: int) -> None:
        assert self._config is not None
        config = self._config

        def on_state(state: str, payload: dict[str, Any]) -> None:
            self._emit_state(run_id, state, payload)

        session = ReconnectSession(config, on_state_change=on_state)
        self._session = session

        while self._is_active(run_id):
            try:
                if self._resolver is not None:
                    session._set_state("RESOLVING")
                    resolved = self._resolver(config)
                    session.state.last_resolved_at = time.monotonic()
                else:
                    resolved = session.resolve()
                if not self._is_active(run_id):
                    break
                session.mark_opening()
                self._adapter.start(
                    config,
                    resolved_dict=resolved.model_dump(mode="json"),
                    runtime_opts={
                        "snapshots_dir": self.snapshots_dir,
                        "clips_dir": self.clips_dir,
                        "data_dir": self.data_dir,
                        "max_snapshots": 500,
                        "max_clips": 200,
                        "mask_watch_path": str(Path(self.data_dir) / "mask.png"),
                    },
                )
                session.mark_streaming()
                self._emit_health(
                    run_id,
                    status="ok",
                    ingest_state="STREAMING",
                    last_error=None,
                    source=redact_url(config.source),
                )

                while self._is_active(run_id):
                    items = self._adapter.poll(max_items=100)
                    for item in items:
                        if not self._is_active(run_id):
                            break
                        self._handle_worker_item(run_id, item)
                    if not self._adapter.is_running():
                        for item in self._adapter.poll(max_items=500):
                            if not self._is_active(run_id):
                                break
                            self._handle_worker_item(run_id, item)
                        break
                    session.note_healthy()
                    time.sleep(0.1)

                if not self._is_active(run_id):
                    break

                is_live = bool(getattr(resolved, "is_live", True))
                err = self.health.last_error
                if not session.should_reconnect(is_live=is_live, error=err):
                    self._emit_state(run_id, "STOPPED", {"reason": "completed"})
                    return
                if not session.backoff(err or "worker exited"):
                    break

            except Exception as e:
                logger.exception("supervisor loop error")
                self._emit_health(run_id, status="degraded", last_error=str(e))
                if not session.should_reconnect(is_live=True, error=str(e)):
                    break
                if not session.backoff(e):
                    break

        try:
            self._adapter.stop()
        except Exception:
            pass
        if self._is_active(run_id) or True:
            # final state update only if still active run
            with self._lock:
                if run_id == self._active_run_id or self._active_run_id == -1:
                    data = self._health.model_dump(mode="json")
                    data["ingest_state"] = "STOPPED"
                    self._health = HealthStatus.model_validate(data)

    def _handle_worker_item(self, run_id: int, item: dict[str, Any]) -> None:
        typ = item.get("type")
        if typ == "meteor_event":
            payload = item.get("event") or {}
            try:
                event = MeteorEvent.model_validate(payload)
                event.source = redact_url(event.source) or event.source
                if self.on_event and self._is_active(run_id):
                    self.on_event(event)
            except Exception:
                logger.warning("Invalid worker event payload", exc_info=True)
            return
        if typ == "status":
            state = str(item.get("state") or "UNKNOWN")
            self._emit_health(run_id, ingest_state=state)
            return
        if typ == "health_provider":
            prov = item.get("provider")
            if isinstance(prov, dict):
                try:
                    self._emit_health(run_id, provider=ProviderStatus.model_validate(prov))
                except Exception:
                    pass
            return
        if typ == "error":
            err = str(item.get("error") or "worker error")
            self._emit_health(run_id, status="degraded", last_error=err)
            return
