from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from meteortrack.astronomy import is_astronomically_dark, night_info, sun_altitude
from meteortrack.observer import load_observer, save_observer


def test_equator_darkness_ordering() -> None:
    info = night_info(date(2026, 3, 20), 0.0, 0.0)
    assert str(info["sunset"]).endswith("Z")
    assert info["dark_start"] > info["sunset"]
    assert info["dark_end"] > info["dark_start"]
    assert info["sunrise"] > info["dark_end"]
    assert 8 < info["dark_hours"] < 12
    assert 0.0 <= info["moon_illumination"] <= 1.0


def test_polar_day_has_no_darkness() -> None:
    info = night_info(date(2026, 6, 21), 80.0, 0.0)
    assert info["dark_start"] is None
    assert info["dark_end"] is None
    assert info["dark_hours"] is None


def test_london_winter_sun_times() -> None:
    info = night_info(date(2026, 12, 21), 51.5, -0.1)
    # Sanity ranges around the real 15:53 sunset / 08:04 sunrise (UTC).
    assert "15:30" <= info["sunset"][11:16] <= "16:15"
    assert "07:40" <= info["sunrise"][11:16] <= "08:30"
    assert info["dark_hours"] > 10


def test_sun_altitude_day_and_night() -> None:
    noon = datetime(2026, 3, 20, 12, 0, tzinfo=UTC)
    night = datetime(2026, 3, 20, 0, 0, tzinfo=UTC)
    assert sun_altitude(noon, 0.0, 0.0) > 60
    assert sun_altitude(night, 0.0, 0.0) < -60
    assert not is_astronomically_dark(noon, 0.0, 0.0)
    assert is_astronomically_dark(night, 0.0, 0.0)


def test_observer_roundtrip(tmp_path) -> None:
    assert load_observer(tmp_path) == {
        "latitude": None,
        "longitude": None,
        "auto_pause": False,
        "pause_on_clouds": False,
        "limiting_magnitude": None,
    }
    saved = save_observer(
        tmp_path,
        {
            "latitude": 51.5,
            "longitude": -0.1,
            "auto_pause": True,
            "pause_on_clouds": True,
            "limiting_magnitude": 6.0,
        },
    )
    assert saved == {
        "latitude": 51.5,
        "longitude": -0.1,
        "auto_pause": True,
        "pause_on_clouds": True,
        "limiting_magnitude": 6.0,
    }
    assert load_observer(tmp_path) == saved


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"latitude": 91, "longitude": 0},
        {"latitude": 0, "longitude": 181},
        {"latitude": "north", "longitude": 0},
    ],
)
def test_observer_rejects_bad(tmp_path, bad: dict) -> None:
    with pytest.raises(ValueError):
        save_observer(tmp_path, bad)


def test_sky_routes(tmp_path) -> None:
    from fastapi.testclient import TestClient

    from meteortrack.server.app import create_app

    app = create_app(data_dir=tmp_path / "d", snapshots_dir=tmp_path / "s")
    client = TestClient(app, headers={"Host": "127.0.0.1"})
    assert client.get("/api/observer").json() == {
        "latitude": None,
        "longitude": None,
        "auto_pause": False,
        "pause_on_clouds": False,
        "limiting_magnitude": None,
    }
    assert client.get("/api/astronomy/night").status_code == 400
    assert (
        client.put(
            "/api/observer", json={"latitude": 51.5, "longitude": -0.1, "auto_pause": True}
        ).status_code
        == 200
    )
    r = client.get("/api/astronomy/night?date=2026-12-21")
    assert r.status_code == 200
    assert r.json()["dark_hours"] > 0
    assert client.get("/api/astronomy/night?date=bad").status_code == 400
    r = client.get("/api/showers?date=2026-08-12")
    assert r.status_code == 200
    assert any(s["code"] == "PER" for s in r.json()["active"])
    assert client.get("/api/showers?date=bad").status_code == 400
