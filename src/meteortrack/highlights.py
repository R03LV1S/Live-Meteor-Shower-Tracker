from __future__ import annotations

import json
import os
import re
import threading
import zipfile
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TS_NAME_RE = re.compile(r"^t(\d+)h(\d+)m(\d+)s(\d+)ms-(.+)$")
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_RESERVED_STEMS = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

_BUNDLE_README = """Highlights bundle (zip)
=======================

Your detection clips for this date could not be stitched into a single MP4
because one or more clips were unreadable or the encoder failed. Everything is
here for manual joining in filename order:

- one .mp4 clip per detection (filename embeds the source-video timestamp)
- manifest.json  - per-clip event metadata (time, confidence, source) + probe params
- this README.txt

Originals are byte-identical copies; nothing was re-encoded.
"""

# One export at a time across the whole server (local-only app; a 4K night
# re-encode is CPU-heavy, so serializing protects the detector worker too).
_export_gate = threading.Lock()

_EXPORT_RETENTION = 5
# Runaway guard: a date with more clips than this is refused rather than
# burning unbounded CPU/disk in one request.
_MAX_CLIPS_PER_EXPORT = 1000


def _safe_export_name(filename: str) -> str:
    name = Path(filename).name
    if name != filename or "/" in filename or "\\" in filename:
        raise ValueError("invalid filename")
    if not _SAFE_NAME_RE.match(name):
        raise ValueError("invalid filename")
    stem = Path(name).stem.upper()
    if stem in _RESERVED_STEMS:
        raise ValueError("invalid filename")
    lower = name.lower()
    if not (lower.endswith(".mp4") or lower.endswith(".zip")):
        raise ValueError("invalid filename")
    # Never serve in-flight temps or dotfiles; only real export artifacts.
    if not name.startswith("highlights-") or ".part." in lower:
        raise ValueError("invalid filename")
    return name


def _redact_for_share(source: Any) -> str | None:
    """Redact a source string for a *shareable* artifact.

    Only ``scheme://host[:port]`` survives; anything without a full URL
    (local paths, ``file://`` with tokens, schemeless ``user:pass@host``,
    query tokens) becomes ``<redacted>``. Unlike :func:`redact_url`, which
    deliberately passes non-URLs through for local display, this never leaks
    filesystem layout or credentials into the exported manifest.
    """
    if not source:
        return None
    text = str(source)
    try:
        parts = urlsplit(text)
    except Exception:
        return "<redacted>"
    if parts.scheme and parts.netloc and parts.hostname:
        netloc = parts.hostname
        if parts.port:
            netloc = f"{netloc}:{parts.port}"
        return f"{parts.scheme}://{netloc}"
    return "<redacted>"


def _valid_date(date: str) -> bool:
    if not _DATE_RE.match(date) or len(date) != len(date.strip()):
        return False
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def _probe(path: Path) -> dict[str, Any] | None:
    import av

    try:
        with av.open(str(path)) as container:
            stream = container.streams.video[0]
            return {
                "codec": stream.codec_context.name or "",
                "width": int(stream.width or 0),
                "height": int(stream.height or 0),
                "fps": str(stream.average_rate or ""),
                "time_base": str(stream.time_base or ""),
            }
    except Exception:
        return None


def _id8_from_clip(clip: Path) -> str:
    """Event-id prefix embedded in a clip filename (timestamped or uuid fallback)."""
    stem = clip.stem
    m = _TS_NAME_RE.match(stem)
    if m:
        return m.group(5)
    return stem[:8]


def _event_index(history_root: Path) -> dict[str, dict[str, Any]]:
    """event_id prefix -> {date, meta} across every run folder under history/
    (layout: history/<folder-date>/<run>/events.jsonl)."""
    idx: dict[str, dict[str, Any]] = {}
    if not history_root.is_dir():
        return idx
    for events_path in sorted(history_root.glob("*/*/events.jsonl")):
        folder_date = events_path.parent.parent.name
        try:
            lines = events_path.read_text(encoding="utf-8").splitlines()
        except Exception:
            continue
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            eid = str(rec.get("event_id") or "")
            if not eid:
                continue
            occurred = str(rec.get("occurred_at_utc") or "")
            idx[eid[:8]] = {
                "folder_date": folder_date,
                "event_date": occurred[:10],
                "occurred_at_utc": rec.get("occurred_at_utc"),
                "t_ms": rec.get("t_ms"),
                "confidence": rec.get("confidence"),
                "source": rec.get("source"),
            }
    return idx


