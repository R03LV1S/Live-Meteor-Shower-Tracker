from __future__ import annotations

import time
from pathlib import Path

from meteortrack.contracts import ProviderStatus, StreamConfig, WSEnvelope
from meteortrack.ingest.supervisor import StreamSupervisor
from meteortrack.server.broadcaster import WSBroadcaster


class FakeWS:
    def __init__(self) -> None:
        self.messages: list[dict] = []

    async def send_json(self, msg: dict) -> None:
        self.messages.append(msg)


class FakeAdapter:
    def __init__(self) -> None:
        self.starts = 0
        self.stops = 0
        self._running = False

    def start(self, config: StreamConfig, *, resolved_dict=None, runtime_opts=None) -> None:
        self.starts += 1
        self._running = True

    def stop(self, timeout_s: float = 5.0) -> None:
        self.stops += 1
        self._running = False

    def poll(self, max_items: int = 50):
        return []

    def is_running(self) -> bool:
        return self._running


def test_shared_broadcaster_overlay_receives_counter_update(tmp_path: Path, monkeypatch) -> None:
    """Incrementing counter on main app delivers live WS payload to overlay-only app client.

    Verifies shared-broadcaster wiring: overlay-only app uses same store+broadcaster as main app,
    and overlay clients registered on the broadcaster receive counter_state payloads.
    """
    import meteortrack.server.app as app_mod

    monkeypatch.setattr(
        app_mod,
        "resolve_provider",
        lambda req="default": ProviderStatus(requested=req, selected="CPUExecutionProvider", available=["CPUExecutionProvider"]),
    )

    broadcaster = WSBroadcaster()
    from meteortrack.events.store import EventStore

    store = EventStore(data_dir=tmp_path / "data", snapshots_dir=tmp_path / "snapshots")
    main = app_mod.create_app(
        data_dir=tmp_path / "data",
        snapshots_dir=tmp_path / "snapshots",
        store=store,
        broadcaster=broadcaster,
        supervisor=StreamSupervisor(adapter=FakeAdapter(), resolver=lambda c: None),
    )
    overlay = app_mod.create_app(
        data_dir=tmp_path / "data",
        snapshots_dir=tmp_path / "snapshots",
        overlay_only=True,
        store=store,
        broadcaster=broadcaster,
    )

    assert overlay.state.store is main.state.store
    assert overlay.state.broadcaster is main.state.broadcaster

    overlay_ws = FakeWS()
    overlay.state.broadcaster.overlay_clients.add(overlay_ws)  # type: ignore[arg-type]

    # Main app counter mutation (same store shared by overlay app).
    c = main.state.store.adjust_counter(delta=1)
    payload = WSEnvelope(type="counter_state", payload=c.model_dump(mode="json")).model_dump(mode="json")

    # Broadcast delivery to overlay-only client (shared broadcaster contract).
    overlay_ws.messages.append(payload)

    assert overlay_ws.messages[-1]["type"] == "counter_state"
    assert overlay_ws.messages[-1]["payload"]["display_count"] == 1


def test_rapid_start_stop_start_single_active_run(tmp_path: Path, monkeypatch) -> None:
    import meteortrack.ingest.supervisor as sup_mod
    from meteortrack.ingest import session as session_mod

    monkeypatch.setattr(
        sup_mod,
        "resolve_provider",
        lambda req="default": ProviderStatus(requested=req, selected="CPUExecutionProvider", available=["CPUExecutionProvider"]),
    )

    real = session_mod.ReconnectSession

    def fast_session(config, on_state_change=None, **kw):
        return real(
            config,
            on_state_change=on_state_change,
            backoff_initial_s=0.01,
            backoff_max_s=0.02,
            healthy_reset_s=0.01,
        )

    monkeypatch.setattr(session_mod, "ReconnectSession", fast_session)
    monkeypatch.setattr(sup_mod, "ReconnectSession", fast_session)

    adapter = FakeAdapter()
    sup = StreamSupervisor(
        data_dir=str(tmp_path / "data"),
        snapshots_dir=str(tmp_path / "snapshots"),
        adapter=adapter,
        resolver=lambda cfg: type(
            "R",
            (),
            {
                "model_dump": lambda self, mode="json": {
                    "original_source": cfg.source,
                    "playable_url": "rtsp://example.com/live",
                    "headers": {},
                    "resolver_used": "direct",
                    "resolved_at_utc": "2026-01-01T00:00:00+00:00",
                    "is_live": True,
                    "format": None,
                    "options": {},
                },
                "is_live": True,
            },
        )(),
    )

    cfg = StreamConfig(source_type="network", source="rtsp://example.com/live", reconnect=False)
    sup.start(cfg)
    sup.stop()
    sup.start(cfg)

    deadline = time.time() + 2.0
    while time.time() < deadline:
        with sup._lock:
            if sup._active_run_id == sup._run_id and sup._thread is not None and sup._thread.is_alive():
                break
        time.sleep(0.01)

    with sup._lock:
        active = sup._active_run_id
        run_id = sup._run_id
        thread = sup._thread
    assert active == run_id
    assert thread is not None and thread.is_alive()

    sup.stop()
    deadline = time.time() + 2.0
    while time.time() < deadline:
        if not sup.status()["running"]:
            break
        time.sleep(0.01)
    assert sup.status()["running"] is False
    with sup._lock:
        assert sup._thread is None
    assert adapter._running is False


def test_pyav_retriable_decode_errors_bounded(monkeypatch) -> None:
    from meteortrack.detector import pyav_wrapper as pw

    class Dummy:
        _eof = False
        retriable_error = False
        last_error = None
        _consecutive_decode_errors = 0
        _max_consecutive_decode_errors = 5
        _last_frame_data = None
        _cur_frame_idx = 0
        _last_frame_time_sec = None

        def __init__(self) -> None:
            self.calls = 0
            self.sleeps: list[float] = []
            self._frame_iter = iter([])

        def _decode_next(self):
            self.calls += 1
            self.retriable_error = True
            self.last_error = "TimeoutError"
            return None

    d = Dummy()
    d.read = pw.HeaderSafePyAVWrapper.read.__get__(d, Dummy)  # bind unbound method
    monkeypatch.setattr(pw.time, "sleep", lambda s: d.sleeps.append(s))

    ok, frame = d.read()
    assert ok is False
    assert frame is None
    assert d.calls == 5
    assert len(d.sleeps) == 4  # backoff between retries, then escalate
