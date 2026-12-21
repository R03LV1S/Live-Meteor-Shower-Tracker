from __future__ import annotations

import csv
import io
import statistics
from collections import Counter
from datetime import datetime
from typing import Any

from meteortrack.detection_grid import compute_grid

CSV_COLUMNS = [
    "event_id",
    "occurred_at_utc",
    "run",
    "video_time",
    "frame_index",
    "t_ms",
    "cell",
    "status",
    "confidence",
    "category",
    "decision",
    "class",
    "length_px",
    "duration_s",
    "speed_px_s",
    "angle_deg",
    "linearity",
    "relative_magnitude",
    "snapshot_path",
    "clip_path",
]


def _video_time(rec: dict[str, Any]) -> str:
    ms = rec.get("t_ms")
    if ms is None:
        raw = rec.get("raw") or {}
        start = raw.get("video_start_s")
        if isinstance(start, (int, float)):
            ms = round(float(start) * 1000)
    if not isinstance(ms, (int, float)):
        return ""
    total = max(0, int(ms)) // 1000
    millis = max(0, int(ms)) % 1000
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    base = f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
    return f"{base}.{millis:03d}"


def events_csv(records: list[dict[str, Any]], *, rows: int = 6, cols: int = 6) -> str:
    """CSV export of raw event records (one row per detection)."""
    grid = compute_grid(records, rows=rows, cols=cols)
    cells: dict[str, str] = grid.get("event_cells", {})
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for rec in records:
        eid = str(rec.get("event_id") or "")
        ph = (rec.get("raw") or {}).get("physics") or {}
        writer.writerow(
            [
                eid,
                rec.get("occurred_at_utc") or "",
                rec.get("_run") or "",
                _video_time(rec),
                rec.get("frame_index") if rec.get("frame_index") is not None else "",
                rec.get("t_ms") if rec.get("t_ms") is not None else "",
                cells.get(eid, ""),
                rec.get("status") or "",
                rec.get("confidence") if rec.get("confidence") is not None else "",
                rec.get("category") or "",
                rec.get("_decision") or "",
                ph.get("class") or "",
                ph.get("length_px") if ph.get("length_px") is not None else "",
                ph.get("duration_s") if ph.get("duration_s") is not None else "",
                ph.get("speed_px_s") if ph.get("speed_px_s") is not None else "",
                ph.get("angle_deg") if ph.get("angle_deg") is not None else "",
                ph.get("linearity") if ph.get("linearity") is not None else "",
                ph.get("relative_magnitude") if ph.get("relative_magnitude") is not None else "",
                rec.get("snapshot_path") or "",
                rec.get("clip_path") or "",
            ]
        )
    return buf.getvalue()


def summary_markdown(
    records: list[dict[str, Any]],
    *,
    date: str,
    version: str,
    observer: dict[str, Any] | None = None,
    night: dict[str, Any] | None = None,
    shower: dict[str, Any] | None = None,
) -> str:
    """Markdown night summary: hourly counts, confidence histogram and hot cells."""
    grid = compute_grid(records, rows=6, cols=6)
    cells: dict[str, str] = grid.get("event_cells", {})
    hours = Counter(str(r.get("occurred_at_utc") or "")[11:13] for r in records)
    hours.pop("", None)
    confs = [
        float(r["confidence"]) for r in records if isinstance(r.get("confidence"), (int, float))
    ]
    buckets = [0] * 10
    for c in confs:
        buckets[min(9, max(0, int(c * 10)))] += 1
    cell_counts = Counter(cells.get(str(r.get("event_id") or ""), "unlocated") for r in records)
    statuses = Counter(str(r.get("status") or "detected") for r in records)
    physics = [(r.get("raw") or {}).get("physics") or {} for r in records]
    classes = Counter(str(p["class"]) for p in physics if p.get("class"))
    lengths = [float(p["length_px"]) for p in physics if isinstance(p.get("length_px"), (int, float))]
    durations = [float(p["duration_s"]) for p in physics if isinstance(p.get("duration_s"), (int, float))]
    speeds = [float(p["speed_px_s"]) for p in physics if isinstance(p.get("speed_px_s"), (int, float))]

    lines = [f"# Meteor night summary - {date}", "", f"Software: Live Meteor Shower Tracker {version}", ""]
    if shower:
        lines.append(f"Active shower: **{shower['name']}** ({shower['code']}, ZHR {shower['zhr']})")
    if observer and observer.get("latitude") is not None:
        lines.append(f"Observer: {observer['latitude']}, {observer['longitude']}")
    if night:
        moon = round(float(night.get("moon_illumination") or 0.0) * 100)
        lines.append(
            f"Darkness: {night.get('dark_start') or '-'} -> {night.get('dark_end') or '-'} "
            f"({night.get('dark_hours') or '-'} h)"
        )
        lines.append(f"Moon: {moon}% illuminated")
    lines += [
        "",
        f"**Meteors:** {len(records)}",
        "**Status:** " + (", ".join(f"{k} {v}" for k, v in sorted(statuses.items())) or "-"),
        "",
        "## Counts per hour (UTC)",
        "",
        "| Hour | Meteors |",
        "| --- | --- |",
    ]
    lines += [f"| {h}:00 | {n} |" for h, n in sorted(hours.items())] or ["| - | - |"]
    lines += ["", "## Confidence distribution", "", "| Confidence | Meteors |", "| --- | --- |"]
    for i, n in enumerate(buckets):
        lines.append(f"| {i / 10:.1f}-{(i + 1) / 10:.1f} | {n} |")
    lines += ["", "## Hot cells", "", "| Cell | Meteors |", "| --- | --- |"]
    lines += [f"| {c} | {n} |" for c, n in cell_counts.most_common(10)] or ["| - | - |"]
    lines += ["", "## Classification", "", "| Class | Meteors |", "| --- | --- |"]
    lines += [f"| {c} | {n} |" for c, n in sorted(classes.items())] or ["| - | - |"]
    lines += ["", "## Streak physics", "", "| Metric | Mean |", "| --- | --- |"]
    lines.append(f"| Length (px) | {statistics.mean(lengths):.1f} |" if lengths else "| Length (px) | - |")
    lines.append(f"| Duration (s) | {statistics.mean(durations):.3f} |" if durations else "| Duration (s) | - |")
    lines.append(f"| Speed (px/s) | {statistics.mean(speeds):.1f} |" if speeds else "| Speed (px/s) | - |")
    return "\n".join(lines) + "\n"


