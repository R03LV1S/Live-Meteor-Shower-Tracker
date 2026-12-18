# Concepts brief — Long-run watchdog (EGM cycle #2)

## Problem

The tracker is meant to run for entire shower nights unattended. Three failure
modes survive a crash-and-reconnect supervisor today (verified in code):

1. **Silent hang (worst).** `worker_main` emits messages only on events,
   status changes, provider health, and errors (pre-watchdog
   `metdet_adapter.py:691-701, 723, 979, 1057-1062`; zoom-out review
   corrected the in-loop event emit from 975 to 979).
   A hung worker (ONNXRuntime stall, loader deadlock, GPU wedge) keeps
   `is_alive() == True` forever; the supervisor's inner loop
   (`supervisor.py:176-189`) polls empty queues forever and `note_healthy()`
   keeps resetting backoff. The count silently freezes while the banner still
   says STREAMING. The user discovers it after the shower is over.
2. **Infinite crash loop.** A worker that dies on start (bad weights, driver
   fault) reconnects forever: `ReconnectSession.backoff` caps at 60 s but
   never gives up (`session.py:92-110`), and `should_reconnect` always returns
   True for live sources (`session.py:112-120`). The machine hammers the
   source and the user sees only a recurring DEGRADED flash.
3. **Invisible cause.** `proc.exitcode` is never read
   (`metdet_adapter.py:1095-1114`); a segfault (0xC0000005) is indistinguishable
   from a clean EOF in logs and UI.

## Users / jobs-to-be-done

- Non-technical streamer running an 8-hour night: the count must not freeze
  silently, and if recovery is impossible the app must say so plainly.
- Owner debugging at 3 a.m.: logs/UI must say *why* it restarted (exit code,
  stall timeout).

## Design shape (Elephant draft, pending Goldfish)

1. **Worker heartbeat**: every ~5 s of the detect loop, `_qput` a
   `{"type": "heartbeat", "frame_index": i}` (short timeout, never blocks).
2. **Supervisor stall watchdog**: while STREAMING, if no item arrives from the
   worker for `worker_stall_s` (default 120 s), treat as hung: stop the
   adapter, emit a DEGRADED error mentioning the stall, reconnect.
3. **Crash-loop breaker**: if the worker dies < 60 s after start
   `crash_streak_limit` (default 5) times consecutively, give up with a clear
   STOPPED + actionable `last_error` instead of retrying forever.
4. **Exit-code surfacing**: adapter exposes the dead process's `exitcode`;
   supervisor includes it in the reconnect error message.

## Constraints

- No new dependencies; heartbeat uses the existing bounded queue + `_qput`.
- No UI changes required (banner/last_error already surface states); i18n
  untouched unless a new user-facing string is added.
- Tests use the existing fake-adapter idiom (`tests/test_supervisor_reconnect.py`)
  with injected short timeouts; no real worker/ONNX in tests.
- Adapter is injected into `StreamSupervisor` already — watchdog logic must
  live in the supervisor so fakes can exercise it; worker heartbeat is a
  one-line addition in the detect loop (not unit-testable without MetLib;
  covered by review + smoke).

## Out of scope

- Watchdog for the FastAPI server process itself (launcher-level concern).
- Watchdog for the supervisor thread itself: the stall check runs on that
  thread, so a wedged `on_event`/`on_health` consumer (blocking I/O in a
  callback) stops the whole loop with the watchdog included.
- Automatic source switching / provider failover.
- Persisting crash history across restarts.
- File-source stall resume: a stalled file restarts from frame 0 (no resume
  state exists); the crash-loop breaker bounds the retry cost.