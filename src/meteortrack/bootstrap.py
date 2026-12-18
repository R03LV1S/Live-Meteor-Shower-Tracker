from __future__ import annotations

import platform
import shutil
import subprocess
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


def serve(
    host: str,
    port: int,
    *,
    streams: bool = True,
    open_browser: bool = True,
    source: str | None = None,
    source_type: str | None = None,
) -> int:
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
        timer = threading.Timer(4.0, lambda: webbrowser.open(url))
        timer.daemon = True  # never keep the process alive; server run below is the blocker
        timer.start()
        print(f"[run]    dashboard opens at {url} in a few seconds; KEEP THIS WINDOW OPEN")
    run_cmd = ["uv", "run", "meteor-track", "--host", host, "--port", str(port)]
    if source:
        run_cmd += ["--source", source]
        if source_type:
            run_cmd += ["--source-type", source_type]
    return subprocess.call(run_cmd)


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="meteortrack.bootstrap", description=__doc__)
    parser.add_argument(
        "--serve", action="store_true", help="detect, sync deps, and run the server"
    )
    parser.add_argument(
        "--run", action="store_true", help="run the recommended sync command (advice mode)"
    )
    parser.add_argument(
        "--host", default="127.0.0.1", help="bind host for --serve (default: 127.0.0.1)"
    )
    parser.add_argument(
        "--port", type=int, default=8765, help="bind port for --serve (default: 8765)"
    )
    parser.add_argument(
        "--no-streams", action="store_true", help="skip the streams extra during --serve sync"
    )
    parser.add_argument(
        "--no-browser", action="store_true", help="do not auto-open the browser during --serve"
    )
    parser.add_argument("--source", default=None, help="pre-fill source for the dashboard")
    parser.add_argument(
        "--source-type", default=None, choices=["file", "network", "platform", "device"]
    )
    args = parser.parse_args(argv)

    if args.serve:
        return serve(
            args.host,
            args.port,
            streams=not args.no_streams,
            open_browser=not args.no_browser,
            source=args.source,
            source_type=args.source_type,
        )
    choice = detect_extra()
    print(f"Detected: {choice.reason}")
    print("Recommended command:")
    print("  " + " ".join(choice.command))
    print("Optional stream resolvers: add `--extra streams`")
    if args.run:
        print("Running...")
        return subprocess.call(choice.command)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
