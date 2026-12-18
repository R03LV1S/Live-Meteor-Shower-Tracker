from __future__ import annotations

import logging
import os
import time
from typing import Any

import av
import numpy as np

logger = logging.getLogger(__name__)


def make_header_safe_wrapper_class(
    *,
    format: str | None = None,
    options: dict[str, str] | None = None,
    rw_timeout_us: int | None = None,
    user_agent: str | None = None,
    instance_registry: list | None = None,
):
    """Return a wrapper class compatible with MetDetPy loader construction.

    Loader calls Wrapper(video_name, hwaccel=...). ``instance_registry`` receives
    every constructed instance so callers can tap pre-resize source frames.
    """

    class _Wrapper(HeaderSafePyAVWrapper):
        def __init__(self, video_name: str, hwaccel: str | None = None) -> None:
            super().__init__(
                video_name,
                hwaccel=hwaccel,
                format=format,
                options=options,
                rw_timeout_us=rw_timeout_us,
                user_agent=user_agent,
            )
            if instance_registry is not None:
                instance_registry.append(self)

    _Wrapper.__name__ = "HeaderSafePyAVWrapper"
    return _Wrapper


class HeaderSafePyAVWrapper:
    """PyAV-backed video wrapper compatible with MetDetPy's BaseVideoWrapper interface.

    Supports:
    - file/URL inputs
    - custom FFmpeg options (including CRLF-delimited HTTP headers and rw_timeout)
    - explicit input format for device capture (dshow/avfoundation/v4l2)
    - optional hardware acceleration

    NOTE: Does not log options/headers.
    """

    def __init__(
        self,
        video_name: str,
        *,
        hwaccel: str | None = None,
        format: str | None = None,
        options: dict[str, str] | None = None,
        rw_timeout_us: int | None = None,
        user_agent: str | None = None,
    ) -> None:
        self.video_name = video_name
        self._hwaccel = hwaccel
        self._format = format
        opts: dict[str, str] = {}
        if options:
            opts.update({str(k): str(v) for k, v in options.items()})
        # Ensure threads option is present (vendor does this)
        opts.setdefault("threads", str(os.cpu_count() or 1))
        if rw_timeout_us is not None and rw_timeout_us > 0:
            opts.setdefault("rw_timeout", str(int(rw_timeout_us)))
        if user_agent:
            opts.setdefault("user_agent", user_agent)
        # If headers provided as dict-like in options, caller should have formatted;
        # we also accept "headers" already as CRLF-delimited string.

        self._open_options = opts
        self.video_decoder = None
        if hwaccel:
            try:
                self.video_decoder = av.codec.hwaccel.HWAccel(
                    device_type=hwaccel, allow_software_fallback=True
                )
            except Exception:
                logger.warning("Failed to configure hwaccel '%s'; continuing without it", hwaccel)
                self.video_decoder = None

        open_kwargs: dict[str, Any] = {"options": opts}
        if self.video_decoder is not None:
            open_kwargs["hwaccel"] = self.video_decoder
        if format:
            open_kwargs["format"] = format

        # Do NOT log opts (may contain headers).
        self.container = av.open(video_name, **open_kwargs)
        if not self.container.streams.video:
            raise ValueError("No video stream found in input")
        self.video = self.container.streams.video[0]
        self.video.thread_type = "FRAME"

        self._bgr_reformatter = av.video.reformatter.VideoReformatter()
        self._target_fps = self._select_target_fps()
        self._num_frames = self._calc_output_frame_count()
        self._cur_frame_idx = 0
        self._last_frame_data: np.ndarray | None = None
        self._last_frame_time_sec: float | None = None
        self._eof = False
        self.last_error: str | None = None
        self.retriable_error: bool = False
        self._consecutive_decode_errors = 0
        self._max_consecutive_decode_errors = 5
        self._frame_iter = self.container.decode(video=0)
        # Most recent decoded frame at SOURCE resolution (pre-resize), for
        # opt-in full-resolution clip capture. Safe to hold: each read() builds
        # a fresh array; the loader's resize allocates its own.
        self.last_source_frame: np.ndarray | None = None

    def _select_target_fps(self) -> float:
        for rate_name in ("guessed_rate", "average_rate", "base_rate"):
            rate = getattr(self.video, rate_name, None)
            if rate is not None and float(rate) > 0:
                return float(rate)
        return 25.0

    def _calc_output_frame_count(self) -> int:
        # For live streams frames may be 0/unknown.
        n = int(getattr(self.video, "frames", 0) or 0)
        if n > 0:
            return n
        duration = getattr(self.video, "duration", None)
        time_base = getattr(self.video, "time_base", None)
        if duration is not None and time_base is not None and float(time_base) > 0:
            seconds = float(duration * time_base)
            if seconds > 0 and self._target_fps > 0:
                return max(1, int(seconds * self._target_fps))
        # Unknown/live: return a very large sentinel.
        return 10**9

    @property
    def fps(self) -> float:
        return float(self._target_fps or 25.0)

    @property
    def num_frames(self) -> int:
        return int(self._num_frames)

    @property
    def size(self) -> list[int]:
        w = int(getattr(self.video, "width", 0) or 0)
        h = int(getattr(self.video, "height", 0) or 0)
        return [w, h]

    @property
    def backend_name(self) -> str:
        codec = getattr(getattr(self.video, "codec_context", None), "name", "unknown")
        return f"PyAV({codec})"

    def set_to(self, frame_num: int) -> bool:
        # Best-effort seek for file sources; for live/device streams this may fail.
        if frame_num <= 0:
            return True
        try:
            # Seek by timestamp if possible.
            ts = int(frame_num / max(self.fps, 1e-6) / float(self.video.time_base))
            self.container.seek(ts, stream=self.video)
            self._frame_iter = self.container.decode(video=0)
            self._cur_frame_idx = frame_num
            self._last_frame_data = None
            self._last_frame_time_sec = None
            self._eof = False
            return True
        except Exception:
            logger.warning("Seek failed; continuing from current position")
            return False

    def force_set_to(self, frame_num: int) -> bool:
        ok = self.set_to(frame_num)
        if not ok:
            self._cur_frame_idx = frame_num
        return True

    def get_video_pos(self) -> int:
        return int(self._cur_frame_idx)

    def release(self) -> None:
        try:
            self.container.close()
        except Exception:
            pass

    def _decode_next(self) -> np.ndarray | None:
        try:
            frame = next(self._frame_iter)
        except StopIteration:
            return None
        except av.error.FFmpegError as e:
            # Transient decode/I/O error (timeout/reset) - do not mark as clean EOF.
            self.retriable_error = True
            self.last_error = f"{type(e).__name__}"
            logger.warning("PyAV decode error: %s", type(e).__name__)
            return None
        # Use the cached VideoReformatter correctly: reformat() takes the frame,
        # not a "reformatter" kwarg on to_ndarray().
        arr = self._bgr_reformatter.reformat(frame, format="bgr24").to_ndarray()
        if arr is None:
            return None
        self._last_frame_time_sec = float(frame.time) if frame.time is not None else None
        return arr

    def read(self) -> tuple[bool, np.ndarray | None]:
        if self._eof:
            return False, None
        while True:
            frame = self._decode_next()
            if frame is None:
                if getattr(self, "retriable_error", False):
                    self._consecutive_decode_errors += 1
                    if self._consecutive_decode_errors < self._max_consecutive_decode_errors:
                        time.sleep(min(0.25 * self._consecutive_decode_errors, 1.0))
                        # reset flag for next attempt
                        self.retriable_error = False
                        continue
                    # escalate to reconnect
                    return False, None
                self._eof = True
                return False, None
            self._consecutive_decode_errors = 0
            self.retriable_error = False
            self._last_frame_data = frame
            self.last_source_frame = frame
            self._cur_frame_idx += 1
            return True, frame
