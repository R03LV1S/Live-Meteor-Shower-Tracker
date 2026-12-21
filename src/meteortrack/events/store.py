from __future__ import annotations

import json
import os
import re
import shutil
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from meteortrack.contracts import CounterState, MeteorEvent
from meteortrack.redaction import redact_url


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _safe_format_template(template: str) -> str:
    """Allow only literal text and the {count} placeholder.

    A run of two or more '#' is normalized to {count} (friendlier shorthand:
    "Geminids Meteor Count: ##" becomes "Geminids Meteor Count: {count}").
    Spaces, colons, and other literal characters are fine.
    """
    t = str(template)
    if len(t) > 200:
        raise ValueError("label too long (max 200 characters)")
    t = re.sub(r"#{2,}", "{count}", t)
    if "{count}" not in t:
        t = t + "{count}"  # plain label: the number is appended automatically
    rendered = t.replace("{count}", "0")
    if "{" in rendered or "}" in rendered:
        raise ValueError("label may only contain plain text and {count}")
    return t


def _jsonl_append(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


@dataclass
class EventStore:
    data_dir: Path
    snapshots_dir: Path
    max_ring: int = 5000
    max_snapshots: int = 500
    confidence_threshold: float = 0.5
    cooldown_seconds: float = 2.0

    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _seen_dedup: dict[str, float] = field(default_factory=dict, init=False, repr=False)
    _counter: CounterState = field(default_factory=CounterState, init=False, repr=False)
    _current_run: tuple[str, str] | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        self.snapshots_dir = Path(self.snapshots_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self._events_path = self.data_dir / "events.jsonl"
        self._counter_path = self.data_dir / "counter_state.json"
        self._count_txt_path = self.data_dir / "meteor_count.txt"
        self._history_root = self.data_dir / "history"
        self._load_counter()

    @property
    def counter(self) -> CounterState:
        with self._lock:
            return self._counter.model_copy(deep=True)

    def _load_counter(self) -> None:
        if self._counter_path.exists():
            try:
                data = json.loads(self._counter_path.read_text(encoding="utf-8"))
                self._counter = CounterState.model_validate(data)
                return
            except Exception:
                pass
        self._counter = CounterState().recompute_display()
        self._persist_counter_locked()

    def _persist_counter_locked(self) -> None:
        self._counter.recompute_display()
        self._counter.format_template = _safe_format_template(self._counter.format_template)
        _atomic_write_text(self._counter_path, self._counter.model_dump_json(indent=2))
        text = self._counter.format_template.format(count=self._counter.display_count)
        _atomic_write_text(self._count_txt_path, text)

    def set_confidence_threshold(self, value: float) -> None:
        with self._lock:
            self.confidence_threshold = float(value)

    # ------------------------------------------------------------------ runs

    def new_run(self, run_id: str | None = None) -> tuple[str, str]:
        """Create a run folder and return (date, run_id) without touching the legacy pointer."""
        with self._lock:
            now = datetime.now(UTC)
            date = now.strftime("%Y-%m-%d")
            base = run_id or now.strftime("%Y%m%dT%H%M%SZ")
            rid = base
            n = 1
            while (self._history_root / date / rid).exists():
                n += 1
                rid = f"{base}-{n}"
            (self._history_root / date / rid / "snapshots").mkdir(parents=True, exist_ok=True)
            return date, rid

    def begin_run(self, run_id: str | None = None) -> str:
        """Start a new history run: history/<UTC-date>/<run-id>/ with its own events + snapshots."""
        date, rid = self.new_run(run_id)
        self._current_run = (date, rid)
        return rid

    @property
    def current_run(self) -> tuple[str, str] | None:
        return self._current_run

    def current_snapshots_dir(self) -> Path:
        if self._current_run:
            date, rid = self._current_run
            return self._history_root / date / rid / "snapshots"
        return self.snapshots_dir

    def current_clips_dir(self) -> Path:
        if self._current_run:
            date, rid = self._current_run
            return self._history_root / date / rid / "clips"
        return self.data_dir / "clips"

    def _run_event_paths(self) -> list[Path]:
        if not self._history_root.exists():
            return []
        out: list[Path] = []
        for date_dir in sorted(self._history_root.iterdir()):
            if not date_dir.is_dir():
                continue
            for run_dir in sorted(date_dir.iterdir()):
                f = run_dir / "events.jsonl"
                if f.exists():
                    out.append(f)
        return out

    def _all_event_paths(self) -> list[Path]:
        paths = list(self._run_event_paths())
        if self._events_path.exists():
            paths.append(self._events_path)
        return paths

    def _read_target(self, path: Path) -> list[dict[str, Any]]:
        recs: list[dict[str, Any]] = []
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if isinstance(rec, dict):
                    recs.append(rec)
        except Exception:
            return []
        return recs

    def _write_target(self, path: Path, recs: list[dict[str, Any]]) -> None:
        lines = [json.dumps(r, ensure_ascii=False) for r in recs]
        _atomic_write_text(path, "".join(ln + "\n" for ln in lines))

    # ---------------------------------------------------------------- events

    def _is_duplicate_locked(self, event: MeteorEvent) -> bool:
        key = event.dedup_key
        if not key:
            return False
        now = datetime.now(UTC).timestamp()
        cutoff = now - max(self.cooldown_seconds * 10, 60.0)
        if len(self._seen_dedup) > 5000:
            self._seen_dedup = {k: v for k, v in self._seen_dedup.items() if v >= cutoff}
        last = self._seen_dedup.get(key)
        if last is not None and (now - last) < self.cooldown_seconds:
            return True
        self._seen_dedup[key] = now
        return False

    def add_event(
        self, event: MeteorEvent, run: tuple[str, str] | None = None
    ) -> tuple[MeteorEvent, bool]:
        """Add event. Returns (event, accepted_for_count).

        `run` routes the event into a specific history run (multi-camera);
        without it the legacy current-run pointer is used.
        """
        with self._lock:
            # Redact sensitive URL tokens before persistence/broadcast.
            event.source = redact_url(event.source) or event.source
            if isinstance(event.raw, dict):
                for k in ("source", "original_source", "playable_url", "url"):
                    if k in event.raw and isinstance(event.raw[k], str):
                        event.raw[k] = redact_url(event.raw[k]) or event.raw[k]
            # filter
            if event.confidence < self.confidence_threshold:
                event.status = "rejected"
                accepted = False
                reason = "low_confidence"
            elif self._is_duplicate_locked(event):
                event.status = "rejected"
                accepted = False
                reason = "duplicate_cooldown"
            else:
                reason = "accepted"
                if self._counter.counting_mode == "auto_with_undo":
                    event.status = "detected"
                    self._counter.auto_confirmed_count += 1
                    self._persist_counter_locked()
                    accepted = True
                else:
                    # confirm_required
                    event.status = "detected"
                    accepted = False  # not counted until confirmed

            record = event.model_dump(mode="json")
            record["_decision"] = reason
            target_run = run if run is not None else self._current_run
            if target_run:
                date, rid = target_run
                target = self._history_root / date / rid / "events.jsonl"
            else:
                target = self._events_path
            _jsonl_append(target, record)
            return event, accepted

    def list_events(self, limit: int = 100) -> list[MeteorEvent]:
        with self._lock:
            recs: list[dict[str, Any]] = []
            for path in self._all_event_paths():
                recs.extend(self._read_target(path))
            recs.sort(key=lambda r: str(r.get("occurred_at_utc") or ""), reverse=True)
            out: list[MeteorEvent] = []
            for rec in recs[: max(0, limit)]:
                try:
                    clean = {k: v for k, v in rec.items() if k in MeteorEvent.model_fields}
                    out.append(MeteorEvent.model_validate(clean))
                except Exception:
                    continue
            return out

    def records_for_date(self, date: str | None = None) -> list[dict[str, Any]]:
        """Raw stored event records (oldest first), optionally for one UTC date."""
        with self._lock:
            out: list[dict[str, Any]] = []
            for path in self._all_event_paths():
                run = path.parent.name if path.parent != self.data_dir else "legacy"
                for rec in self._read_target(path):
                    if date and not str(rec.get("occurred_at_utc") or "").startswith(date):
                        continue
                    row = dict(rec)
                    row["_run"] = run
                    out.append(row)
            out.sort(key=lambda r: str(r.get("occurred_at_utc") or ""))
            return out

    def run_records(self, run: tuple[str, str]) -> list[dict[str, Any]]:
        """Raw records of one history run (works across UTC midnight)."""
        date, rid = run
        path = self._history_root / date / rid / "events.jsonl"
        with self._lock:
            return self._read_target(path)

    def get_record(self, event_id: str) -> dict[str, Any] | None:
        """Find one raw event record by id across all runs."""
        with self._lock:
            for path in self._all_event_paths():
                for rec in self._read_target(path):
                    if rec.get("event_id") == event_id:
                        row = dict(rec)
                        row["_run"] = (
                            path.parent.name if path.parent != self.data_dir else "legacy"
                        )
                        return row
        return None

    def _delete_snapshot_file(self, rec: dict[str, Any]) -> None:
        sp = rec.get("snapshot_path")
        if not sp:
            return
        try:
            path = Path(str(sp))
            if not path.is_absolute():
                path = self.data_dir / path
            resolved = path.resolve()
            for root in (self._history_root.resolve(), self.snapshots_dir.resolve()):
                if resolved.is_relative_to(root) and resolved.is_file():
                    resolved.unlink()
                    return
        except Exception:
            pass

    def delete_event(self, event_id: str) -> CounterState | None:
        """Remove one event (and its snapshot). Counted events undo their count."""
        with self._lock:
            for path in self._all_event_paths():
                recs = self._read_target(path)
                kept = [r for r in recs if r.get("event_id") != event_id]
                if len(kept) == len(recs):
                    continue
                rec = next(r for r in recs if r.get("event_id") == event_id)
                if rec.get("status") in ("detected", "confirmed"):
                    self._counter.auto_confirmed_count = max(
                        0, self._counter.auto_confirmed_count - 1
                    )
                self._delete_snapshot_file(rec)
                self._write_target(path, kept)
                self._persist_counter_locked()
                return self._counter.model_copy(deep=True)
        return None

    def clear_date(self, date: str) -> CounterState:
        """Delete every event (and snapshot) recorded on the given UTC date."""
        with self._lock:
            for path in self._all_event_paths():
                recs = self._read_target(path)
                kept = [r for r in recs if not str(r.get("occurred_at_utc") or "").startswith(date)]
                if len(kept) == len(recs):
                    continue
                for rec in recs:
                    if str(rec.get("occurred_at_utc") or "").startswith(date):
                        if rec.get("status") in ("detected", "confirmed"):
                            self._counter.auto_confirmed_count = max(
                                0, self._counter.auto_confirmed_count - 1
                            )
                        self._delete_snapshot_file(rec)
                self._write_target(path, kept)
                if not kept and path.name == "events.jsonl" and path.parent != self.data_dir:
                    # run folder emptied: prune it (and the date folder if now empty)
                    shutil.rmtree(path.parent, ignore_errors=True)
                    date_dir = path.parent.parent
                    try:
                        if date_dir.exists() and not any(date_dir.iterdir()):
                            date_dir.rmdir()
                    except Exception:
                        pass
            self._persist_counter_locked()
            return self._counter.model_copy(deep=True)

    def clear_history(self) -> CounterState:
        """Wipe all event history (runs + legacy) and their snapshots; reset auto-count."""
        with self._lock:
            shutil.rmtree(self._history_root, ignore_errors=True)
            self._write_target(self._events_path, [])
            try:
                for png in self.snapshots_dir.glob("*.png"):
                    png.unlink()
            except Exception:
                pass
            self._counter.auto_confirmed_count = 0
            self._persist_counter_locked()
            return self._counter.model_copy(deep=True)

    def _set_status(self, event_id: str, status: str) -> CounterState | None:
        with self._lock:
            for path in self._all_event_paths():
                recs = self._read_target(path)
                for rec in recs:
                    if rec.get("event_id") != event_id:
                        continue
                    if rec.get("status") == status:
                        return self._counter.model_copy(deep=True)
                    was_counted_auto = (
                        self._counter.counting_mode == "auto_with_undo"
                        and rec.get("status") == "detected"
                    )
                    rec["status"] = status
                    if status == "confirmed":
                        if (
                            self._counter.counting_mode == "confirm_required"
                            and not was_counted_auto
                        ):
                            self._counter.auto_confirmed_count += 1
                    elif self._counter.counting_mode == "auto_with_undo" and was_counted_auto:
                        self._counter.auto_confirmed_count = max(
                            0, self._counter.auto_confirmed_count - 1
                        )
                    self._write_target(path, recs)
                    self._persist_counter_locked()
                    return self._counter.model_copy(deep=True)
        return None

    def confirm_event(self, event_id: str) -> CounterState | None:
        return self._set_status(event_id, "confirmed")

    def reject_event(self, event_id: str) -> CounterState | None:
        return self._set_status(event_id, "rejected")

    # ---------------------------------------------------------------- counter

    def adjust_counter(
        self, *, delta: int = 0, base_offset: int | None = None, reset: bool = False
    ) -> CounterState:
        with self._lock:
            if reset:
                self._counter.auto_confirmed_count = 0
                self._counter.manual_delta = 0
                if base_offset is not None:
                    self._counter.base_offset = int(base_offset)
            else:
                if base_offset is not None:
                    self._counter.base_offset = int(base_offset)
                if delta:
                    self._counter.manual_delta += int(delta)
            self._persist_counter_locked()
            return self._counter.model_copy(deep=True)

    def set_counting_mode(self, mode: str) -> CounterState:
        with self._lock:
            if mode not in {"auto_with_undo", "confirm_required"}:
                raise ValueError("invalid counting mode")
            self._counter.counting_mode = mode  # type: ignore[assignment]
            self._persist_counter_locked()
            return self._counter.model_copy(deep=True)

    def set_format_template(self, template: str) -> CounterState:
        with self._lock:
            self._counter.format_template = _safe_format_template(str(template))
            self._persist_counter_locked()
            return self._counter.model_copy(deep=True)

    def get_overlay_state(self) -> dict[str, Any]:
        c = self.counter
        return {
            "count": c.display_count,
            "text": c.format_template.format(count=c.display_count),
            "format_template": c.format_template,
            "updated_at_utc": c.updated_at_utc.isoformat(),
        }
