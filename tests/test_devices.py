from __future__ import annotations

from meteortrack.contracts import StreamConfig
from meteortrack.ingest import devices
from meteortrack.ingest.resolver import resolve_stream


def test_device_format_defaults(monkeypatch):
    monkeypatch.setattr(devices.platform, "system", lambda: "Windows")
    assert devices.default_device_format() == "dshow"
    monkeypatch.setattr(devices.platform, "system", lambda: "Darwin")
    assert devices.default_device_format() == "avfoundation"
    monkeypatch.setattr(devices.platform, "system", lambda: "Linux")
    assert devices.default_device_format() == "v4l2"


def test_list_dshow_parses(monkeypatch):
    sample = """
[dshow @ 000] DirectShow video devices (some may be both video and audio devices)
[dshow @ 000]  "Integrated Camera" (video)
[dshow @ 000]     Alternative name "@device_pnp_..."
[dshow @ 000]  "OBS Virtual Camera" (video)
"""
    monkeypatch.setattr(devices, "_run_ffmpeg", lambda args, timeout_s=10: sample)
    monkeypatch.setattr(devices.platform, "system", lambda: "Windows")
    devs = devices.list_devices()
    names = [d.label for d in devs]
    assert "Integrated Camera" in names
    assert "OBS Virtual Camera" in names
    assert all(d.format == "dshow" for d in devs)


def test_list_avfoundation_parses(monkeypatch):
    sample = """
[AVFoundation indev @ 0x] AVFoundation video devices:
[AVFoundation indev @ 0x] [0] FaceTime HD Camera
[AVFoundation indev @ 0x] [1] OBS Virtual Camera
[AVFoundation indev @ 0x] AVFoundation audio devices:
[AVFoundation indev @ 0x] [0] MacBook Pro Microphone
"""
    monkeypatch.setattr(devices, "_run_ffmpeg", lambda args, timeout_s=10: sample)
    monkeypatch.setattr(devices.platform, "system", lambda: "Darwin")
    devs = devices.list_devices()
    assert [d.label for d in devs] == ["FaceTime HD Camera", "OBS Virtual Camera"]
    assert devs[0].source == "0"


def test_list_v4l2(monkeypatch, tmp_path):
    monkeypatch.setattr(devices.platform, "system", lambda: "Linux")
    fake0 = tmp_path / "video0"
    fake1 = tmp_path / "video1"
    fake0.write_text("")
    fake1.write_text("")

    class FakeDevPath:
        def __init__(self, p):
            self.p = str(p)

        def glob(self, pattern):
            if self.p == "/dev" and pattern == "video*":
                return [fake0, fake1]
            return []

    monkeypatch.setattr(devices, "Path", FakeDevPath)
    devs = devices.list_devices()
    assert len(devs) == 2
    assert devs[0].format == "v4l2"


def test_routing_all_source_types(tmp_path, monkeypatch):
    # file
    f = tmp_path / "a.mp4"
    f.write_bytes(b"x")
    r = resolve_stream(StreamConfig(source_type="file", source=str(f)))
    assert r.resolver_used == "direct" and r.is_live is False

    # network
    r = resolve_stream(StreamConfig(source_type="network", source="rtsp://cam/stream"))
    assert r.resolver_used == "direct" and r.playable_url.startswith("rtsp://")

    # device
    monkeypatch.setattr("meteortrack.ingest.resolver._default_device_format", lambda: "dshow")
    r = resolve_stream(StreamConfig(source_type="device", source="video=OBS Virtual Camera", device_format="dshow"))
    assert r.resolver_used == "device"
    assert r.format == "dshow"
    assert r.playable_url == "video=OBS Virtual Camera"


def test_busy_device_guidance():
    msg = devices.busy_device_guidance("Device or resource busy")
    assert msg is not None
    assert "OBS Virtual Camera" in msg
    assert devices.busy_device_guidance("some other error") is None
