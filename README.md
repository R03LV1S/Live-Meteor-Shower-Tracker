# Live Meteor Shower Tracker

Automatically track and record meteors from a live stream, a video URL, or a local video file/camera offline.

It runs on your own computer. Nothing is uploaded anywhere.

## What you need

- A computer running Windows, macOS, or Linux
- Internet the first time you start it (it downloads what it needs automatically)

## Install and start

### Windows

1. On this page, click the green **Code** button (top right of the file list), then click **Download ZIP**. (You can also click the latest version/package and download the "Source code (zip)" file at the bottom)
2. Find the ZIP in your Downloads folder. Right-click it and click **Extract All...**, then select your Desktop folder (or your preferred location) and press **Extract**. Click the **show extracted files when complete** checkbox to automatically open the folder once completed.
3. Once the extracted folder opens Double-click **`run.bat`**.
4. The first time, a black window (command window) downloads a few hundred MB files. **Leave the black window open** - if you close it, the tracker stops. This download can take several minutes depending on your connection speed. When it asks to put a shortcut on your desktop type Y for yes and press enter. You can also manually create a shortcut by right-clicking run.bat and sending it to your desktop, then you can rename the shortcut to Meteor Shower Tracker or whatever you want.
5. When setup finishes, your web browser should open by itself at `http://127.0.0.1:8765`. If it does not automatically open your browser, copy the URL and paste it manually in a new tab/window.

When it finishes the setup installation you should see a browser window with the Live Meteor Shower Tracker dashboard.

### macOS

You need the Terminal app once, for one command. It makes the files runnable.

1. On this page, click the green **Code** button, then click **Download ZIP**.
2. Double-click the ZIP to extract it. A folder appears.
3. Open **Terminal** (press Cmd+Space, type `Terminal`, press Enter).
4. Type exactly this and press Enter - copy and paste is fine:

   ```
   cd ~/Downloads/Live-Meteor-Shower-Tracker-main && chmod +x run.sh run.command
   ```

   If your ZIP went somewhere else, open the folder, drag it into the Terminal window, and press Enter - that fills in the location for you.

5. Start the app with:

   ```
   ./run.sh
   ```

6. Wait for setup (the first time it downloads a few hundred MB), then your browser opens at `http://127.0.0.1:8765`.

Next time, you don't need the Terminal: open the folder and double-click **`run.command`**, or run the shortcut on your desktop/home screen.

### Linux

1. On this page, click the green **Code** button, then click **Download ZIP**.
2. Extract the ZIP (right-click → Extract).
3. Open Terminal in that folder (often: right-click inside the folder → "Open in Terminal").
4. Run:

   ```
   chmod +x run.sh && ./run.sh
   ```

5. Wait for setup (the first time it downloads a few hundred MB), then your browser opens at `http://127.0.0.1:8765`.

### When it has started (any OS)

- You should see a dashboard with a big counter that says `Meteor#0`.
- The black/terminal window is the app itself. **Closing it stops the tracker.** You can minimize it if it bothers you.
- If your browser did not open, type `http://127.0.0.1:8765` yourself in a new tab.

### Prefer git? (optional)

If you already use git, you can clone instead of downloading the ZIP:

```
git clone --recurse-submodules https://github.com/R03LV1S/Live-Meteor-Shower-Tracker.git
cd Live-Meteor-Shower-Tracker
./run.sh        # macOS / Linux
run.bat         # Windows
```

## Use the dashboard (step by step)

### Step 1 - Choose what to watch

Find the **Source / Control** box. Pick the tab that matches what you have, then paste the path or link:

| What you have | Tab to pick | What to paste |
| --- | --- | --- |
| A video file (`.mp4`, `.mkv`, ...) | **Video File** | The full file path. *Windows tip:* right-click the file, choose **Copy as path**. |
| A YouTube live link | **YouTube / TikTok / Twitch** | The normal watch link. |
| A TikTok live link | **YouTube / TikTok / Twitch** | The share link. Test it in your browser first; TikTok often blocks bots. |
| A Twitch channel | **YouTube / TikTok / Twitch** | `https://www.twitch.tv/<channel>` |
| A Kick link | **YouTube / TikTok / Twitch** | The `kick.com/...` link. |
| A camera or stream address | **Camera / Direct Stream** | The address exactly as given (RTSP, RTMP, `.m3u8`, or a direct `.mp4`). |
| A webcam or OBS Virtual Camera | **Webcam / OBS Virtual Cam** | The exact device name. |

