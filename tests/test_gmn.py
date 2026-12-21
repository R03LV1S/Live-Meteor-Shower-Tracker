from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from meteortrack.gmn import build_bundle, detection_index

RECORDS = [
    {
        "event_id": "e1",
        "occurred_at_utc": "2026-12-21T22:31:01Z",
        "confidence": 0.9,
        "raw": {
            "start_frame": 10,
            "end_frame": 20,
            "video_size": [1920, 1080],
            "physics": {
                "duration_s": 0.4,
                "length_px": 120.0,
                "speed_px_s": 300.0,
                "angle_deg": 45.0,
                "relative_magnitude": -1.2,
            },
        },
        "bbox_or_line": [[100, 100], [200, 200]],
    }
]


def test_detection_index() -> None:
    txt = detection_index(RECORDS, station="US0001", date="2026-12-21")
    assert "# Station: US0001" in txt
    assert "# Date (UTC): 2026-12-21" in txt
    assert "# Beginning of meteor 1" in txt
    assert "# End of meteor 1" in txt
    assert "e1" in txt
    assert " 11 0.900 " in txt  # 11 frames, confidence 0.9


def test_build_bundle(tmp_path: Path) -> None:
    run = tmp_path / "history" / "2026-12-21" / "run1"
    (run / "fits").mkdir(parents=True)
    (run / "fits" / "a.fits").write_bytes(b"fits")
    (run / "manifest.json").write_text("{}", encoding="utf-8")
    (run / "events.jsonl").write_text(json.dumps(RECORDS[0]) + "\n", encoding="utf-8")

    blob = build_bundle(tmp_path, "2026-12-21", "US0001")
    zf = zipfile.ZipFile(io.BytesIO(blob))
    names = zf.namelist()
    assert "FTPdetectinfo_US0001_2026-12-21.txt" in names
    assert "fits/run1/a.fits" in names
    assert "manifests/run1.json" in names
    assert "README.txt" in names
    assert "e1" in zf.read("FTPdetectinfo_US0001_2026-12-21.txt").decode("utf-8")


def test_gmn_route(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from meteortrack.server.app import create_app

    app = create_app(data_dir=tmp_path / "d", snapshots_dir=tmp_path / "s")
    client = TestClient(app, headers={"Host": "127.0.0.1"})
    r = client.get("/api/export/gmn/2026-12-21")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/zip"
    assert client.get("/api/export/gmn/nope").status_code == 400
