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


def _make_ydl_capture(captured):
    class FakeYDL:
        def __init__(self, opts):
            captured["opts"] = opts

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def extract_info(self, url, download=False):
            return {"url": "https://cdn.example.com/live.m3u8", "is_live": True, "http_headers": {}}

    return FakeYDL


def _mock_ytdlp_only(monkeypatch, captured):
    if "streamlink" in sys.modules:
        monkeypatch.delitem(sys.modules, "streamlink", raising=False)
    monkeypatch.setitem(sys.modules, "yt_dlp", types.SimpleNamespace(YoutubeDL=_make_ydl_capture(captured)))
    monkeypatch.setattr(resolver, "_module_available", lambda name: name == "yt_dlp")
    monkeypatch.setattr(resolver.shutil, "which", lambda name: None)


def test_ytdlp_cookies_from_browser_is_universal(monkeypatch):
    """Any browser name works (case-insensitive) - not tied to one specific browser."""
    captured = {}
    _mock_ytdlp_only(monkeypatch, captured)
    for browser in ("Brave", "firefox", "Vivaldi", "safari", "opera_gx", "edge"):
        cfg = StreamConfig(
            source_type="platform",
            source="https://www.youtube.com/watch?v=abc",
            cookies_from_browser=browser,
        )
        resolver.resolve_stream(cfg)
        assert captured["opts"]["cookiesfrombrowser"] == (browser.lower(),)
        assert "cookiefile" not in captured["opts"]


def test_ytdlp_cookies_file_and_default_absent(monkeypatch, tmp_path):
    captured = {}
    _mock_ytdlp_only(monkeypatch, captured)

    # Default: no cookie options at all.
    cfg = StreamConfig(source_type="platform", source="https://www.youtube.com/watch?v=abc")
    resolver.resolve_stream(cfg)
    assert "cookiesfrombrowser" not in captured["opts"]
    assert "cookiefile" not in captured["opts"]

    # cookies.txt path fallback (universal, for browsers that cannot be read directly).
    cookies = tmp_path / "cookies.txt"
    cookies.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    cfg2 = StreamConfig(
        source_type="platform",
        source="https://www.youtube.com/watch?v=abc",
        cookies_file=str(cookies),
    )
    resolver.resolve_stream(cfg2)
    assert captured["opts"]["cookiefile"] == str(cookies.resolve())


def test_ytdlp_rejects_invalid_browser_name(monkeypatch):
    captured = {}
    _mock_ytdlp_only(monkeypatch, captured)
    cfg = StreamConfig(
        source_type="platform",
        source="https://www.youtube.com/watch?v=abc",
        cookies_from_browser="chrome; rm -rf /",
    )
    with pytest.raises(ValueError):
        resolver.resolve_stream(cfg)
    assert "cookiesfrombrowser" not in captured.get("opts", {})


def test_ytdlp_rejects_missing_cookies_file(monkeypatch, tmp_path):
    captured = {}
    _mock_ytdlp_only(monkeypatch, captured)
    cfg = StreamConfig(
        source_type="platform",
        source="https://www.youtube.com/watch?v=abc",
        cookies_file=str(tmp_path / "does_not_exist.txt"),
    )
    with pytest.raises(ValueError):
        resolver.resolve_stream(cfg)
    assert "cookiefile" not in captured.get("opts", {})


def test_cookies_file_oserror_becomes_value_error(monkeypatch, tmp_path) -> None:
    captured = {}
    _mock_ytdlp_only(monkeypatch, captured)

    real_resolve = Path.resolve

    def boom(self, *a, **k):
        raise OSError("permission denied")

    monkeypatch.setattr(Path, "resolve", boom)
    cfg = StreamConfig(
        source_type="platform",
        source="https://www.youtube.com/watch?v=abc",
        cookies_file=str(tmp_path / "cookies.txt"),
    )
    try:
        with pytest.raises(ValueError):
            resolver._resolve_with_ytdlp(cfg)
    finally:
        monkeypatch.setattr(Path, "resolve", real_resolve)


def test_both_cookie_options_wire_together(monkeypatch, tmp_path) -> None:
    captured = {}
    _mock_ytdlp_only(monkeypatch, captured)
    cookies = tmp_path / "cookies.txt"
    cookies.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    cfg = StreamConfig(
        source_type="platform",
        source="https://www.youtube.com/watch?v=abc",
        cookies_from_browser="chrome",
        cookies_file=str(cookies),
    )
    resolver.resolve_stream(cfg)
    assert captured["opts"]["cookiesfrombrowser"] == ("chrome",)
    assert captured["opts"]["cookiefile"] == str(cookies.resolve())


def test_transient_ytdlp_error_still_wrapped(monkeypatch) -> None:
    """Genuine transient resolver failures keep the RuntimeError wrapping (fallback semantics)."""
    if "streamlink" in sys.modules:
        monkeypatch.delitem(sys.modules, "streamlink", raising=False)

    class FlakyYDL:
        def __init__(self, opts):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=False):
            raise ConnectionError("network reset")

    monkeypatch.setitem(sys.modules, "yt_dlp", types.SimpleNamespace(YoutubeDL=FlakyYDL))
    monkeypatch.setattr(resolver, "_module_available", lambda name: name == "yt_dlp")
    monkeypatch.setattr(resolver.shutil, "which", lambda name: None)
    cfg = StreamConfig(source_type="platform", source="https://www.youtube.com/watch?v=abc")
    with pytest.raises(RuntimeError) as ei:
        resolver.resolve_stream(cfg)
    assert "Could not resolve platform URL" in str(ei.value)
