from __future__ import annotations

import logging
from typing import Any

from meteortrack.contracts import ProviderStatus

logger = logging.getLogger(__name__)

_CPU = "CPUExecutionProvider"
_PROVIDER_ALIASES: dict[str, str] = {
    "cpu": _CPU,
    "cuda": "CUDAExecutionProvider",
    "dml": "DmlExecutionProvider",
    "directml": "DmlExecutionProvider",
    "coreml": "CoreMLExecutionProvider",
    "default": "default",
}


def _safe_import_ort() -> Any | None:
    try:
        import onnxruntime as ort  # type: ignore

        return ort
    except Exception:
        return None


def available_onnx_providers() -> list[str]:
    ort = _safe_import_ort()
    if ort is None:
        return []
    try:
        providers = ort.get_available_providers()
        return [str(p) for p in providers]
    except Exception:
        logger.warning("Failed to query onnxruntime providers; falling back to CPU", exc_info=True)
        return []


def onnxruntime_version() -> str | None:
    ort = _safe_import_ort()
    if ort is None:
        return None
    return str(getattr(ort, "__version__", None))


def normalize_requested_provider(requested: str | None) -> str:
    raw = (requested or "default").strip().lower()
    if not raw:
        return "default"
    # Preserve device index for dml/cuda (e.g. cuda:0, dml:1)
    if ":" in raw:
        base, idx = raw.split(":", 1)
        base = base.strip()
        if base in {"cuda", "dml", "directml"} and idx.strip().isdigit():
            return f"{'dml' if base == 'directml' else base}:{idx.strip()}"
    if raw in _PROVIDER_ALIASES:
        return raw
    # Unknown keys fall back to default (MetDetPy validates strictly; we stay safe)
    logger.warning("Unknown provider key '%s'; using default", requested)
    return "default"


def resolve_provider(requested: str | None = None) -> ProviderStatus:
    """Resolve a requested provider to a safe runtime selection.

    Guarantees: selected is never empty; CPUExecutionProvider is always the fallback.
    Never raises on missing ORT/GPU.
    """
    norm = normalize_requested_provider(requested)
    available = available_onnx_providers()
    version = onnxruntime_version()

    if not available:
        reason = "onnxruntime not available or no providers reported; using CPU fallback"
        if norm not in {"default", "cpu"}:
            reason = f"Requested '{norm}' but {reason}"
        return ProviderStatus(
            requested=norm,
            selected=_CPU,
            available=[_CPU],
            fallback_reason=reason,
            onnxruntime_version=version,
        )

    # Ensure CPU is always present as last resort.
    avail_set = set(available)
    if _CPU not in avail_set:
        available = [*available, _CPU]
        avail_set.add(_CPU)

    if norm in {"default", "cpu"}:
        selected = _CPU if norm == "cpu" else (_pick_default(available))
        return ProviderStatus(
            requested=norm,
            selected=selected,
            available=available,
            fallback_reason=None if selected != _CPU or norm == "cpu" else None,
            onnxruntime_version=version,
        )

    base = norm.split(":", 1)[0]
    wanted = _PROVIDER_ALIASES.get(base)
    if wanted and wanted in avail_set:
        return ProviderStatus(
            requested=norm,
            selected=norm,
            available=available,
            fallback_reason=None,
            onnxruntime_version=version,
        )

    return ProviderStatus(
        requested=norm,
        selected=_CPU,
        available=available,
        fallback_reason=f"Requested provider '{norm}' unavailable; fell back to CPUExecutionProvider",
        onnxruntime_version=version,
    )


def _pick_default(available: list[str]) -> str:
    # Prefer accelerated providers when present, but keep CPU as safe fallback.
    for p in ("CUDAExecutionProvider", "DmlExecutionProvider", "CoreMLExecutionProvider"):
        if p in available:
            return p
    return _CPU


def provider_key_for_metdetpy(provider_status: ProviderStatus) -> str:
    """Map our resolved status to MetDetPy --provider key (cpu/default/dml[:N]/cuda[:N]/coreml)."""
    sel = (provider_status.selected or "cpu").strip()
    low = sel.lower()
    if sel == _CPU or low == "cpu":
        return "cpu"
    if sel == "CUDAExecutionProvider" or low == "cuda":
        return "cuda"
    if sel == "DmlExecutionProvider" or low in {"dml", "directml"}:
        return "dml"
    if sel == "CoreMLExecutionProvider" or low == "coreml":
        return "coreml"
    if low.startswith("cuda:") or low.startswith("dml:"):
        return low
    if low.startswith("directml:"):
        return "dml:" + low.split(":", 1)[1]
    return "cpu"
