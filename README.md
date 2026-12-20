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

## How to Use (step by step)

### Part 1 — First time only (the script does the work for you)

1. **Download this project with git** (not the ZIP button — the ZIP leaves out the detection engine):

   - Install **git** once: https://git-scm.com → download → Next-Next-Finish installer.
   - Then double-click **Git Bash** (installed with git) and paste these two lines:

     ```bash
     cd ~/Desktop
     git clone --recurse-submodules https://github.com/R03LV1S/live-meteor-shower-tracker.git
     ```

   This creates a `live-meteor-shower-tracker` folder on your Desktop with everything included. (If you already cloned without the `--recurse-submodules` part, run `git submodule update --init --recursive` inside the folder — the launcher also does this for you automatically.)
2. **Start it:**
   - **Windows:** double-click `run.bat` in the project folder.
   - **macOS / Linux:** double-click `run.sh` (or in Terminal: `./run.sh`).

   The script is adaptive — it automatically:
   - installs **uv** if it's missing,
   - tries to install **FFmpeg** for you (Windows `winget`, macOS `brew`, Linux `apt`),
   - **detects your hardware** (NVIDIA/AMD/Intel GPU vs CPU-only) and picks the right acceleration,
   - downloads and installs everything the app needs,
   - starts the server and **opens your web browser automatically**.
