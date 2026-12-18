from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from meteortrack.contracts import StreamConfig
from meteortrack.ingest import session as session_mod
from meteortrack.ingest.supervisor import StreamSupervisor


def _fast_session_factory(monkeypatch):
    real = session_mod.ReconnectSession

    def fast_session(
        config,
        on_state_change=None,
        backoff_initial_s=2.0,
        backoff_max_s=60.0,
        healthy_reset_s=60.0,
    ):
        return real(
            config,
            on_state_change=on_state_change,
            backoff_initial_s=0.01,
            backoff_max_s=0.02,
            healthy_reset_s=0.05,
        )

    import meteortrack.ingest.supervisor as sup_mod

    monkeypatch.setattr(session_mod, "ReconnectSession", fast_session)
    monkeypatch.setattr(sup_mod, "ReconnectSession", fast_session)


def _resolver(cfg: StreamConfig):
    return type(
        "R",
        (),
        {
            "model_dump": lambda self, mode="json": {
                "original_source": cfg.source,
                "playable_url": cfg.source,
                "headers": {},
                "resolver_used": "direct",
                "resolved_at_utc": "2026-01-01T00:00:00+00:00",
                "is_live": True,
                "format": None,
                "options": {},
            },
            "is_live": True,
        },
    )()


def _cfg() -> StreamConfig:
    return StreamConfig(source_type="network", source="rtsp://example.com/live", reconnect=True)


def _supervisor(tmp_path: Path, adapter: Any, **kw: Any) -> StreamSupervisor:
    return StreamSupervisor(
        data_dir=str(tmp_path / "data"),
        snapshots_dir=str(tmp_path / "snapshots"),
        adapter=adapter,
        resolver=_resolver,
        **kw,
    )


class HungAdapter:
    """Worker 'alive' but silent forever (ONNX hang / deadlock)."""

    def __init__(self) -> None:
        self.starts = 0
        self._running = False

    def start(self, config, *, resolved_dict=None, runtime_opts=None) -> None:
        self.starts += 1
        self._running = True

    def stop(self, timeout_s: float = 5.0) -> None:
        self._running = False

    def poll(self, max_items: int = 50) -> list[dict]:
        return []  # never anything

    def is_running(self) -> bool:
        return self._running

    def exitcode(self) -> int | None:
        return None


class HeartbeatAdapter:
    """Healthy worker: emits a heartbeat every poll."""

    def __init__(self) -> None:
        self.starts = 0
        self._running = False
        self._n = 0

    def start(self, config, *, resolved_dict=None, runtime_opts=None) -> None:
        self.starts += 1
        self._running = True

    def stop(self, timeout_s: float = 5.0) -> None:
        self._running = False

    def poll(self, max_items: int = 50) -> list[dict]:
        if not self._running:
            return []
        self._n += 1
        return [{"type": "heartbeat", "frame_index": self._n}]

    def is_running(self) -> bool:
        return self._running

    def exitcode(self) -> int | None:
        return None


class DyingAdapter:
    """Worker dies on first poll, every time (crash loop)."""

    def __init__(self, code: int = -1073741819) -> None:
        self.starts = 0
        self._running = False
        self._code = code

    def start(self, config, *, resolved_dict=None, runtime_opts=None) -> None:
        self.starts += 1
        self._running = True

    def stop(self, timeout_s: float = 5.0) -> None:
        self._running = False

    def poll(self, max_items: int = 50) -> list[dict]:
        if not self._running:
            return []
        self._running = False
        return [{"type": "status", "state": "STOPPED"}]

    def is_running(self) -> bool:
        return self._running

    def exitcode(self) -> int | None:
        return self._code


class DieOnceAdapter(DyingAdapter):
    """Crashes once, then streams healthily (breaker must reset)."""

    def __init__(self) -> None:
        super().__init__(code=1)
        self._died_once = False

    def poll(self, max_items: int = 50) -> list[dict]:
        if not self._running:
            return []
        if not self._died_once:
            self._died_once = True
            self._running = False
            return [{"type": "status", "state": "STOPPED"}]
        return [{"type": "heartbeat", "frame_index": self.starts}]


