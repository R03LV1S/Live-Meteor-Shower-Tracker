from __future__ import annotations

import json
from pathlib import Path

from meteortrack import __version__
from meteortrack.contracts import StreamConfig
from meteortrack.manifest import build_manifest, write_manifest


def test_manifest_fields_and_redaction(tmp_path: Path) -> None:
    cfg = StreamConfig(
        source_type="network",
        source="rtsp://user:secret@camera.local/stream?token=abc",
        confidence_threshold=0.4,
    )
    mask = tmp_path / "mask.png"
    mask.write_bytes(b"fake-png")
    m = build_manifest(
        run_id="r1",
        date="2026-12-21",
        config=cfg,
        provider={"requested": "default", "selected": "cpu"},
        mask_path=mask,
        repo_root=tmp_path,
        shower={"code": "GEM", "name": "Geminids", "zhr": 150},
        camera={"focal_length_mm": 50.0, "sensor_width_mm": 36.0},
    )
    assert m["app"]["version"] == __version__
    assert m["run"] == {"id": "r1", "date": "2026-12-21"}
    assert "secret" not in m["source"]["url"]
    assert "token=abc" not in m["source"]["url"]
    assert m["settings"]["confidence_threshold"] == 0.4
    assert m["mask"]["present"] is True
    assert len(m["mask"]["sha256"]) == 64
    assert m["detector"]["metdetpy_commit"] is None  # no vendor checkout here
    assert m["shower"]["code"] == "GEM"
    assert m["camera"]["focal_length_mm"] == 50.0

    path = write_manifest(tmp_path / "history" / "2026-12-21" / "r1", m)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["schema_version"] == 1


def test_stream_start_writes_a_manifest(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from meteortrack.server.app import create_app

    class FakeSupervisor:
        snapshots_dir = ""
        clips_dir = ""

        def start(self, config: StreamConfig) -> None:
            self.config = config

        def stop(self) -> None:
            pass

        def status(self) -> dict:
            return {"running": False, "config": None}

    app = create_app(
        data_dir=tmp_path / "d",
        snapshots_dir=tmp_path / "s",
        supervisor=FakeSupervisor(),
    )
    client = TestClient(app, headers={"Host": "127.0.0.1"})
    r = client.post(
        "/api/stream/start",
        json={"source_type": "file", "source": "C:/videos/meteor.mp4"},
    )
    assert r.status_code == 200
    manifests = list((tmp_path / "d" / "history").glob("*/*/manifest.json"))
    assert len(manifests) == 1
    data = json.loads(manifests[0].read_text(encoding="utf-8"))
    assert data["app"]["version"] == __version__
    assert data["settings"]["live_mode"] is True
