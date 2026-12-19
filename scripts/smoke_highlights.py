"""Smoke test: highlights export against a realistic simulated night.

Builds a full history tree using ONLY production code paths:
- EventStore.begin_run/add_event  -> real events.jsonl format, redaction, dedup
- metdet_adapter._clip_name_for   -> real clip filename scheme
- metdet_adapter._encode_clip     -> real encoder (libx264 veryfast crf23 yuv420p)
Then runs export_highlights + the FastAPI serve route end-to-end and verifies
the artifact decodes fully (frame-exact), serving works, and cleanup semantics hold.

Usage: uv run python scripts/smoke_highlights.py
Exit code 0 = all checks passed.
"""

from __future__ import annotations

import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import av  # noqa: E402

from meteortrack.contracts import MeteorEvent  # noqa: E402
from meteortrack.detector.metdet_adapter import _clip_name_for, _encode_clip  # noqa: E402
from meteortrack.events.store import EventStore  # noqa: E402
from meteortrack.highlights import export_highlights  # noqa: E402

FAILURES: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    status = "PASS" if ok else "FAIL"
    print(f"[{status}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        FAILURES.append(name)


def make_frames(n: int, w: int, h: int, fps: float) -> list[tuple[int, np.ndarray]]:
    """Synthetic 'meteor streak' frames: dark sky + moving bright line."""
    rng = np.random.default_rng(42)
    frames = []
    for i in range(n):
        img = (rng.random((h, w, 3)) * 12).astype(np.uint8)  # dark noisy sky
        # diagonal streak that grows across the clip
        x0, y0 = int(w * 0.2), int(h * 0.3)
        x1 = x0 + int(w * 0.5 * (i + 1) / n)
        y1 = y0 + int(h * 0.3 * (i + 1) / n)
        cv_steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        for s in range(cv_steps + 1):
            x = x0 + (x1 - x0) * s // cv_steps
            y = y0 + (y1 - y0) * s // cv_steps
            img[y, x] = (240, 240, 255)
            if x + 1 < w:
                img[y, x + 1] = (180, 180, 200)
        frames.append((i, img))
    return frames


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="lmst-smoke-"))
    data_dir = tmp / "data"
    store = EventStore(data_dir=data_dir, snapshots_dir=tmp / "snaps")

    # --- Simulate a real run: Geminids-style stream, Low clip tier (640x360), 25 fps
    date = datetime.now(UTC).strftime("%Y-%m-%d")
    store.begin_run()
    clips_dir = store.current_clips_dir()
    clips_dir.mkdir(parents=True, exist_ok=True)
    fps = 25.0
    w, h = 640, 360
    n_detections = 4
    # Anchor simulated events to NOON of the export date, not wall-clock now:
    # running this near UTC midnight would otherwise put events on the previous
    # day while the history folder is dated today, and the (correct) event-date
    # attribution would find nothing to export.
    t0 = (
        datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=UTC) + timedelta(hours=11)
    ).replace(microsecond=0)
    events = []
    for i in range(n_detections):
        eid = str(uuid.uuid4())
        t_ms = 3_600_000 + i * 45_000 + 137  # spread over an hour, odd ms values
        ev = MeteorEvent(
            event_id=eid,
            occurred_at_utc=t0 + timedelta(seconds=i * 45),
            t_ms=t_ms,
            frame_index=1000 + i * 1123,
            confidence=0.72 + 0.05 * i,
            bbox_or_line=[100 + i, 50, 300, 200],
            track_id=f"trk-{i}",
            source="https://user:SECRET@edge.example/geminids?token=abc123",
            status="detected",
            category="METEOR",
        )
        stored, accepted = store.add_event(ev)
        frames = make_frames(50, w, h, fps)  # ~2 s clip (1 s pre + 1 s post)
        clip_name = _clip_name_for(stored.model_dump(mode="json"))
        out_path = clips_dir / clip_name
        ok = _encode_clip(frames, out_path, fps)
        if not (ok and out_path.is_file() and out_path.stat().st_size > 0):
            check(f"clip {i} encoded", False, "encoder produced nothing")
            return 1
        events.append((stored, clip_name, len(frames)))

    check("events persisted via real EventStore", store.list_events(limit=50).__len__() >= n_detections)
    import re as _re

    check(
        "clip filenames use real scheme",
        all(_re.fullmatch(r"t\d{2}h\d{2}m\d{2}s\d{3}ms-[0-9a-f]{8}\.mp4", name) for _, name, _ in events),
        events[0][1],
    )

    # --- Export
    t_start = time.monotonic()
    result = export_highlights(data_dir, date)
    elapsed = time.monotonic() - t_start
    check("export ok", result.get("ok") is True, str(result))
    check("export kind is video", result.get("kind") == "video")
    check("all clips included", result.get("clips") == n_detections, f"clips={result.get('clips')}")
    check("no orphans", result.get("orphans") == 0)

    artifact = data_dir / "history" / date / result["name"]
    check("artifact exists", artifact.is_file(), f"{artifact.stat().st_size if artifact.is_file() else 0} bytes")
    check("no .part leftovers", not list((data_dir / "history" / date).glob("*.part*")))

    # --- Decode verification: exact frame count, h264, sane duration
    expected_frames = sum(n for _, _, n in events)
    with av.open(str(artifact)) as c:
        stream = c.streams.video[0]
        check("artifact codec h264", stream.codec_context.name == "h264")
        decoded = sum(1 for _ in c.decode(video=0))
    check(
        "artifact decodes frame-exact",
        decoded == expected_frames,
        f"decoded={decoded} expected={expected_frames}",
    )
    check("export completed quickly", elapsed < 60, f"{elapsed:.1f}s for {n_detections} clips")

    # --- Serve route through the real app
    from fastapi.testclient import TestClient

    from meteortrack.server.app import create_app

    app = create_app(data_dir=data_dir, snapshots_dir=tmp / "snaps")
    client = TestClient(app, headers={"Host": "127.0.0.1"})
    r = client.get(f"/api/highlights/export/{date}/{result['name']}")
    check("serve route 200", r.status_code == 200, f"status={r.status_code}")
    check("served bytes match artifact", r.status_code == 200 and len(r.content) == artifact.stat().st_size)
    r2 = client.get(f"/api/highlights/export/{date}/highlights-x.part.mp4")
    check(".part unservable", r2.status_code == 400, f"status={r2.status_code}")

    # --- API progress flow (EGM cycle #3): 202 -> poll -> done
    rp = client.post("/api/highlights/export", json={"date": date})
    check("api export 202", rp.status_code == 202, f"status={rp.status_code}")
    if rp.status_code == 202:
        started = rp.json()
        check("202 carries total", started.get("total") == n_detections, str(started))
        state, final = None, {}
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            pr = client.get(f"/api/highlights/export/progress/{date}")
            final = pr.json() if pr.status_code == 200 else {}
            state = final.get("state")
            if state in ("done", "failed"):
                break
            time.sleep(0.1)
        check("progress reaches done", state == "done", f"state={state} final={final}")
        if state == "done":
            res = final.get("result") or {}
            check(
                "api result matches library export",
                res.get("kind") == "video" and res.get("clips") == n_detections,
                str(res)[:120],
            )
            # The API-exported artifact must exist on disk AND be servable (audit #8).
            api_art = data_dir / "history" / date / (res.get("name") or "")
            check("api artifact on disk", res.get("name") and api_art.is_file())
            if res.get("name"):
                rs = client.get(f"/api/highlights/export/{date}/{res['name']}")
                check("api artifact servable", rs.status_code == 200, f"status={rs.status_code}")

    # --- Source redaction survived the full pipeline (event store redacts;
    # export redacts again for share safety)
    with av.open(str(artifact)) as _:
        pass  # artifact readable
    events_file = next((data_dir / "history" / date).glob("*/events.jsonl"))
    content = events_file.read_text(encoding="utf-8")
    check("stream token redacted in events.jsonl", "SECRET" not in content and "token=abc123" not in content)

    artifact_size = artifact.stat().st_size

    # --- Clear-date removes artifacts (adversarial #5)
    r3 = client.delete(f"/api/history/date/{date}")
    check("clear-date 200", r3.status_code == 200)
    check(
        "clear-date removed artifact",
        not list((data_dir / "history" / date).glob("highlights-*")) if (data_dir / "history" / date).is_dir() else True,
    )
    r4 = client.post("/api/highlights/export", json={"date": date})
    check("re-export after clear -> clean 400", r4.status_code == 400, r4.json().get("detail", "")[:80])

    print()
    if FAILURES:
        print(f"SMOKE FAILED: {len(FAILURES)} check(s): {FAILURES}")
        return 1
    print(f"SMOKE PASSED — {n_detections} real-path clips -> {result['name']} "
          f"({artifact_size} bytes, {expected_frames} frames, {elapsed:.1f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())