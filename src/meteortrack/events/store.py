from __future__ import annotations

import json
import os
import re
import threading
from collections import deque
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
        raise ValueError("format_template too long (max 200 characters)")
    t = re.sub(r"#{2,}", "{count}", t)
    if "{count}" not in t:
        raise ValueError("format_template must contain {count} (or ## as a shorthand)")
    rendered = t.replace("{count}", "0")
    if "{" in rendered or "}" in rendered:
        raise ValueError("format_template may only contain literal text and {count}")
    return t


def _jsonl_append(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


@dataclass
class EventStore:
    data_dir: Path
    snapshots_dir: Path
    max_ring: int = 1000
    max_snapshots: int = 500
    confidence_threshold: float = 0.5
    cooldown_seconds: float = 2.0

    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _events: deque[MeteorEvent] = field(default_factory=deque, init=False, repr=False)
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
            self._events.append(event)
            while len(self._events) > self.max_ring:
                self._events.popleft()
            return event, accepted

    def list_events(self, limit: int = 100) -> list[MeteorEvent]:
        with self._lock:
            items = list(self._events)[-max(0, limit) :]
            return [e.model_copy(deep=True) for e in reversed(items)]

    def confirm_event(self, event_id: str) -> CounterState | None:
        with self._lock:
            for e in self._events:
                if e.event_id == event_id:
                    if e.status == "confirmed":
                        return self._counter.model_copy(deep=True)
                    was_counted_auto = (
                        self._counter.counting_mode == "auto_with_undo" and e.status == "detected"
                    )
                    e.status = "confirmed"
                    if self._counter.counting_mode == "confirm_required" and not was_counted_auto:
                        self._counter.auto_confirmed_count += 1
                    self._persist_counter_locked()
                    return self._counter.model_copy(deep=True)
        return None

    def reject_event(self, event_id: str) -> CounterState | None:
        with self._lock:
            for e in self._events:
                if e.event_id == event_id:
                    if e.status == "rejected":
                        return self._counter.model_copy(deep=True)
                    # if it was auto-counted, undo
                    if self._counter.counting_mode == "auto_with_undo" and e.status == "detected":
                        self._counter.auto_confirmed_count = max(
                            0, self._counter.auto_confirmed_count - 1
                        )
                    e.status = "rejected"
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