def _clean_line(value: str, limit: int = 120) -> str:
    return " ".join(str(value or "").split())[:limit]


def imo_report(
    records: list[dict[str, Any]],
    *,
    date: str,
    version: str,
    observer: str = "",
    location: str = "",
    shower: str = "",
    rows: int = 6,
    cols: int = 6,
) -> str:
    """Human-readable IMO-style night summary (not an official submission form)."""
    grid = compute_grid(records, rows=rows, cols=cols)
    cells: dict[str, str] = grid.get("event_cells", {})
    confidences = [
        float(r["confidence"])
        for r in records
        if isinstance(r.get("confidence"), (int, float))
    ]
    statuses = Counter(str(r.get("status") or "detected") for r in records)
    cell_counts = Counter(cells.get(str(r.get("event_id") or ""), "unlocated") for r in records)
    physics = [(r.get("raw") or {}).get("physics") or {} for r in records]
    classes = Counter(str(p["class"]) for p in physics if p.get("class"))
    lengths = [float(p["length_px"]) for p in physics if isinstance(p.get("length_px"), (int, float))]
    speeds = [float(p["speed_px_s"]) for p in physics if isinstance(p.get("speed_px_s"), (int, float))]
    times = sorted(str(r.get("occurred_at_utc") or "") for r in records if r.get("occurred_at_utc"))
    span_s = 0.0
    if len(times) >= 2:
        try:
            first = datetime.fromisoformat(times[0].replace("Z", "+00:00"))
            last = datetime.fromisoformat(times[-1].replace("Z", "+00:00"))
            span_s = max(0.0, (last - first).total_seconds())
        except ValueError:
            span_s = 0.0
    rate = (len(records) / (span_s / 3600.0)) if span_s > 0 else 0.0
    span_txt = f"{span_s / 3600.0:.2f} h" if span_s else "-"

    lines = [
        "IMO-STYLE METEOR REPORT",
        "=======================",
        f"Observer: {_clean_line(observer) or '(not set)'}",
        f"Location: {_clean_line(location) or '(not set)'}",
        f"Date (UTC): {date}",
        "Camera: video meteor detection",
        f"Software: Live Meteor Shower Tracker {version}",
        f"Shower: {_clean_line(shower) or '(not set)'}",
        "",
        "Summary",
        "-------",
        f"Meteors detected: {len(records)}",
        f"Event span: {span_txt}",
        f"Mean rate: {rate:.1f}/h" if span_s else "Mean rate: -",
        (
            f"Confidence: min {min(confidences):.0%} / median {statistics.median(confidences):.0%} / max {max(confidences):.0%}"
            if confidences
            else "Confidence: -"
        ),
        "By status: " + (", ".join(f"{k} {v}" for k, v in sorted(statuses.items())) or "-"),
        "By cell: " + (", ".join(f"{k} {v}" for k, v in sorted(cell_counts.items())) or "-"),
        "By class: " + (", ".join(f"{k} {v}" for k, v in sorted(classes.items())) or "-"),
        f"Mean length: {statistics.mean(lengths):.1f} px" if lengths else "Mean length: -",
        f"Mean speed: {statistics.mean(speeds):.0f} px/s" if speeds else "Mean speed: -",
        "",
        "Events",
        "------",
        "#  Time (UTC)           Cell  Conf  Status      Video time",
    ]
    for i, rec in enumerate(records, 1):
        eid = str(rec.get("event_id") or "")
        ts = str(rec.get("occurred_at_utc") or "-")[:19].replace("T", " ")
        conf = rec.get("confidence")
        conf_txt = f"{float(conf):.0%}" if isinstance(conf, (int, float)) else "-"
        lines.append(
            f"{i:<2} {ts:<20} {cells.get(eid, '-'):<5} {conf_txt:<5} "
            f"{str(rec.get('status') or 'detected'):<11} {_video_time(rec) or '-'}"
        )
    return "\n".join(lines) + "\n"
