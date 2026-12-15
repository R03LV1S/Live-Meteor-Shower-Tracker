from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from meteortrack.contracts import MaskConfig, NormalizedRect


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def normalized_rect_to_pixels(
    rect: NormalizedRect, width: int, height: int
) -> tuple[int, int, int, int]:
    x1 = int(round(_clamp01(rect.x) * width))
    y1 = int(round(_clamp01(rect.y) * height))
    x2 = int(round(_clamp01(rect.x + rect.w) * width))
    y2 = int(round(_clamp01(rect.y + rect.h) * height))
    x1 = max(0, min(width, x1))
    y1 = max(0, min(height, y1))
    x2 = max(0, min(width, x2))
    y2 = max(0, min(height, y2))
    if x2 < x1:
        x1, x2 = x2, x1
    if y2 < y1:
        y1, y2 = y2, y1
    return x1, y1, x2, y2


def generate_mask_image(config: MaskConfig, width: int, height: int) -> np.ndarray:
    """Return a uint8 mask image (H,W) where 255=keep and 0=exclude."""
    if width <= 0 or height <= 0:
        raise ValueError("width and height must be positive")
    mask = np.full((height, width), 255, dtype=np.uint8)
    for rect in config.exclusion_rects:
        x1, y1, x2, y2 = normalized_rect_to_pixels(rect, width, height)
        if x2 > x1 and y2 > y1:
            mask[y1:y2, x1:x2] = 0
    return mask


def save_mask_png(mask: np.ndarray, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ok = cv2.imwrite(str(path), mask)
    if not ok:
        raise OSError(f"Failed to write mask PNG: {path}")
    return path


def load_mask_png(path: str | Path) -> np.ndarray:
    path = Path(path)
    data = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if data is None:
        raise FileNotFoundError(f"Mask not found or unreadable: {path}")
    # Normalize to strict binary convention (white keep, black exclude)
    _, binary = cv2.threshold(data, 127, 255, cv2.THRESH_BINARY)
    return binary


def resize_mask_to_frame(mask: np.ndarray, width: int, height: int) -> np.ndarray:
    if mask.shape[0] == height and mask.shape[1] == width:
        return mask
    return cv2.resize(mask, (width, height), interpolation=cv2.INTER_NEAREST)


def ensure_mask_for_frame(
    *,
    mask_path: str | Path | None,
    mask_config: MaskConfig | None,
    frame_width: int,
    frame_height: int,
    out_path: str | Path,
) -> Path | None:
    """Return a mask PNG path sized to the frame, or None if no mask requested."""
    if mask_path:
        mask = load_mask_png(mask_path)
        mask = resize_mask_to_frame(mask, frame_width, frame_height)
        return save_mask_png(mask, out_path)
    if mask_config and mask_config.exclusion_rects:
        mask = generate_mask_image(mask_config, frame_width, frame_height)
        return save_mask_png(mask, out_path)
    return None
