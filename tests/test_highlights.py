from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest


def _write_mp4(path: Path, w: int, h: int, frames: int = 10) -> None:
    import av
    import numpy as np

    with av.open(str(path), "w") as container:
        stream = container.add_stream("libx264", rate=25)
        stream.width = w
        stream.height = h
        stream.pix_fmt = "yuv420p"
        for i in range(frames):
            arr = np.full((h, w, 3), (i * 20) % 255, dtype=np.uint8)
            vframe = av.video.frame.VideoFrame.from_ndarray(arr, format="rgb24")
            for packet in stream.encode(vframe):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)


def _packet_count(path: Path) -> int:
    """Count real (pts-bearing) video packets; muxers emit flush placeholders
    with pts=None that carry no data."""
    import av

    with av.open(str(path)) as container:
        return sum(1 for p in container.demux(video=0) if p.pts is not None)


def _event(eid8: str) -> dict:
    return {
        "event_id": eid8 + "-0000-0000-0000-000000000000",
        "occurred_at_utc": "2026-12-18T00:00:00+00:00",
        "t_ms": 1000,
        "confidence": 0.9,
        "source": "https://user:secret@stream.example/live?token=abc",
    }


def _make_tree(
    tmp_path: Path,
    date: str,
    clips: list[tuple[str, int, int]],
    with_events: bool = True,
) -> Path:
    root = tmp_path / "data" / "history" / date / "run"
    (root / "clips").mkdir(parents=True)
    events = []
    for (name, w, h), _i in zip(clips, range(len(clips)), strict=True):
        _write_mp4(root / "clips" / name, w, h)
        id8 = name.split("-")[-1].split(".")[0] if "-" in name else name[:8]
        events.append(_event(id8))
    if with_events:
        (root / "events.jsonl").write_text(
            "\n".join(json.dumps(e) for e in events), encoding="utf-8"
        )
    return tmp_path / "data"


CLIPS = [
    ("t00h00m01s000ms-aaaaaaaa.mp4", 96, 54),
    ("t00h00m02s000ms-bbbbbbbb.mp4", 96, 54),
]


def test_video_export_stitches_all_clips(tmp_path: Path) -> None:
    import av

    from meteortrack.highlights import export_highlights

    data = _make_tree(tmp_path, "2026-12-18", CLIPS)
    result = export_highlights(data, "2026-12-18")
    assert result["kind"] == "video"
    assert result["clips"] == 2
    assert result["skipped"] == 0
    out = data / "history" / "2026-12-18" / result["name"]
    with av.open(str(out)) as container:
        stream = container.streams.video[0]
        assert stream.codec_context.name == "h264"
        # Decode-verify: the artifact must actually PLAY, not just demux
        # (adversarial review found remux outputs that demux but fail decode).
        decoded = sum(1 for _ in container.decode(video=0))
    assert decoded == 20  # 2 clips x 10 frames, nothing dropped or duplicated
    # No leftover .part files.
    assert not list((data / "history" / "2026-12-18").glob("*.part"))


def test_mixed_sizes_still_stitch_via_reencode(tmp_path: Path) -> None:
    from meteortrack.highlights import export_highlights

    clips = [("t00h00m01s000ms-aaaaaaaa.mp4", 96, 54), ("t00h00m02s000ms-bbbbbbbb.mp4", 128, 72)]
    data = _make_tree(tmp_path, "2026-12-18", clips)
    result = export_highlights(data, "2026-12-18")
    # Re-encode fallback normalizes to the first clip's params; kind stays video.
    assert result["kind"] == "video"
    out = data / "history" / "2026-12-18" / result["name"]
    assert out.exists() and out.stat().st_size > 0


def test_orphan_clips_are_skipped(tmp_path: Path) -> None:
    from meteortrack.highlights import export_highlights

    # Two clips on disk but only one surviving event.
    root = tmp_path / "data" / "history" / "2026-12-18" / "run"
    (root / "clips").mkdir(parents=True)
    _write_mp4(root / "clips" / "t00h00m01s000ms-aaaaaaaa.mp4", 96, 54)
    _write_mp4(root / "clips" / "t00h00m02s000ms-bbbbbbbb.mp4", 96, 54)
    (root / "events.jsonl").write_text(json.dumps(_event("aaaaaaaa")), encoding="utf-8")
    result = export_highlights(tmp_path / "data", "2026-12-18")
    assert result["clips"] == 1
    assert result["orphans"] == 1  # cleared/deleted event's clip never re-exported


