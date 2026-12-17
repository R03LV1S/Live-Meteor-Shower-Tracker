from __future__ import annotations

import cv2
import numpy as np

from meteortrack.detector.metdet_adapter import _CameraMotionGuard


def _textured_frame(h: int = 120, w: int = 160, seed: int = 7) -> np.ndarray:
    """Blocky random texture — structure phase correlation needs (pure noise has none)."""
    rng = np.random.default_rng(seed)
    coarse = rng.integers(0, 255, size=(h // 8, w // 8), dtype=np.uint8)
    return cv2.resize(coarse, (w, h), interpolation=cv2.INTER_NEAREST)[..., None].repeat(3, axis=2)


def _panned(frame: np.ndarray, dx: int) -> np.ndarray:
    return np.roll(frame, dx, axis=1)


def _guard(**kw) -> _CameraMotionGuard:
    defaults = dict(enabled=True, shift_px=6.0, fps=25.0, stride=1, tail_seconds=2.0)
    defaults.update(kw)
    return _CameraMotionGuard(**defaults)


def test_static_camera_not_suppressed() -> None:
    g = _guard()
    frame = _textured_frame()
    suppressed_any = False
    for i in range(0, 60, 2):
        suppressed_any |= g.update(frame, i)
    assert not suppressed_any
    assert len(g.windows) == 0
    assert not g.overlaps_suppression(10, 20)


def test_panning_camera_suppressed_and_windowed() -> None:
    g = _guard()
    frame = _textured_frame()
    # Pan 12px per frame: global translation far above the 6px threshold.
    for i in range(0, 40, 2):
        g.update(_panned(frame, (i // 2) * 12), i)
    assert g.windows, "motion window should be recorded"
    ws, we = g.windows[-1]
    assert ws <= 4 and we >= 30
    # A detection overlapping the pan window is suppressed...
    assert g.overlaps_suppression(ws, we)
    # ...but one clearly after the settling tail is not.
    assert not g.overlaps_suppression(we + 200, we + 300)


def test_settling_tail_after_motion_stops() -> None:
    g = _guard(fps=25.0, tail_seconds=2.0)  # tail = 50 frames
    frame = _textured_frame()
    last_moving = 0
    for i in range(0, 20, 2):
        g.update(_panned(frame, (i // 2) * 12), i)
        last_moving = i
    # Motion stops; suppression must persist through the tail window.
    # (The pan->static transition frame itself still reads as motion, correctly
    # extending the tail; from ~last_moving+62 onward everything must be clear.)
    assert g.update(frame, last_moving + 10) is True
    assert g.overlaps_suppression(last_moving + 5, last_moving + 15)
    still = False
    for i in range(last_moving + 70, last_moving + 200, 2):
        still = g.update(frame, i)
    assert not still


def test_disabled_guard_never_suppresses() -> None:
    g = _guard(enabled=False)
    frame = _textured_frame()
    for i in range(0, 40, 2):
        assert g.update(_panned(frame, i * 6), i) is False
    assert not g.overlaps_suppression(0, 100)


def test_real_meteor_bright_dot_does_not_trigger_guard() -> None:
    """A small bright fast-moving streak (<1% of pixels) must not look like camera motion."""
    g = _guard()
    frame = _textured_frame()
    base = frame.copy()
    for i in range(0, 40, 2):
        f = base.copy()
        # Draw a small bright streak moving across the frame (meteor-like).
        x0 = 10 + i * 3
        cv2.line(f, (x0, 20), (x0 + 15, 25), (255, 255, 255), 2)
        assert g.update(f, i) is False, f"meteor frame {i} wrongly suppressed"
    assert not g.overlaps_suppression(0, 100)
