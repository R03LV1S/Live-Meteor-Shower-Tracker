from __future__ import annotations

import json
import shutil
from pathlib import Path

from meteortrack.analytics import AnalyticsDB


def _event(
    eid: str,
    ts: str,
    conf: float = 0.9,
    status: str = "detected",
    cls: str = "meteor",
    length: float = 100.0,
    speed: float = 300.0,
) -> dict:
    return {
        "event_id": eid,
        "occurred_at_utc": ts,
        "confidence": conf,
        "status": status,
        "bbox_or_line": [[100, 100], [200, 200]],
        "raw": {
            "video_size": [1920, 1080],
            "physics": {
                "class": cls,
                "length_px": length,
                "duration_s": 0.4,
                "speed_px_s": speed,
            },
        },
    }


def _write_run(
    root: Path, date: str, run: str, events: list[dict], shower: str | None = "GEM"
) -> Path:
    d = root / "history" / date / run
    d.mkdir(parents=True, exist_ok=True)
    (d / "events.jsonl").write_text(
        "".join(json.dumps(e) + "\n" for e in events), encoding="utf-8"
    )
    if shower:
        (d / "manifest.json").write_text(
            json.dumps({"shower": {"code": shower, "name": shower}}), encoding="utf-8"
        )
    return d


def test_analytics_indexes_and_aggregates(tmp_path: Path) -> None:
    _write_run(
        tmp_path,
        "2026-12-20",
        "r1",
        [
            _event("e1", "2026-12-20T22:00:00Z"),
            _event("e2", "2026-12-20T22:30:00Z", conf=0.4, status="rejected", cls="noise"),
        ],
    )
    _write_run(tmp_path, "2026-12-21", "r2", [_event("e3", "2026-12-21T01:00:00Z")], shower="PER")
    s = AnalyticsDB(tmp_path).summary(days=None)
    assert s["totals"]["events"] == 3
    assert s["totals"]["counted"] == 2
    assert s["totals"]["nights"] == 2
    assert s["totals"]["rate_per_night"] == 1.0
    assert {r["name"]: r["n"] for r in s["by_class"]} == {"meteor": 2, "noise": 1}
    assert {r["name"]: r["n"] for r in s["top_showers"]} == {"GEM": 2, "PER": 1}
    assert s["by_hour"]


def test_analytics_incremental_and_prune(tmp_path: Path) -> None:
    run = _write_run(tmp_path, "2026-12-20", "r1", [_event("e1", "2026-12-20T22:00:00Z")])
    db = AnalyticsDB(tmp_path, ttl_s=0)
    assert db.summary(days=None)["totals"]["events"] == 1
    with (run / "events.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(_event("e2", "2026-12-20T23:00:00Z")) + "\n")
    assert db.summary(days=None)["totals"]["events"] == 2
    shutil.rmtree(run)
    assert db.summary(days=None)["totals"]["events"] == 0


def test_analytics_route(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from meteortrack.server.app import create_app

    _write_run(
        tmp_path / "d", "2026-12-20", "r1", [_event("e1", "2026-12-20T22:00:00Z")]
    )
    app = create_app(data_dir=tmp_path / "d", snapshots_dir=tmp_path / "s")
    client = TestClient(app, headers={"Host": "127.0.0.1"})
    r = client.get("/api/analytics/summary?days=0")
    assert r.status_code == 200
    assert r.json()["totals"]["events"] == 1
    r = client.post("/api/analytics/refresh")
    assert r.status_code == 200
    assert r.json()["totals"]["events"] == 1