def test_no_events_refuses_export(tmp_path: Path) -> None:
    from meteortrack.highlights import export_highlights

    _make_tree(tmp_path, "2026-12-18", CLIPS, with_events=False)
    with pytest.raises(ValueError):
        export_highlights(tmp_path / "data", "2026-12-18")


def test_bad_date_and_empty_dir(tmp_path: Path) -> None:
    from meteortrack.highlights import export_highlights

    with pytest.raises(ValueError):
        export_highlights(tmp_path / "data", "18-12-2026")
    with pytest.raises(ValueError):
        export_highlights(tmp_path / "data", "2026-12-18")
    with pytest.raises(ValueError):
        export_highlights(tmp_path / "data", "2026-02-30")  # impossible calendar date
    with pytest.raises(ValueError):
        export_highlights(tmp_path / "data", "2026-12-18\n")  # trailing newline


def test_repeated_export_unique_names_and_retention(tmp_path: Path) -> None:
    from meteortrack.highlights import export_highlights

    data = _make_tree(tmp_path, "2026-12-18", CLIPS)
    last_name = None
    for _ in range(7):  # exceed retention cap of 5
        r = export_highlights(data, "2026-12-18")
        assert r["kind"] == "video"
        last_name = r["name"]
    arts = sorted(p.name for p in (data / "history" / "2026-12-18").glob("highlights-*"))
    assert len(arts) == 5  # retention prunes to newest 5
    assert last_name in arts  # newest export always survives


def test_midnight_spanning_run_attributed_to_event_date(tmp_path: Path) -> None:
    from meteortrack.highlights import export_highlights

    # Run folder dated 2026-12-17 (run started before UTC midnight),
    # but the event occurred on 2026-12-18.
    root = tmp_path / "data" / "history" / "2026-12-17" / "run1"
    (root / "clips").mkdir(parents=True)
    _write_mp4(root / "clips" / "t00h00m01s000ms-aaaaaaaa.mp4", 96, 54)
    ev = _event("aaaaaaaa")
    ev["occurred_at_utc"] = "2026-12-18T00:05:00+00:00"
    (root / "events.jsonl").write_text(json.dumps(ev), encoding="utf-8")
    # Exporting 2026-12-17 finds nothing (event happened after midnight)...
    with pytest.raises(ValueError):
        export_highlights(tmp_path / "data", "2026-12-17")
    # ...exporting 2026-12-18 (the dashboard section) finds the clip.
    result = export_highlights(tmp_path / "data", "2026-12-18")
    assert result["clips"] == 1
    out = tmp_path / "data" / "history" / "2026-12-18" / result["name"]
    assert out.exists()


def test_safe_export_name_rejections() -> None:
    from meteortrack.highlights import _safe_export_name

    assert _safe_export_name("highlights-20261218-120000.mp4") == "highlights-20261218-120000.mp4"
    assert _safe_export_name("highlights-20261218-120000.zip") == "highlights-20261218-120000.zip"
    for bad in [
        "..",
        "..\\..",
        "a/b.mp4",
        "a\\b.mp4",
        "x.exe",
        "CON.mp4",
        "NUL.zip",
        "com1.mp4",
        "highlights-20261218-120000.mp4.exe",
        "naïme.mp4",
        # In-flight temps must never be servable (security audit M2).
        "highlights-20261218-120000.part.mp4",
        # Non-artifact names and dotfiles are not export artifacts.
        ".mp4",
        "events.jsonl",
        "mask.png",
    ]:
        with pytest.raises(ValueError):
            _safe_export_name(bad)


def test_share_redaction_never_leaks_local_paths_or_tokens() -> None:
    from meteortrack.highlights import _redact_for_share

    # Full URL: host(+explicit port) only, credentials/query/fragment dropped.
    assert (
        _redact_for_share("https://user:secret@stream.example:443/live?token=abc#t")
        == "https://stream.example:443"
    )
    assert _redact_for_share("https://user:secret@stream.example/live") == "https://stream.example"
    # Real URL with trailing junk: host only, junk/token dropped.
    assert _redact_for_share("rtmp://cdn.example/live key=abc") == "rtmp://cdn.example"
    # Everything else: fully redacted (local display redaction is NOT good
    # enough for shareable artifacts — security audit H1).
    for leaky in [
        "C:/Users/me/Videos/meteor.mp4",
        "W:\\videos\\meteor.mp4",
        "file:///C:/videos/stream?token=secret",
        "user:secret@host/path",
        "stream.example/live?token=abc",
    ]:
        assert _redact_for_share(leaky) == "<redacted>", leaky
    assert _redact_for_share(None) is None
    assert _redact_for_share("") is None