3. **Be patient the first time** — it downloads a few hundred MB and can take several minutes. A black/terminal window shows progress. **Leave that window open**; closing it turns the tracker off.
4. Your browser should open to **http://127.0.0.1:8765** showing the **Live Meteor Shower Tracker** dashboard with a big counter that says `Meteor#0`. If the browser didn't open, type that address into it yourself.

   (Prefer to do it manually? The commands are in the **Setup** and **Run** sections above — but you don't need them.)

### Part 2 — Choose what to watch

5. In the **Source / Control** box, pick a tab and tell the app what to watch:

   | I have… | Use this tab | What to paste |
   | --- | --- | --- |
   | A video file (`.mp4`, `.mkv`, …) on my computer | **Video File** | The full file path. *Easy trick (Windows):* in File Explorer hold **Shift**, right-click the file → **Copy as path** → paste. |
   | A TikTok live share link (`tiktok.com/@…/live/…` or `vm.tiktok.com/…`) | **Platform URL** | The copied share link. TikTok is the most fragile source (anti-bot blocks); if it fails, check the link plays in your browser first. |
   | A YouTube live link | **Platform URL** | The normal watch link (`youtube.com/watch?v=…` or `youtu.be/…`). |
   | A Twitch channel/link | **Platform URL** | `https://www.twitch.tv/<channel>` or the live page URL. |
   | A Kick link | **Platform URL** | The `kick.com/…` URL. |
   | A camera/stream address (RTSP, RTMP, `.m3u8`, direct `.mp4` URL) | **Stream / URL** | The address exactly as-is. |
   | A webcam or OBS Virtual Camera | **Local Camera / OBS Virtual Cam** | The exact device name. |

   Platform links (TikTok/YouTube/Twitch/Kick) need the `streams` extra — the one-click launcher installs it automatically.

6. Click **Start**. The status line changes to `running` when it is working.
   If it says an error, check: Is FFmpeg installed? Is the file path/stream address correct? Is the camera being used by another app? For platform links, the status line also shows which resolver failed.

### Part 3 — Watch the count

7. When a meteor is detected, the big counter goes up automatically (for example `Meteor#1`, `Meteor#2`, …), and a row appears in **Recent events** with a small screenshot (snapshot) of the streak.
8. If a detection is wrong (a plane, a satellite, noise): click **Reject** on that row — the counter goes back down. You can also use **Confirm** if you want to double-check a detection.
9. Manual controls, if you need them:
    - **-1 / +1** buttons fix the count by one.
    - **Set Starting Number** lets you start from any number (for example the count your shower already had).
    - **Reset** starts over from zero.
    - The count is also saved to `data/meteor_count.txt` inside the project folder.
10. When you are done: click **Stop**, then close the terminal window.

**Clips:** every detection also saves a short clip (~1 second before + 1 second after). Click **▶ clip** on an event row (or the snapshot thumbnail) to play it in the lightbox. Clips live per-run under `data/history/<date>/<run>/clips/` (newest 200 kept) — drop them straight into your highlight editor. Pick **Clip quality** on the Source card: **Low (counting)** = working-resolution clips (smallest files, for verifying counts); **2K** / **4K** = source-resolution frames capped at 1440p/2160p (never upscaled) for sharp highlight edits. Detection speed is unaffected by the clip tier.

**Highlights export:** in the Events / history card, each date section has an **Export highlights** button. It stitches that night's clips into one shareable MP4 (no video editor needed); if clips can't be joined into a single file it bundles them into a zip with a manifest instead. For big nights the button shows live progress (e.g. "Exporting 12/40…") so you can tell it's working, not hung. The **Open export** link appears next to the button when it's done so you can play or post the result. Deleted/cleared detections are never re-exported, and the newest 5 exports per date are kept.
11. **False detections from one area (trees, roof, lights)?** See **Part 5 — Exclusion masks** below.

### Part 4 — Show the count on your stream (OBS / TikTok LIVE Studio)

12. In OBS (or TikTok LIVE Studio), add a **Browser Source**:
    - **URL:** `http://127.0.0.1:8765/overlay`
    - **Width/Height:** match your stream resolution (for example 1920 × 1080).
    The overlay shows only the meteor count on a transparent background, so you can place it anywhere on your stream.
13. Keep the tracker running while streaming — the overlay updates live the moment a meteor is counted.
14. **Custom text:** in the dashboard's **Label** field, just type what you want before the number (e.g. `Geminids Meteor Count: ` — spaces included) and hit **Save**. The number is appended automatically, a live preview shows the exact result, and the OBS overlay follows instantly. (`##` or `{count}` inside the label also work as the number position.)

### Part 5 — Exclusion masks (stop counting trees, roofs, lights)

If the counter keeps climbing on stationary clutter — tree branches, a roofline, a blinking light — mask that area out:

1. Open the dashboard's **Exclusion mask** card.
2. Click **Use latest snapshot** (or **open image** to load any picture of the scene).
3. Paint over the areas that should NEVER count (adjust the brush size; **Erase** fixes mistakes, **Clear** starts over).
4. Click **Save mask**. That's it — the mask applies **live within ~1 second**, no restart. **Delete mask** clears it just as fast.

Details: painted regions are stored as black = excluded (the MetDetPy mask convention: white = keep). The mask applies to every source type (video file, stream, platform link, camera) and to all future runs until you delete it.

### Troubleshooting

| Problem | Fix |
| --- | --- |
| Error mentions `No module named 'metlib'` / `Failed to import MetDetPy` | The detection engine (a git submodule) wasn't downloaded — ZIP downloads and plain clones don't include it. The launcher tries to fix this automatically. If it asks for git, install it from https://git-scm.com and re-run; or run `git submodule update --init --recursive` inside the project folder (or re-clone with `--recurse-submodules`). |
| `run.bat` flashes and closes | It now pauses on errors. If it still closes, open a terminal in the project folder and run `uv run python -m meteortrack.bootstrap --serve` to see the error message. |
| Setup takes very long / fails | The first run downloads several hundred MB. If it fails, re-run the script (it resumes), or check your internet connection. |
| Page won't open at http://127.0.0.1:8765 | Make sure the terminal window is still open and shows the server started. Try the exact address, including `http://`. |
| Overlay blank in OBS but fine in your browser | First test `http://127.0.0.1:8765/overlay?test=1` in the OBS Browser Source: a red box + "OVERLAY LOADED" proves the page loads (then it's a layer-order/visibility issue — put the source ABOVE your capture, Transform → Fit to screen, or right-click → Refresh). No red box = the source isn't loading (re-check the URL, right-click → Refresh, tick "Refresh browser when scene becomes active"). |
| "Port 8765 is already in use" | Another program is using that port. Run with a different one: `uv run meteor-track --port 9000` and open `http://127.0.0.1:9000`. |
| Platform link won't start (TikTok/YouTube/Twitch/Kick) | First confirm the link plays in your normal browser. TikTok especially blocks bots sometimes. Re-run the app so it picks up the latest `streamlink`/`yt-dlp` (they get platform fixes often): `uv sync --extra directml --extra streams --dev` (or your platform's extras). |
| YouTube says "Sign in to confirm you're not a bot" | Type your browser's name into **Browser cookies** on the dashboard (e.g. `chrome`, `edge`, `firefox`, `brave`, `opera`, `vivaldi`, `safari` — any browser you're logged into works; the app borrows its session). Cookie values are never logged or saved. Advanced: export a `cookies.txt` (Netscape format) and pass `cookies_file` in the start API payload. |
| No detections | Point the camera at more open sky, set the **Confidence** number a little lower (e.g. 0.3), and make sure lights/roofs aren't in the frame. |
| Count keeps going up on trees/roofs | Use **Reject** on the false events, or use the dashboard's **Exclusion mask** card: load a snapshot (or any image), paint the busy areas, **Save mask** — applies live within ~1 second, no restart. |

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

