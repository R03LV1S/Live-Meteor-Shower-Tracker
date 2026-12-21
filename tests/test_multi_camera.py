from __future__ import annotations

import pytest

from meteortrack.contracts import MeteorEvent, StreamConfig
from meteortrack.events.store import EventStore
from meteortrack.ingest.multi_camera import MultiCameraManager


class FakeSup:
    def __init__(self) -> None:
        self.snapshots_dir = ""
        self.clips_dir = ""
        self.on_event = None
        self.on_health = None
        self.running = False
        self.config: StreamConfig | None = None
        self.stopped = 0

    def start(self, config: StreamConfig) -> None:
        self.running = True
        self.config = config

    def stop(self) -> None:
        self.running = False
        self.stopped += 1

    def status(self) -> dict:
        return {
            "running": self.running,
            "health": {
                "ingest_state": "STREAMING" if self.running else "STOPPED",
                "last_error": None,
            },
            "config": self.config.model_dump(mode="json") if self.config else None,
        }


def _event(i: int = 1, conf: float = 0.9) -> MeteorEvent:
    return MeteorEvent(event_id=f"e{i}", confidence=conf, source="test")


def _store(tmp_path) -> EventStore:
    return EventStore(data_dir=tmp_path / "d", snapshots_dir=tmp_path / "s")


def test_new_run_does_not_move_legacy_pointer(tmp_path) -> None:
    store = _store(tmp_path)
    store.begin_run()
    first = store.current_run
    store.new_run()
    assert store.current_run == first


def test_explicit_run_routing(tmp_path) -> None:
    store = _store(tmp_path)
    run = store.new_run()
    store.add_event(_event(), run=run)
    assert len(store.run_records(run)) == 1
    assert store.current_run is None


def test_manager_runs_two_cameras(tmp_path) -> None:
    store = _store(tmp_path)
    store.begin_run()
    main_run = store.current_run
    made: list[FakeSup] = []

    def factory() -> FakeSup:
        sup = FakeSup()
        made.append(sup)
        return sup

    mgr = MultiCameraManager(store=store, supervisor_factory=factory, max_sources=2)
    a = mgr.start("cam1", StreamConfig(source_type="file", source="a.mp4"))
    b = mgr.start("cam2", StreamConfig(source_type="file", source="b.mp4"))
    assert a["run_id"] != b["run_id"]
    assert store.current_run == main_run  # extra cameras never move the legacy pointer

    made[0].on_event(_event(1))
    made[1].on_event(_event(2, 0.8))
    items = {i["id"]: i for i in mgr.list()}
    assert items["cam1"]["counted"] == 1
    assert items["cam2"]["counted"] == 1
    assert items["cam1"]["running"] is True

    with pytest.raises(ValueError):
        mgr.start("cam3", StreamConfig(source_type="file", source="c.mp4"))  # at capacity
    with pytest.raises(ValueError):
        mgr.start("cam1", StreamConfig(source_type="file", source="a.mp4"))  # already running

    assert mgr.stop("cam1") is True
    items = {i["id"]: i for i in mgr.list()}
    assert items["cam1"]["running"] is False
    mgr.start("cam3", StreamConfig(source_type="file", source="c.mp4"))  # slot freed
    mgr.stop_all()


def test_camera_routes(tmp_path) -> None:
    from fastapi.testclient import TestClient

    from meteortrack.server.app import create_app

    def factory() -> FakeSup:
        return FakeSup()

    app = create_app(
        data_dir=tmp_path / "d",
        snapshots_dir=tmp_path / "s",
        camera_factory=factory,
    )
    client = TestClient(app, headers={"Host": "127.0.0.1"})
    r = client.post(
        "/api/cameras/start",
        json={"id": "cam1", "source_type": "file", "source": "a.mp4"},
    )
    assert r.status_code == 200
    assert client.get("/api/cameras").json()["items"][0]["id"] == "cam1"
    assert client.post("/api/cameras/stop", json={"id": "cam1"}).json()["ok"] is True
    assert (
        client.post("/api/cameras/start", json={"id": "x", "source_type": "file"}).status_code
        == 422
    )
