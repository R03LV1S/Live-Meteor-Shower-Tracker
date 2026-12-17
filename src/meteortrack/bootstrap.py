from __future__ import annotations

import platform
import shutil
import subprocess
import sys
import threading
import webbrowser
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


def ensure_ffmpeg() -> bool:
    """Best-effort FFmpeg presence check (non-fatal; warns with install hints)."""
    if shutil.which("ffmpeg"):
        return True
    print("[warn]  FFmpeg not found on PATH. Some video sources may fail to load.")
    print(
        "        Install it: Windows: winget install Gyan.FFmpeg | macOS: brew install ffmpeg | Linux: sudo apt install ffmpeg"
    )
    return False


def serve(host: str, port: int, *, streams: bool = True, open_browser: bool = True) -> int:
    """Adaptive one-command pipeline: detect hardware -> install deps -> run server."""
    choice = detect_extra()
    print(f"[detect] {choice.reason}")
    sync_cmd = ["uv", "sync", "--extra", choice.extra, "--extra", "dev"]
    if streams:
        sync_cmd += ["--extra", "streams"]
    print(f"[setup]  {' '.join(sync_cmd)}")
    print("         (first run downloads dependencies; this can take a few minutes)")
    rc = subprocess.call(sync_cmd)
    if rc != 0:
        print("[error]  dependency install failed; see messages above.")
        return rc
    ensure_ffmpeg()
    url = f"http://{host}:{port}"
    if open_browser:
        threading.Timer(4.0, lambda: webbrowser.open(url)).start()
        print(f"[run]    dashboard opens at {url} in a few seconds; KEEP THIS WINDOW OPEN")
    run_cmd = ["uv", "run", "meteor-track", "--host", host, "--port", str(port)]
    return subprocess.call(run_cmd)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--serve" in argv:
        host = "127.0.0.1"
        port = 8765
        if "--host" in argv:
            host = argv[argv.index("--host") + 1]
        if "--port" in argv:
            port = int(argv[argv.index("--port") + 1])
        no_streams = "--no-streams" in argv
        no_browser = "--no-browser" in argv
        return serve(host, port, streams=not no_streams, open_browser=not no_browser)
    choice = detect_extra()
    print(f"Detected: {choice.reason}")
    print("Recommended command:")
    print("  " + " ".join(choice.command))
    print("Optional stream resolvers: add `--extra streams`")
    if "--run" in argv:
        print("Running...")
        return subprocess.call(choice.command)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
