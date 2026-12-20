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


def test_wrapper_exposes_source_frame_and_registry(tmp_path: Path) -> None:
    """The wrapper registry hands us pre-resize source frames for full-res clips."""
    import av

    from meteortrack.detector.pyav_wrapper import make_header_safe_wrapper_class

    video = tmp_path / "synth.mp4"
    with av.open(str(video), "w") as container:
        stream = container.add_stream("mpeg4", rate=25)
        stream.width = 160
        stream.height = 120
        stream.pix_fmt = "yuv420p"
        for i in range(10):
            arr = np.full((120, 160, 3), (i * 20) % 255, dtype=np.uint8)
            vframe = av.video.frame.VideoFrame.from_ndarray(arr, format="rgb24")
            for packet in stream.encode(vframe):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)

    registry: list = []
    WrapperCls = make_header_safe_wrapper_class(
        format=None,
        options={},
        rw_timeout_us=5_000_000,
        user_agent=None,
        instance_registry=registry,
    )
    w = WrapperCls(str(video))
    ok, _ = w.read()
    assert ok
    assert len(registry) == 1
    src = registry[0].last_source_frame
    assert src is not None and src.shape == (120, 160, 3)


def test_save_clip_mp4_prefers_fullres_ring(tmp_path: Path) -> None:
    """With a populated full-res ring, clips come out at source resolution."""
    from collections import deque

    import av
    import cv2

    from meteortrack.detector.metdet_adapter import _save_clip_mp4

    runtime_ring = deque((fi, np.zeros((54, 96, 3), dtype=np.uint8)) for fi in range(100))
    fullres = deque()
    for fi in range(100):
        img = np.full((120, 160, 3), fi % 255, dtype=np.uint8)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
        assert ok
        fullres.append((fi, buf.tobytes()))

    ev = {"event_id": "ffff0000-1", "t_ms": 2000}
    out = _save_clip_mp4(runtime_ring, 50, 52, 25.0, tmp_path, ev, fullres_ring=fullres)
    assert out is not None
    with av.open(str(Path(out))) as c:
        stream = c.streams.video[0]
        assert stream.width == 160 and stream.height == 120


def test_save_clip_mp4_max_height_downscales(tmp_path: Path) -> None:
    """2k/4k tiers cap output height (downscale only, never upscale)."""
    from collections import deque

    import av
    import cv2

    from meteortrack.detector.metdet_adapter import _save_clip_mp4

    fullres = deque()
    for fi in range(60):
        img = np.full((120, 160, 3), fi % 255, dtype=np.uint8)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
        assert ok
        fullres.append((fi, buf.tobytes()))
    ev = {"event_id": "dddd0000-1", "t_ms": 1000}
    out = _save_clip_mp4(
        deque(), 20, 22, 25.0, tmp_path, ev, fullres_ring=fullres, max_height=60
    )
    assert out is not None
    with av.open(str(Path(out))) as c:
        stream = c.streams.video[0]
        assert stream.height == 60
        assert stream.width == 80  # aspect preserved


def test_save_clip_mp4_falls_back_to_clip_ring_after_runtime_rollover(tmp_path: Path) -> None:
    """When the short runtime ring has rolled past the event, clip_ring still supplies frames."""
    import av
    import cv2

    from meteortrack.detector.metdet_adapter import _save_clip_mp4

    # Runtime ring only has frames 300..389, while event was at frames 50..55.
    runtime_ring = deque(
        (fi, np.zeros((54, 96, 3), dtype=np.uint8)) for fi in range(300, 390)
    )
    clip_ring = deque()
    for fi in range(0, 390):
        img = np.full((54, 96, 3), fi % 255, dtype=np.uint8)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
        assert ok
        clip_ring.append((fi, buf.tobytes()))

    ev = {"event_id": "cccc0000-1", "t_ms": 2000}
    out = _save_clip_mp4(runtime_ring, 50, 55, 25.0, tmp_path, ev, clip_ring=clip_ring)
    assert out is not None
    with av.open(str(Path(out))) as c:
        n = sum(1 for _ in c.decode(video=0))
    assert n >= 45


def test_save_clip_mp4_handles_odd_dimensions(tmp_path: Path) -> None:
    import av

    from meteortrack.detector.metdet_adapter import _save_clip_mp4

    ring = deque((fi, np.zeros((55, 97, 3), dtype=np.uint8)) for fi in range(20))
    out = _save_clip_mp4(ring, 5, 10, 25.0, tmp_path, {"event_id": "oooo0000-1", "t_ms": 500})
    assert out is not None
    with av.open(str(Path(out))) as c:
        stream = c.streams.video[0]
        assert stream.width == 96 and stream.height == 54
