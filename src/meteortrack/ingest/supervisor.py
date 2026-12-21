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
        worker_stall_s: float = 120.0,
        crash_streak_limit: int = 5,
        fast_fail_s: float = 60.0,
    ) -> None:
        self.on_event = on_event
        self.on_health = on_health
        self.on_state = on_state
        self.on_sky: Callable[[dict[str, Any]], None] | None = None
        self.data_dir = data_dir
        self.snapshots_dir = snapshots_dir
        self.clips_dir = clips_dir
        self._resolver = resolver
        self._worker_stall_s = float(worker_stall_s)
        self._crash_streak_limit = int(crash_streak_limit)
        self._fast_fail_s = float(fast_fail_s)

        self._lock = threading.Lock()
        # Serializes start()/stop() so an API-thread stop can never interleave
        # inside an in-flight start (orphaning the fresh run's worker).
        self._lifecycle = threading.RLock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._adapter = adapter or DetectorAdapter()
        self._config: StreamConfig | None = None
        self._session: ReconnectSession | None = None
        self._health = HealthStatus(status="ok", ingest_state="STOPPED", provider=ProviderStatus())
        self._run_id = 0
        self._active_run_id = 0
        # Watchdog state lives in _run locals (per-run by construction; no
        # cross-thread counter races). Only these instance fields are shared.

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
        # Serialize start/stop at the API boundary so a concurrent stop can
        # never interleave inside an in-flight start (Goldfish #7).
        with self._lifecycle:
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
                target=self._run,
                args=(run_id,),
                name=f"meteortrack-supervisor-{run_id}",
                daemon=True,
            )
            with self._lock:
                # Only attach if still the active run (a concurrent stop/start
                # could have changed it).
                if self._active_run_id == run_id:
                    self._thread = t
            t.start()

    def stop(self) -> None:
        with self._lifecycle:
            with self._lock:
                self._active_run_id = -1
                self._stop.set()
                t = self._thread
                self._thread = None
                session = self._session
                self._session = None
            try:
                self._adapter.stop()
            except Exception:
                pass
            # Interrupt any in-flight backoff sleep (Goldfish #2c/#6): without
            # this, stop() waits out a 60 s backoff and the stale thread later
            # races the next run.
            if session is not None:
                try:
                    session.stop()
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

    def _give_up_message(self, fast_fails: int) -> str:
        code = self._adapter_exitcode_safe()
        hint = f" (exit code {code})" if code is not None else ""
        return (
            f"stream kept failing - stopped restarting after {fast_fails} consecutive "
            f"failures{hint} to protect your machine. Check the source URL/weights "
            "or provider, then press Start again."
        )

    def _run(self, run_id: int) -> None:
        assert self._config is not None
        config = self._config

        def on_state(state: str, payload: dict[str, Any]) -> None:
            self._emit_state(run_id, state, payload)

        session = ReconnectSession(config, on_state_change=on_state)
        with self._lock:
            self._session = session

        # Watchdog/breaker state is LOCAL to this run thread by construction:
        # no cross-thread counter races, no stale increments leaking across
        # runs (Goldfish #4). A fresh start() simply spawns a fresh thread.
        fast_fails = 0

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
                        "max_fits": 2000,
                        "mask_watch_path": str(Path(self.data_dir) / "mask.png"),
                    },
                )
                session.mark_streaming()
                stream_started_at = time.monotonic()
                # Stall clock: None until the first worker item; the startup
                # budget (3x) covers MetLib import + ORT init + stream probe
                # before the worker asserts STREAMING (Goldfish #3).
                last_activity: float | None = None
                stream_announced = False
                stalled = False
                self._emit_health(
                    run_id,
                    status="ok",
                    ingest_state="STREAMING",
                    last_error=None,
                    source=redact_url(config.source),
                )

                while self._is_active(run_id):
                    items = self._adapter.poll(max_items=100)
                    if items:
                        last_activity = time.monotonic()
                        session.note_healthy()  # gated on real worker output
                    for item in items:
                        if not self._is_active(run_id):
                            break
                        if (
                            item.get("type") == "status"
                            and item.get("state") == "STREAMING"
                        ):
                            stream_announced = True
                        self._handle_worker_item(run_id, item)
                    if not self._adapter.is_running():
                        for item in self._adapter.poll(max_items=500):
                            if not self._is_active(run_id):
                                break
                            self._handle_worker_item(run_id, item)
                        # Surface the exit code once, right where the death is
                        # observed (cause, not symptom).
                        code = self._adapter_exitcode_safe()
                        if code is not None and code != 0:
                            self._emit_health(
                                run_id,
                                status="degraded",
                                last_error=f"worker exited (exit code {code})",
                            )
                        break
                    # Stall watchdog: worker alive but silent = hung. Budget is
                    # 3x worker_stall_s until the worker asserts STREAMING.
                    if self._worker_stall_s > 0:
                        budget = (
                            self._worker_stall_s if stream_announced else self._worker_stall_s * 3.0
                        )
                        ref = last_activity if last_activity is not None else stream_started_at
                        if time.monotonic() - ref > budget:
                            stalled = True
                            self._emit_health(
                                run_id,
                                status="degraded",
                                last_error=(
                                    f"detection worker unresponsive for "
                                    f"{int(budget)}s (no heartbeat); restarting"
                                ),
                            )
                            try:
                                self._adapter.stop(timeout_s=2.0)
                            except Exception:
                                pass
                            # Bounded drain: detections queued just before the
                            # hang are still delivered (Goldfish/zoom #3).
                            for item in self._adapter.poll(max_items=500):
                                if not self._is_active(run_id):
                                    break
                                self._handle_worker_item(run_id, item)
                            break
                    time.sleep(0.1)

                if not self._is_active(run_id):
                    break

                # Crash-loop breaker classification:
                # - stalls ALWAYS count (a hang at t>fast_fail_s must not escape
                #   via the uptime gate — Goldfish #1 BLOCKING);
                # - clean exits (code 0) are completions, not failures (Goldfish #5);
                # - other deaths count only when they happen shortly after start.
                if stalled:
                    fast_fails += 1
                else:
                    code = self._adapter_exitcode_safe()
                    if code == 0:
                        fast_fails = 0
                    else:
                        uptime = time.monotonic() - stream_started_at
                        if uptime < self._fast_fail_s:
                            fast_fails += 1
                        else:
                            fast_fails = 0
                if fast_fails >= self._crash_streak_limit:
                    self._emit_health(run_id, status="degraded", last_error=self._give_up_message(fast_fails))
                    self._emit_state(run_id, "STOPPED", {"reason": "crash_loop"})
                    return

                is_live_attr = getattr(resolved, "is_live", None)
                is_live = (
                    bool(is_live_attr)
                    if is_live_attr is not None
                    else config.source_type != "file"
                )
                err = self.health.last_error
                if not session.should_reconnect(is_live=is_live, error=err):
                    self._emit_state(run_id, "STOPPED", {"reason": "completed"})
                    return
                if not session.backoff(err or "worker exited"):
                    break

            except Exception as e:
                # Spawn/resolve failures count toward the breaker too
                # (Goldfish #5): repeated failures give up with a clear message.
                logger.exception("supervisor loop error")
                self._emit_health(run_id, status="degraded", last_error=str(e))
                fast_fails += 1
                if fast_fails >= self._crash_streak_limit:
                    self._emit_health(run_id, status="degraded", last_error=self._give_up_message(fast_fails))
                    self._emit_state(run_id, "STOPPED", {"reason": "crash_loop"})
                    return
                if not session.should_reconnect(is_live=True, error=str(e)):
                    break
                if not session.backoff(e):
                    break

        # Cleanup: a stale run thread must NEVER stop the adapter of a newer
        # run (Goldfish #2a) — only the still-active run cleans up.
        try:
            if self._is_active(run_id):
                self._adapter.stop()
        except Exception:
            pass
        with self._lock:
            if run_id == self._active_run_id or self._active_run_id == -1:
                data = self._health.model_dump(mode="json")
                data["ingest_state"] = "STOPPED"
                self._health = HealthStatus.model_validate(data)

    def _adapter_exitcode_safe(self) -> int | None:
        try:
            return self._adapter.exitcode()  # type: ignore[attr-defined]
        except Exception:
            return None

    def _handle_worker_item(self, run_id: int, item: dict[str, Any]) -> None:
        typ = item.get("type")
        if typ == "heartbeat":
            return  # liveness ping; the poll loop updates _last_activity
        if typ == "sky_quality":
            metrics = item.get("metrics")
            if isinstance(metrics, dict) and self.on_sky is not None:
                try:
                    self.on_sky(metrics)
                except Exception:
                    logger.warning("on_sky callback failed", exc_info=True)
            return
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
