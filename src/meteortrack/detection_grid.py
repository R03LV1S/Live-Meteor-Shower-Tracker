from __future__ import annotations

import math
from typing import Any

_ROW_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def cell_label(row: int, col: int) -> str:
    """Bingo/battleship-style label: rows are letters (A=top), columns are numbers (1=left)."""
    letter = _ROW_LETTERS[row] if row < len(_ROW_LETTERS) else str(row + 1)
    return f"{letter}{col + 1}"


def _midpoint(bbox_or_line: Any) -> tuple[float, float] | None:
    """Return (x, y) midpoint of a 2-point streak, or None if malformed."""
    if not isinstance(bbox_or_line, (list, tuple)) or len(bbox_or_line) != 2:
        return None
    p1, p2 = bbox_or_line
    if not isinstance(p1, (list, tuple)) or not isinstance(p2, (list, tuple)):
        return None
    if len(p1) < 2 or len(p2) < 2:
        return None
    try:
        x1, y1 = float(p1[0]), float(p1[1])
        x2, y2 = float(p2[0]), float(p2[1])
    except (TypeError, ValueError):
        return None
    mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    if not (math.isfinite(mx) and math.isfinite(my)):
        return None
    return (mx, my)


def _video_size(event: dict[str, Any]) -> tuple[float, float] | None:
    raw = event.get("raw") or {}
    vs = raw.get("video_size")
    if not isinstance(vs, (list, tuple)) or len(vs) != 2:
        return None
    try:
        w, h = float(vs[0]), float(vs[1])
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(w) and math.isfinite(h)) or w <= 0 or h <= 0:
        return None
    return (w, h)


def compute_grid(events: list[dict[str, Any]], *, rows: int = 6, cols: int = 6) -> dict[str, Any]:
    """Map detection events onto a rows x cols screen grid ("bingo" map).

    Each event's streak midpoint is normalized by its video size and assigned to a cell.
    Returns per-cell counts, event id membership, a per-event label map, and an
    `unlocated` count for events without usable geometry.
    """
    rows = max(1, int(rows))
    cols = max(1, int(cols))
    cells: dict[tuple[int, int], list[str]] = {}
    event_cells: dict[str, str] = {}
    unlocated = 0

    for event in events:
        event_id = event.get("event_id")
        mid = _midpoint(event.get("bbox_or_line"))
        size = _video_size(event)
        if event_id is None or mid is None or size is None:
            unlocated += 1
            continue
        w, h = size
        x, y = mid
        # Clamp to frame bounds, then bucket.
        fx = min(max(x / w, 0.0), 0.999999)
        fy = min(max(y / h, 0.0), 0.999999)
        col = min(int(fx * cols), cols - 1)
        row = min(int(fy * rows), rows - 1)
        label = cell_label(row, col)
        event_cells[str(event_id)] = label
        cells.setdefault((row, col), []).append(str(event_id))

    cell_list = [
        {
            "row": row,
            "col": col,
            "label": cell_label(row, col),
            "count": len(ids),
            "event_ids": ids,
        }
        for (row, col), ids in sorted(cells.items())
    ]
    return {
        "rows": rows,
        "cols": cols,
        "cells": cell_list,
        "event_cells": event_cells,
        "unlocated": unlocated,
    }
