from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from meteortrack.contracts import MaskConfig, NormalizedRect
from meteortrack.mask.generator import generate_mask_image, save_mask_png


def make_synthetic_video(
    path: Path, *, width: int = 320, height: int = 180, fps: int = 20, seconds: int = 5
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, fps, (width, height))
    assert writer.isOpened(), "VideoWriter failed to open (mp4v codec required)"

    rng = np.random.default_rng(42)
    total = fps * seconds
    y_cut = int(height * 0.75)  # top 75% sky, bottom 25% excluded
    for i in range(total):
        frame = np.zeros((height, width, 3), dtype=np.uint8)
        # faint stars/noise
        noise = rng.integers(0, 12, size=(height, width, 1), dtype=np.uint8)
        frame[:, :, :] = noise

        # bright linear upper-sky streak (top region only)
        x1 = 20 + i * 4
        y1 = 15 + i * 2
        x2 = x1 + 25
        y2 = y1 + 8
        if y2 < y_cut - 5 and x2 < width - 5:
            cv2.line(frame, (x1, y1), (x2, y2), (255, 255, 255), 2)

        # flashing UI noise in bottom 25% (should be excluded by mask)
        if i % 2 == 0:
            cv2.rectangle(frame, (10, y_cut + 5), (120, height - 5), (0, 255, 255), -1)
            cv2.putText(
                frame,
                "LIVE CHAT",
                (15, height - 10),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (255, 255, 255),
                1,
            )
        else:
            cv2.rectangle(frame, (140, y_cut + 8), (260, height - 8), (255, 0, 255), -1)

        writer.write(frame)

    writer.release()
    return path


def test_mask_excludes_bottom_25_percent(tmp_path: Path):
    width, height = 320, 180
    cfg = MaskConfig(exclusion_rects=[NormalizedRect(x=0.0, y=0.75, w=1.0, h=0.25)])
    mask = generate_mask_image(cfg, width, height)

    # Top 75% should be kept (255)
    assert np.all(mask[: int(height * 0.75), :] == 255)
    # Bottom 25% should be excluded (0)
    assert np.all(mask[int(height * 0.75) :, :] == 0)

    out = save_mask_png(mask, tmp_path / "mask.png")
    saved = cv2.imread(str(out), cv2.IMREAD_GRAYSCALE)
    assert saved is not None
    assert np.all(saved[int(height * 0.75) :, :] == 0)


def test_synthetic_video_and_no_masked_false_triggers(tmp_path: Path):
    width, height, fps, seconds = 320, 180, 20, 5
    video_path = make_synthetic_video(
        tmp_path / "synthetic.mp4", width=width, height=height, fps=fps, seconds=seconds
    )
    assert video_path.exists()

    cap = cv2.VideoCapture(str(video_path))
    assert cap.isOpened()
    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    assert frame_count == fps * seconds

    cfg = MaskConfig(exclusion_rects=[NormalizedRect(x=0.0, y=0.75, w=1.0, h=0.25)])
    mask = generate_mask_image(cfg, width, height)

    y_cut = int(height * 0.75)
    false_triggers = 0
    saw_upper_streak = 0

    while True:
        ok, frame = cap.read()
        if not ok:
            break
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        # naive "activity" detection: bright pixels
        _, bright = cv2.threshold(gray, 200, 255, cv2.THRESH_BINARY)

        # Masked region: any bright activity here would be a false trigger source.
        masked_bright = cv2.bitwise_and(bright, bright, mask=(255 - mask))
        if int(np.count_nonzero(masked_bright)) > 0:
            # The synthetic video intentionally has flashing UI here; mask must exclude it.
            # So a "trigger" should be considered only after applying mask.
            pass

        # Apply mask as MetDetPy would (keep only sky).
        allowed_bright = cv2.bitwise_and(bright, bright, mask=mask)
        # Any bright pixel in bottom 25% after masking means mask failed.
        if int(np.count_nonzero(allowed_bright[y_cut:, :])) > 0:
            false_triggers += 1

        # Upper streak should be visible in allowed region on some frames.
        if int(np.count_nonzero(allowed_bright[:y_cut, :])) > 20:
            saw_upper_streak += 1

    cap.release()

    assert false_triggers == 0
    assert saw_upper_streak > 0
