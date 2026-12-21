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
            "bold": False,
            "italic": True,
            "outline_color": "#112233",
            "outline_width": 3,
            "border_color": "#445566",
            "border_width": 5,
            "border_radius": 18,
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
    assert s["bold"] is False
    assert s["italic"] is True
    assert s["outline_color"] == "#112233"
    assert s["outline_width"] == 3
    assert s["border_color"] == "#445566"
    assert s["border_width"] == 5
    assert s["border_radius"] == 18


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
        {"outline_color": "red"},
        {"border_color": "#12345"},
        {"outline_width": -1},
        {"outline_width": 11},
        {"outline_width": "wide"},
        {"border_width": 21},
        {"border_width": "wide"},
        {"border_radius": -1},
        {"border_radius": 41},
        {"border_radius": "round"},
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


def test_text_colors_gradient_roundtrip(tmp_path: Path) -> None:
    s = ov.save_style(
        tmp_path,
        {"text_colors": ["#ff6ec7", "#b967ff", "#01cdfe"], "glow": "#b967ff"},
    )
    assert s["text_colors"] == ["#ff6ec7", "#b967ff", "#01cdfe"]
    assert ov.load_style(tmp_path)["text_colors"] == ["#ff6ec7", "#b967ff", "#01cdfe"]


def test_text_colors_single_collapses_to_empty(tmp_path: Path) -> None:
    s = ov.save_style(tmp_path, {"text_colors": ["#abcdef"]})
    assert s["text_colors"] == []  # one color == solid color, not a gradient


@pytest.mark.parametrize(
    "bad",
    [
        {"text_colors": "not-a-list"},
        {"text_colors": ["#ffffff"] * 4},
        {"text_colors": ["#ffffff", "red"]},
        {"text_colors": [123]},
    ],
)
def test_text_colors_validation(tmp_path: Path, bad: dict) -> None:
    with pytest.raises(ValueError):
        ov.save_style(tmp_path, bad)
