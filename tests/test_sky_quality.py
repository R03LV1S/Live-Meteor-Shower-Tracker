from __future__ import annotations

import numpy as np

from meteortrack.sky_quality import SkyMonitor, measure_frame


def _dark_frame(stars: int = 8) -> np.ndarray:
    frame = np.full((240, 320), 5, dtype=np.uint8)
    for i in range(stars):
        frame[20 + i * 10, 30 + i * 15] = 255
    return frame


def test_measure_dark_frame() -> None:
    m = measure_frame(_dark_frame())
    assert m["background"] == 5.0
    assert m["stars"] >= 8
    assert 20.0 <= m["sqm_like"] <= 22.0
    assert m["sqm_calibrated"] is False


def test_measure_bright_frame() -> None:
    m = measure_frame(np.full((100, 100), 200, dtype=np.uint8))
    assert m["sqm_like"] <= 17.0


def test_measure_color_frame() -> None:
    m = measure_frame(np.zeros((60, 80, 3), dtype=np.uint8))
    assert m["background"] == 0.0
    assert m["sqm_like"] == 22.0


def test_monitor_detects_clouds() -> None:
    mon = SkyMonitor()
    for _ in range(6):
        mon.update({"stars": 20, "background": 10.0})
    out = mon.update({"stars": 2, "background": 12.0})
    assert out["status"] == "cloudy"
    assert out["star_baseline"] == 20


def test_monitor_detects_dawn() -> None:
    mon = SkyMonitor()
    for _ in range(6):
        mon.update({"stars": 20, "background": 10.0})
    assert mon.update({"stars": 10, "background": 40.0})["status"] == "dawn"


def test_monitor_daylight_and_unknown() -> None:
    assert SkyMonitor().update({"stars": 0, "background": 100})["status"] == "daylight"
    assert SkyMonitor().update({"stars": 0, "background": 10})["status"] == "unknown"
