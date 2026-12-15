from __future__ import annotations

import time
from pathlib import Path

from meteortrack.contracts import StreamConfig
from meteortrack.ingest import session as session_mod
from meteortrack.ingest.supervisor import StreamSupervisor


class FlakyAdapter:
    def __init__(self, fail_mode: str):
        self.fail_mode = fail_mode
        self.starts = 0
        self._running = False

    def start(self, config: StreamConfig, *, resolved_dict=None, runtime_opts=None) -> None:
        self.starts += 1
        self._running = True

    def stop(self, timeout_s: float = 5.0) -> None:
        self._running = False

    def poll(self, max_items: int = 50):
        if not self._running:
            return []
        # simulate one poll cycle then fail/EOF
        self._running = False
        if self.fail_mode == "403":
            return [
                {"type": "error", "error": "HTTP 403 Forbidden"},
                {"type": "status", "state": "STOPPED"},
            ]
        # EOF
        return [{"type": "status", "state": "STOPPED"}]

    def is_running(self) -> bool:
        return self._running


def _run_case(tmp_path: Path, fail_mode: str, monkeypatch):
    # Speed up backoff for tests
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
            healthy_reset_s=0.01,
        )

    monkeypatch.setattr(session_mod, "ReconnectSession", fast_session)
    import meteortrack.ingest.supervisor as sup_mod
    monkeypatch.setattr(sup_mod, "ReconnectSession", fast_session)

    resolve_calls = {"n": 0}

    def resolver(cfg: StreamConfig):
        resolve_calls["n"] += 1
        return type(
            "R",
            (),
            {
                "model_dump": lambda self, mode="json": {
                    "original_source": cfg.source,
                    "playable_url": f"rtsp://cdn.example.com/live?token={resolve_calls['n']}",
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

    adapter = FlakyAdapter(fail_mode=fail_mode)
    sup = StreamSupervisor(
        data_dir=str(tmp_path / "data"),
        snapshots_dir=str(tmp_path / "snapshots"),
        adapter=adapter,
        resolver=resolver,
    )
    cfg = StreamConfig(
        source_type="network",
        source="rtsp://user:pass@example.com/live?token=ORIGINAL",
        reconnect=True,
    )
    sup.start(cfg)
    deadline = time.time() + 5.0
    while time.time() < deadline and resolve_calls["n"] < 2:
        time.sleep(0.05)
    sup.stop()
    return resolve_calls["n"], adapter.starts


def test_supervisor_reconnects_on_eof(tmp_path: Path, monkeypatch):
    resolves, starts = _run_case(tmp_path / "eof", "eof", monkeypatch)
    assert resolves >= 2
    assert starts >= 2


def test_supervisor_reconnects_on_403(tmp_path: Path, monkeypatch):
    resolves, starts = _run_case(tmp_path / "403", "403", monkeypatch)
    assert resolves >= 2
    assert starts >= 2
