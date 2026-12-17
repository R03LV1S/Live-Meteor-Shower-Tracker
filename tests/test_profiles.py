from __future__ import annotations

from pathlib import Path

import pytest

from meteortrack import profiles


def test_profile_roundtrip_and_whitelist(tmp_path: Path) -> None:
    p = {
        "source_type": "platform",
        "source": "https://example.com/live",
        "provider": "cpu",
        "confidence_threshold": 0.6,
        "camera_motion_guard": True,
        "label": "Geminids Meteor Count: {count}",
    }
    profiles.save_profile(tmp_path, "Geminids night", p)
    profiles.save_profile(tmp_path, "other", {**p, "evil": "x"})

    loaded = profiles.load_profiles(tmp_path)
    assert set(loaded) == {"Geminids night", "other"}
    assert loaded["Geminids night"]["label"] == "Geminids Meteor Count: {count}"
    assert loaded["Geminids night"]["camera_motion_guard"] is True
    assert "evil" not in loaded["other"]  # whitelist strips unknown keys

    assert profiles.delete_profile(tmp_path, "other") is True
    assert profiles.delete_profile(tmp_path, "other") is False
    assert list(profiles.load_profiles(tmp_path)) == ["Geminids night"]


def test_profile_survives_reload(tmp_path: Path) -> None:
    profiles.save_profile(tmp_path, "p1", {"source_type": "file", "source": "a.mp4"})
    again = profiles.load_profiles(tmp_path)
    assert again["p1"]["source"] == "a.mp4"


@pytest.mark.parametrize("bad", ["", "bad/name", "semi;colon", "x" * 65, "  spaced out  ok  "])
def test_profile_name_validation(tmp_path: Path, bad: str) -> None:
    # "  spaced out  ok  " is valid after strip? no: inner spaces allowed, so this passes;
    # only truly invalid names raise.
    stripped = bad.strip()
    if stripped and profiles._NAME_RE.match(stripped):
        profiles.save_profile(tmp_path, bad, {})  # must not raise
        assert stripped in profiles.load_profiles(tmp_path)
    else:
        with pytest.raises(ValueError):
            profiles.save_profile(tmp_path, bad, {})


def test_profile_rejects_non_object(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        profiles.save_profile(tmp_path, "ok-name", "not-an-object")  # type: ignore[arg-type]
