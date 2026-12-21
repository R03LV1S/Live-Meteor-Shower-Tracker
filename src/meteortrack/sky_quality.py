from __future__ import annotations

import math
from collections import deque
from typing import Any

import cv2
import numpy as np

_MAX_WIDTH = 640
_STAR_MAX_AREA = 400
_MIN_BASELINE_SAMPLES = 5


def _gray(frame: Any) -> np.ndarray:
    if frame is None:
        return np.zeros((1, 1), dtype=np.uint8)
    arr = np.asarray(frame)
    if arr.ndim == 3:
        arr = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY)
    if arr.dtype != np.uint8:
        arr = cv2.convertScaleAbs(arr)
    h, w = arr.shape[:2]
    if w > _MAX_WIDTH:
        scale = _MAX_WIDTH / float(w)
        arr = cv2.resize(arr, (_MAX_WIDTH, max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
    return arr


def measure_frame(frame: Any) -> dict[str, Any]:
    """Background level, star count and an uncalibrated SQM-like value for one frame.

    The SQM-like number is a monotonic proxy from the frame's median sky level,
    NOT a calibrated mag/arcsec^2 reading - `sqm_calibrated` is always False
    until a photometric zero point exists.
    """
    gray = _gray(frame)
    bg = float(np.median(gray))
    mad = float(np.median(np.abs(gray.astype(np.float32) - bg)))
    threshold = bg + max(8.0, 5.0 * mad)
    binary = (gray > threshold).astype(np.uint8)
    num, _, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    stars = 0
    for i in range(1, num):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if 1 <= area <= _STAR_MAX_AREA:
            stars += 1
    sqm_like = max(14.0, min(22.0, 22.0 - 2.5 * math.log10(max(bg, 1.0))))
    return {
        "background": round(bg, 2),
        "noise": round(mad, 2),
        "stars": stars,
        "star_coverage": round(float(binary.mean()), 4),
        "sqm_like": round(sqm_like, 2),
        "sqm_calibrated": False,
    }


class SkyMonitor:
    """Turns frame metrics into clear/cloudy/dawn/daylight with a rolling baseline."""

    def __init__(self, window: int = 30, min_baseline_stars: int = 6) -> None:
        self._stars: deque[int] = deque(maxlen=window)
        self._bg: deque[float] = deque(maxlen=window)
        self._min_baseline = min_baseline_stars

    @staticmethod
    def _median(values: deque[Any]) -> Any:
        ordered = sorted(values)
        return ordered[len(ordered) // 2]

    def update(self, metrics: dict[str, Any]) -> dict[str, Any]:
        stars = int(metrics.get("stars") or 0)
        bg = float(metrics.get("background") or 0.0)
        base_stars = (
            self._median(self._stars) if len(self._stars) >= _MIN_BASELINE_SAMPLES else None
        )
        base_bg = self._median(self._bg) if len(self._bg) >= _MIN_BASELINE_SAMPLES else None
        status = "unknown"
        if bg >= 60.0:
            status = "daylight"
        elif base_bg is not None and bg >= max(25.0, base_bg * 2.2 + 5.0):
            status = "dawn"
        elif base_stars is not None and base_stars >= self._min_baseline and stars < 0.35 * base_stars:
            status = "cloudy"
        elif stars >= 3:
            status = "clear"
        self._stars.append(stars)
        self._bg.append(bg)
        return {
            **metrics,
            "status": status,
            "star_baseline": base_stars,
            "background_baseline": base_bg,
        }
