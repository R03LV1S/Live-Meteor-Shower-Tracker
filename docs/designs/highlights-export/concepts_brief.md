# Concepts brief — Highlights Export (EGM brainstorm artifact)

## Idea

The tracker already saves a short clip (~1 s pre/post) per detection under
`data/history/<date>/<run>/clips/`. Streamers want a **shareable highlight reel**
without opening a video editor. One click per date should produce either a single
stitched MP4 or (when clips are not directly concatenatable) a zip bundle with a
manifest, ready to post.

## Users / jobs-to-be-done

- Non-technical streamer: "give me tonight's meteors as one video I can post."
- Reviewer of the shower: a dated reel with a manifest mapping clip → event time,
  position, confidence.

## Constraints discovered from the codebase

- Clips are encoded by `src/meteortrack/detector/metdet_adapter.py::_encode_clip`:
  H.264 (libx264, veryfast, crf 23, yuv420p) with mp4v fallback; resolution depends
  on the run's clip-quality tier (Low = runtime ~960-wide, 2K/4K = source capped).
  Different tiers/dates can therefore differ in resolution → not always concat-safe.
- Clip filenames embed the source-video timestamp (`t00h03m53s800ms-<id>.mp4`),
  giving a stable chronological order without parsing events.
- No ffmpeg CLI guarantee: dependency checks only *warn* about missing FFmpeg; the
  pipeline must work with Python-only tooling (PyAV is already a hard dependency).
- History layout: `data/history/<YYYY-MM-DD>/<run>/clips/*.mp4` + per-run `events.jsonl`.

## Decisions (Elephant, pending Goldfish + owner approval)

1. **Entry point:** per-date "Export highlights" button in each date section of the
   Events/history card (the date is the natural unit for a shower night).
2. **Output:** stitched MP4 via PyAV **packet remux** (no re-encode) when every clip
   shares codec/size/fps/timebase; otherwise a **zip bundle** (clips + manifest.json +
   README.txt). Never silently re-encode (costs minutes on long nights).
3. **Location:** `data/history/<date>/highlights-<UTCstamp>.mp4|.zip`; served back to
   the dashboard through a contained route so the owner can play/verify in-browser.
4. **Ordering:** filename timestamp order (stable, matches what the user watched).
5. **Failure mode:** zero clips for the date → clear message, nothing written.

## Out of scope (this cycle)

- Cross-date reels, background/queued exports, re-encode normalization, cloud upload.