from __future__ import annotations

from meteortrack.physics import (
    METEOR,
    NOISE,
    SLOW_OBJECT,
    UNCERTAIN,
    classify,
    streak_metrics,
    summarize,
)


def test_metrics_from_upstream_fields() -> None:
    raw = {
        "real_dist": 240.0,
        "fix_duration": 0.4,
        "drct_cv": 0.1,
        "relative_brightness": 100.0,
        "video_size": [1920, 1080],
        "num_pts": 8,
    }
    m = streak_metrics(raw, [[100, 100], [340, 100]])
    assert m["length_px"] == 240.0
    assert m["duration_s"] == 0.4
    assert m["speed_px_s"] == 600.0
    assert m["angle_deg"] == 0.0
    assert m["linearity"] == 0.909
    assert m["points"] == 8
    assert m["length_frame_frac"] == 0.125
    assert m["relative_magnitude"] == -5.0  # -2.5 * log10(100)


def test_metrics_fall_back_to_endpoints() -> None:
    m = streak_metrics({}, [[0, 0], [30, 40]])
    assert m["length_px"] == 50.0
    assert m["speed_px_s"] is None  # no duration available
    assert m["angle_deg"] == 53.1


def test_plate_scale_gives_degrees() -> None:
    m = streak_metrics({"real_dist": 100.0}, None, plate_scale_px_per_deg=50.0)
    assert m["length_deg"] == 2.0


def test_classify() -> None:
    assert classify({"length_px": 4, "duration_s": 0.5}) == NOISE
    assert classify({"length_px": 100, "duration_s": 0.01}) == NOISE
    assert classify({"length_px": 100, "duration_s": 10.0}) == SLOW_OBJECT
    assert classify({"length_px": 100, "duration_s": 0.5, "speed_frame_frac_s": 0.001}) == SLOW_OBJECT
    assert classify({"length_px": 100, "duration_s": 0.5, "speed_frame_frac_s": 0.2}) == METEOR
    assert classify({}) == UNCERTAIN


def test_summarize_marks_heuristic() -> None:
    s = summarize({"real_dist": 100.0, "fix_duration": 0.2}, None)
    assert s["class"] == METEOR
    assert s["class_source"] == "heuristic"
