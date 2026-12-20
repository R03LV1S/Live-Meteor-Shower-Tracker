from __future__ import annotations

import os
import platform
import shutil
import subprocess
import tempfile
import threading
import urllib.request
import webbrowser
import zipfile
from dataclasses import dataclass
from pathlib import Path

METDETPY_OWNER = "LilacMeteorObservatory"
METDETPY_REPO = "MetDetPy"
METDETPY_COMMIT = "a757ee45882b11a148a56f990e289fcaee2603e2"
METDETPY_WEIGHTS = (
    "weights/mobilenet_v3_large_v2_alpha_fp16.onnx",
    "weights/yolov5s_v2.onnx",
    "weights/yolov5s_v2_fp16.onnx",
)
LFS_HEADER = b"version https://git-lfs.github.com/spec/v1"


def _is_lfs_pointer(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            return f.read(len(LFS_HEADER)) == LFS_HEADER
    except OSError:
        return False


def _vendor_ready(vendor_dir: Path) -> bool:
    if not (vendor_dir / "MetLib" / "__init__.py").is_file():
        return False
    for rel in METDETPY_WEIGHTS:
        wp = vendor_dir / rel
        if not wp.is_file() or _is_lfs_pointer(wp):
            return False
    return True


def _download_to_file(url: str, dest: Path, *, timeout: float = 120.0) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "live-meteor-shower-tracker"})
    with urllib.request.urlopen(req, timeout=timeout) as resp, dest.open("wb") as out:
        shutil.copyfileobj(resp, out, length=1024 * 256)


def _extract_metdetpy_zip(zip_path: Path, vendor_dir: Path) -> None:
    vendor_dir.mkdir(parents=True, exist_ok=True)
    vendor_resolved = vendor_dir.resolve()
    prefix = f"{METDETPY_REPO}-{METDETPY_COMMIT}/"
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename
            if name.startswith(prefix):
                rel = name[len(prefix) :]
            elif "/" in name:
                rel = name.split("/", 1)[1]
            else:
                rel = name
            if not rel:
                continue
            target = (vendor_resolved / rel).resolve()
            if not target.is_relative_to(vendor_resolved):
                raise RuntimeError(f"Refusing unsafe zip entry outside vendor dir: {name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)


def _default_cache_vendor_root() -> Path:
    sysname = platform.system().lower()
    if sysname == "windows":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "LiveMeteorShowerTracker" / "vendor" / "MetDetPy"
    if sysname == "darwin":
        return (
            Path.home()
            / "Library"
            / "Caches"
            / "live-meteor-shower-tracker"
            / "vendor"
            / "MetDetPy"
        )
    base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    return base / "live-meteor-shower-tracker" / "vendor" / "MetDetPy"


def resolve_vendor_root(repo_root: Path | None = None) -> Path:
    """Return vendor/MetDetPy for either a source checkout or a packaged wheel install."""
    if repo_root is not None:
        return repo_root / "vendor" / "MetDetPy"
    env_override = os.environ.get("METEORTRACK_VENDOR_DIR")
    if env_override:
        return Path(env_override).expanduser().resolve()
    source_root = Path(__file__).resolve().parents[2]
    if (source_root / "pyproject.toml").is_file() or (source_root / "vendor").is_dir():
        return source_root / "vendor" / "MetDetPy"
    return _default_cache_vendor_root()


def ensure_vendor_metdetpy(repo_root: Path | None = None) -> bool:
    """Ensure vendor/MetDetPy and its ONNX weights are present (supports ZIP and wheel installs)."""
    git_root = repo_root if repo_root is not None else Path(__file__).resolve().parents[2]
    vendor_dir = resolve_vendor_root(repo_root)
    if _vendor_ready(vendor_dir):
        return True

    if (
        (git_root / ".git").exists()
        and vendor_dir == git_root / "vendor" / "MetDetPy"
        and shutil.which("git")
    ):
        print("[setup]  initializing vendor/MetDetPy submodule...")
        subprocess.call(["git", "-C", str(git_root), "submodule", "update", "--init", "--recursive"])
        if _vendor_ready(vendor_dir):
            return True

    try:
        if not (vendor_dir / "MetLib" / "__init__.py").is_file():
            zip_url = (
                f"https://github.com/{METDETPY_OWNER}/{METDETPY_REPO}"
                f"/archive/{METDETPY_COMMIT}.zip"
            )
            print("[setup]  vendor/MetDetPy missing (ZIP download?); downloading MetDetPy...")
            with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tf:
                tmp_zip = Path(tf.name)
            try:
                _download_to_file(zip_url, tmp_zip)
                _extract_metdetpy_zip(tmp_zip, vendor_dir)
            finally:
                tmp_zip.unlink(missing_ok=True)

        for rel in METDETPY_WEIGHTS:
            target = vendor_dir / rel
            if target.is_file() and not _is_lfs_pointer(target):
                continue
            weight_url = (
                f"https://media.githubusercontent.com/media/{METDETPY_OWNER}/{METDETPY_REPO}"
                f"/{METDETPY_COMMIT}/{rel}"
            )
            print(f"[setup]  downloading {rel}...")
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp_weight = target.with_suffix(target.suffix + ".tmp")
            try:
                _download_to_file(weight_url, tmp_weight)
                if not tmp_weight.is_file() or tmp_weight.stat().st_size == 0:
                    raise RuntimeError(f"Downloaded empty weight file: {rel}")
                if _is_lfs_pointer(tmp_weight):
                    raise RuntimeError(f"Downloaded Git LFS pointer instead of weight binary: {rel}")
                tmp_weight.replace(target)
            finally:
                tmp_weight.unlink(missing_ok=True)
    except Exception as exc:
        print(f"[error]  failed to fetch vendor/MetDetPy: {exc}")
        print(
            "         Ensure internet access and try again, or clone with: "
            "git clone --recurse-submodules <repo-url>"
        )
        return False

    return _vendor_ready(vendor_dir)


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
    if not ensure_vendor_metdetpy():
        return 1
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
