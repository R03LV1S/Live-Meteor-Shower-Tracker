from __future__ import annotations

from datetime import UTC, datetime

from meteortrack.contracts import StreamConfig
from meteortrack.darkness_guard import DarknessGuard

CFG = StreamConfig(source_type="file", source="C:/videos/meteor.mp4")


class FakeSupervisor:
    def __init__(self, running: bool = True) -> None:
        self.running = running
        self.config = CFG.model_dump(mode="json") if running else None
        self.starts = 0
        self.stops = 0

    def status(self) -> dict:
        return {"running": self.running, "config": self.config}

    def stop(self) -> None:
        self.running = False
        self.stops += 1

    def start(self, cfg: StreamConfig) -> None:
        self.running = True
        self.starts += 1
        self.config = cfg.model_dump(mode="json")


def _guard(
    sup: FakeSupervisor,
    settings: dict,
    clock: list[datetime],
    sky: dict | None = None,
    cloud_retry_s: float = 900.0,
) -> DarknessGuard:
    return DarknessGuard(
        supervisor=lambda: sup,
        settings=lambda: settings,
        now=lambda: clock[0],
        sky=(lambda: sky) if sky is not None else None,
        cloud_retry_s=cloud_retry_s,
    )


def test_guard_pauses_in_daylight_and_resumes_at_night() -> None:
    sup = FakeSupervisor()
    settings = {"latitude": 51.5, "longitude": -0.1, "auto_pause": True}
    clock = [datetime(2026, 12, 21, 12, 0, tzinfo=UTC)]  # daylight
    guard = _guard(sup, settings, clock)
    assert guard.tick() == "paused"
    assert sup.stops == 1 and not sup.running
    assert guard.tick() is None  # already paused
    clock[0] = datetime(2026, 12, 21, 23, 0, tzinfo=UTC)  # dark
    assert guard.tick() == "resumed"
    assert sup.starts == 1 and sup.running


def test_guard_manual_stop_wins() -> None:
    sup = FakeSupervisor()
    settings = {"latitude": 51.5, "longitude": -0.1, "auto_pause": True}
    clock = [datetime(2026, 12, 21, 12, 0, tzinfo=UTC)]
    guard = _guard(sup, settings, clock)
    assert guard.tick() == "paused"
    guard.user_stopped()
    clock[0] = datetime(2026, 12, 21, 23, 0, tzinfo=UTC)
    assert guard.tick() is None
    assert sup.starts == 0


def test_guard_pauses_on_sustained_clouds_and_retries() -> None:
    sup = FakeSupervisor()
    settings = {
        "latitude": 51.5,
        "longitude": -0.1,
        "auto_pause": True,
        "pause_on_clouds": True,
    }
    sky = {"status": "cloudy"}
    clock = [datetime(2026, 12, 21, 23, 0, tzinfo=UTC)]  # dark
    guard = _guard(sup, settings, clock, sky=sky, cloud_retry_s=600)
    assert guard.tick() is None  # first cloudy sample
    assert guard.tick() is None
    assert guard.tick() == "paused"  # sustained for 3 ticks
    assert not sup.running
    clock[0] = clock[0].replace(minute=10)
    assert guard.tick() == "resumed"  # retry after the cooldown
    assert sup.running


def test_guard_ignores_clouds_when_disabled() -> None:
    sup = FakeSupervisor()
    settings = {"latitude": 51.5, "longitude": -0.1, "auto_pause": True, "pause_on_clouds": False}
    clock = [datetime(2026, 12, 21, 23, 0, tzinfo=UTC)]
    guard = _guard(sup, settings, clock, sky={"status": "cloudy"})
    for _ in range(5):
        assert guard.tick() is None
    assert sup.stops == 0


def test_guard_disabled_or_without_location_does_nothing() -> None:
    sup = FakeSupervisor()
    clock = [datetime(2026, 12, 21, 12, 0, tzinfo=UTC)]
    for settings in (
        {"latitude": 51.5, "longitude": -0.1, "auto_pause": False},
        {"latitude": None, "longitude": None, "auto_pause": True},
    ):
        guard = _guard(sup, settings, clock)
        assert guard.tick() is None
    assert sup.stops == 0