### Step 2 - Click Start

Click **Start**. When it is working, the status line says `running` and the banner turns green.

If you see an error, check:
- Is FFmpeg installed? (The launcher tries to install it.)
- Is the file path or URL link correct?
- Is another app already using the camera?

Want to reuse this setup later? Open **Advanced settings & saved profiles** under the source box, type a name, and click **Save**. Next time, pick the name and click **Load** instead of retyping everything.

### Step 3 - Watch the count

- Each meteor makes the big counter go up: `Meteor#1`, `Meteor#2`, ...
- Every detection appears in **Events / history** with a small picture (snapshot).
- Wrong detection (a plane, satellite, or noise)? Click **Reject**. The count goes back down.
- Want to double-check one? Click **Confirm**.
- Prefer to approve every meteor yourself before it counts? Set **Mode** to **Confirm first** in the Counter card, then click **Save**.
- **See the moment itself:** click a snapshot picture or **▶ clip** to play the ~2-second video of that detection.
- **Hear it:** tick **Sound alerts** in the Counter card to get a beep (or spoken count) on every detection. Volume is adjustable.
- **Find one event:** use the filter row above the table (confidence, status, type, or grid cell). Your last filter is remembered.
- **Where in the sky:** the **Mask & Map** tab has a detection map. Cells show where meteors appeared; click a cell to see only those events. **Hot zones** colors the busiest cells.
- Need to fix the number by hand? Use **-1**, **+1**, **Set Starting Number**, or **Reset**.
- The count is also saved in `data/meteor_count.txt`.

### Step 4 - Make a highlight video

After a night of detections, turn the clips into one shareable video:

1. Scroll to **Events / history** and find the date header for that night.
2. Click **Export highlights**. The button shows live progress (for example `Exporting 12/40…`) so you know it is working.
3. When it finishes, click **Open export** to play or share the video.

Rejected events are left out automatically. The result is one MP4 you can post anywhere.

### Step 5 - Show the count on your stream (OBS / TikTok LIVE Studio)

1. In OBS, add a **Browser Source**.
2. Set **URL** to `http://127.0.0.1:8765/overlay`.

The overlay has a transparent background, so you can place it anywhere. It updates automatically while you stream - the number changes the moment a meteor is counted.

To change the text before the number, type it in **Label** on the dashboard and click **Save**. The overlay updates instantly.

If the numbers look too small or too big, open the **Overlay Style** tab and change **Size**, colors, font, or glow. It updates in OBS right away - no restart needed.

### Step 6 - Hide trees, roofs, or lights that cause false counts

If the count keeps going up on things that are not meteors:

1. Open the **Exclusion mask** card.
2. Click **Use latest snapshot** (or **open image**).
3. Paint over the areas that should NEVER count.
   - **Brush** changes the paint size.
   - **Erase** fixes mistakes.
   - **Clear** starts over.
4. Click **Save mask**. It applies live in about one second, with no restart.

### Step 7 - When you are done

Click **Stop**, then close the black terminal window.

## If something goes wrong

