from __future__ import annotations

import math
from typing import Any

import cv2
import numpy as np

_MAX_WIDTH = 640


class FrameStabilizer:
    """Translation-only frame alignment for drifting or shaky cameras.

    Estimates the inter-frame shift with phase correlation on a downscaled
    grayscale copy, accumulates it against the lock's reference, and warps the
    full-resolution frame back. Low-confidence estimates return the frame
    untouched, so the Motion guard can still suppress detections.
    """

    def __init__(
        self,
        max_width: int = _MAX_WIDTH,
        min_response: float = 0.05,
        max_shift_frac: float = 0.3,
    ) -> None:
        self._max_width = int(max_width)
        self._min_response = float(min_response)
        self._max_shift_frac = float(max_shift_frac)
        self._prev: np.ndarray | None = None
        self._total = np.zeros(2, dtype=np.float64)
        self._locked = False
        self._last: dict[str, Any] = {
            "dx": 0.0,
            "dy": 0.0,
            "response": 0.0,
            "locked": False,
        }

    @property
    def locked(self) -> bool:
        return self._locked

    @property
    def total_shift(self) -> tuple[float, float]:
        return float(self._total[0]), float(self._total[1])

    def _small_gray(self, frame: np.ndarray) -> tuple[np.ndarray, float]:
        gray = frame
        if gray.ndim == 3:
            gray = cv2.cvtColor(gray, cv2.COLOR_BGR2GRAY)
        if gray.dtype != np.uint8:
            gray = cv2.convertScaleAbs(gray)
        h, w = gray.shape[:2]
        scale = min(1.0, self._max_width / float(w or 1))
        if scale < 1.0:
            gray = cv2.resize(
                gray,
                (max(1, int(w * scale)), max(1, int(h * scale))),
                interpolation=cv2.INTER_AREA,
            )
        return gray, scale

    def update(self, frame: np.ndarray) -> np.ndarray:
        gray, scale = self._small_gray(frame)
        if self._prev is None or self._prev.shape != gray.shape:
            self._prev = gray
            self._total[:] = 0
            self._locked = False
            return frame
        (dx, dy), response = cv2.phaseCorrelate(
            self._prev.astype(np.float32), gray.astype(np.float32)
        )
        self._prev = gray
        h, w = gray.shape[:2]
        limit = self._max_shift_frac * w
        if (
            response < self._min_response
            or not math.isfinite(dx)
            or not math.isfinite(dy)
            or abs(dx) > limit
            or abs(dy) > limit
        ):
            self._locked = False
            self._last = {
                "dx": float(dx),
                "dy": float(dy),
                "response": float(response),
                "locked": False,
            }
            return frame
        self._total[0] += dx
        self._total[1] += dy
        if abs(self._total[0]) > limit or abs(self._total[1]) > limit:
            self._total[:] = 0
            self._locked = False
            return frame
        tx, ty = self._total / max(scale, 1e-9)
        h_full, w_full = frame.shape[:2]
        mat = np.float32([[1, 0, -tx], [0, 1, -ty]])
        out = cv2.warpAffine(
            frame,
            mat,
            (w_full, h_full),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )
        self._locked = True
        self._last = {
            "dx": float(dx),
            "dy": float(dy),
            "response": float(response),
            "locked": True,
        }
        return out

    def status(self) -> dict[str, Any]:
        return {
            **self._last,
            "total_dx": float(self._total[0]),
            "total_dy": float(self._total[1]),
        }
