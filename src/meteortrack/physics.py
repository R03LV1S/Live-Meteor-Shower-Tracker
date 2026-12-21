from __future__ import annotations

import math
from typing import Any

# Stable class identifiers (exported to CSV/Markdown and shown as badges).
METEOR = "meteor"
SLOW_OBJECT = "slow_object"
NOISE = "noise"
UNCERTAIN = "uncertain"

MIN_LENGTH_PX = 8.0
MIN_DURATION_S = 0.03
MAX_DURATION_S = 3.0
SLOW_SPEED_FRAC_S = 0.05  # frame widths per second
FAST_SPEED_FRAC_S = 20.0


def _num(value: Any) -> float | None:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _line_points(bbox_or_line: Any) -> tuple[tuple[float, float], tuple[float, float]] | None:
    if not isinstance(bbox_or_line, (list, tuple)) or len(bbox_or_line) != 2:
        return None
    p1, p2 = bbox_or_line
    if not isinstance(p1, (list, tuple)) or not isinstance(p2, (list, tuple)):
        return None
    if len(p1) < 2 or len(p2) < 2:
        return None
    x1, y1, x2, y2 = _num(p1[0]), _num(p1[1]), _num(p2[0]), _num(p2[1])
    if None in (x1, y1, x2, y2):
        return None
    return (x1, y1), (x2, y2)


def _round(value: float | None, digits: int) -> float | None:
    return round(value, digits) if value is not None else None


def streak_metrics(
    raw: dict[str, Any] | None = None,
    bbox_or_line: Any = None,
    *,
    plate_scale_px_per_deg: float | None = None,
) -> dict[str, Any]:
    """Physics of one detected streak from upstream metrics and the streak line.

    Values come from MetDetPy's target record when present (real distance,
    duration, speed, direction variance, relative brightness) and fall back to
    the two streak endpoints. Magnitudes are RELATIVE (no photometric zero
    point yet) - good for ranking, not for absolute photometry.
    """
    raw = raw or {}
    pts = _line_points(bbox_or_line)

    length = _num(raw.get("real_dist")) or _num(raw.get("fix_dist"))
    if length is None and pts:
        length = math.hypot(pts[1][0] - pts[0][0], pts[1][1] - pts[0][1])

    duration = _num(raw.get("fix_duration"))
    if duration is None:
        start, end = _num(raw.get("video_start_s")), _num(raw.get("video_end_s"))
        if start is not None and end is not None and end >= start:
            duration = end - start

    speed = _num(raw.get("fix_speed"))
    if speed is None and length is not None and duration and duration > 0:
        speed = length / duration

    angle = None
    if pts:
        angle = round(
            math.degrees(math.atan2(pts[1][1] - pts[0][1], pts[1][0] - pts[0][0])) % 360.0, 1
        )

    vs = raw.get("video_size")
    width = _num(vs[0]) if isinstance(vs, (list, tuple)) and len(vs) == 2 else None
    length_frac = (length / width) if length is not None and width else None
    speed_frac = (speed / width) if speed is not None and width else None

    cv = _num(raw.get("drct_cv"))
    linearity = round(1.0 / (1.0 + max(0.0, cv)), 3) if cv is not None else None

    brightness = _num(raw.get("relative_brightness"))
    rel_mag = (
        round(-2.5 * math.log10(max(brightness, 1e-6)), 2)
        if brightness is not None and brightness > 0
        else None
    )

    scale = _num(plate_scale_px_per_deg)
    return {
        "length_px": _round(length, 1),
        "length_deg": _round(length / scale, 3) if length is not None and scale else None,
        "duration_s": _round(duration, 3),
        "speed_px_s": _round(speed, 1),
        "speed_deg_s": _round(speed / scale, 2) if speed is not None and scale else None,
        "angle_deg": angle,
        "linearity": linearity,
        "points": int(_num(raw.get("num_pts")) or 0) or None,
        "brightness_rel": _round(brightness, 4),
        "relative_magnitude": rel_mag,
        "length_frame_frac": _round(length_frac, 4),
        "speed_frame_frac_s": _round(speed_frac, 4),
    }


def classify(metrics: dict[str, Any]) -> str:
    """Heuristic meteor / slow-object / noise split (never rejects by itself)."""
    length = _num(metrics.get("length_px"))
    duration = _num(metrics.get("duration_s"))
    speed_frac = _num(metrics.get("speed_frame_frac_s"))
    if length is not None and length < MIN_LENGTH_PX:
        return NOISE
    if duration is not None and duration < MIN_DURATION_S:
        return NOISE
    if speed_frac is not None and speed_frac > FAST_SPEED_FRAC_S:
        return NOISE
    if (duration is not None and duration > MAX_DURATION_S) or (
        speed_frac is not None and speed_frac < SLOW_SPEED_FRAC_S
    ):
        return SLOW_OBJECT
    if length is not None and duration is not None:
        return METEOR
    return UNCERTAIN


def summarize(
    raw: dict[str, Any] | None = None,
    bbox_or_line: Any = None,
    *,
    plate_scale_px_per_deg: float | None = None,
) -> dict[str, Any]:
    metrics = streak_metrics(raw, bbox_or_line, plate_scale_px_per_deg=plate_scale_px_per_deg)
    return {**metrics, "class": classify(metrics), "class_source": "heuristic"}