def test_stall_detected_and_restarted(tmp_path: Path, monkeypatch) -> None:
    _fast_session_factory(monkeypatch)
    adapter = HungAdapter()
    sup = _supervisor(tmp_path, adapter, worker_stall_s=0.3, crash_streak_limit=100)
    sup.start(_cfg())
    deadline = time.time() + 5.0
    saw_stall = False
    while time.time() < deadline and (adapter.starts < 2 or not saw_stall):
        err = sup.health.last_error or ""
        if "unresponsive" in err:
            saw_stall = True  # captured before the restart clears last_error
        time.sleep(0.05)
    sup.stop()
    assert adapter.starts >= 2, "stalled worker was never restarted"
    assert saw_stall, "stall was never reported as degraded"


def test_heartbeats_prevent_stall(tmp_path: Path, monkeypatch) -> None:
    _fast_session_factory(monkeypatch)
    adapter = HeartbeatAdapter()
    sup = _supervisor(tmp_path, adapter, worker_stall_s=0.6, crash_streak_limit=100)
    sup.start(_cfg())
    time.sleep(1.5)  # >> worker_stall_s; heartbeats every poll must keep it alive
    starts = adapter.starts
    health = sup.health
    sup.stop()
    assert starts == 1, f"healthy worker was restarted (starts={starts})"
    assert health.ingest_state == "STREAMING"
    assert not health.last_error


def test_crash_loop_breaker_gives_up(tmp_path: Path, monkeypatch) -> None:
    _fast_session_factory(monkeypatch)
    adapter = DyingAdapter()
    sup = _supervisor(tmp_path, adapter, worker_stall_s=30, crash_streak_limit=3, fast_fail_s=60)
    sup.start(_cfg())
    deadline = time.time() + 5.0
    while time.time() < deadline and adapter.starts < 3:
        time.sleep(0.05)
    time.sleep(0.5)  # let the breaker fire if it is going to
    starts = adapter.starts
    health = sup.health
    sup.stop()
    assert starts <= 4, f"breaker did not bound retries (starts={starts})"
    # Neutral wording (Goldfish #5): failures, not "crashed" — and the exit
    # code is surfaced so the 3 a.m. owner sees the cause.
    assert health.last_error and "consecutive failures" in health.last_error
    assert "exit code" in health.last_error


def test_healthy_stream_resets_breaker(tmp_path: Path, monkeypatch) -> None:
    _fast_session_factory(monkeypatch)
    adapter = DieOnceAdapter()
    sup = _supervisor(tmp_path, adapter, worker_stall_s=30, crash_streak_limit=2, fast_fail_s=60)
    sup.start(_cfg())
    deadline = time.time() + 5.0
    while time.time() < deadline and adapter.starts < 2:
        time.sleep(0.05)
    time.sleep(0.8)  # would exceed the limit if the breaker miscounted
    starts = adapter.starts
    health = sup.health
    sup.stop()
    assert starts == 2, f"expected exactly one restart then healthy streaming (starts={starts})"
    assert health.ingest_state == "STREAMING"


def test_repeated_stalls_trip_breaker_despite_long_uptime(tmp_path: Path, monkeypatch) -> None:
    """BLOCKING regression (Goldfish #1): a worker that hangs every attempt at
    t > fast_fail_s must still trip the breaker. The old uptime gate would
    reset the counter and loop forever."""
    _fast_session_factory(monkeypatch)
    adapter = HungAdapter()
    sup = _supervisor(
        tmp_path,
        adapter,
        worker_stall_s=0.2,
        crash_streak_limit=3,
        fast_fail_s=0.05,  # stall detected (~0.2s+) is ABOVE this -> old code reset
    )
    sup.start(_cfg())
    deadline = time.time() + 8.0
    gave_up = False
    while time.time() < deadline:
        err = sup.health.last_error or ""
        if "consecutive failures" in err:
            gave_up = True
            break
        time.sleep(0.05)
    time.sleep(0.3)  # confirm no further restarts after give-up
    starts = adapter.starts
    health = sup.health
    sup.stop()
    assert gave_up, "repeated stalls never tripped the breaker"
    assert starts <= 4, f"repeated stalls were not bounded (starts={starts})"
    assert health.last_error and "consecutive failures" in health.last_error


def test_exitcode_surfaced_on_death(tmp_path: Path, monkeypatch) -> None:
    _fast_session_factory(monkeypatch)
    adapter = DyingAdapter(code=3)
    sup = _supervisor(tmp_path, adapter, worker_stall_s=30, crash_streak_limit=100)
    sup.start(_cfg())
    deadline = time.time() + 5.0
    saw_code = False
    while time.time() < deadline and not saw_code:
        err = sup.health.last_error or ""
        saw_code = "exit code 3" in err
        time.sleep(0.05)
    sup.stop()
    assert saw_code, "worker exit code never surfaced in last_error"