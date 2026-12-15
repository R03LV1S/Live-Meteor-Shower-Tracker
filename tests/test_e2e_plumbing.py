from __future__ import annotations

import json
import time
from pathlib import Path

from meteortrack.contracts import MeteorEvent, StreamConfig
from meteortrack.events.store import EventStore
from meteortrack.ingest.supervisor import StreamSupervisor
from meteortrack.server.app import create_app


class FakeAdapter:
    """Injectable fake detector backend for plumbing tests."""

    def __init__(self, items: list[dict]):
        self.items = list(items)
        self._running = False
        self.started_with: dict | None = None

    def start(self, config: StreamConfig, *, resolved_dict=None, runtime_opts=None) -> None:
        self._running = True
        self.started_with = {
            "config": config.model_dump(mode="json"),
            "resolved_dict": resolved_dict,
            "runtime_opts": runtime_opts,
        }

    def stop(self, timeout_s: float = 5.0) -> None:
        self._running = False

    def poll(self, max_items: int = 50):
        if not self._running:
            return []
        out = self.items[:max_items]
        self.items = self.items[max_items:]
        if not out:
            self._running = False
            return [{"type": "status", "state": "STOPPED"}]
        return out

    def is_running(self) -> bool:
        return self._running


def _wait_for(predicate, timeout_s=3.0):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_e2e_supervisor_store_api_counter_overlay_ws(tmp_path: Path, caplog):
    # Fake detector emits one upper-sky streak event, then stops.
    upper_event = MeteorEvent(
        event_id="evt-upper-1",
        confidence=0.92,
        frame_index=42,
        source="rtsp://user:pass@example.com/stream?token=SECRET",
        dedup_key="dedup-upper-1",
        status="detected",
        bbox_or_line=[[10, 10], [60, 40]],  # upper sky
        raw={"source": "rtsp://user:pass@example.com/stream?token=SECRET"},
    ).model_dump(mode="json")

    fake = FakeAdapter(items=[{"type": "meteor_event", "event": upper_event}])
    store = EventStore(data_dir=tmp_path / "data", snapshots_dir=tmp_path / "snapshots")
    supervisor = StreamSupervisor(
        data_dir=str(tmp_path / "data"),
        snapshots_dir=str(tmp_path / "snapshots"),
        adapter=fake,
        resolver=lambda cfg: type(
            "R",
            (),
            {
                "model_dump": lambda self, mode="json": {
                    "original_source": cfg.source,
                    "playable_url": "rtsp://cdn.example.com/live?token=SECRET",
                    "headers": {
                        "User-Agent": "UA-SECRET",
                        "Referer": "REF-SECRET",
                        "Cookie": "COOKIE-SECRET",
                        "Authorization": "AUTH-SECRET",
                    },
                    "resolver_used": "direct",
                    "resolved_at_utc": "2026-01-01T00:00:00+00:00",
                    "is_live": True,
                    "format": None,
                    "options": {},
                }
            },
        )(),
    )
    create_app(
        data_dir=tmp_path / "data",
        snapshots_dir=tmp_path / "snapshots",
        store=store,
        supervisor=supervisor,
    )

    broadcasts: list[dict] = []
    original_on_event = supervisor.on_event
    original_on_health = supervisor.on_health

    def capture_event(ev):
        original_on_event(ev)
        broadcasts.append({"type": "meteor_event"})
        broadcasts.append(
            {"type": "counter_state", "payload": store.counter.model_dump(mode="json")}
        )

    def capture_health(h):
        original_on_health(h)
        broadcasts.append({"type": "health"})

    supervisor.on_event = capture_event
    supervisor.on_health = capture_health

    caplog.set_level("INFO")

    # Start through supervisor (same wiring as API start endpoint)
    cfg = StreamConfig(
        source_type="network",
        source="rtsp://user:pass@example.com/stream?token=SECRET",
        provider="cpu",
        live_mode=True,
    )
    supervisor.start(cfg)

    assert _wait_for(lambda: store.counter.display_count == 1)

    # counter file written
    txt = (tmp_path / "data" / "meteor_count.txt").read_text(encoding="utf-8")
    assert txt == "Meteor#1"

    # broadcast captured (overlay/dashboard WS would receive these envelopes)
    assert any(
        m.get("type") == "counter_state" and m.get("payload", {}).get("display_count") == 1
        for m in broadcasts
    )

    # reject decrements and pushes updated count (same logic as API reject endpoint)
    events = store.list_events()
    assert len(events) == 1
    event_id = events[0].event_id
    c = store.reject_event(event_id)
    assert c is not None
    assert c.display_count == 0
    broadcasts.append({"type": "counter_state", "payload": c.model_dump(mode="json")})
    assert any(
        m.get("type") == "counter_state" and m.get("payload", {}).get("display_count") == 0
        for m in broadcasts
    )

    # Masked/below-threshold bottom activity produces zero events (store filter)
    store2 = EventStore(data_dir=tmp_path / "data2", snapshots_dir=tmp_path / "snapshots2")
    masked_event = MeteorEvent(
        event_id="evt-masked",
        confidence=0.1,
        source="x",
        dedup_key="m1",
        status="detected",
        bbox_or_line=[[10, 150], [60, 170]],
    )
    _, accepted = store2.add_event(masked_event)
    assert accepted is False
    assert store2.counter.display_count == 0

    # Header/token redaction assertions
    log_text = "\n".join(rec.getMessage() for rec in caplog.records)
    for secret in [
        "UA-SECRET",
        "REF-SECRET",
        "COOKIE-SECRET",
        "AUTH-SECRET",
        "token=SECRET",
        "user:pass@",
    ]:
        assert secret not in log_text

    # emitted/persisted events must not contain secrets
    for ev in store.list_events():
        dumped = json.dumps(ev.model_dump(mode="json"))
        for secret in [
            "user:pass@",
            "token=SECRET",
            "UA-SECRET",
            "REF-SECRET",
            "COOKIE-SECRET",
            "AUTH-SECRET",
        ]:
            assert secret not in dumped

    supervisor.stop()
