# AGENTS.md — Live Meteor Shower Tracker

## Project rules (must follow)

- **Upstream boundary (MPL-2.0):** `vendor/MetDetPy` is a read-only git submodule. NEVER modify files inside `vendor/MetDetPy`. All MetDetPy/MetLib imports are isolated to `src/meteortrack/detector/metdet_adapter.py` only.
- **No global chdir:** Never call `os.chdir()` inside the FastAPI process. Resolve `./weights/...` and config paths to absolute paths in memory; worker entrypoint registers absolute `vendor/MetDetPy` on `sys.path` (Windows `spawn` safe).
- **Single decode path:** Do not run a separate FFmpeg relay that re-decodes frames before MetDetPy. Pass resolved source URL/file/device directly to the adapter/loader.
- **Local safe defaults:** Bind dashboard/API to `127.0.0.1` by default. Never log HTTP headers (User-Agent, Referer, Cookie, Authorization) or secrets.
- **Snapshots over MP4 clips (v1):** Export stacked PNG detection snapshots from in-memory detection frames (bounded ring buffer). No rolling MP4 ring-buffer recording.

## Setup / run (uv)

```bash
# CPU (default, includes CoreML on macOS via onnxruntime)
uv sync --extra cpu --extra dev

# Windows universal GPU (NVIDIA/AMD/Intel)
uv sync --extra directml --extra dev

# NVIDIA CUDA (Linux/Windows)
uv sync --extra cuda --extra dev

# Linux Intel OpenVINO
uv sync --extra openvino --extra dev

# Optional stream resolvers (orthogonal; can combine with any hardware extra)
uv sync --extra cpu --extra streams --extra dev
```

**Do not install multiple `onnxruntime*` wheels simultaneously.** Hardware extras (`cpu`, `directml`, `cuda`, `openvino`) are mutually exclusive via `[tool.uv] conflicts`. The `streams` extra is orthogonal and may be combined.

## Test / lint

```bash
uv lock --check
uv run ruff check .
uv run pytest -v -m "not upstream"
```

CI (ubuntu-latest) requires `ffmpeg`, `libgl1`, and `libglib2.0-0` for `opencv-python` imports.

## Architecture notes

- Library-driven adapter mirrors MetDetPy `detect_video()` loop and emits typed `MeteorEvent`s per iteration; `--live-mode` pacing is handled by adapter (upstream live-mode is pacing-only).
- Worker isolation: `multiprocessing.get_context("spawn")` process; picklable config dict in, bounded Queue + stop Event out.
- Mask convention: white=keep, black=exclude (MetDetPy binary mask). Store exclusion regions normalized [0,1] and resize masks with `cv2.INTER_NEAREST`.
- Weight sanity check before ORT init: file exists and is not a Git LFS pointer.
- Snapshot retention cap: default 500 PNGs, prune oldest on write.

## License

PolyForm Noncommercial 1.0.0. Upstream: LilacMeteorObservatory/MetDetPy (MPL-2.0) vendored at `vendor/MetDetPy` (see `NOTICE`).
