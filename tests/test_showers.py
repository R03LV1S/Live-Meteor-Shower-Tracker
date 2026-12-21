from __future__ import annotations

from datetime import date

from meteortrack.showers import active_showers, best_shower


def test_perseids_peak() -> None:
    active = active_showers(date(2026, 8, 12))
    assert "PER" in [s["code"] for s in active]
    assert best_shower(date(2026, 8, 12))["code"] == "PER"


def test_geminids_peak() -> None:
    assert best_shower(date(2026, 12, 14))["code"] == "GEM"


def test_quadrantids_window_wraps_new_year() -> None:
    codes = [s["code"] for s in active_showers(date(2026, 12, 30))]
    assert "QUA" in codes
    assert "QUA" in [s["code"] for s in active_showers(date(2026, 1, 3))]


def test_quiet_date_has_no_showers() -> None:
    assert active_showers(date(2026, 2, 1)) == []
    assert best_shower(date(2026, 2, 1)) is None
