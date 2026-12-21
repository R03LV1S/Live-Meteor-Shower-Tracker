from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    "sensor_width_mm": None,
    "sensor_height_mm": None,
    "focal_length_mm": None,
    "rotation_deg": 0.0,
    "center_ra_deg": None,
    "center_dec_deg": None,
}


def _path(data_dir: str | Path) -> Path:
    return Path(data_dir) / "camera.json"


def _num(value: Any, lo: float, hi: float) -> float | None:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num) or not (lo <= num <= hi):
        return None
    return num


def fov_degrees(sensor_mm: float, focal_mm: float) -> float:
    return 2.0 * math.degrees(math.atan(float(sensor_mm) / (2.0 * float(focal_mm))))


def calibration(
    camera: dict[str, Any], frame_size: tuple[int, int] | None = None
) -> dict[str, Any]:
    """Field of view and pixel scale from sensor size + focal length."""
    sw = camera.get("sensor_width_mm")
    sh = camera.get("sensor_height_mm")
    fl = camera.get("focal_length_mm")
    out: dict[str, Any] = {
        "fov_width_deg": None,
        "fov_height_deg": None,
        "pixel_scale_px_per_deg": None,
    }
    if sw and sh and fl and fl > 0:
        out["fov_width_deg"] = round(fov_degrees(sw, fl), 3)
        out["fov_height_deg"] = round(fov_degrees(sh, fl), 3)
        if frame_size and frame_size[0] > 0:
            out["pixel_scale_px_per_deg"] = round(frame_size[0] / out["fov_width_deg"], 3)
    return out


def load_camera(data_dir: str | Path) -> dict[str, Any]:
    p = _path(data_dir)
    data: dict[str, Any] = {}
    if p.exists():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data = raw
        except Exception:
            data = {}
    return {
        "sensor_width_mm": _num(data.get("sensor_width_mm"), 0.1, 1000.0),
        "sensor_height_mm": _num(data.get("sensor_height_mm"), 0.1, 1000.0),
        "focal_length_mm": _num(data.get("focal_length_mm"), 0.1, 100000.0),
        "rotation_deg": _num(data.get("rotation_deg"), 0.0, 360.0) or 0.0,
        "center_ra_deg": _num(data.get("center_ra_deg"), 0.0, 360.0),
        "center_dec_deg": _num(data.get("center_dec_deg"), -90.0, 90.0),
    }


def save_camera(data_dir: str | Path, payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("camera calibration must be an object")
    out = dict(DEFAULTS)
    for key, hi in (
        ("sensor_width_mm", 1000.0),
        ("sensor_height_mm", 1000.0),
        ("focal_length_mm", 100000.0),
    ):
        if payload.get(key) is not None:
            val = _num(payload.get(key), 0.1, hi)
            if val is None:
                raise ValueError(f"{key} must be between 0.1 and {hi:g}")
            out[key] = val
    for key, lo, hi in (
        ("rotation_deg", 0.0, 360.0),
        ("center_ra_deg", 0.0, 360.0),
        ("center_dec_deg", -90.0, 90.0),
    ):
        if payload.get(key) is not None:
            val = _num(payload.get(key), lo, hi)
            if val is None:
                raise ValueError(f"{key} must be between {lo:g} and {hi:g}")
            out[key] = val
    p = _path(data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, indent=2), encoding="utf-8")
    os.replace(tmp, p)
    return out