| Problem | What to try |
| --- | --- |
| The page won't open at http://127.0.0.1:8765 | Make sure the black window is still open and says the server started. Type the address exactly, including `http://`. |
| `run.bat` opens and closes instantly | Open a terminal in the project folder and run `uv run python -m meteortrack.bootstrap --serve` to see the error message. |
| Setup is very slow or fails | The first run downloads a lot. Run the launcher again (it resumes), or check your internet connection. |
| No meteors are detected | Point the camera at more open sky, lower **Confidence** a little (for example 0.3), and keep lights and roofs out of the picture. |
| The count keeps going up on trees or roofs | Click **Reject** on the false events, or paint them out with the **Exclusion mask** (Step 6). |
| The overlay is blank in OBS but fine in your browser | Put `http://127.0.0.1:8765/overlay?test=1` in the OBS Browser Source. A red box with "OVERLAY LOADED" means the page loads (fix layer order or visibility). No red box means the source is not loading (check the URL, then Refresh). |
| "Port 8765 is already in use" | Another program is using that port. Run `uv run meteor-track --port 9000` and open `http://127.0.0.1:9000`. |
| A YouTube/TikTok/Twitch/Kick link won't start | First check that the link plays in your normal browser. TikTok especially blocks bots. |
| YouTube says "Sign in to confirm you're not a bot" | On Windows/Brave/Chrome/Edge, browsers block direct cookie reads (App-Bound Encryption). Click **Setup Cookie Bridge** in the **YouTube / TikTok / Twitch** tab (or run `scripts/setup_cookie_bridge.bat` on Windows / `scripts/setup_cookie_bridge.sh` on macOS & Linux) to load the companion extension in `companion_extension/`, click its toolbar icon to sync your YouTube cookies to `127.0.0.1:8765`, select **Imported cookies.txt**, and press **Start**. (Firefox works directly without the extension.) |
| It says `No module named 'metlib'` | The detection engine was not downloaded. Check your internet connection and run the launcher again. If you cloned with git, run `git submodule update --init --recursive` inside the folder. |

## Words on the screen, explained

| Word | What it means |
| --- | --- |
| **Hot zones** | Colors the cells where meteors appeared most (blue = few, red = many) and lists the top 5. Use it to point the camera at the busiest part of the sky. |
| **Cell highlighting** | Tints each cell of the detection map by how many meteors were seen there. Click a cell to show only its events. |
| **Browser cookies** | Optional. Only needed when YouTube or TikTok shows a sign-in or "not a bot" error. Pick the browser where you are logged into that site. The app uses that login to play the stream, and never saves or shares it. |
| **Confidence** | How sure the detector must be before a streak counts. Lower = more detections but more false ones. Higher = fewer, safer counts. |
| **Motion guard** | Ignores fake "meteors" caused by the camera itself moving (pan, tilt, zoom, shake). Leave it on for handheld or moving cameras. |
| **Provider** | Which engine runs the detection. **Auto** is recommended. |
| **Clip quality** | How detailed the saved clips are. Low is smallest; 2K/4K are sharper for highlight videos. |
| **Exclusion mask** | A painted layer that tells the detector which parts of the picture to ignore. |
| **Overlay** | The transparent page you add to OBS. It shows only the count. |
| **Snapshot** | The saved picture of a detection. |
| **Run folder** | Each time you press Start, a new folder is created under the date in `data/history/`. |

---

# Part 2 - Power users guide

Everything below is optional. You do not need it to use the tracker.

## Sky & darkness, ZHR, and auto-pause

Open the **Sky & darkness** card and enter your latitude/longitude once, then **Save**. It shows for tonight (UTC): sunset/sunrise, moon illumination and rise/set, the astronomical-darkness window, and dark hours. It also lists the active meteor showers.

- **Pause outside darkness**: stops capture when the sky is not fully dark and resumes at dusk.
- **Pause when cloudy**: after about 3 minutes of clouds it pauses, then retries every 15 minutes. Requires live sky quality.
- **Limiting mag**: your naked-eye limit. With it, the card estimates **ZHR** (Zenithal Hourly Rate) from the active shower's radiant altitude.
- The card also shows live sky quality from the camera frames: background, star count, clear/cloudy/dawn status, and an SQM-like number. That number is a relative proxy, not a calibrated mag/arcsec² reading.

## Clips, highlights, and FITS

