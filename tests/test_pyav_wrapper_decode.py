from __future__ import annotations

from pathlib import Path

import numpy as np


def _write_synthetic_mp4(path: Path, frames: int = 30) -> None:
    import av

    with av.open(str(path), "w") as container:
        stream = container.add_stream("mpeg4", rate=25)
        stream.width = 160
        stream.height = 120
        stream.pix_fmt = "yuv420p"
        for i in range(frames):
            arr = np.full((120, 160, 3), (i * 7) % 255, dtype=np.uint8)
            frame = av.video.frame.VideoFrame.from_ndarray(arr, format="rgb24")
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)


def test_wrapper_reads_synthetic_video(tmp_path: Path) -> None:
    """End-to-end decode path: open synthetic mp4 via our wrapper, read all frames as BGR24."""
    from meteortrack.detector.pyav_wrapper import make_header_safe_wrapper_class

    video = tmp_path / "synth.mp4"
    _write_synthetic_mp4(video, frames=30)

    WrapperCls = make_header_safe_wrapper_class(
        format=None, options={}, rw_timeout_us=5_000_000, user_agent=None
    )
    wrapper = WrapperCls(str(video))

    count = 0
    shapes: set[tuple[int, ...]] = set()
    while True:
        ok, frame = wrapper.read()
        if not ok:
            break
        count += 1
        shapes.add(frame.shape)
        assert frame.dtype == np.uint8
        assert count <= 60  # sanity bound

    assert count == 30
    assert shapes == {(120, 160, 3)}  # BGR24, no channels lost/reordered
    assert wrapper.retriable_error is False


def test_wrapper_retriable_errors_bounded(tmp_path: Path, monkeypatch) -> None:
    """Transient decode errors retry up to the cap, then escalate (no hot loop)."""
    from meteortrack.detector import pyav_wrapper as pw

    class Dummy:
        _eof = False
        retriable_error = False
        last_error = None
        _consecutive_decode_errors = 0
        _max_consecutive_decode_errors = 5
        _last_frame_data = None
        _cur_frame_idx = 0
        _last_frame_time_sec = None

        def __init__(self) -> None:
            self.calls = 0
            self.sleeps: list[float] = []
            self._frame_iter = iter([])

        def _decode_next(self):
            self.calls += 1
            self.retriable_error = True
            self.last_error = "TimeoutError"
            return None

    d = Dummy()
    d.read = pw.HeaderSafePyAVWrapper.read.__get__(d, Dummy)
    monkeypatch.setattr(pw.time, "sleep", lambda s: d.sleeps.append(s))

    ok, frame = d.read()
    assert ok is False
    assert frame is None
    assert d.calls == 5
    assert len(d.sleeps) == 4
