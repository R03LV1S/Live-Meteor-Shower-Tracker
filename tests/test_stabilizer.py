from __future__ import annotations

import cv2
import numpy as np

from meteortrack.stabilizer import FrameStabilizer


def _star_field(shift: tuple[int, int] = (0, 0)) -> np.ndarray:
    img = np.zeros((240, 320), dtype=np.uint8)
    rng = np.random.default_rng(7)
    for _ in range(35):
        y, x = int(rng.integers(20, 220)), int(rng.integers(20, 300))
        img[y, x] = 255
    if shift != (0, 0):
        m = np.float32([[1, 0, shift[1]], [0, 1, shift[0]]])
        img = cv2.warpAffine(img, m, (img.shape[1], img.shape[0]))
    img = cv2.GaussianBlur(img, (3, 3), 0.6)
    return img


def test_stabilizer_undoes_translation() -> None:
    base = _star_field()
    moved = _star_field((7, 5))  # shifted down 7, right 5
    st = FrameStabilizer(min_response=0.0)
    st.update(base)
    out = st.update(moved)
    assert st.locked
    total_dx, total_dy = st.total_shift
    assert abs(total_dx - 5) <= 1.0
    assert abs(total_dy - 7) <= 1.0
    inner = (slice(20, 220), slice(20, 300))
    err_aligned = np.abs(out.astype(int) - base.astype(int))[inner].mean()
    err_raw = np.abs(moved.astype(int) - base.astype(int))[inner].mean()
    assert err_aligned < err_raw * 0.6


def test_stabilizer_first_frame_passthrough() -> None:
    st = FrameStabilizer()
    base = _star_field()
    out = st.update(base)
    assert out is base
    assert not st.locked


def test_stabilizer_unlocks_on_blank_frames() -> None:
    st = FrameStabilizer(min_response=0.2)
    st.update(_star_field())
    out = st.update(np.zeros((240, 320), dtype=np.uint8))
    assert not st.locked
    assert out.dtype == np.uint8


def test_stabilizer_color_frame() -> None:
    base = cv2.cvtColor(_star_field(), cv2.COLOR_GRAY2BGR)
    moved = cv2.cvtColor(_star_field((4, 3)), cv2.COLOR_GRAY2BGR)
    st = FrameStabilizer(min_response=0.0)
    st.update(base)
    out = st.update(moved)
    assert out.shape == moved.shape
    assert out.ndim == 3
