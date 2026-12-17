from __future__ import annotations

from pathlib import Path

import numpy as np

from meteortrack.detection_grid import cell_label, compute_grid


def _ev(event_id: str, bbox, video_size=(100, 100)) -> dict:
    return {
        "event_id": event_id,
        "bbox_or_line": bbox,
        "raw": {"video_size": list(video_size)},
    }


def test_cell_label_format() -> None:
    assert cell_label(0, 0) == "A1"
    assert cell_label(1, 2) == "B3"
    assert cell_label(3, 3) == "D4"


def test_midpoint_maps_to_expected_cell() -> None:
    # Midpoint (35, 25) of a 100x100 frame in a 6x6 grid -> row 1 (B), col 2 (3).
    g = compute_grid([_ev("e1", [[10, 10], [60, 40]])], rows=6, cols=6)
    assert g["event_cells"]["e1"] == "B3"
    cell = next(c for c in g["cells"] if c["label"] == "B3")
    assert cell["count"] == 1
    assert cell["event_ids"] == ["e1"]
    assert g["unlocated"] == 0


def test_boundaries() -> None:
    g = compute_grid(
        [
            _ev("tl", [[0, 0], [2, 2]]),  # midpoint (1,1) -> A1
            _ev("br", [[98, 98], [100, 100]]),  # midpoint (99,99) -> F6
        ],
        rows=6,
        cols=6,
    )
    assert g["event_cells"]["tl"] == "A1"
    assert g["event_cells"]["br"] == "F6"


def test_aggregation_and_unlocated() -> None:
    g = compute_grid(
        [
            _ev("a", [[10, 10], [16, 16]]),  # midpoint (13,13) -> A1 in 6x6
            _ev("b", [[12, 12], [18, 18]]),  # midpoint (15,15) -> same cell A1
            {"event_id": "c", "bbox_or_line": None, "raw": {}},
            {"event_id": "d", "bbox_or_line": [[1, 1], [5, 5]], "raw": {}},  # no video_size
        ]
    )
    a1 = next(c for c in g["cells"] if c["label"] == "A1")
    assert a1["count"] == 2
    assert set(a1["event_ids"]) == {"a", "b"}
    assert g["unlocated"] == 2
    assert "c" not in g["event_cells"]
    assert "d" not in g["event_cells"]


def test_non_square_video_and_custom_grid() -> None:
    # 200x100 frame, midpoint (150, 50) -> fx=0.75, fy=0.5 -> 2x2 grid: row B, col 2.
    g = compute_grid([_ev("e", [[100, 40], [200, 60]], video_size=(200, 100))], rows=2, cols=2)
    assert g["event_cells"]["e"] == "B2"


def test_snapshot_draws_streak(tmp_path: Path) -> None:
    import cv2

    from meteortrack.detector.metdet_adapter import _save_snapshot_png

    frames = [np.zeros((100, 100, 3), dtype=np.uint8)]
    out = tmp_path / "snap.png"
    assert _save_snapshot_png(frames, out, streak=[[10, 10], [90, 90]]) is not None
    img = cv2.imread(str(out))
    assert img is not None
    # Streak drawn yellow (BGR 0,255,255): find bright yellow pixels.
    yellow = (img[:, :, 2] > 200) & (img[:, :, 1] > 200) & (img[:, :, 0] < 100)
    assert int(yellow.sum()) > 0

    # Malformed streak must not break export.
    out2 = tmp_path / "snap2.png"
    assert _save_snapshot_png(frames, out2, streak=[[1, 1]]) is not None
    assert out2.exists()

    # No streak -> still exports plain snapshot.
    out3 = tmp_path / "snap3.png"
    assert _save_snapshot_png(frames, out3) is not None
    img3 = cv2.imread(str(out3))
    assert img3 is not None
    yellow3 = (img3[:, :, 2] > 200) & (img3[:, :, 1] > 200) & (img3[:, :, 0] < 100)
    assert int(yellow3.sum()) == 0


def test_non_finite_coords_and_sizes_are_unlocated() -> None:
    nan = float("nan")
    inf = float("inf")
    g = compute_grid(
        [
            _ev("nan-mid", [[nan, 1], [3, 4]]),  # NaN midpoint
            _ev("inf-mid", [[inf, 1], [3, 4]]),  # Inf midpoint
            {"event_id": "nan-size", "bbox_or_line": [[1, 1], [5, 5]], "raw": {"video_size": [nan, 100]}},
            {"event_id": "inf-size", "bbox_or_line": [[1, 1], [5, 5]], "raw": {"video_size": [100, inf]}},
            {"event_id": "zero-size", "bbox_or_line": [[1, 1], [5, 5]], "raw": {"video_size": [0, 0]}},
        ]
    )
    assert g["unlocated"] == 5
    assert g["event_cells"] == {}
    assert g["cells"] == []  # must not raise on int(NaN)


def test_snapshot_streak_scaled_to_image_space(tmp_path: Path) -> None:
    """Streak coords are source-video space; snapshots are downscaled frames.

    Regression: unscaled raw coords drawn on a smaller frame landed in the
    wrong grid cell (e.g. highlighted E3 while the line appeared in F).
    """
    import cv2

    from meteortrack.detector.metdet_adapter import _save_snapshot_png

    frames = [np.zeros((54, 96, 3), dtype=np.uint8)]
    out = tmp_path / "scaled.png"
    assert (
        _save_snapshot_png(frames, out, streak=[[100, 100], [200, 200]], video_size=[1280, 720])
        is not None
    )
    img = cv2.imread(str(out))
    # pure-yellow line only (G=255); gold cell border has G=209
    yellow = (img[:, :, 2] > 200) & (img[:, :, 1] > 240) & (img[:, :, 0] < 100)
    assert int(yellow.sum()) > 0  # unscaled coords would clip outside this frame
    ys, xs = np.where(yellow)
    # scaled: (100,100)*(96/1280) = (7.5,7.5) .. (15,15)
    assert 5 <= xs.min() and xs.max() <= 18
    assert 5 <= ys.min() and ys.max() <= 18


def test_snapshot_bakes_cell_highlight_into_image(tmp_path: Path) -> None:
    """Saved snapshot is self-contained: frame + tinted/highlighted cell + streak."""
    import cv2

    from meteortrack.detector.metdet_adapter import _save_snapshot_png

    frames = [np.zeros((54, 96, 3), dtype=np.uint8)]
    marked = tmp_path / "marked.png"
    plain = tmp_path / "plain.png"
    assert _save_snapshot_png(
        frames, marked, streak=[[100, 100], [200, 200]], video_size=[1280, 720]
    ) is not None
    assert _save_snapshot_png(frames, plain) is not None

    im = cv2.imread(str(marked))
    ip = cv2.imread(str(plain))
    # Cell for midpoint (150,150) in 6x6: row 1, col 0 -> x 0..16, y 9..18.
    # Gold border pixel just inside the cell's top edge.
    border = im[9, 4]
    assert border[0] < 80 and border[1] > 150 and border[2] > 180
    # Tinted interior pixel differs from the plain (black) frame.
    interior_marked = im[16, 2].astype(int)
    interior_plain = ip[16, 2].astype(int)
    assert int(np.abs(interior_marked - interior_plain).sum()) > 10
    # Streak line still drawn (pure-yellow pixels present, distinct from gold border).
    yellow = (im[:, :, 2] > 200) & (im[:, :, 1] > 240) & (im[:, :, 0] < 100)
    assert int(yellow.sum()) > 0
