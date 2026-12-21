from __future__ import annotations

import hashlib
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from meteortrack import __version__
from meteortrack.contracts import StreamConfig
from meteortrack.redaction import redact_url


def _mask_sha256(mask_path: Path | None) -> str | None:
    if mask_path is None or not mask_path.is_file():
        return None
    try:
        return hashlib.sha256(mask_path.read_bytes()).hexdigest()
    except OSError:
        return None


def _metdetpy_commit(repo_root: Path) -> str | None:
    """Best effort: the vendored submodule commit, when this is a git checkout."""
    vendor = repo_root / "vendor" / "MetDetPy"
    if not vendor.exists():
        return None
    try:
        res = subprocess.run(
            ["git", "-C", str(vendor), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode != 0:
        return None
    return res.stdout.strip() or None


def build_manifest(
    *,
    run_id: str,
    date: str,
    config: StreamConfig,
    provider: dict[str, Any],
    mask_path: Path | None,
    repo_root: Path,
    shower: dict[str, Any] | None = None,
    camera: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "created_at_utc": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "app": {"name": "Live Meteor Shower Tracker", "version": __version__},
        "run": {"id": run_id, "date": date},
        "source": {
            "type": config.source_type,
            "url": redact_url(config.source) or config.source,
        },
        "provider": provider,
        "detector": {
            "config": Path(config.config_path).name,
            "metdetpy_commit": _metdetpy_commit(repo_root),
        },
        "settings": {
            "confidence_threshold": config.confidence_threshold,
            "cooldown_seconds": config.cooldown_seconds,
            "clip_quality": config.clip_quality,
            "save_fits": config.save_fits,
            "stabilize": config.stabilize,
            "camera_motion_guard": config.camera_motion_guard,
            "camera_motion_shift_px": config.camera_motion_shift_px,
            "live_mode": config.live_mode,
        },
        "mask": {"present": bool(mask_path and mask_path.is_file()), "sha256": _mask_sha256(mask_path)},
        "shower": shower,
        "camera": camera,
        "video": None,
    }


def write_manifest(run_dir: Path, manifest: dict[str, Any]) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / "manifest.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
    return path