def _client(tmp_path: Path):
    from fastapi.testclient import TestClient

    from meteortrack.server.app import create_app

    app = create_app(data_dir=tmp_path / "data", snapshots_dir=tmp_path / "s")
    return TestClient(app, headers={"Host": "127.0.0.1"})


def test_api_export_and_serve_roundtrip(tmp_path: Path) -> None:
    client = _client(tmp_path)
    _make_tree(tmp_path, "2026-12-18", CLIPS)
    r = client.post("/api/highlights/export", json={"date": "2026-12-18"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "video" and body["clips"] == 2
    assert "path" not in body  # no absolute-path leak
    url = f"/api/highlights/export/2026-12-18/{body['name']}"
    r2 = client.get(url)
    assert r2.status_code == 200
    assert len(r2.content) > 0


def test_api_export_rejects_bad_dates(tmp_path: Path) -> None:
    client = _client(tmp_path)
    assert client.post("/api/highlights/export", json={"date": "unknown"}).status_code == 400
    assert client.post("/api/highlights/export", json={"date": "2026-02-30"}).status_code == 400
    assert client.post("/api/highlights/export", json={}).status_code == 400
    # Empty history dir -> 400 with clear detail.
    r = client.post("/api/highlights/export", json={"date": "2026-12-18"})
    assert r.status_code == 400 and "no exportable clips" in r.json()["detail"]


def test_api_serve_route_containment(tmp_path: Path) -> None:
    client = _client(tmp_path)
    _make_tree(tmp_path, "2026-12-18", CLIPS)
    r = client.post("/api/highlights/export", json={"date": "2026-12-18"})
    name = r.json()["name"]
    # Valid name serves.
    assert client.get(f"/api/highlights/export/2026-12-18/{name}").status_code == 200
    # Traversal / bad chars / wrong extension -> 400 or 404, never 200.
    for bad in ["..%2F..%2Fsecret.mp4", "a%2Fb.mp4", "x.exe", "CON.mp4", "highlights.MP4.exe"]:
        assert client.get(f"/api/highlights/export/2026-12-18/{bad}").status_code in (400, 404)
    # Wrong date folder -> 404.
    assert client.get(f"/api/highlights/export/2026-01-01/{name}").status_code == 404
    # Invalid date -> 404.
    assert client.get("/api/highlights/export/not-a-date/x.mp4").status_code == 404


def test_api_export_absent_in_overlay_only_app(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from meteortrack.server.app import create_overlay_only_app

    app = create_overlay_only_app(data_dir=tmp_path / "data")
    client = TestClient(app, headers={"Host": "127.0.0.1"})
    assert client.post("/api/highlights/export", json={"date": "2026-12-18"}).status_code == 404
    assert client.get("/api/highlights/export/2026-12-18/x.mp4").status_code == 404


def test_manifest_redacts_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Force the zip path by making the stitch fail, then verify manifest
    content (share-safe redaction, arcname/manifest consistency)."""
    from meteortrack import highlights as H

    data = _make_tree(tmp_path, "2026-12-18", CLIPS)
    monkeypatch.setattr(H, "_reencode_concat", lambda *a, **k: None)
    result = H.export_highlights(data, "2026-12-18")
    assert result["kind"] == "zip"
    out = data / "history" / "2026-12-18" / result["name"]
    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()
        assert "manifest.json" in names and "README.txt" in names
        assert names.count("t00h00m01s000ms-aaaaaaaa.mp4") == 1
        manifest = json.loads(zf.read("manifest.json"))
        # Fixture source is a credential-bearing URL: share redaction keeps
        # host only (H1). Manifest "file" must match the zip arcname.
        src = manifest["clips"][0]["event"]["source"]
        assert src == "https://stream.example"
        assert manifest["clips"][0]["file"] == "t00h00m01s000ms-aaaaaaaa.mp4"
        assert manifest["clips"][0]["event"]["confidence"] == 0.9
        assert result["note"] and "stitch failed" in result["note"]


def test_api_serve_rejects_part_file(tmp_path: Path) -> None:
    """Security audit M2: an in-flight .part.mp4 must never be servable."""
    client = _client(tmp_path)
    _make_tree(tmp_path, "2026-12-18", CLIPS)
    date_dir = tmp_path / "data" / "history" / "2026-12-18"
    date_dir.mkdir(parents=True, exist_ok=True)
    (date_dir / "highlights-20261218-120000.part.mp4").write_bytes(b"partial")
    r = client.get("/api/highlights/export/2026-12-18/highlights-20261218-120000.part.mp4")
    assert r.status_code == 400
