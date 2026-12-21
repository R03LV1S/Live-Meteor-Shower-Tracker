from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

_lock = threading.Lock()

_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_FONT_RE = re.compile(r"^[A-Za-z0-9 ,\-']{1,64}$")

GLOW_LEVELS = ("off", "small", "medium", "heavy")
ALIGNS = ("left", "center", "right")

# Curated safe defaults; users can also type any font installed on their machine.
FONTS = (
    "Arial",
    "Helvetica",
    "Verdana",
    "Trebuchet MS",
    "Segoe UI",
    "system-ui",
    "Georgia",
    "Times New Roman",
    "Courier New",
    "Impact",
)

DEFAULTS: dict[str, Any] = {
    "font": "Arial",
    "color": "#ffffff",
    "text_colors": [],  # 2-3 hex colors -> gradient text; empty -> solid `color`
    "glow": "#4F8CFF",
    "glow_level": "medium",
    "size": 48,
    "align": "left",
    "animate": True,
    "bold": True,
    "italic": False,
    "outline_color": "#000000",
    "outline_width": 0,
    "border_color": "#4F8CFF",
    "border_width": 0,
    "border_radius": 12,
}


def _path(data_dir: str | Path) -> Path:
    return Path(data_dir) / "overlay_style.json"


def _load_unlocked(data_dir: str | Path) -> dict[str, Any]:
    p = _path(data_dir)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def load_style(data_dir: str | Path) -> dict[str, Any]:
    with _lock:
        stored = _load_unlocked(data_dir)
    style = dict(DEFAULTS)
    for k, v in stored.items():
        if k in DEFAULTS:
            style[k] = v
    return style


def save_style(data_dir: str | Path, style: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(style, dict):
        raise ValueError("style must be an object")
    clean = dict(DEFAULTS)

    font = str(style.get("font", DEFAULTS["font"])).strip()
    if not _FONT_RE.match(font):
        raise ValueError("font may only contain letters, numbers, spaces, and , - '")
    clean["font"] = font

    for key in ("color", "glow"):
        val = str(style.get(key, DEFAULTS[key])).strip()
        if not _HEX_RE.match(val):
            raise ValueError(f"{key} must be a #rrggbb hex color")
        clean[key] = val

    tcolors = style.get("text_colors", [])
    if not isinstance(tcolors, list) or len(tcolors) > 3:
        raise ValueError("text_colors must be a list of at most 3 colors")
    validated: list[str] = []
    for c in tcolors:
        cv = str(c).strip()
        if not _HEX_RE.match(cv):
            raise ValueError("text_colors entries must be #rrggbb hex colors")
        validated.append(cv)
    if 1 <= len(validated) < 2:
        validated = []  # a single entry is just `color`; keep gradient only for 2-3
    clean["text_colors"] = validated

    level = str(style.get("glow_level", DEFAULTS["glow_level"])).strip().lower()
    if level not in GLOW_LEVELS:
        raise ValueError("glow_level must be small, medium, or heavy")
    clean["glow_level"] = level

    try:
        size = int(style.get("size", DEFAULTS["size"]))
    except (TypeError, ValueError):
        raise ValueError("size must be an integer") from None
    if not 8 <= size <= 400:
        raise ValueError("size must be between 8 and 400")
    clean["size"] = size

    align = str(style.get("align", DEFAULTS["align"])).strip().lower()
    if align not in ALIGNS:
        raise ValueError("align must be left, center, or right")
    clean["align"] = align

    clean["animate"] = bool(style.get("animate", DEFAULTS["animate"]))
    clean["bold"] = bool(style.get("bold", DEFAULTS["bold"]))
    clean["italic"] = bool(style.get("italic", DEFAULTS["italic"]))

    for key in ("outline_color", "border_color"):
        val = str(style.get(key, DEFAULTS[key])).strip()
        if not _HEX_RE.match(val):
            raise ValueError(f"{key} must be a #rrggbb hex color")
        clean[key] = val

    for key, lo, hi in (
        ("outline_width", 0, 10),
        ("border_width", 0, 20),
        ("border_radius", 0, 40),
    ):
        try:
            num = int(style.get(key, DEFAULTS[key]))
        except (TypeError, ValueError):
            raise ValueError(f"{key} must be an integer") from None
        if not lo <= num <= hi:
            raise ValueError(f"{key} must be between {lo} and {hi}")
        clean[key] = num

    with _lock:
        p = _path(data_dir)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)
        return clean
