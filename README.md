# Live Meteor Shower Tracker

Watches the sky from a video, a stream, or a camera, finds meteors, and counts them live. The count appears on a local dashboard and in an OBS overlay.

It runs on your own computer. Nothing is uploaded anywhere.

Built on [MetDetPy](https://github.com/LilacMeteorObservatory/MetDetPy), the detection engine.

> Status: v1. Detection, live counting, dashboard, OBS overlay, history, and highlight export all work.

## What it does

- Watches a video file, a stream address, a YouTube/TikTok/Twitch/Kick link, or a webcam / OBS Virtual Camera.
- Finds meteor streaks and counts them as they happen.
- Lets you paint over trees, roofs, or lights so they stop creating false counts.
- Shows a big live counter, event history, snapshots, and short clips at `http://127.0.0.1:8765`.
- Gives you a see-through OBS overlay at `/overlay` and a plain text counter at `data/meteor_count.txt`.
- Exports each night's clips as one highlight video.

## What you need

- Python 3.11 to 3.13
- [uv](https://docs.astral.sh/uv/)
- FFmpeg
- Windows, macOS, or Linux (WSL2 works)

The one-click launcher installs uv and FFmpeg for you if they are missing.

## Quick start (recommended)

1. **Install git once:** go to https://git-scm.com, download, and click Next, Next, Finish.
2. **Open Git Bash** (it comes with git) and paste:
   ```bash
   cd ~/Desktop
   git clone --recurse-submodules https://github.com/R03LV1S/live-meteor-shower-tracker.git
   ```
   This puts a `live-meteor-shower-tracker` folder on your Desktop with everything inside.
   (Already cloned without `--recurse-submodules`? Run `git submodule update --init --recursive` inside the folder. The launcher also does this automatically.)
3. **Start it:**
   - Windows: double-click `run.bat`
   - macOS / Linux: double-click `run.sh` (or run `./run.sh` in a terminal)
4. **Wait the first time.** It downloads a few hundred MB and can take several minutes. Keep the black window open; closing it stops the tracker.
5. Your browser should open `http://127.0.0.1:8765`. If it does not, type that address yourself.

The launcher is automatic: it installs uv, tries to install FFmpeg, detects your GPU (NVIDIA/AMD/Intel or CPU), installs what the app needs, starts the server, and opens the browser.

## Manual setup (developers)

```bash
git clone --recurse-submodules <repo-url>
cd live-meteor-shower-tracker

# CPU (default; includes CoreML on macOS)
uv sync --extra cpu --extra dev

# Optional: add stream resolvers (YouTube/Twitch/TikTok/...)
uv sync --extra cpu --extra streams --extra dev
```

Hardware extras are mutually exclusive: `cpu`, `directml` (Windows), `cuda` (Linux/Windows NVIDIA), `openvino` (Linux Intel). Never install two `onnxruntime*` wheels at once.

Run:

```bash
uv run meteor-track --help
./run.sh        # Linux/macOS
run.bat         # Windows
```

The dashboard listens on `127.0.0.1:8765` by default.

## Using the dashboard

### 1. Choose what to watch

In **Source / Control**, pick a tab:

| If you have... | Use this tab | Paste this |
| --- | --- | --- |
| A video file (`.mp4`, `.mkv`, ...) | **Video File** | The full file path. *Windows trick:* hold **Shift**, right-click the file, **Copy as path**. |
| A TikTok live link | **YouTube / TikTok / Twitch** | The share link. TikTok blocks bots often; test it in your browser first. |
| A YouTube live link | **YouTube / TikTok / Twitch** | The normal watch link (`youtube.com/watch?v=...` or `youtu.be/...`). |
| A Twitch channel | **YouTube / TikTok / Twitch** | `https://www.twitch.tv/<channel>` |
| A Kick link | **YouTube / TikTok / Twitch** | The `kick.com/...` link. |
| A camera or stream address (RTSP, RTMP, `.m3u8`, direct `.mp4`) | **Camera / Direct Stream** | The address exactly as given. |
| A webcam or OBS Virtual Camera | **Webcam / OBS Virtual Cam** | The exact device name. |

Platform links need the `streams` extra. The one-click launcher installs it for you.

### 2. Start

Click **Start**. The status line says `running` when it works.

If it shows an error, check: Is FFmpeg installed? Is the path or address correct? Is another app using the camera? For platform links, the status line also says which resolver failed.

### Run more than one camera

Use the **Extra cameras** card to add up to 4 more sources at the same time. Paste the source, pick its type, and click Start.

- Each extra camera gets its own run folder and its own per-camera count.
- The main counter, the overlay, and the detection map combine all cameras.
- Every camera runs its own detection process, so watch CPU/GPU load before adding many.

### 3. Watch and correct the count

- The big counter goes up automatically: `Meteor#1`, `Meteor#2`, ...
- Each detection appears in **Events / history** with a snapshot.
- Wrong detection (a plane, a satellite, noise)? Click **Reject**. The counter goes back down.
- Want to double-check? Click **Confirm**.
- Manual fixes: **-1 / +1**, **Set Starting Number**, **Reset**.
- The count is also saved to `data/meteor_count.txt`.
- Use the filter row above the table to narrow events by confidence, status, or grid cell, and to sort by time or confidence. Your last view is remembered.
- Each event now carries a **Type** hint (meteor / slow object / noise) computed from streak physics: length, duration, speed, direction consistency and relative brightness. Filter by type in the filter row, and see the numbers in the lightbox caption and in the CSV/IMO/Markdown exports. It is a hint, not an automatic rejection.
- Sound alerts (in the Counter card) can beep or speak the count when a meteor is detected. Volume is adjustable and the setting is remembered.

Click **Stop** when you are done, then close the terminal window.

### 4. Put the count on stream (OBS / TikTok LIVE Studio)

Add a **Browser Source** in OBS (or TikTok LIVE Studio):

- **URL:** `http://127.0.0.1:8765/overlay`
- **Width/Height:** your stream size (for example 1920 × 1080)

The overlay is transparent, so you can place it anywhere. Keep the tracker running while streaming.

To change the text before the number, type it in **Label** on the dashboard and click **Save**. The overlay updates instantly. A live preview shows the exact result.

More text options are in the **Overlay Style** tab: 1–3 color gradients, bold/italic, a text outline, and a border around the count.

### 5. Hide clutter with the exclusion mask

If trees, a roof, or a light keep adding counts:

1. Open the **Exclusion mask** card.
2. Click **Use latest snapshot** (or **open image**).
3. Paint over areas that should NEVER count. **Brush** changes the size, **Erase** fixes mistakes, **Clear** starts over.
4. Click **Save mask**. It applies live in about 1 second, with no restart. **Delete mask** removes it just as fast.

The mask works for every source type and every future run until you delete it. Painted areas are stored as black = excluded (the MetDetPy convention is white = keep).

### 6. Check the sky conditions

In the **Sky & darkness** card, enter your latitude and longitude once and click **Save**. The card then shows, for tonight (all times UTC):

- sunset and sunrise
- moon illumination, moonrise, and moonset
- the astronomical-darkness window and how many dark hours you get
- the meteor showers active tonight, with their peak zenithal hourly rate (ZHR)

Tick **Pause outside darkness** if you want capture to stop automatically when the sky is not fully dark and start again at dusk.

While a stream is running, the card also shows **live sky quality** from the camera frames: background level, star count, a clear/cloudy/dawn status, and an SQM-like number. That number is a relative proxy, not a calibrated mag/arcsec² reading. Tick **Pause when cloudy** to stop capture after about 3 minutes of clouds; it retries every 15 minutes.

If you enter a **Limiting mag** (your naked-eye limit) the card also estimates **ZHR** (Zenithal Hourly Rate) for the active shower, using the radiant altitude at your location.

### 7. Exports for each night

In **Events / history**, every date header has **CSV** and **IMO** links beside the highlights export:

- **CSV** opens a spreadsheet-friendly file with one row per event (time, run, grid cell, confidence, status, class, streak physics, clip and snapshot paths).
- **IMO** downloads an International Meteor Organization-style text summary of the night, ready to paste into an observing log.
- **MD** downloads a Markdown night summary with counts per hour, a confidence histogram, hot cells, moon/darkness info, and the active shower.
- **GMN** downloads a zip with that night's FITS frames, run manifests, and an FTPdetectinfo-style index for Global Meteor Network-style analysis. It is an analysis bundle, not an official RMS submission (the FITS frames carry no WCS solution).

Each run folder also contains a `manifest.json` with the app version, provider, detection settings, mask hash, and active shower (plus the MetDetPy commit when it can be read from the checkout). That makes a session reproducible and easier to report.

## Clips and highlights

Every detection also saves a short clip (~1 second before and after). Click **▶ clip** or the snapshot to play it. Clips live in `data/history/<date>/<run>/clips/`, and the newest 200 are kept.

**Clip quality** (on the Source card):

- **Low (counting):** small clips at working resolution, good for checking counts.
- **2K / 4K:** source-resolution frames capped at 1440p / 2160p (never upscaled), for sharp highlight edits.

Detection speed is the same for all three.

Tick **Save FITS frames** on the Source card to also write the raw frames around each detection as FITS files (with event metadata) under the run folder's `fits/` directory. The newest 2000 files are kept. FITS is the format astronomy tools expect for further analysis.

Tick **Stabilize frames** to align each frame to the previous one (star matching) before detection. It helps with drifting or shaky mounts, and Motion guard still catches sudden shakes when alignment fails.

### Camera calibration (field of view)

In **Mask & Map → Camera calibration**, enter your sensor width/height and focal length (from your camera and lens specs). The card shows the field of view and the pixel scale in px/°. Those values are saved with each session manifest and let event physics report degrees instead of only pixels.

In **Events / history**, each date has an **Export highlights** button. It joins that night's clips into one MP4. If they cannot be joined, it makes a zip with a manifest instead. The button shows progress (for example `Exporting 12/40…`). When it finishes, **Open export** appears. Deleted detections are skipped, and the newest 5 exports per date are kept.

## Season stats

The **Season stats** card (Mask & Map tab) builds a local SQLite index of your run history and shows totals, nights, meteors per night, counts by type, top showers, top cells, and an hour histogram. Choose 7/30/90 days or All. **Refresh** reindexes immediately; otherwise it updates automatically every 20 seconds.

## Triangulating two cameras

If you run cameras at two different places, you can estimate a meteor's altitude. In **Mask & Map → Triangulation**:

1. Paste the two event IDs (one from each camera).
2. For each camera, enter its latitude, longitude, altitude, the azimuth and centre altitude it was pointed at, and its field of view.
3. Click **Compute**.

The result shows `h` (estimated altitude), `Δ` (miss distance between the two sight lines), `B` (camera baseline), `∠` (convergence angle) and `L` (track length). A small miss distance and a large convergence angle mean a better estimate.

## Dashboard words, explained

| Word | What it means |
| --- | --- |
| **Hot zones** | Colors the cells where meteors appeared most (blue = few, red = many) and lists the top 5. Use it to point the camera at the busiest part of the sky. |
| **Cell highlighting** | Tints each cell of the detection map by how many meteors were seen there. Click a cell to show only its events. |
| **Browser cookies** | Optional. Only needed when YouTube or TikTok shows a sign-in or "not a bot" error. Pick the browser where you are logged into that site; the app uses that login to play the stream. It is never saved or shared. |
| **Confidence** | How sure the detector must be before a streak counts. Lower = more detections but more false ones. Higher = fewer, safer counts. |
| **Motion guard** | Ignores fake "meteors" caused by the camera itself moving (pan, tilt, zoom, shake). Leave it on for handheld or moving cameras. |
| **Provider** | Which engine runs the detection. **Auto** is recommended. |
| **Clip quality** | How detailed the saved clips are. Low is smallest; 2K/4K are sharper for highlight videos. |
| **Exclusion mask** | A painted layer that tells the detector which parts of the picture to ignore. |
| **Overlay** | The transparent page you add to OBS. It shows only the count. |
| **Snapshot** | The saved picture of a detection. |
| **Run folder** | Each time you press Start, a new folder is created under the date in `data/history/`. |

## Troubleshooting

| Problem | Fix |
| --- | --- |
| Error mentions `No module named 'metlib'` / `Failed to import MetDetPy` | The detection engine (a git submodule) was not downloaded. ZIP downloads and plain clones leave it out. The launcher tries to fix this. If it asks for git, install it from https://git-scm.com and re-run, or run `git submodule update --init --recursive` inside the folder (or re-clone with `--recurse-submodules`). |
| `run.bat` flashes and closes | Open a terminal in the project folder and run `uv run python -m meteortrack.bootstrap --serve` to see the error. |
| Setup takes very long or fails | The first run downloads several hundred MB. Re-run the script (it resumes), or check your internet connection. |
| Page won't open at http://127.0.0.1:8765 | Make sure the terminal window is still open and says the server started. Try the exact address, including `http://`. |
| Overlay blank in OBS but fine in your browser | Test `http://127.0.0.1:8765/overlay?test=1` in the OBS Browser Source. A red box + "OVERLAY LOADED" means the page loads (so it is a layer-order or visibility issue: put the source ABOVE your capture, Transform → Fit to screen, or right-click → Refresh). No red box means the source is not loading (re-check the URL, Refresh, and tick "Refresh browser when scene becomes active"). |
| "Port 8765 is already in use" | Another program uses that port. Run `uv run meteor-track --port 9000` and open `http://127.0.0.1:9000`. |
| Platform link won't start (TikTok/YouTube/Twitch/Kick) | First check the link plays in your normal browser. TikTok especially blocks bots. Re-run the app to get the newest `streamlink`/`yt-dlp`: `uv sync --extra directml --extra streams --dev` (or your platform's extras). |
| YouTube says "Sign in to confirm you're not a bot" | On the dashboard, set **Browser cookies** to the browser you are logged into (for example `chrome`, `edge`, `firefox`, `brave`). Advanced: export a `cookies.txt` (Netscape format) and pass `cookies_file` in the start API payload. Cookie values are never logged or saved. |
| No detections | Point the camera at more open sky, lower **Confidence** a little (for example 0.3), and keep lights and roofs out of the frame. |
| Count keeps going up on trees/roofs | Click **Reject** on the false events, or use the **Exclusion mask** card: load a snapshot, paint the busy areas, **Save mask**. It applies live within about 1 second, with no restart. |

## Remote access (another computer, phone, or OBS on the LAN)

By default the app only listens on `127.0.0.1`. To reach it from another device:

```bash
uv run meteor-track --host 0.0.0.0 \
  --control-token "<long random control secret>" \
  --viewer-token "<long random viewer secret>"
```

Or set `LMST_CONTROL_TOKEN` / `LMST_VIEWER_TOKEN`. The app refuses to bind a non-local host without a control token.

- Open `http://<this-computer-ip>:8765`, paste a token into **Access token** in the header, and click **Use**.
- **Control token** = full access. **Viewer token** = read-only (no start/stop, no settings changes).
- For the OBS overlay, copy the **Overlay URL** (it includes the token) into your Browser Source. Use the viewer token there when possible.
- Tokens stay in memory only; they are never written to disk.

Optional TLS (HTTPS/WSS):

```bash
uv run meteor-track --host 0.0.0.0 --control-token "..." \
  --tls-cert cert.pem --tls-key key.pem
```

Without TLS, tokens travel unencrypted over the network. Use it on a trusted LAN, or add TLS.

## Development

```bash
uv lock --check
uv run ruff check .
uv run pytest -v -m "not upstream"
```

Linux CI also installs `libgl1` and `libglib2.0-0` for `opencv-python`.

## License / attribution

This project is licensed under the **PolyForm Noncommercial License 1.0.0** (see `LICENSE`). It is free for personal, academic, and non-profit research use; commercial use requires a separate license.

Built on **MetDetPy** by LilacMeteorObservatory (MPL-2.0), vendored as a read-only submodule at `vendor/MetDetPy` (see `NOTICE`).

Stream resolvers are optional: `streamlink` (BSD-2-Clause) and `yt-dlp` (Unlicense).
