from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from meteortrack.triangulation import (
    CameraView,
    closest_approach,
    enu_basis,
    geodetic_to_ecef,
    record_frame_size,
    record_points,
    triangulate_pair,
)

FRAME = (1920, 1080)


def _setup() -> tuple[CameraView, CameraView, tuple[float, float], tuple[float, float]]:
    point = geodetic_to_ecef(40.15, -3.0, 80000.0)

    def camera(lat: float) -> CameraView:
        origin = geodetic_to_ecef(lat, -3.0, 100.0)
        vec = enu_basis(lat, -3.0) @ (point - origin)
        vec = vec / np.linalg.norm(vec)
        az = math.degrees(math.atan2(vec[0], vec[1])) % 360
        alt = math.degrees(math.asin(vec[2]))
        return CameraView(
            latitude=lat,
            longitude=-3.0,
            altitude_m=100.0,
            azimuth_deg=az,
            center_altitude_deg=alt,
            fov_width_deg=60.0,
            fov_height_deg=40.0,
        )

    cam_a, cam_b = camera(40.0), camera(40.3)

    def pixel(cam: CameraView) -> tuple[float, float]:
        origin = geodetic_to_ecef(cam.latitude, cam.longitude, cam.altitude_m)
        vec = enu_basis(cam.latitude, cam.longitude) @ (point - origin)
        vec = vec / np.linalg.norm(vec)
        az = math.degrees(math.atan2(vec[0], vec[1])) % 360
        alt = math.degrees(math.asin(vec[2]))
        dx = ((az - cam.azimuth_deg + 540) % 360 - 180) * math.cos(
            math.radians(cam.center_altitude_deg)
        )
        dy = alt - cam.center_altitude_deg
        return (
            (dx / cam.fov_width_deg + 0.5) * FRAME[0],
            (0.5 - dy / cam.fov_height_deg) * FRAME[1],
        )

    return cam_a, cam_b, pixel(cam_a), pixel(cam_b)


def test_triangulate_recovers_known_point() -> None:
    cam_a, cam_b, pa, pb = _setup()
    out = triangulate_pair(cam_a, cam_b, pa, pb, FRAME, FRAME)
    assert abs(out["latitude"] - 40.15) < 0.05
    assert abs(out["longitude"] + 3.0) < 0.05
    assert abs(out["altitude_m"] - 80000.0) < 3000.0
    assert out["baseline_m"] == pytest.approx(33300, rel=0.05)
    assert out["convergence_angle_deg"] > 10


def test_closest_approach_geometry() -> None:
    d = np.array([1.0, 0.0, 0.0])
    assert closest_approach(np.zeros(3), d, np.array([0.0, 10.0, 0.0]), d) is None
    hit = closest_approach(
        np.zeros(3), d, np.array([5.0, 10.0, 0.0]), np.array([0.0, -1.0, 0.0])
    )
    assert hit is not None
    assert hit["point"][0] == pytest.approx(5.0)
    assert hit["point"][1] == pytest.approx(0.0)
    assert hit["miss_m"] == pytest.approx(0.0)


def test_record_helpers() -> None:
    assert record_points({"bbox_or_line": [[1, 2], [3, 4]]}) == ((1.0, 2.0), (3.0, 4.0))
    assert record_points({"bbox_or_line": [10, 20, 30, 40]}) == ((10.0, 20.0), (40.0, 60.0))
    with pytest.raises(ValueError):
        record_points({"bbox_or_line": None})
    assert record_frame_size({"raw": {"video_size": [1920, 1080]}}) == (1920, 1080)
    with pytest.raises(ValueError):
        record_frame_size({"raw": {}})


def test_triangulate_route(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from meteortrack.server.app import create_app

    cam_a, cam_b, pa, pb = _setup()
    run = tmp_path / "d" / "history" / "2026-12-21" / "r1"
    run.mkdir(parents=True)
    events = [
        {
            "event_id": "ea",
            "occurred_at_utc": "2026-12-21T22:00:00Z",
            "confidence": 0.9,
            "bbox_or_line": [[pa[0], pa[1]], [pa[0] + 10, pa[1] + 10]],
            "raw": {"video_size": [1920, 1080]},
        },
        {
            "event_id": "eb",
            "occurred_at_utc": "2026-12-21T22:00:01Z",
            "confidence": 0.8,
            "bbox_or_line": [[pb[0], pb[1]], [pb[0] + 10, pb[1] + 10]],
            "raw": {"video_size": [1920, 1080]},
        },
    ]
    (run / "events.jsonl").write_text(
        "".join(json.dumps(e) + "\n" for e in events), encoding="utf-8"
    )
    app = create_app(data_dir=tmp_path / "d", snapshots_dir=tmp_path / "s")
    client = TestClient(app, headers={"Host": "127.0.0.1"})
    payload = {
        "event_a": "ea",
        "event_b": "eb",
        "camera_a": cam_a.model_dump(),
        "camera_b": cam_b.model_dump(),
    }
    r = client.post("/api/triangulate", json=payload)
    assert r.status_code == 200
    body = r.json()
    assert body["start"]["altitude_m"] > 50000
    assert body["time_delta_s"] == 1.0
    assert body["track_length_km"] is not None
    assert client.post("/api/triangulate", json={**payload, "event_a": "nope"}).status_code == 404