- Every detection saves a short clip (~1 s before/after) under `data/history/<date>/<run>/clips/`; the newest 200 are kept. Click **▶ clip** or the snapshot to play it.
- **Clip quality**: Low = working resolution for counting; 2K/4K = source resolution capped at 1440p/2160p for editing. Detection speed is unchanged.
- Each date header has an **Export highlights** button: it joins that night's clips into one MP4 (or a zip with a manifest if they can't be joined). Newest 5 exports per date are kept.
- **Save FITS frames** writes the frames around each detection as FITS files (with metadata) in `fits/`; the newest 2000 are kept.
- **Stabilize frames** aligns each frame to the previous one (star matching) before detection. Useful for drifting or shaky mounts; Motion guard remains the fallback.

## Camera calibration (field of view)

In **Mask & Map → Camera calibration**, enter sensor width/height and focal length. The card shows the field of view and pixel scale (`px/°`). The value is stored in the session manifest and lets event physics report degrees as well as pixels.

## Extra cameras

The **Extra cameras** card runs up to 4 more sources at once. Each gets its own run folder and per-camera count, while the main counter, overlay, and detection map combine all of them. Each camera runs its own detection process, so keep an eye on CPU/GPU load.

## Season stats

The **Season stats** card indexes your whole run history into a local SQLite database and shows totals, nights, meteors/night, counts by type, top showers, top cells, and an hour histogram. Pick 7/30/90 days or All. It refreshes automatically every 20 seconds.

## Triangulating two cameras

If you have cameras at two different places, **Mask & Map → Triangulation** can estimate a meteor's altitude:

1. Paste the two event IDs (one from each camera).
2. Enter each camera's latitude, longitude, altitude, the azimuth and centre altitude it pointed at, and its FOV.
3. Click **Compute**.

The result shows `h` (altitude), `Δ` (miss distance), `B` (baseline), `∠` (convergence) and `L` (track length). Small `Δ` and large `∠` mean a better estimate.

## Night exports and session manifests

Each date header also has:

- **CSV** - one row per event with time, run, cell, confidence, status, class, physics, and file paths.
- **IMO** - an International Meteor Organization-style text summary.
- **MD** - a Markdown summary with hourly counts, confidence histogram, hot cells, moon/darkness, and active shower.
- **GMN** - a zip with FITS frames, manifests, and an FTPdetectinfo-style index. It is an analysis bundle, not an official RMS submission (the frames carry no WCS solution).

Each run folder has a `manifest.json` with app version, provider, settings, mask hash, active shower, and the MetDetPy commit when readable.

## Remote access (another computer, phone, or OBS on the LAN)

By default the app listens only on `127.0.0.1`. To reach it from another device:

```bash
uv run meteor-track --host 0.0.0.0 \
  --control-token "<long random control secret>" \
  --viewer-token "<long random viewer secret>"
```

Or set `LMST_CONTROL_TOKEN` / `LMST_VIEWER_TOKEN`. The app refuses to bind a non-local host without a control token.

- Open `http://<this-computer-ip>:8765`, paste a token into **Access token**, and click **Use**.
- **Control token** = full access. **Viewer token** = read-only (no start/stop or settings changes).
- For the OBS overlay, copy the **Overlay URL** (it includes the token). Prefer the viewer token there.
- Tokens stay in memory; they are never written to disk.

Optional TLS (HTTPS/WSS):

```bash
uv run meteor-track --host 0.0.0.0 --control-token "..." \
  --tls-cert cert.pem --tls-key key.pem
```

Without TLS, tokens travel unencrypted over the network. Use a trusted LAN, or add TLS.

## Manual setup (developers)

```bash
git clone --recurse-submodules <repo-url>
cd Live-Meteor-Shower-Tracker

# CPU (default; includes CoreML on macOS)
uv sync --extra cpu --extra dev

# Optional: stream resolvers (YouTube/Twitch/TikTok/...)
uv sync --extra cpu --extra streams --extra dev
```

Hardware extras are mutually exclusive: `cpu`, `directml` (Windows), `cuda` (Linux/Windows NVIDIA), `openvino` (Linux Intel). Never install two `onnxruntime*` wheels at once.

Run `uv run meteor-track --help`, `./run.sh` (Linux/macOS), or `run.bat` (Windows). The dashboard listens on `127.0.0.1:8765` by default.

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
