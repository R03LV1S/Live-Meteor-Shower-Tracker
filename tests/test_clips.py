from __future__ import annotations

from collections import deque
from pathlib import Path

import numpy as np


def test_save_clip_mp4_window_and_encode(tmp_path: Path) -> None:
    import av

    from meteortrack.detector.metdet_adapter import _save_clip_mp4

    ring = deque()
    for fi in range(0, 100):
        ring.append((fi, np.full((54, 96, 3), fi % 255, dtype=np.uint8)))

    ev = {"event_id": "abcdef12-0000-0000-0000-000000000000", "t_ms": 1000}
    out = _save_clip_mp4(ring, 50, 52, 25.0, tmp_path, ev)
    assert out is not None
    p = Path(out)
    assert p.exists() and p.stat().st_size > 0
    # window = [50-25, 52+25] = [25, 77] inclusive -> ~53 frames
    with av.open(str(p)) as c:
        n = sum(1 for _ in c.decode(video=0))
    assert 45 <= n <= 60
    assert p.name == "t00h00m01s000ms-abcdef12.mp4"


def test_save_clip_mp4_empty_ring_returns_none(tmp_path: Path) -> None:
    from meteortrack.detector.metdet_adapter import _save_clip_mp4

    assert _save_clip_mp4(deque(), 10, 12, 25.0, tmp_path, {"event_id": "x", "t_ms": None}) is None


def test_save_clip_mp4_truncates_at_ring_edges(tmp_path: Path) -> None:
    """Detection near stream start: clip is shorter but still produced."""
    from meteortrack.detector.metdet_adapter import _save_clip_mp4

    ring = deque((fi, np.zeros((54, 96, 3), dtype=np.uint8)) for fi in range(0, 10))
    out = _save_clip_mp4(ring, 2, 3, 25.0, tmp_path, {"event_id": "yyyyyyyy-1", "t_ms": 0})
    assert out is not None
    assert Path(out).stat().st_size > 0


def test_event_clip_path_defaults_none() -> None:
    from meteortrack.contracts import MeteorEvent

    ev = MeteorEvent(event_id="e", confidence=0.9, source="s")
    assert ev.clip_path is None
