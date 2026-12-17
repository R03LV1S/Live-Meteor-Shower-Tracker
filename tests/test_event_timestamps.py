from __future__ import annotations

from meteortrack.detector.metdet_adapter import (
    _fmt_video_seconds,
    _snapshot_name_for,
    _ts_to_video_seconds,
)


def test_ts_to_video_seconds_parses_frame2ts_format() -> None:
    # MetDetPy frame2ts() emits "HH:MM:SS.mmm" where clock time == video position.
    assert _ts_to_video_seconds("00:00:12.345") == 12.345
    assert _ts_to_video_seconds("01:02:03.500") == 3723.5
    assert _ts_to_video_seconds(None) is None
    assert _ts_to_video_seconds("") is None
    assert _ts_to_video_seconds("garbage") is None


def test_fmt_video_seconds_roundtrip() -> None:
    assert _fmt_video_seconds(12.345) == "00:12.345"
    assert _fmt_video_seconds(3723.5) == "1:02:03.500"
    assert _fmt_video_seconds(None) is None
    assert _ts_to_video_seconds(_fmt_video_seconds(75.456)) == 75.456


def test_snapshot_name_embeds_timestamp_and_is_filename_safe() -> None:
    ev = {"event_id": "abcdef12-3456-7890-abcd-ef1234567890", "t_ms": 75456}
    name = _snapshot_name_for(ev)
    assert name == "t00h01m15s456ms-abcdef12.png"
    # Must satisfy server-side _safe_snapshot_name charset (alnum + ._-).
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")
    assert set(name) <= allowed
    assert name.lower().endswith(".png")

    ev2 = {"event_id": "x1", "t_ms": None}
    assert _snapshot_name_for(ev2) == "x1.png"


def test_record_positive_category_filter() -> None:
    """Only METEOR/RED_SPRITE records count; OTHERS/DROPPED rejections are skipped."""
    from types import SimpleNamespace

    from meteortrack.detector.metdet_adapter import _record_positive_category

    pos = {"METEOR", "RED_SPRITE"}
    mk = lambda cat: SimpleNamespace(target=[SimpleNamespace(category=cat)])  # noqa: E731

    assert _record_positive_category(mk("METEOR"), pos) is True
    assert _record_positive_category(mk("RED_SPRITE"), pos) is True
    assert _record_positive_category(mk("OTHERS"), pos) is False
    assert _record_positive_category(mk("DROPPED"), pos) is False
    assert _record_positive_category(SimpleNamespace(target=[]), pos) is False
    assert _record_positive_category(SimpleNamespace(target=[SimpleNamespace(category=None)]), pos) is False
    assert _record_positive_category(SimpleNamespace(), pos) is False  # missing attr
