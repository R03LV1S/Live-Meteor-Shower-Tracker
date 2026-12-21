from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def _path(data_dir: str | Path) -> Path:
    return Path(data_dir) / "observer.json"


def _valid_coord(value: Any, lo: float, hi: float) -> float | None:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not (lo <= num <= hi):
        return None
    return num


def load_observer(data_dir: str | Path) -> dict[str, Any]:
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
        "latitude": _valid_coord(data.get("latitude"), -90.0, 90.0),
        "longitude": _valid_coord(data.get("longitude"), -180.0, 180.0),
        "auto_pause": bool(data.get("auto_pause", False)),
        "pause_on_clouds": bool(data.get("pause_on_clouds", False)),
        "limiting_magnitude": _valid_coord(data.get("limiting_magnitude"), 0.0, 8.0),
    }


def save_observer(data_dir: str | Path, payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("observer must be an object")
    lat = _valid_coord(payload.get("latitude"), -90.0, 90.0)
    lon = _valid_coord(payload.get("longitude"), -180.0, 180.0)
    if lat is None or lon is None:
        raise ValueError("latitude must be -90..90 and longitude -180..180")
    lm = payload.get("limiting_magnitude")
    limiting = None
    if lm is not None:
        limiting = _valid_coord(lm, 0.0, 8.0)
        if limiting is None:
            raise ValueError("limiting_magnitude must be between 0 and 8")
    out = {
        "latitude": lat,
        "longitude": lon,
        "auto_pause": bool(payload.get("auto_pause", False)),
        "pause_on_clouds": bool(payload.get("pause_on_clouds", False)),
        "limiting_magnitude": limiting,
    }
    p = _path(data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, indent=2), encoding="utf-8")
    os.replace(tmp, p)
    return out
