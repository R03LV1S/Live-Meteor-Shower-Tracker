from __future__ import annotations

import json
from pathlib import Path

from meteortrack.contracts import MaskConfig


def save_mask_config(config: MaskConfig, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(config.model_dump_json(indent=2), encoding="utf-8")
    return path


def load_mask_config(path: str | Path) -> MaskConfig:
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    return MaskConfig.model_validate(data)
