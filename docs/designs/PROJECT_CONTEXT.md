# PROJECT_CONTEXT — Live Meteor Shower Tracker (Elephant context loader)

Purpose of this file: give a fresh session (or a zero-context reviewer) enough
context to work on this project without re-reading everything. Keep it current;
if code and this file disagree, the code wins and this file gets fixed.

## What the product is

A local-first desktop app (Python + FastAPI + vanilla JS dashboard) that watches
sky-facing video (file / stream URL / platform link / camera), detects meteors with
vendored MetDetPy (read-only git submodule under `vendor/`), counts them live, and
publishes: a web dashboard (127.0.0.1:8765), an OBS/TikTok browser overlay, a plain
text counter (`data/meteor_count.txt`), per-detection snapshots (PNG with the streak
and grid cell drawn in) and short clips (~1 s pre/post), grouped by date/run folders.

## Module map

- `src/meteortrack/cli.py` — entry point; `--serve` pipeline lives in `bootstrap.py`.
- `src/meteortrack/bootstrap.py` — adaptive one-command setup: hardware detect →
  dependency sync → server → browser; first-run desktop-shortcut prompt in
  `run.bat` / `run.sh`; drag-a-file-onto-launcher passes `--source`.
- `src/meteortrack/server/app.py` — FastAPI app: REST control plane, WebSocket
  broadcasts, overlay + dashboard static files, localhost Host/Origin guard.
- `src/meteortrack/server/static/index.html` — dashboard (single file, i18n via
  `i18n.json`, light/dark via CSS variables, drag-and-drop, mask editor canvas).
- `src/meteortrack/server/static/overlay.html` — transparent OBS overlay (styles +
  template follow the saved server-side style; `?test=1` diagnostic canary).
- `src/meteortrack/server/static/i18n.json` — UI translations (en, es, fr, ru, zh,
  ar, fa; ar/fa are RTL). Parity + placeholder consistency enforced by
  `tests/test_i18n.py`.
- `src/meteortrack/ingest/` — source resolution (streamlink/yt-dlp/cookie support),
  reconnect sessions, `StreamSupervisor` (run tokens, backoff), device list.
- `src/meteortrack/detector/metdet_adapter.py` — the only module importing vendored
  MetLib: worker process, frame ring buffer, snapshot/clip emission, camera-motion
  guard, exclusion-mask hot-swap.
- `src/meteortrack/detector/pyav_wrapper.py` — header-safe PyAV wrapper (timeouts,
  source-frame tap for full-res clips).
- `src/meteortrack/events/store.py` — event history (per-run JSONL), counter state,
  confirm/reject/delete/clear semantics, overlay state.
- `src/meteortrack/profiles.py`, `overlay_style.py` — saved user presets (JSON files).
- `src/meteortrack/detection_grid.py` — 6×6 "bingo" grid mapping of detections.
- `src/meteortrack/highlights.py` — per-date highlights export (decode-verified
  re-encode concat stitch → zip bundle fallback), orphan-clip exclusion,
  share-safe manifest redaction, retention-capped artifacts.

## Invariants (do not break)

- `vendor/MetDetPy` is read-only; never edit it. Upstream loop shape is mirrored in
  the adapter, not forked.
- Local-only by default: bind 127.0.0.1; never log HTTP headers or secrets.
- Single decode path: no FFmpeg relay re-decoding before the detector.
- No `os.chdir()` inside the server process.
- Clips/snapshots are bounded (retention caps); masks apply live without restart.

## Verification gates (run before concluding any change)

```
uv lock --check
uv run ruff check .
uv run pytest -v -m "not upstream"
node --check <extracted inline JS>   # for dashboard/overlay edits
```

## Current state (as of 2026-12-18)

Shipped: detection pipeline, live counting, overlay, clips (Low/2K/4K tiers),
snapshots with streak + grid cell, detection map with hot zones, history with
date/run folders + multi-select delete, exclusion mask editor (live apply),
profiles, overlay styles (schemes, gradient text, glow levels), i18n (7 languages),
light/dark theme, drag-and-drop, first-run shortcut prompt, onboarding card,
highlights export per date (stitched MP4 or zip bundle; EGM cycle #1),
long-run watchdog (worker heartbeat + stall restart + crash-loop breaker +
exit-code surfacing; EGM cycle #2), export progress feedback (202 + per-date
registry + 1 s poll with done/total; EGM cycle #3).
Known open gaps: translations beyond 7 languages; light-theme pixel review;
export cancellation for very long nights.

## EGM workflow notes

- Designs live in `docs/designs/<feature>.md`; briefs/reports sit beside them.
- Goldfish reviews here are run by spawning fresh-context subagents (zero prior
  conversation) over the design doc + referenced code paths, per EGM's requirement
  that reviewers see no earlier context.
- Human (project owner) approves every design before implementation; the agent
  triages review findings as SME and records decisions in the consolidated report.