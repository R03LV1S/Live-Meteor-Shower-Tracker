from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

_lock = threading.Lock()

# Profile names: letters, numbers, spaces, _ . -  (1..64 chars)
_NAME_RE = re.compile(r"^[A-Za-z0-9 _.\-]{1,64}$")

# Only these keys are persisted per profile (whitelist; keeps files tidy/safe).
ALLOWED_KEYS = (
    "source_type",
    "source",
    "provider",
    "confidence_threshold",
    "camera_motion_guard",
    "label",
    "quality",
)


def _profiles_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / "profiles.json"


def _load_unlocked(data_dir: str | Path) -> dict[str, dict[str, Any]]:
    p = _profiles_path(data_dir)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(v, dict)}


def load_profiles(data_dir: str | Path) -> dict[str, dict[str, Any]]:
    with _lock:
        return _load_unlocked(data_dir)


def save_profile(
    data_dir: str | Path, name: str, profile: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    name = str(name).strip()
    if not _NAME_RE.match(name):
        raise ValueError(
            "profile name may only contain letters, numbers, spaces, and _ . - (max 64)"
        )
    if not isinstance(profile, dict):
        raise ValueError("profile must be an object")
    clean = {k: v for k, v in profile.items() if k in ALLOWED_KEYS}
    with _lock:
        profiles = _load_unlocked(data_dir)
        profiles[name] = clean
        p = _profiles_path(data_dir)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(profiles, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)
        return profiles


def delete_profile(data_dir: str | Path, name: str) -> bool:
    with _lock:
        profiles = _load_unlocked(data_dir)
        if name not in profiles:
            return False
        del profiles[name]
        p = _profiles_path(data_dir)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(profiles, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)
        return True
