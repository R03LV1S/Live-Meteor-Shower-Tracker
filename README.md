# Live Meteor Shower Tracker

Real-time meteor streak tracker built on [MetDetPy](https://github.com/LilacMeteorObservatory/MetDetPy) (MPL-2.0).  
Runs as a local Python app with a web dashboard and OBS/TikTok LIVE Studio browser overlay.

> Status: v1 implementation in progress (Phase 0 inspection complete; Phases 1-5 under construction).

## What it does (v1)

- Ingests local files, direct RTSP/RTMP/HTTP(S) streams, platform URLs (via optional `streamlink`/`yt-dlp`), and local cameras/OBS Virtual Camera.
- Runs MetDetPy-based meteor detection with a library-driven adapter (real-time event emission, no vendor edits).
- Applies static exclusion masks (roofline/UI/clock) using MetDetPy mask convention.
- Shows live confidence-filtered counting in a local dashboard (`http://127.0.0.1:8765`).
- Exposes a transparent OBS overlay (`/overlay`) and a plain-text counter file (`data/meteor_count.txt`).
- Saves stacked PNG detection snapshots (bounded retention) for review.

## Requirements

- Python 3.11–3.13
- [uv](https://docs.astral.sh/uv/)
- FFmpeg
- Windows / macOS / Linux (WSL2 supported)

## Setup

```bash
git clone --recurse-submodules <repo-url>
cd live-meteor-shower-tracker

# CPU (default; includes CoreML on macOS via onnxruntime)
uv sync --extra cpu --extra dev

# Optional: add stream resolvers (YouTube/Twitch/TikTok/etc.)
uv sync --extra cpu --extra streams --extra dev
```

Hardware extras (mutually exclusive): `cpu`, `directml` (Windows), `cuda` (Linux/Windows NVIDIA), `openvino` (Linux Intel).  
Do **not** install multiple `onnxruntime*` wheels at the same time.

## Run

```bash
# after setup
uv run meteor-track --help
# or
./run.sh        # Linux/macOS
run.bat         # Windows
```

The dashboard binds to `127.0.0.1:8765` by default.

## Development

```bash
uv lock --check
uv run ruff check .
uv run pytest -v -m "not upstream"
```

Linux CI also installs `libgl1` and `libglib2.0-0` for `opencv-python`.

## License / attribution

This project is licensed under **MPL-2.0** (see `LICENSE`).  
Built on **MetDetPy** by LilacMeteorObservatory (MPL-2.0), vendored as a read-only submodule at `vendor/MetDetPy` (see `NOTICE`).

Stream resolvers are optional: `streamlink` (BSD-2-Clause) and `yt-dlp` (Unlicense).

