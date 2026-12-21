from __future__ import annotations

import pytest

from meteortrack.camera import calibration, fov_degrees, load_camera, save_camera


def test_fov_math() -> None:
    # 36 mm sensor, 50 mm lens -> ~39.6 deg horizontally.
    assert round(fov_degrees(36.0, 50.0), 1) == 39.6


def test_calibration_with_frame_size() -> None:
    cam = {"sensor_width_mm": 36.0, "sensor_height_mm": 24.0, "focal_length_mm": 50.0}
    c = calibration(cam, (1920, 1080))
    assert c["fov_width_deg"] == pytest.approx(39.598, abs=0.01)
    assert c["fov_height_deg"] == pytest.approx(26.991, abs=0.01)
    assert c["pixel_scale_px_per_deg"] == pytest.approx(1920 / c["fov_width_deg"], abs=0.01)


def test_calibration_needs_full_lens_data() -> None:
    assert calibration({"sensor_width_mm": 36.0})["fov_width_deg"] is None


def test_camera_roundtrip(tmp_path) -> None:
    assert load_camera(tmp_path) == {
        "sensor_width_mm": None,
        "sensor_height_mm": None,
        "focal_length_mm": None,
        "rotation_deg": 0.0,
        "center_ra_deg": None,
        "center_dec_deg": None,
    }
    saved = save_camera(
        tmp_path,
        {
            "sensor_width_mm": 36,
            "sensor_height_mm": 24,
            "focal_length_mm": 50,
            "rotation_deg": 12,
            "center_ra_deg": 90,
            "center_dec_deg": -5,
        },
    )
    assert saved["sensor_width_mm"] == 36.0
    assert load_camera(tmp_path) == saved


@pytest.mark.parametrize(
    "bad",
    [
        {"sensor_width_mm": 0},
        {"focal_length_mm": -1},
        {"rotation_deg": 400},
        {"center_ra_deg": 361},
        {"center_dec_deg": -91},
        {"sensor_height_mm": "big"},
    ],
)
def test_camera_rejects_bad(tmp_path, bad: dict) -> None:
    with pytest.raises(ValueError):
        save_camera(tmp_path, bad)


def test_camera_routes(tmp_path) -> None:
    from fastapi.testclient import TestClient

    from meteortrack.server.app import create_app

    app = create_app(data_dir=tmp_path / "d", snapshots_dir=tmp_path / "s")
    client = TestClient(app, headers={"Host": "127.0.0.1"})
    r = client.get("/api/camera")
    assert r.status_code == 200
    assert r.json()["calibration"]["fov_width_deg"] is None
    r = client.put(
        "/api/camera",
        json={"sensor_width_mm": 36, "sensor_height_mm": 24, "focal_length_mm": 50},
    )
    assert r.status_code == 200
    assert r.json()["calibration"]["fov_width_deg"] > 0
    assert client.put("/api/camera", json={"rotation_deg": 999}).status_code == 400
