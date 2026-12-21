from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

from meteortrack import __version__
from meteortrack.detection_grid import compute_grid


def _clean(value: Any, limit: int = 40) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit] or "UNKNOWN"


def _station(value: str | None) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "", str(value or ""))[:16] or "UNKNOWN"


def _fmt(value: Any, spec: str) -> str:
    try:
        return format(float(value), spec)
    except (TypeError, ValueError):
        return "-"


def detection_index(
    records: list[dict[str, Any]], *, station: str = "UNKNOWN", date: str = ""
) -> str:
    """FTPdetectinfo-style index (documented columns, not an official RMS file)."""
    grid = compute_grid(records, rows=6, cols=6)
    cells: dict[str, str] = grid.get("event_cells", {})
    lines = [
        "# FTPdetectinfo-style index - Global Meteor Network",
        f"# Station: {_station(station)}",
        f"# Date (UTC): {date or '-'}",
        f"# Software: Live Meteor Shower Tracker {__version__}",
        "# Columns: meteor date time_utc duration_s frames conf cell len_px speed_px_s angle_deg rel_mag event_id",
        "# FITS frames are processed (not raw sensor) and carry no WCS solution.",
    ]
    ordered = sorted(records, key=lambda r: str(r.get("occurred_at_utc") or ""))
    for i, rec in enumerate(ordered, 1):
        raw = rec.get("raw") or {}
        ph = raw.get("physics") or {}
        ts = str(rec.get("occurred_at_utc") or "")
        day = ts[:10] if len(ts) >= 10 else "-"
        clock = ts[11:23] if len(ts) >= 19 else "-"
        frames = 0
        if raw.get("start_frame") is not None and raw.get("end_frame") is not None:
            try:
                frames = max(0, int(raw["end_frame"]) - int(raw["start_frame"]) + 1)
            except (TypeError, ValueError):
                frames = 0
        eid = str(rec.get("event_id") or f"ev{i}")
        lines.append(f"# Beginning of meteor {i}")
        lines.append(
            f"{i} {day} {clock} {_fmt(ph.get('duration_s'), '.3f')} {frames} "
            f"{_fmt(rec.get('confidence'), '.3f')} {cells.get(eid, '-')} "
            f"{_fmt(ph.get('length_px'), '.1f')} {_fmt(ph.get('speed_px_s'), '.1f')} "
            f"{_fmt(ph.get('angle_deg'), '.1f')} {_fmt(ph.get('relative_magnitude'), '.2f')} {eid}"
        )
        lines.append(f"# End of meteor {i}")
    return "\n".join(lines) + "\n"


def _read_run_events(history: Path) -> tuple[list[dict[str, Any]], list[Path]]:
    records: list[dict[str, Any]] = []
    run_dirs: list[Path] = []
    for path in sorted(history.glob("*/events.jsonl")):
        run_dirs.append(path.parent)
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if isinstance(rec, dict):
                    rec["_run"] = path.parent.name
                    records.append(rec)
        except OSError:
            continue
    return records, run_dirs


def build_bundle(data_dir: str | Path, date: str, station: str = "UNKNOWN") -> bytes:
    """Zip with the FITS frames, manifests and a detection index for one night."""
    history = Path(data_dir) / "history" / date
    records, run_dirs = _read_run_events(history)
    station_clean = _station(station)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            f"FTPdetectinfo_{station_clean}_{date}.txt",
            detection_index(records, station=station_clean, date=date),
        )
        zf.writestr(
            "README.txt",
            "GMN-style meteor bundle\n"
            f"Software: Live Meteor Shower Tracker {__version__}\n"
            f"Date (UTC): {date}\n"
            f"Station: {station_clean}\n\n"
            "Contents: FITS frames per run, run manifests and an FTPdetectinfo-style index.\n"
            "The FITS files are processed frames without a WCS solution, so this bundle is\n"
            "for analysis and archiving - it is not an official RMS/GMN submission.\n",
        )
        for run_dir in run_dirs:
            for fits in sorted((run_dir / "fits").glob("*.fits")):
                zf.write(fits, arcname=f"fits/{run_dir.name}/{fits.name}")
            manifest = run_dir / "manifest.json"
            if manifest.is_file():
                zf.write(manifest, arcname=f"manifests/{run_dir.name}.json")
    return buf.getvalue()
