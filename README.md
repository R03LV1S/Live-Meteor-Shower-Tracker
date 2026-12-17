# Live Meteor Shower Tracker

Real-time meteor streak tracker built on [MetDetPy](https://github.com/LilacMeteorObservatory/MetDetPy) (MPL-2.0).  
Runs as a local Python app with a web dashboard and OBS/TikTok LIVE Studio browser overlay.

> Status: v1 — detection, live counting, dashboard, and OBS overlay are working.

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

## How to Use (step by step, no computer knowledge needed)

### Part 1 — One-time setup

1. **Install FFmpeg** (the program that reads video):
   - Windows: download from [ffmpeg.org/download.html](https://ffmpeg.org/download.html) (the "Windows Builds" link), or ask someone to run `winget install ffmpeg` for you.
   - macOS: install [Homebrew](https://brew.sh), then run `brew install ffmpeg` in Terminal.
   - Linux (Ubuntu): open Terminal and run `sudo apt install ffmpeg`.
2. **Install uv** (the program that runs this app): follow the instructions at [docs.astral.sh/uv](https://docs.astral.sh/uv/).
3. **Download this project**: click the green **Code** button on this page → **Download ZIP**, then unzip it somewhere easy, like your Desktop.
4. **Install the app once**: open a terminal in the project folder and run:
   - Windows: `uv sync --extra directml --extra streams --dev`
   - macOS: `uv sync --extra cpu --extra streams --dev`
   - Linux: `uv sync --extra cpu --extra streams --dev` (or `--extra cuda` if you have an NVIDIA graphics card)

   This only needs to be done once. You only need to repeat it after updating the app.

### Part 2 — Start the tracker

5. **Windows:** double-click `run.bat` in the project folder.
   **macOS/Linux:** double-click `run.sh` (or in Terminal: `./run.sh`).
6. A terminal window will open and show some text, then stay quiet. **Leave that window open** — closing it turns the tracker off.
7. Open your web browser (Chrome, Edge, Firefox, anything) and go to:
   **http://127.0.0.1:8765**
   You should see the **Live Meteor Shower Tracker** dashboard with a big counter that says `Meteor#0`.

### Part 3 — Choose what to watch

8. In the **Source / Control** box, pick a tab and tell the app what to watch:
   - **Video File:** type the path to a video file on your computer.
     *Easy trick (Windows):* find the video in File Explorer, hold **Shift**, right-click it, choose **Copy as path**, then paste it into the box.
   - **Stream / URL:** paste a direct video address (for example an RTSP camera address).
   - **Platform URL:** paste a YouTube/Twitch/TikTok live link (works if you installed the `streams` extra).
   - **Local Camera / OBS Virtual Cam:** type the exact name of your camera device.
9. Click **Start**. The status line changes to `running` when it is working.
   If it says an error, check: Is FFmpeg installed? Is the file path/stream address correct? Is the camera being used by another app?

### Part 4 — Watch the count

10. When a meteor is detected, the big counter goes up automatically (for example `Meteor#1`, `Meteor#2`, …), and a row appears in **Recent events** with a small screenshot (snapshot) of the streak.
11. If a detection is wrong (a plane, a satellite, noise): click **Reject** on that row — the counter goes back down. You can also use **Confirm** if you want to double-check a detection.
12. Manual controls, if you need them:
    - **-1 / +1** buttons fix the count by one.
    - **Set Starting Number** lets you start from any number (for example the count your shower already had).
    - **Reset** starts over from zero.
    - The count is also saved to `data/meteor_count.txt` inside the project folder.
13. When you are done: click **Stop**, then close the terminal window.

### Part 5 — Show the count on your stream (OBS / TikTok LIVE Studio)

14. In OBS (or TikTok LIVE Studio), add a **Browser Source**:
    - **URL:** `http://127.0.0.1:8765/overlay`
    - **Width/Height:** match your stream resolution (for example 1920 × 1080).
    The overlay shows only the meteor count on a transparent background, so you can place it anywhere on your stream.
15. Keep the dashboard open while streaming — the overlay updates live the moment a meteor is counted.

### Troubleshooting

| Problem | Fix |
| --- | --- |
| `run.bat` flashes and closes | You installed uv/FFmpeg in a way the launcher can't find — open a terminal in the project folder and run `uv run meteor-track` to see the error message. |
| Page won't open at http://127.0.0.1:8765 | Make sure the terminal window is still open and shows the server started. Try the exact address, including `http://`. |
| "Port 8765 is already in use" | Another program is using that port. Run with a different one: `uv run meteor-track --port 9000` and open `http://127.0.0.1:9000`. |
| No detections | Point the camera at more open sky, set the **Confidence** number a little lower (e.g. 0.3), and make sure lights/roofs aren't in the frame. |
| Count keeps going up on trees/roofs | Use **Reject** on the false events, or draw an exclusion mask over the busy area (see mask tooling docs). |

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

