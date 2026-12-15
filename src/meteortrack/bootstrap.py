from __future__ import annotations

import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass


@dataclass
class BootstrapChoice:
    extra: str
    reason: str
    command: list[str]


def detect_extra() -> BootstrapChoice:
    sysname = platform.system().lower()
    # Best-effort GPU detection.
    if sysname == "windows":
        # DirectML is the universal Windows choice.
        return BootstrapChoice(
            extra="directml",
            reason="Windows detected; DirectML is the universal GPU backend (falls back to CPU).",
            command=["uv", "sync", "--extra", "directml", "--extra", "dev"],
        )
    if sysname == "darwin":
        return BootstrapChoice(
            extra="cpu",
            reason="macOS detected; onnxruntime CPU package includes CoreML EP.",
            command=["uv", "sync", "--extra", "cpu", "--extra", "dev"],
        )
    # Linux
    has_nvidia = bool(shutil.which("nvidia-smi"))
    if has_nvidia:
        return BootstrapChoice(
            extra="cuda",
            reason="Linux + NVIDIA detected (nvidia-smi found); use CUDA extra (ensure compatible NVIDIA drivers).",
            command=["uv", "sync", "--extra", "cuda", "--extra", "dev"],
        )
    return BootstrapChoice(
        extra="cpu",
        reason="Linux detected without NVIDIA; using CPU extra (add --extra openvino manually for Intel OpenVINO).",
        command=["uv", "sync", "--extra", "cpu", "--extra", "dev"],
    )


def main(argv: list[str] | None = None) -> int:
    choice = detect_extra()
    print(f"Detected: {choice.reason}")
    print("Recommended command:")
    print("  " + " ".join(choice.command))
    print("Optional stream resolvers: add `--extra streams`")
    if argv and "--run" in argv:
        print("Running...")
        return subprocess.call(choice.command)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
