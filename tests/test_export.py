from __future__ import annotations

from meteortrack.export import CSV_COLUMNS, events_csv, imo_report, summary_markdown

RECORDS = [
    {
        "event_id": "ev1",
        "occurred_at_utc": "2026-12-21T03:12:45Z",
        "confidence": 0.87,
        "status": "detected",
        "category": "meteor, bright",
        "raw": {
            "video_size": [1920, 1080],
            "physics": {
                "class": "meteor",
                "length_px": 120.0,
                "duration_s": 0.4,
                "speed_px_s": 300.0,
                "angle_deg": 45.0,
                "linearity": 0.9,
                "relative_magnitude": -1.2,
            },
        },
        "bbox_or_line": [[100, 200], [300, 400]],
        "t_ms": 65000,
        "frame_index": 130,
        "snapshot_path": "snap1.png",
        "clip_path": "clip1.mp4",
        "_run": "run1",
        "_decision": "accepted",
    },
    {
        "event_id": "ev2",
        "occurred_at_utc": "2026-12-21T03:42:00Z",
        "confidence": 0.42,
        "status": "rejected",
        "raw": {},
        "bbox_or_line": None,
        "_run": "run1",
        "_decision": "low_confidence",
    },
]


def test_csv_header_and_rows() -> None:
    rows = events_csv(RECORDS).splitlines()
    assert rows[0] == ",".join(CSV_COLUMNS)
    assert len(rows) == len(RECORDS) + 1
    assert '"meteor, bright"' in rows[1]  # csv quoting
    assert "01:05.000" in rows[1]  # video time from t_ms
    assert "B1" in rows[1]  # grid cell from the bbox midpoint
    assert "run1" in rows[1]
    assert "accepted,meteor,120.0,0.4,300.0,45.0,0.9,-1.2" in rows[1]


def test_imo_report_summary() -> None:
    txt = imo_report(
        RECORDS,
        date="2026-12-21",
        version="1.0.0",
        observer="Ada",
        location="Backyard",
        shower="Geminids",
    )
    assert "IMO-STYLE METEOR REPORT" in txt
    assert "Meteors detected: 2" in txt
    assert "Software: Live Meteor Shower Tracker 1.0.0" in txt
    assert "Observer: Ada" in txt
    assert "Location: Backyard" in txt
    assert "Shower: Geminids" in txt
    assert "By status: detected 1, rejected 1" in txt
    assert "By class: meteor 1" in txt
    assert "Mean length: 120.0 px" in txt


def test_imo_report_strips_newlines() -> None:
    txt = imo_report([], date="2026-12-21", version="1.0.0", observer="bad\nname")
    assert "Observer: bad name" in txt


def test_summary_markdown() -> None:
    txt = summary_markdown(
        RECORDS,
        date="2026-12-21",
        version="1.0.0",
        observer={"latitude": 51.5, "longitude": -0.1},
        shower={"name": "Geminids", "code": "GEM", "zhr": 150},
    )
    assert "# Meteor night summary - 2026-12-21" in txt
    assert "**Meteors:** 2" in txt
    assert "| 03:00 | 2 |" in txt
    assert "Geminids" in txt
    assert "Observer: 51.5, -0.1" in txt
    assert "## Confidence distribution" in txt
    assert "## Hot cells" in txt
    assert "## Classification" in txt
    assert "| meteor | 1 |" in txt
    assert "| Length (px) | 120.0 |" in txt


def test_export_routes(tmp_path) -> None:
    from fastapi.testclient import TestClient

    from meteortrack.server.app import create_app

    app = create_app(data_dir=tmp_path / "d", snapshots_dir=tmp_path / "s")
    client = TestClient(app, headers={"Host": "127.0.0.1"})
    r = client.get("/api/export/events.csv?date=2026-12-21")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "event_id" in r.text
    r = client.get("/api/export/imo.txt?date=2026-12-21")
    assert r.status_code == 200
    assert "IMO-STYLE" in r.text
    assert client.get("/api/export/events.csv?date=nope").status_code == 400
    assert client.get("/api/export/imo.txt?date=nope").status_code == 400
    r = client.get("/api/export/summary.md?date=2026-12-21")
    assert r.status_code == 200
    assert "# Meteor night summary" in r.text
    assert client.get("/api/export/summary.md?date=nope").status_code == 400
