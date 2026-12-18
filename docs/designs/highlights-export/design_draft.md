# Design draft — Highlights Export

Status: implemented (EGM cycle #1; two Goldfish reviews folded in — see §9).
Owner approval delegated per standing instruction ("always perform your
recommendations"). Sections 1–8 below are the original draft; §9 records the
final implemented behavior where it diverges.

## 1. Goal

One click per date turns the night's saved detection clips into a shareable artifact:
a single stitched MP4 when technically safe, otherwise a zip bundle with a manifest.
No video-editor skill required; no re-encode surprise; never writes on empty input.

## 2. User flow

1. Dashboard → Events / history → date section header → **Export highlights**.
2. Confirmation toast reports result: stitched video (clip count) or zip bundle,
   with an in-dashboard link to open/verify the artifact.
3. Zero clips for that date → error toast, nothing written.

## 3. API (superseded by §9/§10 — implemented contract below)

- `POST /api/highlights/export` body `{"date": "YYYY-MM-DD"}` →
  `{"ok": true, "kind": "video"|"zip", "name": "<artifact filename>",
  "clips": n, "skipped": n, "orphans": n, "note"?: "..."}`; 400 with detail when
  date invalid, no clips exist, cap exceeded, or another export is running.
  Runs off the event loop (`asyncio.to_thread`). No absolute paths are returned.
- `GET /api/highlights/export/{date}/{filename}` → serves the artifact from
  `data/history/<date>/` only; strict filename allowlist (`highlights-` prefix,
  no `.part.`, no Windows reserved stems), resolve+containment; registered after
  the `overlay_only` guard (404 in overlay-only mode).

## 4. Core logic (new module `src/meteortrack/highlights.py`)

`export_highlights(data_dir: Path, date: str) -> dict`

1. Validate date format `YYYY-MM-DD`; resolve `data_dir/history/<date>`; must exist.
2. Gather clips: `history/<date>/*/clips/*.mp4`, sorted by filename (embedded
   timestamp order). Empty → raise ValueError("no clips for date").
3. Probe each clip with PyAV: `codec_name`, `width`, `height`, `avg_frame_rate`,
   `time_base` of the first video stream.
4. If all probes identical → **remux concat**: open output with PyAV, copy codec
   context parameters from the first clip, append packets of every clip in order
   (no decode, no re-encode). Write
   `history/<date>/highlights-<UTC YYYYmmdd-HHMMSS>.mp4`.
5. Else → **zip bundle**: same timestamp stem, `.zip`, containing all clips plus
   `manifest.json` (per clip: file, occurred_at_utc, t_ms, confidence, source
   redacted, probe params) and `README.txt` (why a bundle, how to use it).
6. Return dict as in §3. Any PyAV failure on remux → fall back to bundle and record
   `note` in the result (never fail the user's click because of a codec surprise).

## 5. UI

- Date-section header gains an **Export highlights** button (i18n keys added for all
  seven languages). On success: toast + a persistent link line under the date header
  ("Open export") pointing at the serve route.
- No new top-level card; keeps the dashboard's density intentional.

## 6. Tests

- `tests/test_highlights.py`:
  - two synthetic same-parameter MP4s → video kind, frame count = sum, playable via av
  - mismatched sizes → zip kind, zip contains both clips + manifest.json + README.txt
  - empty date dir → ValueError
  - serve-route containment (zip traversal filename rejected)

## 7. Docs

- README: one how-to step under Part 3/4 ("Export highlights per date").
- `docs/designs/SITEMAP.md` + `PROJECT_CONTEXT.md` state lines updated.

## 8. Risks / mitigations

- Remux with mismatched timebase despite identical params → validate by opening the
  output and counting packets; on anomaly fall back to zip with note.
- Very many clips (memory) → packet streaming keeps memory O(1) per packet.
- Windows path length in zips → use relative arcnames inside the zip.

## 9. Post-Goldfish decisions log (SME triage; implemented)

Two fresh-context Goldfish reviews returned 12 + 23 findings. Changes adopted:

1. **Stitch pipeline is now three-tier**: packet remux (identical probes) →
   re-encode concat to the first clip's params (mixed tiers/sizes, or remux
   failure) → zip bundle (only if both fail). Rationale: PyAV 15–18 has no
   `add_stream(template=...)`, and one mp4v-fallback clip would otherwise
   downgrade a whole night to a zip.
2. **Remux timestamp handling** (BLOCKING finding): pts *and* dts rescaled
   separately, per-clip DTS shifted ≥ 0 (B-frame lead-in), cumulative output
   offset per clip; output verified by demux before success.
3. **Event-date matching, not folder-date**: clips are attributed by the
   event's `occurred_at_utc` date (the dashboard's section key), fixing the
   UTC-midnight split-brain between run-folder date and event date.
4. **Orphan policy**: clips whose event was deleted/cleared are never
   re-exported; counted as `orphans` in the API result for transparency.
5. **Atomic writes**: artifacts written to `*.part.mp4` / `*.part.zip` then
   `os.replace`; partial files never served. Zip uses `ZIP_STORED` for clips
   (H.264 is incompressible; deflate wasted minutes of CPU).
6. **Serve route** (`GET /api/highlights/export/{date}/{filename}`): strict
   charset allowlist + Windows reserved-device-name rejection + resolve/
   containment; registered after the `overlay_only` guard (404 there, tested).
   API returns `name` only — no absolute-path leak.
7. **Concurrency**: per-date in-flight lock (400 on re-entry) + UI busy state;
   export link persisted in client state across table re-renders.
8. **Retention**: newest 5 artifacts per date (mtime-sorted prune), mirroring
   the snapshot-retention precedent.
9. **i18n gate hardened**: full key parity (not just placeholders) and JS
   `t('...')` literal scan added to `tests/test_i18n.py`; 7 new keys × 7 langs.
10. **Manifest defense-in-depth**: `redact_url()` applied at export time even
    if stored records predate redaction.
11. Dropped `path` from API contract; date validated via `strptime` (rejects
    `2026-02-30`, trailing newlines); tests avoid symlinks (Windows-safe) and
    generate fixtures with libx264 via PyAV only (no ffmpeg CLI assumption).

Deferred (documented, not implemented): cross-date reels, queued/background
exports with progress, upload. Export while a run is live is tolerated
(vanished/unreadable clips are skipped and reported in `skipped`).

## 10. Security-audit fixes (post-implementation gate)

- **H1 (manifest privacy):** share artifacts use `_redact_for_share` — only
  `scheme://host[:port]` survives; local paths, `file://` tokens, schemeless
  credentials, and query tokens all become `<redacted>`. `redact_url` (which
  passes non-URLs through for local display) is no longer used in the manifest.
- **M2 (`.part.mp4` servability):** `_safe_export_name` now requires the
  `highlights-` prefix and rejects any `.part.` segment; in-flight temps and
  dotfiles can never be served.
- **M1 (partial):** a single global export gate serializes all exports
  (protects the detector worker's CPU); `_MAX_CLIPS_PER_EXPORT = 1000`
  runaway cap with a clear error. Size/time budgets remain deferred (local-only,
  127.0.0.1, owner-triggered).
- **L1:** per-date lock dict replaced by the global gate — no growth.
- **L2:** zip arcnames deduplicated across same-named clips from different runs.
- **L3:** `highlights-` prefix requirement also rejects empty/dotfile stems.
- New tests: share-redaction matrix, `.part.mp4` 400, manifest arcname match.

## 11. Adversarial-review fixes (final gate)

- **BLOCKING (remux):** packet-remux concat **removed entirely**. Empirical
  evidence (independent reproduction): on PyAV 18.1 + Windows mp4 muxer +
  B-frame h264 clips, the documented remux pattern aborts with EINVAL at the
  first mux, and the manual pts/dts-rewrite variant produces files that demux
  but fail `avcodec_send_packet` (size-1 packets, no keyframe flags, 0
  decodable frames). The stitch path is now re-encode concat **only**, and
  `_verify_output` **decodes** the artifact with an exact expected-frame count
  before declaring success (the old packet-count check passed corrupt output).
  Stitch tests now assert decoded frame count.
- **#2 (i18n gate):** JS scan matches `t('key'` as first argument (var-args
  calls) plus any quoted literal in an existing i18n namespace (catches
  variable-passed keys like the toast kindKey ternary).
- **#3:** global gate acquired before the O(history) event scan.
- **#4:** `_unique_path` extends to 1000 slots then a microsecond-stamped
  guaranteed-unique name (raises instead of silently overwriting); prune no
  longer takes a dead `keep_name` and survives a vanished directory.
- **#5:** `DELETE /api/history/date/{date}` now also removes that date's
  `highlights-*` artifacts; UI link always points at the newest export, which
  retention can never prune (newest-mtime).
- **#6:** video-path `_atomic_replace` wrapped so `.part.mp4` can never leak
  on failure (finally-unlink; no-op after successful replace).
- **#13:** zip-build failures degrade to a clean 400 (`ValueError`), never a 500.
- **Accepted/documented (no code change):** #8 8-char event-prefix collisions
  are last-wins (clip filenames only expose 8 chars; probability negligible at
  this scale, and a misattributed clip still exports); #9 `orphans` counts only
  the requested date's folder; #10 mtime ties resolve by name (fresh artifact
  always has newest mtime); #12 folded into the remux removal.