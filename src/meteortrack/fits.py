from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import numpy as np

_BLOCK = 2880


def _card(key: str, value: Any, comment: str = "") -> str:
    key = str(key).upper()[:8]
    if isinstance(value, bool):
        val = ("T" if value else "F").rjust(20)
    elif isinstance(value, int):
        val = str(value).rjust(20)
    elif isinstance(value, float):
        val = f"{value:.10g}".rjust(20)
    else:
        max_text = (70 if not comment else max(17, 67 - len(comment))) - 2
        text = str(value).replace("'", "''")[:max_text]
        val = ("'" + text + "'").ljust(20)
    card = f"{key:<8}= {val}"
    if comment:
        card += " / " + comment
    return card[:80].ljust(80)


def _pad(blob: bytes, fill: bytes = b" ") -> bytes:
    remainder = len(blob) % _BLOCK
    return blob if remainder == 0 else blob + fill * (_BLOCK - remainder)


def encode_fits(image: Any, header: dict[str, Any] | None = None) -> bytes:
    """Minimal FITS primary HDU for 2-D images (uint8, uint16, int16, float32)."""
    arr = np.asarray(image)
    if arr.ndim == 3:
        mean = arr.mean(axis=2)
        arr = mean.astype(np.uint8) if arr.dtype == np.uint8 else mean
    if arr.ndim != 2:
        raise ValueError("FITS image must be 2-D")

    extra: dict[str, Any] = dict(header or {})
    if arr.dtype == np.uint8:
        bitpix, data = 8, arr.tobytes()
    elif arr.dtype == np.uint16:
        bitpix = 16
        data = (arr.astype(np.int32) - 32768).astype(">i2").tobytes()
        extra.setdefault("BZERO", 32768)
        extra.setdefault("BSCALE", 1)
    elif arr.dtype == np.int16:
        bitpix, data = 16, arr.astype(">i2").tobytes()
    elif np.issubdtype(arr.dtype, np.floating):
        bitpix, data = -32, arr.astype(">f4").tobytes()
    else:
        raise ValueError(f"unsupported FITS dtype: {arr.dtype}")

    height, width = arr.shape
    cards = [
        _card("SIMPLE", True),
        _card("BITPIX", bitpix),
        _card("NAXIS", 2),
        _card("NAXIS1", int(width)),
        _card("NAXIS2", int(height)),
        _card("EXTEND", True),
    ]
    for key, value in extra.items():
        cards.append(_card(key, value))
    cards.append("END".ljust(80))
    header_blob = _pad("".join(cards).encode("ascii"))
    return header_blob + _pad(data, b"\x00")


def write_fits(path: str | Path, image: Any, header: dict[str, Any] | None = None) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_bytes(encode_fits(image, header))
    os.replace(tmp, p)
    return p