def _gather_clips(history_root: Path, date: str, idx: dict[str, dict[str, Any]]) -> list[Path]:
    """Clips belonging to `date`, matched by the event's UTC occurrence date
    (the same key the dashboard uses for its date sections). This handles runs
    spanning UTC midnight: a clip physically stored under folder D but whose
    event occurred on D+1 is exported with D+1. Order: (run id, filename).
    Orphan clips (no surviving event) are excluded so cleared/deleted
    detections are never re-exported.
    """
    if not history_root.is_dir():
        return [], 0
    selected: list[tuple[str, str, str, Path]] = []
    orphans = 0
    for date_dir in sorted(p for p in history_root.iterdir() if p.is_dir()):
        for run_dir in sorted(p for p in date_dir.iterdir() if p.is_dir()):
            for clip in sorted((run_dir / "clips").glob("*.mp4")):
                if not clip.is_file():
                    continue
                info = idx.get(_id8_from_clip(clip))
                if info is None:
                    # Event deleted/cleared: never re-exported. Count only when
                    # the clip lives under the requested date's folder (its
                    # event date is unknowable without the event record).
                    if date_dir.name == date:
                        orphans += 1
                    continue
                if info.get("event_date") == date:
                    selected.append((run_dir.parent.name, run_dir.name, clip.name, clip))
    return [item[3] for item in sorted(selected)], orphans


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for i in range(1, 1000):
        cand = path.with_name(f"{stem}-{i}{suffix}")
        if not cand.exists():
            return cand
    # Exhausted: microsecond-unique name; still guaranteed-free by loop bound.
    micro = datetime.now(UTC).strftime("%H%M%S-%f")
    cand = path.with_name(f"{stem}-{micro}{suffix}")
    if cand.exists():
        raise RuntimeError("cannot allocate unique export name")
    return cand


def _reencode_concat(clips: list[Path], out_path: Path, probe0: dict[str, Any]) -> Path | None:
    """Decode+encode concat with a clean monotonic timeline (uniform params from
    the first clip). Used when packet remux is unavailable (PyAV API limits) or
    clips differ in codec/size. Cost is bounded: veryfast preset at source size."""
    import av

    out: Any = None
    try:
        width = int(probe0.get("width") or 0) or 960
        height = int(probe0.get("height") or 0) or 540
        try:
            rate = int(round(float(probe0.get("fps") or 25)))
        except (TypeError, ValueError):
            rate = 25
        out = av.open(str(out_path), "w")
        out_stream = out.add_stream("libx264", rate=rate)
        out_stream.width = width
        out_stream.height = height
        out_stream.pix_fmt = "yuv420p"
        out_stream.options = {"preset": "veryfast", "crf": "23"}
        out_tb = Fraction(1, rate)
        n = 0
        for clip in clips:
            container = av.open(str(clip))
            try:
                for frame in container.decode(video=0):
                    frame.pts = n
                    frame.time_base = out_tb
                    n += 1
                    for packet in out_stream.encode(frame):
                        out.mux(packet)
            finally:
                container.close()
        for packet in out_stream.encode():
            out.mux(packet)
        out.close()
        out = None
        if n == 0:
            out_path.unlink(missing_ok=True)
            return None
        return _verify_output(out_path, expect_frames=n)
    except Exception:
        try:
            if out is not None:
                out.close()
        except Exception:
            pass
        try:
            out_path.unlink(missing_ok=True)
        except OSError:
            pass
        return None


def _verify_output(out_path: Path, expect_frames: int | None = None) -> Path | None:
    """Decode-verify a stitched artifact.

    Packet counting is NOT enough: adversarial review showed remuxed MP4s that
    demux cleanly but fail ``avcodec_send_packet`` (invalid stream config on
    some PyAV/platform combos). We fully decode the output; any anomaly
    (undecodable, zero frames, frame count mismatch) fails verification so the
    caller falls back to the re-encode path.
    """
    import av

    try:
        with av.open(str(out_path)) as check:
            frames = 0
            for _ in check.decode(video=0):
                frames += 1
                if frames > 500000:
                    break
            if frames == 0:
                out_path.unlink(missing_ok=True)
                return None
            if expect_frames is not None and frames != expect_frames:
                out_path.unlink(missing_ok=True)
                return None
        return out_path
    except Exception:
        try:
            out_path.unlink(missing_ok=True)
        except OSError:
            pass
        return None


def _atomic_replace(part: Path, final: Path) -> None:
    os.replace(part, final)


def _prune_old_exports(date_dir: Path) -> None:
    """Keep the newest _EXPORT_RETENTION artifacts for this date.

    Sort by mtime (name suffixes from same-second exports sort misleadingly);
    the just-created artifact has the newest mtime so it always survives.
    """
    try:
        arts = sorted(
            (p for p in date_dir.glob("highlights-*") if p.is_file()),
            key=lambda p: (p.stat().st_mtime, p.name),
        )
    except OSError:
        return  # directory vanished mid-export (clear_date/clear_history race)
    for p in arts[: max(0, len(arts) - _EXPORT_RETENTION)]:
        try:
            p.unlink()
        except OSError:
            pass


