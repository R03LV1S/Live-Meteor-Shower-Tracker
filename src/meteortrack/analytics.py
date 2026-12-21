from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from meteortrack.detection_grid import compute_grid

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  run_key TEXT PRIMARY KEY,
  date TEXT NOT NULL,
  run_id TEXT NOT NULL,
  shower_code TEXT,
  shower_name TEXT,
  signature TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
  event_id TEXT PRIMARY KEY,
  run_key TEXT NOT NULL,
  occurred_at TEXT NOT NULL,
  date TEXT NOT NULL,
  confidence REAL,
  status TEXT,
  class TEXT,
  length_px REAL,
  duration_s REAL,
  speed_px_s REAL,
  cell TEXT,
  shower_code TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_date ON events(date);
CREATE INDEX IF NOT EXISTS idx_events_class ON events(class);
CREATE INDEX IF NOT EXISTS idx_events_shower ON events(shower_code);
"""

_COUNTED = "status IN ('detected', 'confirmed')"


def _signature(path: Path) -> str:
    st = path.stat()
    return f"{st.st_mtime_ns}:{st.st_size}"


def _read_events(path: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if isinstance(rec, dict):
                out.append(rec)
    except OSError:
        return []
    return out


def _read_shower(run_dir: Path) -> dict[str, Any]:
    manifest = run_dir / "manifest.json"
    if not manifest.is_file():
        return {}
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except Exception:
        return {}
    shower = data.get("shower") if isinstance(data, dict) else None
    return shower if isinstance(shower, dict) else {}


class AnalyticsDB:
    """SQLite index over run history for season-long statistics.

    Each run's events are indexed once (keyed by file mtime/size); removed
    runs are pruned. Deletions inside an existing run are picked up because
    the events.jsonl signature changes.
    """

    def __init__(self, data_dir: str | Path, ttl_s: float = 20.0) -> None:
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / "analytics.db"
        self._ttl = float(ttl_s)
        self._last_sync = 0.0
        self._lock = threading.RLock()
        with self._lock:
            with self._connect() as conn:
                conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _discover(self) -> list[tuple[str, Path, Path]]:
        out: list[tuple[str, Path, Path]] = []
        history = self.data_dir / "history"
        if history.is_dir():
            for date_dir in sorted(history.iterdir()):
                if not date_dir.is_dir():
                    continue
                for run_dir in sorted(date_dir.iterdir()):
                    events = run_dir / "events.jsonl"
                    if run_dir.is_dir() and events.is_file():
                        out.append((f"{date_dir.name}/{run_dir.name}", run_dir, events))
        legacy = self.data_dir / "events.jsonl"
        if legacy.is_file():
            out.append(("legacy", self.data_dir, legacy))
        return out

    def _sync_locked(self, force: bool) -> dict[str, Any]:
        if not force and time.monotonic() - self._last_sync < self._ttl:
            return {"synced": False}
        indexed = 0
        conn = self._connect()
        try:
            with conn:
                found = self._discover()
                keys = {k for k, _, _ in found}
                for row in conn.execute("SELECT run_key FROM runs").fetchall():
                    if row["run_key"] not in keys:
                        conn.execute("DELETE FROM events WHERE run_key = ?", (row["run_key"],))
                        conn.execute("DELETE FROM runs WHERE run_key = ?", (row["run_key"],))
                for key, run_dir, events_path in found:
                    try:
                        sig = _signature(events_path)
                    except OSError:
                        continue
                    cur = conn.execute(
                        "SELECT signature FROM runs WHERE run_key = ?", (key,)
                    ).fetchone()
                    if cur is not None and cur["signature"] == sig:
                        continue
                    if "/" in key:
                        date, run_id = key.split("/", 1)
                    else:
                        date, run_id = "legacy", "legacy"
                    shower = _read_shower(run_dir)
                    records = _read_events(events_path)
                    cells = compute_grid(records, rows=6, cols=6).get("event_cells", {})
                    conn.execute("DELETE FROM events WHERE run_key = ?", (key,))
                    for rec in records:
                        eid = str(rec.get("event_id") or "")
                        if not eid:
                            continue
                        ph = (rec.get("raw") or {}).get("physics") or {}
                        conn.execute(
                            "INSERT OR REPLACE INTO events (event_id, run_key, occurred_at, date,"
                            " confidence, status, class, length_px, duration_s, speed_px_s, cell,"
                            " shower_code) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                            (
                                eid,
                                key,
                                str(rec.get("occurred_at_utc") or ""),
                                date,
                                rec.get("confidence"),
                                rec.get("status"),
                                ph.get("class"),
                                ph.get("length_px"),
                                ph.get("duration_s"),
                                ph.get("speed_px_s"),
                                cells.get(eid),
                                shower.get("code"),
                            ),
                        )
                    conn.execute(
                        "INSERT OR REPLACE INTO runs (run_key, date, run_id, shower_code,"
                        " shower_name, signature) VALUES (?,?,?,?,?,?)",
                        (key, date, run_id, shower.get("code"), shower.get("name"), sig),
                    )
                    indexed += 1
        finally:
            conn.close()
        self._last_sync = time.monotonic()
        return {"synced": True, "indexed_runs": indexed}

    def sync(self, force: bool = False) -> dict[str, Any]:
        with self._lock:
            return self._sync_locked(force)

    def summary(self, days: int | None = None) -> dict[str, Any]:
        with self._lock:
            self._sync_locked(False)
            where, params = "", ()
            if days:
                cutoff = (datetime.now(UTC).date() - timedelta(days=int(days))).isoformat()
                where = "WHERE date >= ?"
                params = (cutoff,)
            conn = self._connect()
            try:
                totals = conn.execute(
                    f"SELECT COUNT(*) AS n,"
                    f" COALESCE(SUM({_COUNTED}), 0) AS counted,"
                    f" COUNT(DISTINCT date) AS nights,"
                    f" MIN(date) AS first_date, MAX(date) AS last_date,"
                    f" AVG(length_px) AS mean_length, AVG(speed_px_s) AS mean_speed"
                    f" FROM events {where}",
                    params,
                ).fetchone()
                by_class = conn.execute(
                    f"SELECT COALESCE(class, 'uncertain') AS name, COUNT(*) AS n"
                    f" FROM events {where} GROUP BY 1 ORDER BY n DESC",
                    params,
                ).fetchall()
                by_date = conn.execute(
                    f"SELECT date, COUNT(*) AS n, COALESCE(SUM({_COUNTED}), 0) AS counted"
                    f" FROM events {where} GROUP BY date ORDER BY date DESC LIMIT 30",
                    params,
                ).fetchall()
                extra = " AND" if where else " WHERE"
                top_cells = conn.execute(
                    f"SELECT cell AS name, COUNT(*) AS n FROM events {where}{extra}"
                    f" cell IS NOT NULL GROUP BY cell ORDER BY n DESC LIMIT 10",
                    params,
                ).fetchall()
                top_showers = conn.execute(
                    f"SELECT shower_code AS name, COUNT(*) AS n FROM events {where}{extra}"
                    f" shower_code IS NOT NULL GROUP BY shower_code ORDER BY n DESC LIMIT 10",
                    params,
                ).fetchall()
                by_hour = conn.execute(
                    f"SELECT substr(occurred_at, 12, 2) AS hour, COUNT(*) AS n"
                    f" FROM events {where}{extra} length(occurred_at) >= 13"
                    f" GROUP BY hour ORDER BY hour",
                    params,
                ).fetchall()
            finally:
                conn.close()
            nights = int(totals["nights"] or 0)
            counted = int(totals["counted"] or 0)
            return {
                "generated_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
                "totals": {
                    "events": int(totals["n"] or 0),
                    "counted": counted,
                    "nights": nights,
                    "first_date": totals["first_date"],
                    "last_date": totals["last_date"],
                    "rate_per_night": round(counted / nights, 2) if nights else None,
                    "mean_length_px": round(totals["mean_length"], 1)
                    if totals["mean_length"] is not None
                    else None,
                    "mean_speed_px_s": round(totals["mean_speed"], 1)
                    if totals["mean_speed"] is not None
                    else None,
                },
                "by_class": [dict(r) for r in by_class],
                "by_date": [dict(r) for r in by_date],
                "top_cells": [dict(r) for r in top_cells],
                "top_showers": [dict(r) for r in top_showers],
                "by_hour": [dict(r) for r in by_hour],
            }
