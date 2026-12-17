from __future__ import annotations

from pathlib import Path

import pytest

from meteortrack import overlay_style as ov


def test_defaults_when_no_file(tmp_path: Path) -> None:
    assert ov.load_style(tmp_path) == ov.DEFAULTS


def test_roundtrip(tmp_path: Path) -> None:
    ov.save_style(
        tmp_path,
        {
            "font": "Impact",
            "color": "#ff8800",
            "glow": "#00ff88",
            "glow_level": "heavy",
            "size": 96,
            "align": "center",
            "animate": False,
        },
    )
    s = ov.load_style(tmp_path)
    assert s["font"] == "Impact"
    assert s["color"] == "#ff8800"
    assert s["glow"] == "#00ff88"
    assert s["glow_level"] == "heavy"
    assert s["size"] == 96
    assert s["align"] == "center"
    assert s["animate"] is False


def test_partial_save_merges_defaults(tmp_path: Path) -> None:
    ov.save_style(tmp_path, {"glow_level": "small"})
    s = ov.load_style(tmp_path)
    assert s["glow_level"] == "small"
    assert s["color"] == "#ffffff"
    assert s["size"] == 48


@pytest.mark.parametrize(
    "bad",
    [
        {"color": "red"},
        {"color": "#12345"},
        {"glow": "blue"},
        {"glow_level": "ultra"},
        {"size": 4},
        {"size": 500},
        {"size": "big"},
        {"align": "middle"},
        {"font": "<script>"},
        {"font": "a" * 65},
    ],
)
def test_validation_rejects_bad(tmp_path: Path, bad: dict) -> None:
    with pytest.raises(ValueError):
        ov.save_style(tmp_path, bad)


def test_save_rejects_non_object(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        ov.save_style(tmp_path, "nope")  # type: ignore[arg-type]


def test_glow_level_off_accepted(tmp_path: Path) -> None:
    s = ov.save_style(tmp_path, {"glow_level": "off"})
    assert s["glow_level"] == "off"
    assert ov.load_style(tmp_path)["glow_level"] == "off"