def export_highlights(data_dir: str | Path, date: str) -> dict[str, Any]:
    """Build a shareable highlight artifact for one date.

    Result kinds:
    - "video": stitched MP4 (decode+encode concat at the first clip's params,
      decode-verified before success)
    - "zip":   bundle of original clips + manifest (only when stitching fails)
    Orphan clips (event deleted/cleared) are never re-exported.
    """
    data_dir = Path(data_dir)
    if not _valid_date(date):
        raise ValueError("date must be YYYY-MM-DD")
    # Acquire the global gate BEFORE the (O(history)-sized) event scan so a
    # rejected/concurrent request costs nothing and double-clicks are cheap.
    if not _export_gate.acquire(blocking=False):
        raise ValueError("another export is already running; try again when it finishes")
    try:
        history_root = data_dir / "history"
        idx = _event_index(history_root)
        clips, orphans = _gather_clips(history_root, date, idx)
        if not clips:
            raise ValueError(
                f"no exportable clips for {date} (history folders only; the legacy flat "
                "data/clips layout is not included; deleted/cleared detections are never "
                "re-exported)"
            )
        if len(clips) > _MAX_CLIPS_PER_EXPORT:
            raise ValueError(
                f"{len(clips)} clips for {date} exceeds the export cap "
                f"({_MAX_CLIPS_PER_EXPORT}); export a narrower range or clear older history"
            )
        return _export_locked(data_dir, history_root, date, clips, idx, orphans)
    finally:
        _export_gate.release()


def _export_locked(
    data_dir: Path,
    history_root: Path,
    date: str,
    clips: list[Path],
    idx: dict[str, dict[str, Any]],
    orphans: int = 0,
) -> dict[str, Any]:
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    out_dir = history_root / date
    out_dir.mkdir(parents=True, exist_ok=True)
    probes = [_probe(p) for p in clips]
    good = [(clip, probe) for clip, probe in zip(clips, probes, strict=True) if probe is not None]
    skipped_unreadable = len(clips) - len(good)
    if not good:
        raise ValueError("all clips for this date are unreadable")
    clips = [c for c, _ in good]
    probes = [p for _, p in good]

    note: str | None = None
    target = _unique_path(out_dir / f"highlights-{stamp}.mp4")
    # Keep a real .mp4 suffix on the temp file: PyAV guesses the muxer from the
    # extension, so ".part" alone would make av.open(...) fail.
    part = target.with_name(f"{target.stem}.part.mp4")
    # NOTE: packet-remux concat was REMOVED after adversarial review: on the
    # supported stack (PyAV 18.x + Windows mp4 muxer + B-frame h264 clips) it
    # either aborts with EINVAL (documented pattern, negative-dts lead-in) or
    # produces files that demux but never decode. Re-encode concat is the only
    # verified-correct stitch path; _verify_output decode-gates its result.
    stitched = _reencode_concat(clips, part, probes[0])
    if stitched is not None:
        try:
            _atomic_replace(part, target)
        finally:
            part.unlink(missing_ok=True)  # no-op after successful replace
        _prune_old_exports(out_dir)
        return {
            "ok": True,
            "kind": "video",
            "name": target.name,
            "clips": len(clips),
            "skipped": skipped_unreadable,
            "orphans": orphans,
        }
    note = "stitch failed; bundled clips instead"

    zip_target = _unique_path(out_dir / f"highlights-{stamp}.zip")
    part = zip_target.with_suffix(".part")
    manifest = []
    skipped_vanished = 0
    seen_arcnames: set[str] = set()
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_STORED) as zf:
            for clip, probe in zip(clips, probes, strict=True):
                try:
                    arcname = clip.name
                    n = 1
                    while arcname in seen_arcnames:  # same filename across runs
                        arcname = f"{clip.stem}-{n}{clip.suffix}"
                        n += 1
                    seen_arcnames.add(arcname)
                    zf.write(clip, arcname=arcname)
                except OSError:
                    skipped_vanished += 1  # vanished mid-export (prune/clear)
                    continue
                info = idx.get(_id8_from_clip(clip)) or {}
                manifest.append(
                    {
                        "file": arcname,
                        "event": {
                            "occurred_at_utc": info.get("occurred_at_utc"),
                            "t_ms": info.get("t_ms"),
                            "confidence": info.get("confidence"),
                            "source": _redact_for_share(info.get("source")),
                        },
                        "probe": probe,
                    }
                )
            zf.writestr("manifest.json", json.dumps({"date": date, "clips": manifest}, indent=2))
            zf.writestr("README.txt", _BUNDLE_README)
        _atomic_replace(part, zip_target)
    except Exception as e:
        # Never surface a 500 for a bundle failure: clean the temp and degrade
        # to a clear, actionable error (adversarial review #13).
        part.unlink(missing_ok=True)
        raise ValueError(f"highlights bundle failed ({type(e).__name__}); try clearing older clips") from e
    _prune_old_exports(out_dir)
    result: dict[str, Any] = {
        "ok": True,
        "kind": "zip",
        "name": zip_target.name,
        "clips": len(clips) - skipped_vanished,
        "skipped": skipped_unreadable + skipped_vanished,
        "orphans": orphans,
    }
    if note:
        result["note"] = note
    if skipped_unreadable:
        result["note"] = (
            result.get("note") or ""
        ) + f"; {skipped_unreadable} unreadable clip(s) skipped"
    return result
