from __future__ import annotations

import json
import os
import re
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
    _records: list[dict[str, Any]] = field(default_factory=list, init=False, repr=False)
    _seen_dedup: dict[str, float] = field(default_factory=dict, init=False, repr=False)
    _counter: CounterState = field(default_factory=CounterState, init=False, repr=False)

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        self.snapshots_dir = Path(self.snapshots_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self._events_path = self.data_dir / "events.jsonl"
        self._counter_path = self.data_dir / "counter_state.json"
        self._count_txt_path = self.data_dir / "meteor_count.txt"
        self._load_counter()
        self._load_records_locked()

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

    def _is_duplicate_locked(self, event: MeteorEvent) -> bool:
        key = event.dedup_key
        if not key:
            return False
        now = datetime.now(UTC).timestamp()
        # prune old
        cutoff = now - max(self.cooldown_seconds * 10, 60.0)
        if len(self._seen_dedup) > 5000:
            self._seen_dedup = {k: v for k, v in self._seen_dedup.items() if v >= cutoff}
        last = self._seen_dedup.get(key)
        if last is not None and (now - last) < self.cooldown_seconds:
            return True
        self._seen_dedup[key] = now
        return False

    def add_event(self, event: MeteorEvent) -> tuple[MeteorEvent, bool]:
        """Add event. Returns (event, accepted_for_count)."""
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
            _jsonl_append(self._events_path, record)
            self._records.append(record)
            while len(self._records) > self.max_ring:
                self._records.pop(0)
                self._rewrite_events_locked()
            return event, accepted

    def list_events(self, limit: int = 100) -> list[MeteorEvent]:
        with self._lock:
            items = self._records[-max(0, limit) :]
            out: list[MeteorEvent] = []
            for rec in reversed(items):
                try:
                    clean = {k: v for k, v in rec.items() if k in MeteorEvent.model_fields}
                    out.append(MeteorEvent.model_validate(clean))
                except Exception:
                    continue
            return out

    def _load_records_locked(self) -> None:
        self._records = []
        if not self._events_path.exists():
            return
        try:
            for line in self._events_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if isinstance(rec, dict):
                    self._records.append(rec)
        except Exception:
            self._records = []

    def _rewrite_events_locked(self) -> None:
        lines = [json.dumps(r, ensure_ascii=False) for r in self._records]
        _atomic_write_text(self._events_path, "".join(ln + "\n" for ln in lines))

    def delete_event(self, event_id: str) -> CounterState | None:
        """Remove one event from history. Counted events undo their count."""
        with self._lock:
            idx = next(
                (i for i, r in enumerate(self._records) if r.get("event_id") == event_id),
                None,
            )
            if idx is None:
                return None
            rec = self._records.pop(idx)
            if rec.get("status") in ("detected", "confirmed"):
                self._counter.auto_confirmed_count = max(0, self._counter.auto_confirmed_count - 1)
            self._rewrite_events_locked()
            self._persist_counter_locked()
            return self._counter.model_copy(deep=True)

    def clear_history(self) -> CounterState:
        """Wipe all event history and reset the auto-count."""
        with self._lock:
            self._records = []
            self._rewrite_events_locked()
            self._counter.auto_confirmed_count = 0
            self._persist_counter_locked()
            return self._counter.model_copy(deep=True)

    def confirm_event(self, event_id: str) -> CounterState | None:
        with self._lock:
            for rec in self._records:
                if rec.get("event_id") == event_id:
                    if rec.get("status") == "confirmed":
                        return self._counter.model_copy(deep=True)
                    was_counted_auto = (
                        self._counter.counting_mode == "auto_with_undo"
                        and rec.get("status") == "detected"
                    )
                    rec["status"] = "confirmed"
                    if self._counter.counting_mode == "confirm_required" and not was_counted_auto:
                        self._counter.auto_confirmed_count += 1
                    self._rewrite_events_locked()
                    self._persist_counter_locked()
                    return self._counter.model_copy(deep=True)
        return None

    def reject_event(self, event_id: str) -> CounterState | None:
        with self._lock:
            for rec in self._records:
                if rec.get("event_id") == event_id:
                    if rec.get("status") == "rejected":
                        return self._counter.model_copy(deep=True)
                    # if it was auto-counted, undo
                    if (
                        self._counter.counting_mode == "auto_with_undo"
                        and rec.get("status") == "detected"
                    ):
                        self._counter.auto_confirmed_count = max(
                            0, self._counter.auto_confirmed_count - 1
                        )
                    rec["status"] = "rejected"
                    self._rewrite_events_locked()
                    self._persist_counter_locked()
                    return self._counter.model_copy(deep=True)
        return None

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
