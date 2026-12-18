# Design draft — Long-run watchdog (EGM cycle #2)

Status: implemented (two Goldfish reviews folded in — see §9 decisions log).
Owner approval delegated per standing instruction. Sections 1–8 are the
original draft; §9 records where the implementation diverges.

## 1. Goal

An unattended shower night must never freeze silently, must not hammer a dead
source forever, and must explain itself when it restarts.

## 2. Worker heartbeat (`metdet_adapter.py::worker_main`)

- In the main detect loop, at most once per 5 s wall clock:
  `_qput({"type": "heartbeat", "frame_index": int(i)}, timeout=0.05)`.
- Also once immediately after the STREAMING status is emitted (so the
  supervisor's activity clock starts at first light, not at model load).
- `_qput` semantics unchanged (never blocks the loop; drop on full queue).
- Heartbeat items are consumed by `StreamSupervisor._handle_worker_item`
  (no-op branch; they exist to keep the activity clock alive).

## 3. Supervisor stall watchdog (`supervisor.py`)

- New constructor kwargs (defaults production-safe, tests inject small):
  `worker_stall_s: float = 120.0`, `crash_streak_limit: int = 5`,
  `fast_fail_s: float = 60.0`.
- `self._last_activity: float` updated (monotonic) whenever `poll()` returns
  ≥1 item, and reset when `mark_streaming()` happens.
- Inner streaming loop: if `adapter.is_running()` and
  `now - _last_activity > worker_stall_s`:
  - emit DEGRADED with `last_error = f"detection worker unresponsive for {int(worker_stall_s)}s (no heartbeat); restarting"`,
  - `adapter.stop()`, drain-fallthrough to the existing reconnect path
    (backoff applies; a hung-worker restart counts as a crash attempt).

## 4. Crash-loop breaker (`supervisor.py`)

- Track `self._stream_started_at` when the adapter starts; on worker death or
  stall-restart, if `(now - _stream_started_at) < fast_fail_s` then
  `self._fast_fails += 1` else `self._fast_fails = 0`.
- If `self._fast_fails >= crash_streak_limit`: stop retrying —
  `_emit_state(run_id, "STOPPED", {"reason": "crash_loop"})` and set
  `last_error = "detection worker crashed N times in a row within Xs — stopped
  to protect your machine. Check the source URL/weights or provider, then press
  Start again."` and return from `_run`.
- `_fast_fails` resets on any successful stream lasting ≥ fast_fail_s
  (the else-branch above) and on every `start()`.

## 5. Exit-code surfacing

- `DetectorAdapter.exitcode() -> int | None`: returns
  `self._proc.exitcode` if a process object exists (alive or dead), else None.
  `stop()` keeps the last proc object in `self._last_proc` for post-mortem.
- Supervisor's worker-exit branch appends `(exit code {code})` to the error
  string when available; positive codes and negative (signal) values are both
  reported raw.

## 6. States & UI

- No new `ingest_state` values (RESOLVING/OPENING/STREAMING/BACKOFF/STOPPED
  unchanged); crash-loop give-up uses STOPPED + DEGRADED status + last_error.
- Dashboard banner already renders status/last_error; no i18n changes.

## 7. Tests (`tests/test_supervisor_watchdog.py`, fake-adapter idiom)

1. **Stall detected & restarted**: fake adapter `is_running()=True`, `poll()`
   returns [] forever; `worker_stall_s=0.2`, fast backoff → `adapter.starts`
   reaches 2 and a DEGRADED last_error mentions "unresponsive".
2. **Heartbeats prevent stall**: fake adapter emits a heartbeat item every
   poll; runs 1 s with `worker_stall_s=0.5` → exactly 1 start, no restart.
3. **Crash-loop breaker gives up**: adapter dies on first poll every time;
   `crash_streak_limit=3`, `fast_fail_s=10` → supervisor ends STOPPED with
   last_error mentioning "crashed", `adapter.starts == 3` (bounded).
4. **Healthy long stream resets the breaker**: die-once-then-steady adapter →
   after the first crash it streams happily; starts == 2, no give-up.
5. **Exit code in error message**: adapter fake exposes exitcode()=−1073741819;
   supervisor error path includes "exit code".

## 8. Risks / mitigations

- Heartbeat under load: 0.05 s timeout, ≤1 per 5 s — negligible vs detect loop.
- Slow first frame (model load > stall window): activity clock starts at
  mark_streaming + first item; 120 s default covers CPU ORT init.
- False-positive stall during a multi-second clip encode: encode happens
  inside the loop but heartbeats resume right after; 120 s ≫ encode time.
- Breaker too aggressive for flaky streams: 5 fast-fails × <60 s each is
  already pathological; a stream that survives ≥60 s always resets.

## 9. Post-Goldfish decisions log (two fresh-context reviews; SME triage)

Both reviews confirmed the core design and found one BLOCKING arithmetic bug
plus several races. All fixed; changes vs §1–§8 above:

1. **BLOCKING — breaker vs stalls.** Stalls are detected at ~120 s, above the
   60 s `fast_fail_s` gate, so the original uptime rule would reset the
   counter forever (infinite hang→restart→hang loop). **Stall restarts now
   always count** toward `_fast_fails`; the uptime gate applies only to
   non-stall deaths. Regression test:
   `test_repeated_stalls_trip_breaker_despite_long_uptime`.
2. **Stall clock arming.** The clock no longer starts at `adapter.start()`
   (before MetLib import / ORT init / stream probe — a slow healthy worker
   could be killed). `_last_activity` is None until the first worker item;
   before the worker asserts STREAMING, the budget is 3× `worker_stall_s`.
3. **Breaker state is per-run locals.** `_fast_fails`/timing live in the
   `_run` thread by construction — no cross-thread races, no stale
   increments leaking across runs; `start()` no longer resets shared state.
4. **Clean-exit exemption.** Exit code 0 = completion, not a failure (never
   counted, resets the streak). Give-up wording is neutral ("stream kept
   failing — stopped restarting after N consecutive failures") because
   failures may be resolve/spawn errors, not crashes. Spawn/resolve
   exceptions count toward the breaker too.
5. **`is_live` default** derives from `config.source_type` instead of a
   hardcoded True, so file sources get correct completion semantics.
6. **Stale-thread safety.** The `_run` cleanup now stops the adapter only
   when the run is still active (a stale thread can no longer kill the next
   run's worker); `supervisor.stop()` calls `ReconnectSession.stop()` so
   backoff sleeps are interruptible instead of blocking Stop for up to 60 s;
   `start()`/`stop()` are serialized under a lifecycle lock (no
   stop-interleaved-inside-start orphaning).
7. **Adapter thread-safety.** `DetectorAdapter` methods are serialized by an
   RLock (supervisor thread + API thread + stall path share it); `stop()`
   re-joins after `terminate()` so `exitcode()` is meaningful; queue-drain
   corruption is logged, not silent.
8. **Stall path**: shorter join (2 s) + bounded post-stop drain so queued
   detections just before the hang are still delivered.
9. **`note_healthy()` gated on actual worker output** (was unconditional
   every 0.1 s, which kept session backoff artificially fresh).

Accepted/documented (no code change): supervisor-thread hangs are out of
scope (the watchdog runs on that thread; a wedged `on_event` consumer stops
the whole loop — launcher-level concern); stall on a FILE source restarts
the file from frame 0 (no resume state exists) but is now bounded by the
breaker; worker `last_error` strings stay raw English consistent with all
existing server-side diagnostics (future i18n pass may localize them).

## 10. Test results

`tests/test_supervisor_watchdog.py` (6 tests): stall detect+restart,
heartbeats prevent stall, breaker bounds crash loop, breaker trips on
repeated stalls despite long uptime (BLOCKING regression), healthy stream
resets breaker, exit code surfaced. Plus existing
`test_supervisor_reconnect.py` (2) unchanged and passing. Full suite: 143
passed, ruff clean.