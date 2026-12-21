from __future__ import annotations

import logging
import math
import os
import queue
import sys
import threading
import time
import uuid
from collections import deque
from multiprocessing import get_context
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from meteortrack.contracts import MeteorEvent, ProviderStatus, StreamConfig, utc_now
from meteortrack.fits import write_fits
from meteortrack.physics import summarize as summarize_physics
from meteortrack.redaction import redact_url
from meteortrack.runtime.providers import (
    provider_key_for_metdetpy,
    resolve_provider,
)
from meteortrack.sky_quality import SkyMonitor, measure_frame
from meteortrack.stabilizer import FrameStabilizer

logger = logging.getLogger(__name__)

LFS_HEADER = b"version https://git-lfs.github.com/spec/v1"


def _vendor_root() -> Path:
    from meteortrack.bootstrap import resolve_vendor_root

    return resolve_vendor_root()


def _ensure_vendor_on_syspath() -> Path:
    root = _vendor_root()
    root_str = str(root)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
    return root


def _is_lfs_pointer(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            head = f.read(len(LFS_HEADER))
        return head == LFS_HEADER
    except Exception:
        return False


def _resolve_vendor_path(path_str: str, vendor_root: Path) -> Path:
    p = Path(path_str)
    if p.is_absolute():
        return p
    # MetDetPy relative2abs treats "./x" as relative to RESOURCE_DIR (vendor root)
    s = str(path_str).replace("\\", "/")
    if s.startswith("./"):
        s = s[2:]
    return (vendor_root / s).resolve()


def _sanitize_weight_paths(cfg: Any, vendor_root: Path) -> list[Path]:
    """Resolve relative weight paths to absolute paths in-memory and sanity check."""
    checked: list[Path] = []

    def _check_and_fix(model_cfg: Any) -> None:
        if model_cfg is None:
            return
        wp = getattr(model_cfg, "weight_path", None)
        if not wp:
            return
        resolved = _resolve_vendor_path(str(wp), vendor_root)
        if not resolved.exists():
            raise FileNotFoundError(
                f"Model weight not found: {resolved}. "
                "Ensure vendor/MetDetPy weights are present (not missing/LFS)."
            )
        if _is_lfs_pointer(resolved):
            raise RuntimeError(
                f"Model weight is a Git LFS pointer (not downloaded): {resolved}. "
                "Run `git lfs pull` in vendor/MetDetPy or provide a real weight file."
            )
        model_cfg.weight_path = str(resolved)
        checked.append(resolved)

    try:
        recheck = cfg.collector.recheck_cfg
        _check_and_fix(getattr(recheck, "model", None))
        if getattr(recheck, "gate", None) is not None:
            _check_and_fix(recheck.gate)
    except Exception:
        pass
    try:
        det_cfg = cfg.detector.cfg
        if hasattr(det_cfg, "model"):
            _check_and_fix(det_cfg.model)
    except Exception:
        pass
    return checked


def _apply_provider(cfg: Any, provider_status: ProviderStatus) -> None:
    key = provider_key_for_metdetpy(provider_status)
    try:
        cfg.collector.recheck_cfg.model.providers_key = key
    except Exception:
        pass
    try:
        det_cfg = cfg.detector.cfg
        if hasattr(det_cfg, "model") and hasattr(det_cfg.model, "providers_key"):
            det_cfg.model.providers_key = key
    except Exception:
        pass


def _build_resolved_for_worker(cfg: StreamConfig) -> dict[str, Any]:
    # Resolve in worker so reconnect can re-resolve original source.
    from meteortrack.ingest.resolver import resolve_stream

    resolved = resolve_stream(cfg)
    return resolved.model_dump(mode="json")


def _make_video_wrapper_cls(
    resolved: dict[str, Any], cfg: StreamConfig, instance_registry: list | None = None
):
    from meteortrack.detector.pyav_wrapper import make_header_safe_wrapper_class

    headers = dict(resolved.get("headers") or {})
    options = dict(resolved.get("options") or {})
    fmt = resolved.get("format")
    # Merge user headers (never log). PyAV expects CRLF-delimited "headers" option.
    if headers:
        header_lines = "".join(f"{k}: {v}\r\n" for k, v in headers.items())
        options.setdefault("headers", header_lines)
        # Provide user_agent convenience if present.
        ua = headers.get("User-Agent") or headers.get("user-agent")
        if ua:
            options.setdefault("user_agent", ua)
    # Timeouts for network/device stability.
    rw_timeout_us = int(cfg.read_timeout_us) if cfg.read_timeout_us else 15_000_000
    return make_header_safe_wrapper_class(
        format=fmt,
        options=options,
        rw_timeout_us=rw_timeout_us,
        user_agent=options.get("user_agent"),
        instance_registry=instance_registry,
    )


def _ts_to_video_seconds(ts: Any) -> float | None:
    """MetDetPy frame2ts() emits 'HH:MM:SS.mmm' UTC strings where the clock time
    equals the position in the video (frame/fps since epoch). Return position in seconds."""
    if ts is None:
        return None
    s = str(ts).strip()
    if not s:
        return None
    try:
        parts = s.split(":")
        if len(parts) == 3:
            h, m, sec = parts
            value = int(h) * 3600 + int(m) * 60 + float(sec)
        elif len(parts) == 2:
            value = int(parts[0]) * 60 + float(parts[1])
        else:
            value = float(parts[0])
    except Exception:
        return None
    if not math.isfinite(value):
        return None
    return value


def _fmt_video_seconds(seconds: float | None) -> str | None:
    if seconds is None:
        return None
    total_ms = int(round(seconds * 1000))
    h, rem = divmod(total_ms, 3600_000)
    m, rem = divmod(rem, 60_000)
    sec, ms = divmod(rem, 1000)
    if h:
        return f"{h}:{m:02d}:{sec:02d}.{ms:03d}"
    return f"{m:02d}:{sec:02d}.{ms:03d}"


def _snapshot_name_for(ev: dict[str, Any]) -> str:
    """Snapshot filename embedding the source-video timestamp (filename-safe chars only)."""
    t_ms = ev.get("t_ms")
    if isinstance(t_ms, int) and t_ms >= 0:
        total_s, ms = divmod(t_ms, 1000)
        h, rem = divmod(total_s, 3600)
        m, sec = divmod(rem, 60)
        return f"t{h:02d}h{m:02d}m{sec:02d}s{ms:03d}ms-{ev['event_id'][:8]}.png"
    return f"{ev['event_id']}.png"


class _CameraMotionGuard:
    """Suppress detections during global camera motion (pan/tilt/zoom/shake).

    When the camera moves, every star/light in the frame becomes an apparent
    streak that passes geometric candidate checks. We detect whole-frame
    translation with phase correlation on downscaled grayscale frames and
    suppress detections whose frame window overlaps a motion period, plus a
    settling tail (the detector's dynamic background is still readjusting).
    A real meteor changes <1% of pixels and does NOT trip this guard.
    """

    def __init__(
        self,
        *,
        enabled: bool = True,
        shift_px: float = 6.0,
        response_floor: float = 0.08,
        recent_hits: int = 2,
        recent_window: int = 5,
        tail_seconds: float = 2.0,
        fps: float = 25.0,
        stride: int = 1,
        small_size: tuple[int, int] = (160, 90),
    ) -> None:
        self.enabled = enabled
        self.shift_px = float(shift_px)
        self.response_floor = float(response_floor)
        self.recent_hits = recent_hits
        self.tail_frames = max(1, int(tail_seconds * max(float(fps), 1.0)))
        self.stride = max(1, int(stride))
        self.small_size = small_size
        self._prev: np.ndarray | None = None
        self._recent: deque[bool] = deque(maxlen=recent_window)
        self._tail_until = -1
        self.windows: deque[tuple[int, int]] = deque(maxlen=256)

    def update(self, frame: np.ndarray, frame_index: int) -> bool:
        """Feed one runtime frame; return True if this frame is motion-suppressed."""
        if not self.enabled or frame is None:
            return False
        try:
            gray = frame
            if gray.ndim == 3:
                gray = cv2.cvtColor(gray, cv2.COLOR_BGR2GRAY)
            small = cv2.resize(gray, self.small_size, interpolation=cv2.INTER_AREA).astype(
                np.float32
            )
        except Exception:
            return False
        moving = False
        if self._prev is not None:
            try:
                (dx, dy), response = cv2.phaseCorrelate(self._prev, small)
                h, w = gray.shape[:2]
                scale_x = w / self.small_size[0]
                scale_y = h / self.small_size[1]
                shift = math.hypot(dx * scale_x, dy * scale_y)
                moving = shift > self.shift_px or response < self.response_floor
            except Exception:
                moving = False
        self._prev = small
        self._recent.append(moving)
        if sum(self._recent) >= self.recent_hits:
            self._tail_until = max(self._tail_until, frame_index + self.tail_frames)
        suppressed = frame_index <= self._tail_until
        if suppressed:
            # Merge with the previous window when frames are adjacent in
            # processing order (the loop advances by `stride` per iteration).
            if self.windows and self.windows[-1][1] >= frame_index - self.stride - 1:
                s, _ = self.windows[-1]
                self.windows[-1] = (s, frame_index)
            else:
                self.windows.append((frame_index, frame_index))
        return suppressed

    def overlaps_suppression(self, start: int | None, end: int | None) -> bool:
        """True if a detection's frame window [start, end] overlaps motion suppression."""
        if not self.enabled or not self.windows:
            return False
        if start is None and end is None:
            return False
        s = start if start is not None else end
        e = end if end is not None else start
        for ws, we in self.windows:
            if s <= we and e >= ws:
                return True
        return False


def _record_positive_category(record: Any, positive_cates: set[str]) -> bool:
    """MetDetPy's meteor_list contains ALL finalized records, including recheck
    rejections (category OTHERS) and drops (DROPPED). Only positive categories
    (METEOR/RED_SPRITE per config) are actual detections."""
    targets = getattr(record, "target", []) or []
    if not targets:
        return False
    cat = getattr(targets[0], "category", None)
    if cat is None:
        return False
    return str(cat) in positive_cates


def _mdrecord_to_event(
    record: Any,
    *,
    source: str,
    dedup_cooldown_s: float,
    plate_scale_px_per_deg: float | None = None,
) -> dict[str, Any]:
    # record is MetLib.metstruct.SingleMDRecord
    start_frame = getattr(record, "start_frame", None)
    end_frame = getattr(record, "end_frame", None)
    start_time = getattr(record, "start_time", None)
    end_time = getattr(record, "end_time", None)
    video_size = getattr(record, "video_size", None)
    targets = getattr(record, "target", []) or []
    t0 = targets[0] if targets else None
    confidence = float(getattr(t0, "score", 0.0) or 0.0) if t0 else 0.0
    category = str(getattr(t0, "category", "METEOR")) if t0 else None
    pt1 = list(getattr(t0, "pt1", [])) if t0 else None
    pt2 = list(getattr(t0, "pt2", [])) if t0 else None
    # Dedup key: coarse time+space bucket
    cx = (
        int(((pt1[0] + pt2[0]) / 2) // 20) if pt1 and pt2 and len(pt1) == 2 and len(pt2) == 2 else 0
    )
    cy = (
        int(((pt1[1] + pt2[1]) / 2) // 20) if pt1 and pt2 and len(pt1) == 2 and len(pt2) == 2 else 0
    )
    bucket = int((start_frame or 0) // max(1, int(dedup_cooldown_s * 25)))
    dedup_key = f"{source}|{bucket}|{cx}|{cy}|{category}"
    video_start_s = _ts_to_video_seconds(start_time)
    video_end_s = _ts_to_video_seconds(end_time)
    t_ms = int(video_start_s * 1000) if video_start_s is not None else None
    raw: dict[str, Any] = {
        "start_time": start_time,
        "end_time": end_time,
        "video_start_s": video_start_s,
        "video_end_s": video_end_s,
        "video_ts": _fmt_video_seconds(video_start_s),
        "video_ts_end": _fmt_video_seconds(video_end_s),
        "start_frame": start_frame,
        "end_frame": end_frame,
        "video_size": video_size,
        "target_count": len(targets),
    }
    if t0 is not None:
        upstream = {
            "speed": getattr(t0, "speed", None),
            "dist": getattr(t0, "dist", None),
            "fix_dist": getattr(t0, "fix_dist", None),
            "fix_speed": getattr(t0, "fix_speed", None),
            "fix_motion_duration": getattr(t0, "fix_motion_duration", None),
            "fix_duration": getattr(t0, "fix_duration", None),
            "num_pts": getattr(t0, "num_pts", None),
            "drct_loss": getattr(t0, "drct_loss", None),
            "drct_cv": getattr(t0, "drct_cv", None),
            "real_dist": getattr(t0, "real_dist", None),
            "relative_brightness": getattr(t0, "relative_brightness", None),
            "raw_score": getattr(t0, "raw_score", None),
            "recheck_score": getattr(t0, "recheck_score", None),
            "aesthetic_score": getattr(t0, "aesthetic_score", None),
        }
        raw.update({k: v for k, v in upstream.items() if v is not None})
    raw["physics"] = summarize_physics(
        raw,
        [pt1, pt2] if pt1 and pt2 else None,
        plate_scale_px_per_deg=plate_scale_px_per_deg,
    )
    event = MeteorEvent(
        event_id=str(uuid.uuid4()),
        occurred_at_utc=utc_now(),
        t_ms=t_ms,
        frame_index=int(start_frame) if start_frame is not None else None,
        confidence=confidence,
        bbox_or_line=[pt1, pt2] if pt1 and pt2 else None,
        track_id=None,
        source=(redact_url(source) or source),
        snapshot_path=None,
        status="detected",
        dedup_key=dedup_key,
        category=category,
        raw=raw,
    )
    return event.model_dump(mode="json")


def _stack_frames(frames: list[np.ndarray]) -> np.ndarray | None:
    if not frames:
        return None
    stacked = frames[0].copy()
    for f in frames[1:]:
        if f.shape == stacked.shape:
            np.maximum(stacked, f, out=stacked)
    return stacked


def _save_snapshot_png(
    frames: list[np.ndarray],
    out_path: Path,
    streak: Any = None,
    video_size: Any = None,
    grid: tuple[int, int] = (6, 6),
) -> str | None:
    if not frames:
        return None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img = _stack_frames(frames)
    if img is None:
        return None
    # Draw the detected streak (and endpoints) so the snapshot is self-explanatory.
    try:
        if (
            isinstance(streak, (list, tuple))
            and len(streak) == 2
            and all(isinstance(p, (list, tuple)) and len(p) >= 2 for p in streak)
        ):
            pt1 = (float(streak[0][0]), float(streak[0][1]))
            pt2 = (float(streak[1][0]), float(streak[1][1]))
            # Coordinates are in source-video space; snapshots are downscaled
            # runtime frames, so scale the streak into the image's own space.
            if (
                isinstance(video_size, (list, tuple))
                and len(video_size) == 2
                and float(video_size[0]) > 0
                and float(video_size[1]) > 0
            ):
                ih, iw = img.shape[:2]
                sx = iw / float(video_size[0])
                sy = ih / float(video_size[1])
                pt1 = (pt1[0] * sx, pt1[1] * sy)
                pt2 = (pt2[0] * sx, pt2[1] * sy)
            p1 = (int(round(pt1[0])), int(round(pt1[1])))
            p2 = (int(round(pt2[0])), int(round(pt2[1])))

            # Highlight the detection's grid cell in the saved image too, so the
            # snapshot is self-contained: original frame + cell + label + streak.
            if (
                isinstance(video_size, (list, tuple))
                and len(video_size) == 2
                and float(video_size[0]) > 0
                and float(video_size[1]) > 0
            ):
                from meteortrack.detection_grid import cell_label

                ih, iw = img.shape[:2]
                rows, cols = max(1, int(grid[0])), max(1, int(grid[1]))
                mid = ((streak[0][0] + streak[1][0]) / 2.0, (streak[0][1] + streak[1][1]) / 2.0)
                fx = min(max(mid[0] / float(video_size[0]), 0.0), 0.999999)
                fy = min(max(mid[1] / float(video_size[1]), 0.0), 0.999999)
                col = min(int(fx * cols), cols - 1)
                row = min(int(fy * rows), rows - 1)
                cx0 = int(col * iw / cols)
                cy0 = int(row * ih / rows)
                cx1 = int((col + 1) * iw / cols)
                cy1 = int((row + 1) * ih / rows)
                tint = np.array([0, 209, 255], dtype=np.uint8)  # BGR gold
                region = img[cy0:cy1, cx0:cx1]
                if region.size:
                    img[cy0:cy1, cx0:cx1] = (0.8 * region + 0.2 * tint).astype(np.uint8)
                cv2.rectangle(img, (cx0, cy0), (cx1, cy1), (0, 209, 255), 2)
                label = cell_label(row, col)
                cv2.putText(
                    img,
                    label,
                    (cx0 + 4, cy0 + 18),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    (0, 0, 0),
                    3,
                    cv2.LINE_AA,
                )
                cv2.putText(
                    img,
                    label,
                    (cx0 + 4, cy0 + 18),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    (255, 255, 255),
                    1,
                    cv2.LINE_AA,
                )

            cv2.rectangle(img, p1, p2, (0, 255, 255), 2)
    except Exception:
        pass  # drawing must never break snapshot export
    ok = cv2.imwrite(str(out_path), img)
    return str(out_path) if ok else None


def _clip_name_for(ev: dict[str, Any]) -> str:
    t_ms = ev.get("t_ms")
    if isinstance(t_ms, int) and t_ms >= 0:
        total_s, ms = divmod(t_ms, 1000)
        h, rem = divmod(total_s, 3600)
        m, sec = divmod(rem, 60)
        return f"t{h:02d}h{m:02d}m{sec:02d}s{ms:03d}ms-{ev['event_id'][:8]}.mp4"
    return f"{ev['event_id']}.mp4"


def _encode_clip(frames: list[tuple[int, np.ndarray]], out_path: Path, fps: float) -> bool:
    """Encode (frame_idx, bgr) pairs to mp4. H.264 first (edit-friendly), mp4v fallback."""
    if not frames:
        return False
    frames = sorted(frames, key=lambda t: t[0])
    h, w = frames[0][1].shape[:2]
    # libx264 yuv420p requires even width and height.
    ew, eh = w - (w % 2), h - (h % 2)
    if ew <= 0 or eh <= 0:
        return False
    try:
        import av

        container = av.open(str(out_path), "w")
        stream = container.add_stream("libx264", rate=max(1, int(round(fps))))
        stream.width = ew
        stream.height = eh
        stream.pix_fmt = "yuv420p"
        stream.options = {"preset": "veryfast", "crf": "23"}
        for _, fr in frames:
            bgr = fr if fr.ndim == 3 else cv2.cvtColor(fr, cv2.COLOR_GRAY2BGR)
            if bgr.shape[0] != eh or bgr.shape[1] != ew:
                bgr = bgr[:eh, :ew]
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            vframe = av.VideoFrame.from_ndarray(rgb, format="rgb24")
            for packet in stream.encode(vframe):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
        container.close()
        if out_path.exists() and out_path.stat().st_size > 0:
            return True
        raise RuntimeError("empty output")
    except Exception:
        logger.debug("h264 clip encode failed; falling back to mp4v", exc_info=True)
        try:
            out_path.unlink()
        except OSError:
            pass
    try:
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        vw = cv2.VideoWriter(str(out_path), fourcc, max(1.0, float(fps)), (w, h))
        if not vw.isOpened():
            return False
        for _, fr in frames:
            vw.write(fr if fr.ndim == 3 else cv2.cvtColor(fr, cv2.COLOR_GRAY2BGR))
        vw.release()
        return out_path.exists() and out_path.stat().st_size > 0
    except Exception:
        logger.warning("clip encode failed", exc_info=True)
        return False


def _decode_jpeg_window(
    jpeg_ring: deque[tuple[int, bytes]],
    lo: int,
    hi: int,
    max_height: int | None = None,
) -> list[tuple[int, np.ndarray]]:
    sel: list[tuple[int, np.ndarray]] = []
    for fi, buf in list(jpeg_ring):
        if lo <= fi <= hi:
            img = cv2.imdecode(np.frombuffer(buf, np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                continue
            if max_height and img.shape[0] > max_height:
                scale = max_height / float(img.shape[0])
                img = cv2.resize(
                    img,
                    (max(1, int(round(img.shape[1] * scale))), int(max_height)),
                    interpolation=cv2.INTER_AREA,
                )
            sel.append((fi, img))
    return sel


def _frames_for_snapshot(
    ring: deque[tuple[int, np.ndarray]],
    clip_ring: deque[tuple[int, bytes]],
    fullres_ring: deque[tuple[int, bytes]],
    sf: int | None,
    ef: int | None,
) -> list[np.ndarray]:
    frames = [
        f
        for (fi, f) in list(ring)
        if (sf is None or fi >= sf) and (ef is None or fi <= ef)
    ]
    if frames:
        return frames
    lo = sf if sf is not None else 0
    hi = ef if ef is not None else lo
    if clip_ring:
        decoded = [img for _, img in _decode_jpeg_window(clip_ring, lo, hi)]
        if decoded:
            return decoded
    if fullres_ring:
        decoded = [img for _, img in _decode_jpeg_window(fullres_ring, lo, hi, max_height=720)]
        if decoded:
            return decoded
    if ring:
        return [ring[-1][1]]
    return []


def _save_clip_mp4(
    ring: deque[tuple[int, np.ndarray]],
    rec_start: int | None,
    rec_end: int | None,
    fps: float,
    clips_dir: Path,
    ev: dict[str, Any],
    fullres_ring: deque[tuple[int, bytes]] | None = None,
    max_height: int | None = None,
    clip_ring: deque[tuple[int, bytes]] | None = None,
) -> str | None:
    """Clip the detection: 1s before start_frame through 1s after end_frame.

    Prefers the source-resolution JPEG ring (2k/4k clip tiers); falls back to
    the runtime-resized ring ("low" tier) and then the longer JPEG-compressed
    ``clip_ring`` (handles collector buffering delays). ``max_height`` caps the
    output height (downscale only, never upscale).
    """
    pad = max(1, int(round(float(fps))))  # ~1 second pre and post
    lo = (rec_start if rec_start is not None else 0) - pad
    hi = (rec_end if rec_end is not None else lo + pad) + pad
    clips_dir.mkdir(parents=True, exist_ok=True)
    out = clips_dir / _clip_name_for(ev)
    if fullres_ring:
        sel = _decode_jpeg_window(fullres_ring, lo, hi, max_height=max_height)
        if sel and _encode_clip(sel, out, fps):
            return str(out)
    sel_runtime = [(fi, f) for (fi, f) in list(ring) if lo <= fi <= hi]
    if sel_runtime and _encode_clip(sel_runtime, out, fps):
        return str(out)
    if clip_ring:
        sel_jpg = _decode_jpeg_window(clip_ring, lo, hi)
        if sel_jpg and _encode_clip(sel_jpg, out, fps):
            return str(out)
    return None


def _prune_dir(dir_path: Path, ext: str, max_count: int) -> None:
    if max_count <= 0:
        return
    files = sorted(dir_path.glob(f"*{ext}"), key=lambda p: p.stat().st_mtime)
    extra = len(files) - max_count
    for p in files[: max(0, extra)]:
        try:
            p.unlink()
        except OSError:
            pass


def _save_event_fits(
    frames: list[np.ndarray],
    fits_dir: Path,
    ev: dict[str, Any],
    frame_index: int | None,
    max_fits: int,
    max_frames: int = 60,
) -> list[str]:
    """Save the frames around a detection as FITS (opt-in, bounded)."""
    if not frames:
        return []
    fits_dir.mkdir(parents=True, exist_ok=True)
    eid = str(ev.get("event_id") or "event")
    saved: list[str] = []
    for seq, frame in enumerate(frames[:max_frames]):
        header = {
            "DATE-OBS": str(ev.get("occurred_at_utc") or ""),
            "EVENTID": eid,
            "CONF": float(ev.get("confidence") or 0.0),
            "FRAME": int(frame_index) if frame_index is not None else 0,
            "INSTRUME": "Live Meteor Shower Tracker",
            "ORIGIN": "meteortrack",
        }
        try:
            saved.append(str(write_fits(fits_dir / f"{eid}_{seq:03d}.fits", frame, header)))
        except Exception:
            logger.debug("FITS frame write failed", exc_info=True)
    if saved:
        _prune_dir(fits_dir, ".fits", max_fits)
    return saved


def _prune_snapshots(snapshots_dir: Path, max_count: int) -> None:
    if max_count <= 0:
        return
    pngs = sorted(snapshots_dir.glob("*.png"), key=lambda p: p.stat().st_mtime)
    extra = len(pngs) - max_count
    for p in pngs[: max(0, extra)]:
        try:
            p.unlink()
        except Exception:
            pass


class _MaskWatcher:
    """Polls a mask file's mtime so exclusions can change while a stream runs.

    poll() returns (changed, mask) where mask is a uint8 {0,1} array (1=keep,
    0=exclude) or None for "no mask". The first poll never reports a change for
    a file that already exists (the loader loaded it at start).
    """

    def __init__(self, path: str | None) -> None:
        self.path = path
        self._state: str | None = None
        self._mtime: int | None = None

    def poll(self) -> tuple[bool, Any]:
        if not self.path:
            return (False, None)
        try:
            mtime = os.stat(self.path).st_mtime_ns
        except OSError:
            if self._state is None:
                self._state = "absent"
                return (False, None)  # never had a mask: nothing to clear
            if self._state != "absent":
                self._state = "absent"
                self._mtime = None
                return (True, None)  # deleted mid-run: clear the mask
            return (False, None)
        if self._state is None:
            self._state = "present"
            self._mtime = mtime
            return (False, None)  # loader already applied this mask at start
        if self._state != "present" or mtime != self._mtime:
            self._state = "present"
            self._mtime = mtime
            arr = cv2.imread(self.path, cv2.IMREAD_GRAYSCALE)
            if arr is None:
                return (True, None)
            return (True, (arr > 127).astype(np.uint8))
        return (False, None)


def _apply_mask(video_loader: Any, detector: Any, mask: np.ndarray | None) -> None:
    """Hot-swap the exclusion mask on a running loader/detector (no restart)."""
    try:
        if mask is None:
            video_loader.mask = None
            if hasattr(detector, "mask"):
                detector.mask = None
            return
        cur = getattr(video_loader, "mask", None)
        if cur is not None and getattr(cur, "shape", None) == mask.shape:
            cur[...] = mask  # in-place: keeps loader/detector references valid
        else:
            video_loader.mask = mask
        if hasattr(detector, "mask"):
            detector.mask = video_loader.mask
    except Exception:
        logger.warning("live mask update failed", exc_info=True)


def worker_main(
    config_dict: dict[str, Any],
    out_queue: Any,
    stop_event: Any,
    resolved_dict: dict[str, Any] | None = None,
    runtime_opts: dict[str, Any] | None = None,
) -> None:
    """Worker process entrypoint. Must be top-level/picklable for Windows spawn."""
    vendor_root = _ensure_vendor_on_syspath()

    def _qput(msg: dict[str, Any], timeout: float = 1.0) -> None:
        try:
            out_queue.put(msg, timeout=timeout)
        except Exception:
            # Never block worker forever on a full/stale queue.
            pass

    try:
        cfg = StreamConfig.model_validate(config_dict)
    except Exception as e:
        _qput({"type": "error", "error": f"Invalid config: {e}"})
        return

    # Register vendor root on sys.path before MetLib imports (Windows spawn safe).
    _ensure_vendor_on_syspath()

    try:
        from MetLib import get_detector, get_loader
        from MetLib.metlog import get_default_logger, set_default_logger
        from MetLib.metstruct import MainDetectCfg
    except Exception as e:
        hint = ""
        if not (_vendor_root() / "MetLib").is_dir():
            hint = " (vendor/MetDetPy is missing; run run.bat/run.sh or git submodule update --init --recursive)"
        _qput({"type": "error", "error": f"Failed to import MetDetPy: {e}{hint}"})
        return

    try:
        from meteortrack.ingest.resolver import resolve_stream
        from meteortrack.redaction import redact_url

        runtime_opts = runtime_opts or {}
        mask_watcher = _MaskWatcher(runtime_opts.get("mask_watch_path"))
        if resolved_dict is None:
            resolved = resolve_stream(cfg).model_dump(mode="json")
        else:
            resolved = dict(resolved_dict)
        _qput(
            {
                "type": "status",
                "state": "RESOLVED",
                "resolved": {
                    "original_source": redact_url(resolved.get("original_source")),
                    "resolver_used": resolved.get("resolver_used"),
                    "is_live": resolved.get("is_live"),
                },
            }
        )

        # Config
        repo_root = Path(__file__).resolve().parents[3]
        config_path = Path(cfg.config_path)
        if not config_path.is_absolute():
            norm = str(config_path).replace("\\", "/")
            if norm.startswith("vendor/MetDetPy/"):
                config_path = (vendor_root / norm[len("vendor/MetDetPy/") :]).resolve()
            elif norm.startswith("vendor/"):
                config_path = (repo_root / config_path).resolve()
            else:
                config_path = (vendor_root / config_path).resolve()
        config_path = config_path.resolve()
        # Containment: allow config under repo/vendor root only.
        if not (
            str(config_path).startswith(str(vendor_root.resolve()))
            or str(config_path).startswith(str(repo_root.resolve()))
        ):
            raise ValueError("config_path escapes allowed roots")
        met_cfg = MainDetectCfg.from_json_file(str(config_path))

        # Provider
        provider_status = resolve_provider(cfg.provider)
        _apply_provider(met_cfg, provider_status)
        _qput({"type": "health_provider", "provider": provider_status.model_dump(mode="json")})

        # Weight sanity
        _sanitize_weight_paths(met_cfg, vendor_root)

        # Logger (backend mode)
        set_default_logger(False, "backend")
        met_logger = get_default_logger()
        try:
            met_logger.start()
        except Exception:
            pass

        VideoLoaderCls = get_loader(met_cfg.loader.name)
        # Use our header-safe wrapper for all sources (supports format/options/timeout).
        wrapper_instances: list = []
        clip_quality = str(getattr(cfg, "clip_quality", "low")).lower()
        full_res_enabled = clip_quality in ("2k", "4k")
        clip_max_height = 1440 if clip_quality == "2k" else (2160 if clip_quality == "4k" else None)
        fullres_ring: deque[tuple[int, bytes]] = deque(maxlen=900)
        clip_ring: deque[tuple[int, bytes]] = deque(maxlen=900)
        VideoWrapperCls = _make_video_wrapper_cls(
            resolved, cfg, instance_registry=wrapper_instances
        )

        mask_name = cfg.mask_path
        if mask_name:
            mp = Path(mask_name)
            if not mp.is_absolute():
                mask_name = str((Path(__file__).resolve().parents[3] / mp).resolve())

        resize_option = met_cfg.loader.resize
        exp_option = met_cfg.loader.exp_time
        exp_upper_bound = met_cfg.loader.upper_bound
        merge_func = met_cfg.loader.merge_func
        grayscale = met_cfg.loader.grayscale

        # Recheck frame cache, mirroring upstream detect_video(): the gate/YOLO
        # recheck stack needs frames pushed via the loader's frame_sink.
        from MetLib.recheck_cache import RecheckFrameCache

        recheck_cfg = met_cfg.collector.recheck_cfg
        gate_on = bool(recheck_cfg.gate is not None and recheck_cfg.gate.switch)
        needs_frame_cache = gate_on or recheck_cfg.yolo_stack_source == "cache"
        frame_cache = (
            RecheckFrameCache()
            if recheck_cfg.switch and recheck_cfg.frame_cache and needs_frame_cache
            else None
        )

        # Frame ring buffer for snapshots (index -> frame copy)
        ring: deque[tuple[int, np.ndarray]] = deque(maxlen=90)

        def frame_sink(index: int, frame: np.ndarray) -> None:
            # keep a small copy for snapshot stacking
            try:
                ring.append((int(index), frame.copy()))
            except Exception:
                pass
            if frame_cache is not None:
                try:
                    frame_cache.push(index, frame)
                except Exception:
                    pass
            if full_res_enabled:
                # Tap the pre-resize source frame for opt-in full-res clips.
                src = next(
                    (
                        w.last_source_frame
                        for w in reversed(wrapper_instances)
                        if getattr(w, "last_source_frame", None) is not None
                    ),
                    None,
                )
                if src is not None:
                    try:
                        ok, buf = cv2.imencode(".jpg", src, [cv2.IMWRITE_JPEG_QUALITY, 88])
                        if ok:
                            fullres_ring.append((int(index), buf.tobytes()))
                    except Exception:
                        pass
            else:
                # Keep a ~30s JPEG-compressed runtime ring for clip export after collector delay.
                try:
                    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
                    if ok:
                        clip_ring.append((int(index), buf.tobytes()))
                except Exception:
                    pass

        video_loader = VideoLoaderCls(
            VideoWrapperCls,
            str(resolved["playable_url"]),
            mask_name,
            resize_option,
            hwaccel=met_cfg.loader.hwaccel,
            start_time=None,
            end_time=None,
            grayscale=grayscale,
            exp_option=exp_option,
            exp_upper_bound=exp_upper_bound,
            merge_func=merge_func,
            continue_on_err=True,
            frame_sink=frame_sink,
        )
        video_loader.start()

        DetectorCls = get_detector(met_cfg.detector.name)
        from MetLib.metstruct import RuntimeParams

        rt_param = RuntimeParams(
            fps=video_loader.fps,
            exp_frame=video_loader.exp_frame,
            eq_fps=video_loader.eq_fps,
            eq_int_fps=video_loader.eq_int_fps,
            exp_time=video_loader.exp_time,
            runtime_size=video_loader.runtime_size,
            raw_size=video_loader.raw_size,
            positive_category_list=["METEOR", "RED_SPRITE"],
        )

        camera_motion_guard = _CameraMotionGuard(
            enabled=bool(getattr(cfg, "camera_motion_guard", True)),
            shift_px=float(getattr(cfg, "camera_motion_shift_px", 6.0)),
            fps=float(rt_param.fps or 25.0),
            stride=max(1, int(rt_param.exp_frame)),
        )

        detector = DetectorCls(
            window_sec=met_cfg.detector.window_sec,
            fps=rt_param.eq_fps,
            mask=video_loader.mask,
            cfg=met_cfg.detector.cfg,
            logger=met_logger,
        )

        from MetLib.collector import MeteorCollector

        positive_cates = set(
            getattr(getattr(met_cfg.collector, "positive_cfg", None), "positive_cates", None)
            or ["METEOR", "RED_SPRITE"]
        )

        # Recheck loader mirrors upstream detect_video(): same source/wrapper,
        # constructed but NOT started (upstream never starts it; it serves
        # best-effort window re-reads when the frame cache misses).
        recheck_loader = None
        if recheck_cfg.switch:
            recheck_loader = VideoLoaderCls(
                VideoWrapperCls,
                str(resolved["playable_url"]),
                None,
                resize_option,
                hwaccel=met_cfg.loader.hwaccel,
                grayscale=False,
                exp_option="real-time",
                merge_func=merge_func,
                continue_on_err=True,
            )

        meteor_collector = MeteorCollector(
            met_cfg.collector,
            rt_param,
            video_loader=recheck_loader,
            logger=met_logger,
            mask_name=mask_name,
            frame_cache=frame_cache,
            producer_maxsize=getattr(video_loader, "maxsize", 0),
        )

        _qput({"type": "status", "state": "STREAMING"})

        # Liveness heartbeat: the supervisor's stall watchdog treats a silent
        # worker as hung. Cheap: <=1 item / 5 s, never blocks the detect loop.
        last_heartbeat = 0.0
        last_sky = 0.0
        sky_monitor = SkyMonitor()
        stabilizer = FrameStabilizer() if getattr(cfg, "stabilize", False) else None

        start_frame = video_loader.start_frame
        end_frame = video_loader.end_frame
        last_emitted = 0
        snapshots_dir = Path(
            (runtime_opts or {}).get("snapshots_dir")
            or (Path(__file__).resolve().parents[3] / "snapshots")
        )
        snapshots_dir.mkdir(parents=True, exist_ok=True)
        max_snapshots = int((runtime_opts or {}).get("max_snapshots", 500))
        clips_dir = Path(
            (runtime_opts or {}).get("clips_dir") or (Path(__file__).resolve().parents[3] / "clips")
        )
        max_clips = int((runtime_opts or {}).get("max_clips", 200))
        fits_dir = Path((runtime_opts or {}).get("fits_dir") or (clips_dir.parent / "fits"))
        max_fits = int((runtime_opts or {}).get("max_fits", 2000))

        for prog_int, i in enumerate(range(start_frame, end_frame, rt_param.exp_frame)):
            if stop_event.is_set():
                break
            _now = time.monotonic()
            if _now - last_heartbeat >= 5.0:
                _qput({"type": "heartbeat", "frame_index": int(i)}, timeout=0.05)
                last_heartbeat = _now
            x = video_loader.pop()
            if video_loader.stopped or x is None:
                break
            if stabilizer is not None:
                try:
                    x = stabilizer.update(x)
                except Exception:
                    logger.debug("frame stabilization failed", exc_info=True)

            # Keep a ring copy only if frame_sink wasn't called by loader.
            if not ring or ring[-1][0] < int(i):
                try:
                    ring.append((int(i), x.copy()))
                except Exception:
                    pass

            # Sky quality: cheap sample every ~2 s for the dashboard/guard.
            _now_sky = time.monotonic()
            if _now_sky - last_sky >= 2.0:
                try:
                    metrics = sky_monitor.update(measure_frame(x))
                    if stabilizer is not None:
                        metrics["stabilized"] = stabilizer.locked
                    metrics["at_utc"] = (
                        utc_now().isoformat(timespec="seconds").replace("+00:00", "Z")
                    )
                    _qput({"type": "sky_quality", "metrics": metrics}, timeout=0.05)
                except Exception:
                    logger.debug("sky quality measurement failed", exc_info=True)
                last_sky = _now_sky

            # Hot-swap exclusion mask if the user saved/deleted it mid-stream.
            changed, new_mask = mask_watcher.poll()
            if changed:
                _apply_mask(video_loader, detector, new_mask)

            camera_motion_guard.update(x, int(i))
            detector.update(x)
            lines, cates = detector.detect()
            if len(lines) or (
                ((i - start_frame) // max(1, rt_param.exp_frame)) % max(1, rt_param.eq_int_fps) == 0
            ):
                meteor_collector.update(i, lines=lines, cates=cates)

            # Poll exporter for finalized records
            met_list = getattr(meteor_collector.met_exporter, "meteor_list", [])
            if len(met_list) > last_emitted:
                for rec in met_list[last_emitted:]:
                    if not _record_positive_category(rec, positive_cates):
                        continue  # recheck rejection / drop: not a detection
                    if camera_motion_guard.overlaps_suppression(
                        getattr(rec, "start_frame", None), getattr(rec, "end_frame", None)
                    ):
                        logger.debug("dropped record overlapping camera-motion window")
                        continue
                    ev = _mdrecord_to_event(
                        rec,
                        source=str(resolved.get("original_source") or cfg.source),
                        dedup_cooldown_s=cfg.cooldown_seconds,
                        plate_scale_px_per_deg=cfg.plate_scale_px_per_deg,
                    )
                    # Snapshot stacking for record range
                    sf = getattr(rec, "start_frame", None)
                    ef = getattr(rec, "end_frame", None)
                    frames_for_snap = _frames_for_snapshot(
                        ring, clip_ring, fullres_ring, sf, ef
                    )
                    snap_name = _snapshot_name_for(ev)
                    snap_path = _save_snapshot_png(
                        frames_for_snap,
                        snapshots_dir / snap_name,
                        streak=ev.get("bbox_or_line"),
                        video_size=(ev.get("raw") or {}).get("video_size"),
                    )
                    if snap_path:
                        ev["snapshot_path"] = snap_path
                        _prune_snapshots(snapshots_dir, max_snapshots)
                    if cfg.save_fits:
                        _save_event_fits(frames_for_snap, fits_dir, ev, sf, max_fits)
                    clip_path = _save_clip_mp4(
                        ring,
                        sf,
                        ef,
                        float(rt_param.fps or 25.0),
                        clips_dir,
                        ev,
                        fullres_ring=fullres_ring,
                        max_height=clip_max_height,
                        clip_ring=clip_ring,
                    )
                    if clip_path:
                        ev["clip_path"] = clip_path
                        _prune_dir(clips_dir, ".mp4", max_clips)
                    _qput({"type": "meteor_event", "event": ev})
                last_emitted = len(met_list)

            # Simple live pacing to avoid runaway CPU on file sources in live mode.
            if cfg.live_mode:
                # Best-effort: pace by frame index / fps.
                target_s = (prog_int * rt_param.exp_frame) / max(float(rt_param.fps), 1e-6) * 0.9
                # no global t0; use wall clock per loop start stored on function attribute
                t0 = getattr(worker_main, "_t0", None)
                if t0 is None:
                    t0 = time.perf_counter()
                    worker_main._t0 = t0
                elapsed = time.perf_counter() - t0
                if elapsed < target_s:
                    time.sleep(min(0.5, target_s - elapsed))

        # finalize
        try:
            meteor_collector.clear()
        except Exception:
            pass
        # drain final
        met_list = getattr(meteor_collector.met_exporter, "meteor_list", [])
        if len(met_list) > last_emitted:
            for rec in met_list[last_emitted:]:
                if not _record_positive_category(rec, positive_cates):
                    continue  # recheck rejection / drop: not a detection
                if camera_motion_guard.overlaps_suppression(
                    getattr(rec, "start_frame", None), getattr(rec, "end_frame", None)
                ):
                    logger.debug("dropped record overlapping camera-motion window")
                    continue
                ev = _mdrecord_to_event(
                    rec,
                    source=str(resolved.get("original_source") or cfg.source),
                    dedup_cooldown_s=cfg.cooldown_seconds,
                    plate_scale_px_per_deg=cfg.plate_scale_px_per_deg,
                )
                sf = getattr(rec, "start_frame", None)
                ef = getattr(rec, "end_frame", None)
                frames_for_snap = _frames_for_snapshot(
                    ring, clip_ring, fullres_ring, sf, ef
                )
                snap_name = _snapshot_name_for(ev)
                snap_path = _save_snapshot_png(
                    frames_for_snap,
                    snapshots_dir / snap_name,
                    streak=ev.get("bbox_or_line"),
                    video_size=(ev.get("raw") or {}).get("video_size"),
                )
                if snap_path:
                    ev["snapshot_path"] = snap_path
                    _prune_snapshots(snapshots_dir, max_snapshots)
                if cfg.save_fits:
                    _save_event_fits(frames_for_snap, fits_dir, ev, sf, max_fits)
                clip_path = _save_clip_mp4(
                    ring,
                    sf,
                    ef,
                    float(rt_param.fps or 25.0),
                    clips_dir,
                    ev,
                    fullres_ring=fullres_ring,
                    max_height=clip_max_height,
                    clip_ring=clip_ring,
                )
                if clip_path:
                    ev["clip_path"] = clip_path
                    _prune_dir(clips_dir, ".mp4", max_clips)
                _qput({"type": "meteor_event", "event": ev})

        try:
            if video_loader is not None:
                video_loader.release()
        except Exception:
            pass
        try:
            if met_logger is not None:
                met_logger.stop()
        except Exception:
            pass

        _qput({"type": "status", "state": "STOPPED"})

    except Exception as e:
        logger.exception("worker failed")
        _qput({"type": "error", "error": str(e)})
        _qput({"type": "status", "state": "STOPPED"})


class DetectorAdapter:
    """Spawn-isolated detector worker controller.

    All public methods are serialized by an RLock: the supervisor thread
    (poll/is_running), the API thread (stop via StreamSupervisor.stop), and
    the stall path (stop from the run thread) can otherwise race on _proc and
    orphan or double-kill workers (Goldfish #2b).
    """

    def __init__(self) -> None:
        self._ctx = get_context("spawn")
        self._lock = threading.RLock()
        self._proc: Any = None
        self._queue: Any = None
        self._stop_event: Any = None
        self._last_proc: Any = None  # post-mortem exit code after death

    def start(
        self,
        config: StreamConfig,
        *,
        resolved_dict: dict[str, Any] | None = None,
        runtime_opts: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            self.stop()
            self._last_proc = None
            self._queue = self._ctx.Queue(maxsize=500)
            self._stop_event = self._ctx.Event()
            self._proc = self._ctx.Process(
                target=worker_main,
                args=(
                    config.model_dump(mode="json"),
                    self._queue,
                    self._stop_event,
                    resolved_dict,
                    runtime_opts or {},
                ),
                daemon=True,
            )
            self._proc.start()

    def stop(self, timeout_s: float = 5.0) -> None:
        with self._lock:
            proc = self._proc
            ev = self._stop_event
            self._proc = None
            self._stop_event = None
            if ev is not None:
                try:
                    ev.set()
                except Exception:
                    pass
            if proc is not None:
                try:
                    proc.join(timeout=timeout_s)
                except Exception:
                    pass
                if proc.is_alive():
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    # Reap so exitcode() is meaningful shortly after (Goldfish #9).
                    try:
                        proc.join(timeout=2.0)
                    except Exception:
                        pass
                # Retain unconditionally: a still-unreaped proc simply reports
                # exitcode None, which callers already handle.
                self._last_proc = proc

    def exitcode(self) -> int | None:
        """Exit code of the current (or last) worker process, for diagnostics.

        None while running or unknown; 0 = clean; positive = sys.exit value or
        an NTSTATUS crash code on Windows (e.g. 3221225477 = 0xC0000005);
        negative = signal number on POSIX.
        """
        with self._lock:
            proc = self._proc if self._proc is not None else self._last_proc
            if proc is None:
                return None
            try:
                code = proc.exitcode
            except Exception:
                return None
            return None if code is None else int(code)

    def poll(self, max_items: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            q = self._queue
            if q is None:
                return []
            items: list[dict[str, Any]] = []
            for _ in range(max_items):
                try:
                    items.append(q.get_nowait())
                except queue.Empty:
                    break
                except Exception:
                    # Corrupted/truncated tail (e.g. killed mid-write): stop
                    # draining but keep what was already read; loss is bounded
                    # to the tail (Goldfish #10b).
                    logger.debug("worker queue drain hit a bad item; stopping drain", exc_info=True)
                    break
            return items

    def is_running(self) -> bool:
        with self._lock:
            return bool(self._proc and self._proc.is_alive())
