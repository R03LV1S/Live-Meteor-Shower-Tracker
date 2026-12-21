from __future__ import annotations

from pathlib import Path

import numpy as np

from meteortrack.fits import encode_fits, write_fits


def _cards(blob: bytes) -> list[str]:
    out = []
    for i in range(0, len(blob), 80):
        card = blob[i : i + 80].decode("ascii")
        out.append(card)
        if card.startswith("END"):
            break
    return out


def _value(cards: list[str], key: str) -> str | None:
    for card in cards:
        if card.startswith(key.ljust(8)):
            return card[10:].split("/")[0].strip()
    return None


def test_encode_uint8_roundtrip() -> None:
    img = np.arange(6, dtype=np.uint8).reshape(2, 3)
    blob = encode_fits(img, {"DATE-OBS": "2026-12-21T03:00:00Z", "CONF": 0.87})
    assert len(blob) % 2880 == 0
    cards = _cards(blob)
    assert _value(cards, "BITPIX") == "8"
    assert _value(cards, "NAXIS1") == "3"
    assert _value(cards, "NAXIS2") == "2"
    assert _value(cards, "DATE-OBS") == "'2026-12-21T03:00:00Z'"
    assert blob[2880 : 2880 + 6] == img.tobytes()


def test_encode_uint16_uses_bzero() -> None:
    img = np.array([[0, 65535]], dtype=np.uint16)
    blob = encode_fits(img)
    cards = _cards(blob)
    assert _value(cards, "BITPIX") == "16"
    assert _value(cards, "BZERO") == "32768"
    data = np.frombuffer(blob[2880 : 2880 + 4], dtype=">i2")
    assert data.tolist() == [-32768, 32767]


def test_encode_color_frame_is_luminance() -> None:
    img = np.zeros((10, 10, 3), dtype=np.uint8)
    img[:, :, 2] = 30  # red channel only
    blob = encode_fits(img)
    data = np.frombuffer(blob[2880 : 2880 + 100], dtype=np.uint8).reshape(10, 10)
    assert int(data[0, 0]) == 10  # mean of (0, 0, 30)


def test_write_fits(tmp_path: Path) -> None:
    p = write_fits(tmp_path / "a.fits", np.zeros((2, 2), dtype=np.uint8))
    assert p.is_file()
    assert p.stat().st_size == 2880 * 2
