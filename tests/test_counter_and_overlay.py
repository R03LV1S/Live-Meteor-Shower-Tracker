from __future__ import annotations

import json
from pathlib import Path

import pytest

from meteortrack.contracts import MeteorEvent
from meteortrack.events.store import EventStore
from meteortrack.server.app import create_app


def test_counter_offset_increment_and_reject(tmp_path: Path):
    store = EventStore(data_dir=tmp_path / "data", snapshots_dir=tmp_path / "snapshots")
    store.adjust_counter(base_offset=67)
    event = MeteorEvent(event_id="e1", confidence=0.9, source="test.mp4", dedup_key="k1")
    stored, accepted = store.add_event(event)
    assert accepted is True
    counter = store.counter
    assert counter.base_offset == 67
    assert counter.auto_confirmed_count == 1
    assert counter.display_count == 68

    txt = (tmp_path / "data" / "meteor_count.txt").read_text(encoding="utf-8")
    assert txt == "Meteor#68"

    # reject should undo in auto_with_undo mode
    store.reject_event("e1")
    counter2 = store.counter
    assert counter2.display_count == 67
    txt2 = (tmp_path / "data" / "meteor_count.txt").read_text(encoding="utf-8")
    assert txt2 == "Meteor#67"


def test_confirm_required_holds_count_until_confirmed(tmp_path: Path):
    store = EventStore(data_dir=tmp_path / "data", snapshots_dir=tmp_path / "snapshots")
    store.adjust_counter(base_offset=10)
    store.set_counting_mode("confirm_required")

    event = MeteorEvent(event_id="e2", confidence=0.9, source="test.mp4", dedup_key="k2")
    _, accepted = store.add_event(event)
    assert accepted is False
    assert store.counter.display_count == 10  # held

    store.confirm_event("e2")
    assert store.counter.display_count == 11


def test_atomic_counter_write_safety(tmp_path: Path):
    store = EventStore(data_dir=tmp_path / "data", snapshots_dir=tmp_path / "snapshots")
    store.adjust_counter(base_offset=1)
    # file exists and is valid json
    data = json.loads((tmp_path / "data" / "counter_state.json").read_text(encoding="utf-8"))
    assert data["display_count"] == 1
    assert (tmp_path / "data" / "meteor_count.txt").exists()
    # no temp file left behind
    assert not (tmp_path / "data" / "counter_state.tmp").exists()
    assert not (tmp_path / "data" / "meteor_count.tmp").exists()


def test_overlay_routes_and_ws(tmp_path: Path):
    app = create_app(data_dir=tmp_path / "data", snapshots_dir=tmp_path / "snapshots")
    # Verify routes exist
    paths = {getattr(r, "path", None) for r in app.routes}
    assert "/" in paths
    assert "/overlay" in paths
    assert "/api/health" in paths
    assert "/api/events" in paths
    assert "/api/overlay/state" in paths
    assert "/ws" in paths
    assert "/ws/overlay" in paths

    # Overlay HTML is transparent and has no external assets
    from meteortrack.server.app import STATIC_DIR
    overlay_html = (STATIC_DIR / "overlay.html").read_text(encoding="utf-8")
    assert "transparent" in overlay_html.lower()
    assert "Meteor#" in overlay_html
    assert "http://" not in overlay_html.lower().replace("ws://", "")
    assert "https://" not in overlay_html.lower().replace("wss://", "")
    assert "<script src=" not in overlay_html.lower()
    assert "<link href=" not in overlay_html.lower()

    # API state works via store
    state = app.state.store.get_overlay_state()
    assert state["text"] == "Meteor#0"
    app.state.store.adjust_counter(delta=1)
    assert (tmp_path / "data" / "meteor_count.txt").read_text(encoding="utf-8") == "Meteor#1"


def test_core_routes(tmp_path: Path):
    app = create_app(data_dir=tmp_path / "data", snapshots_dir=tmp_path / "snapshots")
    # health
    h = app.state.health.model_dump(mode="json")
    assert "status" in h
    assert "provider" in h
    # events
    assert app.state.store.list_events() == []
    # index exists
    from meteortrack.server.app import STATIC_DIR
    assert (STATIC_DIR / "index.html").exists()
    assert (STATIC_DIR / "overlay.html").exists()


def test_custom_label_simple_and_shorthand(tmp_path: Path):
    store = EventStore(data_dir=tmp_path / "data", snapshots_dir=tmp_path / "snapshots")
    store.adjust_counter(delta=42)

    # Plain label (no placeholder): number appended automatically, spaces kept.
    store.set_format_template("Geminids Meteor Count: ")
    assert store.counter.format_template == "Geminids Meteor Count: {count}"
    assert store.get_overlay_state()["text"] == "Geminids Meteor Count: 42"
    assert (tmp_path / "data" / "meteor_count.txt").read_text(encoding="utf-8") == "Geminids Meteor Count: 42"

    # "##" shorthand means the same thing.
    store.set_format_template("Geminids Meteor Count: ##")
    assert store.get_overlay_state()["text"] == "Geminids Meteor Count: 42"

    # Explicit placeholder still works.
    store.set_format_template("Count: {count}")
    assert store.get_overlay_state()["text"] == "Count: 42"

    # Stray braces are rejected with a clear error.
    with pytest.raises(ValueError):
        store.set_format_template("bad {name} label")
