from __future__ import annotations

from meteortrack.zhr import estimate_for_records, estimate_zhr


def test_estimate_zhr_basic() -> None:
    assert estimate_zhr(count=10, hours=1.0, radiant_alt_deg=90.0, limiting_mag=6.5) == 10.0


def test_estimate_zhr_altitude_and_limiting_mag() -> None:
    # sin(30) = 0.5 doubles the rate; r^(6.5-5.5) = 2.5 doubles it again.
    assert estimate_zhr(count=10, hours=1.0, radiant_alt_deg=30.0, limiting_mag=5.5) == 50.0


def test_estimate_zhr_missing_inputs() -> None:
    assert estimate_zhr(count=10, hours=None, radiant_alt_deg=60.0, limiting_mag=6.0) is None
    assert estimate_zhr(count=10, hours=1.0, radiant_alt_deg=60.0, limiting_mag=None) is None
    assert estimate_zhr(count=10, hours=1.0, radiant_alt_deg=-10.0, limiting_mag=6.0) is None
    assert estimate_zhr(count=10, hours=0.0, radiant_alt_deg=60.0, limiting_mag=6.0) is None


def test_estimate_for_records() -> None:
    records = [
        {"occurred_at_utc": "2026-12-21T22:00:00Z"},
        {"occurred_at_utc": "2026-12-21T23:00:00Z"},
    ]
    out = estimate_for_records(
        records,
        shower={"code": "GEM", "radiant_ra_deg": 112.0, "radiant_dec_deg": 33.0},
        observer={"latitude": 51.5, "longitude": -0.1, "limiting_magnitude": 6.0},
    )
    assert out["count"] == 2
    assert out["effective_hours"] == 1.0
    assert out["radiant_altitude_deg"] is not None
    assert out["zhr"] is not None


def test_estimate_for_records_without_observer_or_shower() -> None:
    out = estimate_for_records([{"occurred_at_utc": "2026-12-21T22:00:00Z"}])
    assert out["zhr"] is None
    assert out["effective_hours"] is None


def test_zhr_route(tmp_path) -> None:
    from fastapi.testclient import TestClient

    from meteortrack.server.app import create_app

    app = create_app(data_dir=tmp_path / "d", snapshots_dir=tmp_path / "s")
    client = TestClient(app, headers={"Host": "127.0.0.1"})
    r = client.get("/api/zhr?date=2026-12-21")
    assert r.status_code == 200
    assert r.json()["zhr"] is None  # no events yet
    assert client.get("/api/zhr?date=bad").status_code == 400
