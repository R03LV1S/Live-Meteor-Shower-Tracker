from __future__ import annotations

from pathlib import Path

from meteortrack.contracts import MeteorEvent
from meteortrack.events.store import EventStore


def _ev(i: int, conf: float = 0.9) -> MeteorEvent:
    return MeteorEvent(
        event_id=f"e{i}",
        confidence=conf,
        source="s",
        dedup_key=None,
        bbox_or_line=[[10, 10], [20, 20]],
        raw={"video_size": [100, 100]},
    )


def _store(tmp_path: Path, tag: str = "a") -> EventStore:
    return EventStore(data_dir=tmp_path / f"d{tag}", snapshots_dir=tmp_path / f"s{tag}")


def test_history_persists_across_restart(tmp_path: Path) -> None:
    st = _store(tmp_path)
    st.add_event(_ev(1))
    st.add_event(_ev(2))
    assert st.counter.display_count == 2

    st2 = _store(tmp_path)  # "restart"
    assert len(st2.list_events()) == 2
    assert st2.counter.display_count == 2


def test_delete_event_counter_consistency(tmp_path: Path) -> None:
    st = _store(tmp_path)
    st.add_event(_ev(1))
    st.add_event(_ev(2))
    c = st.delete_event("e1")
    assert c is not None and c.display_count == 1

    st.reject_event("e2")  # count back to 0
    c2 = st.delete_event("e2")  # rejected: removal must not change count
    assert c2 is not None and c2.display_count == 0
    assert st.list_events() == []
    assert st.delete_event("nope") is None


def test_reject_status_persists_across_restart(tmp_path: Path) -> None:
    st = _store(tmp_path)
    st.add_event(_ev(1))
    st.reject_event("e1")

    st2 = _store(tmp_path)
    evs = st2.list_events()
    assert len(evs) == 1
    assert evs[0].status == "rejected"
    assert st2.counter.display_count == 0


def test_clear_history(tmp_path: Path) -> None:
    st = _store(tmp_path)
    st.add_event(_ev(1))
    st.add_event(_ev(2))
    c = st.clear_history()
    assert c.display_count == 0
    assert st.list_events() == []

    st2 = _store(tmp_path)
    assert st2.list_events() == []
    assert st2.counter.display_count == 0


def test_run_folders_snapshot_and_date_clear(tmp_path: Path) -> None:
    st = _store(tmp_path)
    rid = st.begin_run()
    date, _ = st.current_run
    snap_dir = st.current_snapshots_dir()
    assert snap_dir == st._history_root / date / rid / "snapshots"

    ev1 = _ev(1)
    ev1.snapshot_path = str(snap_dir / "a.png")
    (snap_dir / "a.png").write_bytes(b"1")
    ev2 = _ev(2)
    ev2.snapshot_path = str(snap_dir / "b.png")
    (snap_dir / "b.png").write_bytes(b"2")
    st.add_event(ev1)
    st.add_event(ev2)

    run_file = st._history_root / date / rid / "events.jsonl"
    assert run_file.exists()
    assert len(st.list_events()) == 2

    # per-event delete removes the record AND its snapshot file
    c = st.delete_event("e1")
    assert c is not None and c.display_count == 1
    assert not (snap_dir / "a.png").exists()
    assert (snap_dir / "b.png").exists()

    # clear the whole date: removes remaining events/snapshots, prunes run+date dirs
    c2 = st.clear_date(date)
    assert c2.display_count == 0
    assert st.list_events() == []
    assert not (st._history_root / date).exists()


def test_multi_delete_counts(tmp_path: Path) -> None:
    st = _store(tmp_path)
    st.add_event(_ev(1))
    st.add_event(_ev(2))
    st.add_event(_ev(3))
    deleted = sum(1 for i in (1, 3) if st.delete_event(f"e{i}") is not None)
    assert deleted == 2
    assert st.counter.display_count == 1
