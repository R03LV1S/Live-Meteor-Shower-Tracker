# Concepts brief — Export progress feedback (EGM cycle #3)

## Problem

`POST /api/highlights/export` is synchronous: the dashboard button shows a
static "Exporting..." state for the whole run. For a big shower night
(100–300 clips at 2K/4K tiers) the decode+re-encode concat takes 1–5 minutes.
A non-technical user cannot distinguish "working" from "hung" — the exact
anxiety the cycle-2 watchdog was built to eliminate, now on the export path.

Verified current behavior:
- `app.py` export route: `await asyncio.to_thread(export_highlights, ...)` —
  no intermediate feedback possible.
- `highlights.py::_export_locked`: probes every clip (fast), then stitches
  clip-by-clip (the slow phase), then verifies by decoding the output (slow
  again). Natural progress units: clips done / clips total; verify phase =
  "finalizing".
- A global one-at-a-time gate already rejects concurrent exports.

## Users / jobs-to-be-done

- Streamer after a big night: "is it still working? how much longer?" — wants
  visible progress and a firm finish signal.
- Nobody: this must not turn a 30-line feature into a job queue.

## Design space (Elephant)

(a) WebSocket push — extend the closed `WSEnvelope.type` contract with
    "export_progress"; broadcast from the export thread via the existing
    `WSBroadcaster.schedule`. Best UX latency; touches the shared WS contract
    and every client's message handler.
(b) Polling — POST returns immediately; export runs in a background thread
    with a small per-date progress registry; dashboard polls
    `GET /api/highlights/export/progress/{date}` every ~1 s while busy.
    No contract churn; ~1 s latency is irrelevant here.
(c) Elapsed-time-only UI — cheapest, but doesn't answer "how much longer".

Decision delegated to the principal-architect consultation (mandatory gate:
API/schema contract change), with implementation following the winner.

## Constraints

- No new dependencies; single-process FastAPI on 127.0.0.1.
- Server restart mid-export: no resume, no phantom "running" states surviving
  a restart (registry is in-process; clients must tolerate "unknown" state).
- Double-click / re-entry: existing global gate semantics preserved (clear
  error), progress endpoint must not itself become a load source.
- i18n: any new user-facing string needs all 7 languages + the parity gate.
- Tests via fastapi TestClient + fake export functions; no real 5-minute
  encodes in CI.

## Out of scope

- Queued/multi-date exports, cancellation of a running export, upload.
- Progress for snapshot stacking or detection (detection already streams live).