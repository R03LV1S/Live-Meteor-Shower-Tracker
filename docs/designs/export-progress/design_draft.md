# Design draft — Export progress feedback (EGM cycle #3)

Status: implemented (channel chosen by principal-architect consultation §9;
Goldfish critic review folded in §10). Owner approval delegated per standing
instruction.

## 1. Goal

A big-night export (100–300 clips, 1–5 min) shows live `done/total` progress
and a firm finish signal, instead of a static "Exporting..." that users fear
is hung. No job queue, no new dependencies.

## 2. Channel decision (principal-architect consultation)

**Polling with a per-date in-process registry** — chosen over extending the
closed `WSEnvelope.type` Literal with "export_progress". Rationale: zero
churn to the shared WS contract and every client handler; the dashboard
already polls on a 5 s cadence, so a 1 s poll for the one in-flight date is
free; and an in-memory registry degrades honestly across a server restart
(GET → `idle` → button resets) whereas WS push would leave a stuck label
forever. Rejected: WS push (contract churn, stuck-state on restart),
elapsed-only UI (doesn't answer "how much longer").

## 3. API contract

- `POST /api/highlights/export` — request unchanged `{"date": "YYYY-MM-DD"}`.
  Validation stays synchronous and honest: invalid date / no clips / cap
  exceeded / busy → **400** (before anything spawns). On success the export
  is spawned in a daemon thread and the route returns
  **`202 {"started": true, "date": ..., "total": N}`**.
- `GET /api/highlights/export/progress/{date}` →
  `{"date", "state": "idle"|"running"|"done"|"failed", "done": int,
  "total": int, "result"?: <the old 200 body>, "error"?: str}`.
  - `idle`: never started in this process, or server restarted mid-export.
  - terminal states persist in memory until the next export for that date,
    so the dashboard can show the final outcome after polling stops.
- Registry lives on `app.state` (per-app instance; no cross-test leaks).
- The module gate in `highlights.py` is held from the 202 until the thread
  finishes, so "started" never lies about a queued job; a lost race on a
  second concurrent POST fails honestly via the 400 busy path.

## 4. Core logic (`highlights.py` refactor)

Split the monolith into two phases so the route can validate synchronously:

- `prepare_export(data_dir, date) -> dict` — date validation, **gate
  acquire**, event index, clip gather, orphan filter, cap check. Raises
  `ValueError` for every 400 case. Returns a context dict (paths, clips,
  idx, orphans).
- `run_export(ctx, on_progress=None) -> dict` — probe, stitch/re-encode,
  verify, zip fallback; **releases the gate in `finally`**. `on_progress
  (done, total)` fires after each clip in the re-encode loop and the zip
  loop; callback exceptions are swallowed (a broken reporter must not kill
  an export).
- `export_highlights(data_dir, date, on_progress=None)` — thin
  prepare+run wrapper; existing sync callers (tests, smoke script) unchanged.

## 5. Route wiring (`app.py`)

- POST: validate+prepare in `asyncio.to_thread` (the O(history) scan stays
  off the event loop); on ValueError → 400 as today; else register
  `{"state":"running","done":0,"total":ctx.total}` and spawn the worker
  thread that calls `run_export` with a registry-updating `on_progress`,
  setting `done`/`failed` + `result`/`error` at the end.
- GET progress: registry read under its lock; unknown date → `idle`.
- Both routes stay after the `overlay_only` guard (404 in overlay-only mode,
  as cycle #1).

## 6. UI (`index.html` + i18n)

- `exportHighlights(date)`: POST → on 202 start a 1 s `setInterval` poll;
  `renderEvents` shows **`Exporting {done}/{total}…`** (new i18n key
  `events.exportingProgress` × 7 languages) while running; on `done` →
  success toast + persistent link + stop polling; on `failed` → error toast
  (server `error` text) + stop polling; on `idle` (server restarted) →
  silent reset.
- Per-date interval handles in a `exportTimers` Map; every terminal path
  clears its timer (no leaks across re-renders or dates).
- Double-click: `busyExports` still disables the button; a lost client-side
  race is answered by the server 400.

## 7. Tests

- `tests/test_highlights.py`: sync `export_highlights` unchanged (existing
  suite); new — `on_progress` monotonic and total-correct on the video path;
  callback exception does not abort; `prepare_export` raises for bad date /
  no clips / cap.
- API: POST → 202 with `total`; poll GET until `done`; result matches the
  old body; serve route still works; busy → 400 (patched slow export);
  progress for unknown date → `idle`; fresh app instance → `idle`
  (restart semantics).
- i18n: new key covered by the existing parity + JS-literal gates.

## 8. Risks / mitigations

- Gate leak if the worker thread never runs (start() failure): route wraps
  thread spawn; on failure it calls the gate release path immediately.
- Registry growth: one entry per exported date per process — bounded by
  shower-night count; terminal entries overwritten on re-export.
- Poll stampede: one interval per in-flight date, cleared on terminal state.
- Honest ceiling: per-clip granularity (no frame-accurate %); verify phase
  shows `done==total` until the terminal flip — accepted by design.

## 9. Deviations from the architect brief (SME notes)

- The architect suggested the route check registry-running first and 400
  before spawning; implemented stronger: the **module gate itself** is
  acquired inside `prepare_export` (synchronously), so the 202 can never be
  returned for a job that isn't actually held — the registry check would
  still allow a same-millisecond double-POST to lie.
- Registry on `app.state` rather than module-level (TestClient isolation).

## 10. Post-Goldfish decisions log (fresh-context critic review; SME triage)

All findings adopted:

1. **Import/logger BLOCKINGs** (`Callable`, `logger` for the swallow-branch):
   fixed before review completed (concurrent implementation); regression
   covered by the full suite importing the module.
2. **Route shadowing (BLOCKING):** the progress route is registered BEFORE
   `{date}/{filename}` with an explicit comment; regression test
   `test_progress_route_not_shadowed_by_file_route` polls it while the file
   route exists. Invalid date on progress → 404 (consistent with the file
   route, diverging from the reviewer's 400 suggestion for feature-local
   consistency).
3. **Gate/registry clobber race (HIGH):** `run_export` releases the gate
   *before* the worker wrapper writes its terminal state, so a newer export
   for the same date could register `running` in between and be clobbered by
   the stale worker. Fixed with a **per-run token**: every registry entry
   carries `_token`; all writers (progress + terminal) compare-and-set on
   it. Tokens are stripped from GET responses.
4. **Worker exception scope (HIGH):** wrapper uses `except Exception` — any
   failure (not just ValueError) surfaces as `failed` with the message; test
   `test_api_failed_state_surfaces_error` (patched OSError).
5. **Spawn-failure path (HIGH):** gate released via `abort_export()` AND the
   registry entry removed; `abort_export` logs a warning if called without
   holding the gate and its docstring scopes it to the spawn-except branch.
6. **Total denominator flip (MED):** callback `(done, total)` is
   authoritative; terminal writes preserve the last progress values instead
   of overwriting with the prepare-phase total.
7. **UI re-render storm (MED):** the 1 s poll never calls `renderEvents`; it
   writes the `exportProgress` map and touches only the button's text/disabled
   state via `button[data-export-date]`. `renderEvents` runs once at terminal
   state to place the persistent link.
8. **busyExports lifecycle (MED):** the date stays in `busyExports` from
   click until a terminal poll state; `stopExportPoll` clears timer + busy +
   progress + fail counters atomically; clear-date stops the poll too.
9. **Transport failures (MED):** 3 consecutive poll failures (fetch rejection
   or missing/unknown `state`) stop polling with an error toast.
10. **Cross-test gate leak (HIGH):** workers are exposed on
    `app.state.export_workers` so tests join deterministically; the busy test
    joins before asserting.
11. **Zip-path progress (MED):** `_notify` fires per clip in the zip loop too
    (vanished clips still advance the counter).
12. Tests rewritten for the 202 contract (roundtrip + containment), plus six
    new: route shadowing, overlay-only 404, progress monotonic + exception
    safety, prepare-failure gate-leak, busy 400 with drain, failed-state
    surfacing. Smoke script extended with the 202 → poll → done flow.

## 11. Adversarial-review fixes (final gate)

Verdict: **no BLOCKING**; the gate/token protocol was verified race-clean
(no double-202 window — zero awaits between prepare and the registry write;
worker captures verified; spawn-failure cleanup verified). All adopted:

- **#1 HIGH (progress regression):** stitch→zip fallback restarted `done` at
  1 after the video path reached N → high-water clamp in `on_progress`
  (`done = max(done, reported)`); zip-loop semantics documented (a clip is
  "processed" when attempted; the result's `clips` field reports what was
  actually bundled).
- **#2 HIGH (test gate leak):** the failed-state test's mock replaced
  `run_export` (bypassing its gate-releasing finally) → mock now releases the
  gate in its own finally; CAS test does the same.
- **#3 MED (OpenAPI):** POST documents `202` with a poll-pointer description.
- **#4 MED (worker list growth):** workers prune themselves from
  `app.state.export_workers` in their finally; tests snapshot the list
  before joining.
- **#5 LOW (double terminal toast):** concurrent immediate+interval polls are
  guarded — only the poll that still sees the date busy acts on a terminal
  state.
- **#6 LOW (stuck-running escape):** 10 minutes without counter movement →
  polling stops, button re-enables, localized toast `toast.exportStalled`
  (× 7 languages). The server remains authoritative; a retry reports the
  truth (busy or fresh start).
- **#7 LOW (stale registry after clear):** `DELETE /api/history/date/{date}`
  now pops the registry entry under its lock → progress reports `idle`.
- **#8 LOW (smoke gap):** smoke verifies the API-exported artifact exists on
  disk AND serves via the route. Bonus: the smoke script itself hit a real
  UTC-midnight edge (events dated yesterday, folder dated today) — the
  export correctly refused; the script now anchors simulated events to noon
  of the export date.
- **#9 LOW (untested invariant):** dedicated CAS regression test — a stale
  worker's terminal write is provably skipped when a newer export for the
  same date registered in between (`test_token_cas_stale_worker_cannot_clobber_newer_export`).
- **#10 LOW (total drift):** 202-body total documented as the prepared count;
  the registry/progress total (post-probe) is authoritative once ticks fire.
- **#11 NIT:** registry entries persist per date by design (bounded by
  shower-night count; local app).

Final gates: uv lock --check ✓ · ruff ✓ · 150 pytest ✓ · dashboard JS ✓ ·
smoke 21 checks ✓.