from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

from meteortrack.contracts import StreamConfig
from meteortrack.ingest import resolver


def test_direct_file_passthrough(tmp_path: Path):
    p = tmp_path / "clip.mp4"
    p.write_bytes(b"fake")
    cfg = StreamConfig(source_type="file", source=str(p))
    resolved = resolver.resolve_stream(cfg)
    assert resolved.resolver_used == "direct"
    assert resolved.playable_url == str(p.resolve())
    assert resolved.is_live is False


def test_direct_url_passthrough():
    cfg = StreamConfig(source_type="network", source="rtsp://example.com/live")
    resolved = resolver.resolve_stream(cfg)
    assert resolved.resolver_used == "direct"
    assert resolved.playable_url == "rtsp://example.com/live"
    assert resolved.headers == {}


def test_platform_uses_streamlink_first(monkeypatch):
    class FakeSession:
        def set_option(self, *args, **kwargs):
            return None

        def streams(self, url):
            return {"best": types.SimpleNamespace(url="https://cdn.example.com/live.m3u8")}

    fake_streamlink = types.SimpleNamespace(Streamlink=lambda: FakeSession())
    monkeypatch.setitem(sys.modules, "streamlink", fake_streamlink)
    # ensure yt_dlp not used
    monkeypatch.setitem(sys.modules, "yt_dlp", None)

    cfg = StreamConfig(
        source_type="platform", source="https://www.twitch.tv/example", quality="best"
    )
    resolved = resolver.resolve_stream(cfg)
    assert resolved.resolver_used == "streamlink"
    assert resolved.playable_url == "https://cdn.example.com/live.m3u8"
    assert resolved.headers == {}


def test_platform_falls_back_to_ytdlp(monkeypatch):
    # streamlink missing
    if "streamlink" in sys.modules:
        monkeypatch.delitem(sys.modules, "streamlink", raising=False)

    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def extract_info(self, url, download=False):
            return {
                "url": "https://cdn.example.com/video.mp4?sig=1",
                "is_live": False,
                "http_headers": {"User-Agent": "ua", "Referer": "https://tiktok.com/x"},
            }

    fake_yt_dlp = types.SimpleNamespace(YoutubeDL=FakeYDL)
    monkeypatch.setitem(sys.modules, "yt_dlp", fake_yt_dlp)
    monkeypatch.setattr(resolver, "_module_available", lambda name: name == "yt_dlp")
    monkeypatch.setattr(resolver.shutil, "which", lambda name: None)

    cfg = StreamConfig(source_type="platform", source="https://www.tiktok.com/@x/live")
    resolved = resolver.resolve_stream(cfg)
    assert resolved.resolver_used == "yt_dlp"
    assert "sig=1" in resolved.playable_url
    assert resolved.headers["User-Agent"] == "ua"
    assert resolved.is_live is False


def test_missing_streams_extra_message(monkeypatch):
    monkeypatch.setattr(resolver, "_module_available", lambda name: False)
    monkeypatch.setattr(resolver.shutil, "which", lambda name: None)
    cfg = StreamConfig(source_type="platform", source="https://www.youtube.com/watch?v=abc")
    with pytest.raises(RuntimeError) as e:
        resolver.resolve_stream(cfg)
    assert "uv sync --extra" in str(e.value)
    assert "--extra streams" in str(e.value)
