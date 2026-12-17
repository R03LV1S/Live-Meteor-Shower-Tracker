from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path
from urllib.parse import urlparse

from meteortrack.contracts import ResolvedStream, StreamConfig

logger = logging.getLogger(__name__)

# Conservative charset for browser names passed to yt-dlp (no shell/interp involved,
# but reject anything unexpected so errors stay clear).
_BROWSER_NAME_RE = re.compile(r"^[a-z0-9_+-]+$")

_DIRECT_SCHEMES = {"rtsp", "rtsps", "rtmp", "rtmps", "srt", "udp", "tcp", "http", "https", "file"}
_DIRECT_SUFFIXES = (".m3u8", ".flv", ".mp4", ".mkv", ".avi", ".mov", ".ts", ".webm")


def _is_direct_url(source: str) -> bool:
    parsed = urlparse(source)
    if parsed.scheme.lower() in {"rtsp", "rtsps", "rtmp", "rtmps", "srt", "udp", "tcp"}:
        return True
    lower = source.lower()
    if parsed.scheme.lower() in {"http", "https", "file"}:
        if any(lower.split("?", 1)[0].endswith(s) for s in _DIRECT_SUFFIXES):
            return True
        # plain http(s) without platform page is ambiguous; treat as direct network
        if parsed.scheme.lower() in {"http", "https"} and not _looks_like_platform_page(source):
            return True
    return False


def _looks_like_platform_page(source: str) -> bool:
    host = (urlparse(source).hostname or "").lower()
    platform_hosts = (
        "youtube.com",
        "www.youtube.com",
        "youtu.be",
        "twitch.tv",
        "www.twitch.tv",
        "kick.com",
        "www.kick.com",
        "tiktok.com",
        "www.tiktok.com",
        "vm.tiktok.com",
        "live.tiktok.com",
    )
    return any(host == h or host.endswith("." + h) for h in platform_hosts)


def _missing_streams_extra_message() -> str:
    return (
        "Platform URL resolution requires optional stream resolvers. "
        "Install with: uv sync --extra <cpu|directml|cuda|openvino> --extra streams"
    )


def resolve_stream(config: StreamConfig) -> ResolvedStream:
    """Resolve a StreamConfig to a playable source.

    Never logs headers. Never retries stale signed URLs (caller controls reconnect).
    """
    source = config.source.strip()
    if not source:
        raise ValueError("source is empty")

    if config.source_type == "file":
        path = Path(source).expanduser()
        if not path.exists():
            raise FileNotFoundError(f"Input file not found: {path}")
        return ResolvedStream(
            original_source=source,
            playable_url=str(path.resolve()),
            headers={},
            resolver_used="direct",
            is_live=False,
        )

    if config.source_type == "device":
        return _resolve_device(config)

    if config.source_type in {"network", "platform"}:
        if config.source_type == "network" or _is_direct_url(source):
            return ResolvedStream(
                original_source=source,
                playable_url=source,
                headers=dict(config.headers),
                resolver_used="direct",
                is_live=True,
            )
        # platform page URL: try streamlink then yt-dlp
        return _resolve_platform(config)

    # Fallback: treat as direct
    return ResolvedStream(
        original_source=source,
        playable_url=source,
        headers=dict(config.headers),
        resolver_used="direct",
        is_live=not Path(source).exists(),
    )


def _resolve_device(config: StreamConfig) -> ResolvedStream:
    # The actual ffmpeg format/device name is passed via ResolvedStream.format/options.
    fmt = (config.device_format or _default_device_format()).lower()
    options = dict(config.device_options)
    # Common defaults: keep framerate/size optional; user can override via device_options.
    return ResolvedStream(
        original_source=config.source,
        playable_url=config.source,
        headers={},
        resolver_used="device",
        is_live=True,
        format=fmt,
        options=options,
    )


def _default_device_format() -> str:
    import sys

    if sys.platform == "win32":
        return "dshow"
    if sys.platform == "darwin":
        return "avfoundation"
    return "v4l2"


def _resolve_platform(config: StreamConfig) -> ResolvedStream:
    streamlink_err: Exception | None = None
    ytdlp_err: Exception | None = None

    if shutil.which("streamlink") or _module_available("streamlink"):
        try:
            return _resolve_with_streamlink(config)
        except Exception as e:
            streamlink_err = e
            logger.info(
                "streamlink resolution failed; trying yt-dlp fallback (%s)", type(e).__name__
            )

    if shutil.which("yt-dlp") or _module_available("yt_dlp"):
        try:
            return _resolve_with_ytdlp(config)
        except ValueError:
            raise  # config validation errors are not retryable resolver failures
        except Exception as e:
            ytdlp_err = e
            logger.info("yt-dlp resolution failed (%s)", type(e).__name__)

    # Neither available or both failed
    if (
        not _module_available("streamlink")
        and not _module_available("yt_dlp")
        and not shutil.which("streamlink")
        and not shutil.which("yt-dlp")
    ):
        raise RuntimeError(_missing_streams_extra_message())

    detail = str(streamlink_err or ytdlp_err or "unknown resolver error")
    raise RuntimeError(f"Could not resolve platform URL: {detail}")


def _module_available(name: str) -> bool:
    try:
        __import__(name)
        return True
    except Exception:
        return False


def _resolve_with_streamlink(config: StreamConfig) -> ResolvedStream:
    try:
        from streamlink import Streamlink  # type: ignore
    except Exception as e:
        raise RuntimeError(_missing_streams_extra_message()) from e

    session = Streamlink()
    # Never log headers; only pass through. Set once to avoid overwriting.
    if config.headers:
        try:
            session.set_option("http-headers", dict(config.headers))
        except Exception:
            pass
    streams = session.streams(config.source)
    if not streams:
        raise RuntimeError("streamlink found no streams for URL")
    chosen = _pick_streamlink_quality(streams, config.quality)
    stream = streams[chosen]
    url = getattr(stream, "url", None)
    if not url:
        # Some stream types don't expose .url; fail clearly.
        raise RuntimeError("streamlink resolved a non-URL stream type; use a direct URL or yt-dlp")
    return ResolvedStream(
        original_source=config.source,
        playable_url=str(url),
        headers={},  # streamlink URL is typically pre-signed/playable; do not forward user headers
        resolver_used="streamlink",
        is_live=True,
    )


def _pick_streamlink_quality(streams: dict[str, object], quality_pref: str) -> str:
    prefs = [p.strip() for p in quality_pref.split(",") if p.strip()]
    for p in prefs:
        if p in streams:
            return p
    # common fallbacks
    for p in ("best", "worst"):
        if p in streams:
            return p
    return next(iter(streams.keys()))


def _resolve_with_ytdlp(config: StreamConfig) -> ResolvedStream:
    try:
        import yt_dlp  # type: ignore
    except Exception as e:
        raise RuntimeError(_missing_streams_extra_message()) from e

    ydl_opts: dict[str, object] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        # format selection: prefer <=1080p h264-ish? keep simple and robust
        "format": "best[height<=1080]/best",
    }
    # Only pass headers to yt-dlp; do not log them.
    if config.headers:
        ydl_opts["http_headers"] = dict(config.headers)
    # Optional browser-cookie auth (browser-agnostic; any browser yt-dlp supports).
    # Cookie values never leave this function; never logged.
    browser = (config.cookies_from_browser or "").strip().lower()
    if browser:
        if not _BROWSER_NAME_RE.match(browser):
            raise ValueError("invalid cookies_from_browser value")
        ydl_opts["cookiesfrombrowser"] = (browser,)
    if config.cookies_file:
        try:
            cookie_path = Path(config.cookies_file).expanduser().resolve()
            exists = cookie_path.is_file()
        except OSError as e:
            # Config/FS errors are validation errors, not transient resolver failures.
            raise ValueError(f"invalid cookies_file path ({type(e).__name__})") from e
        if not exists:
            raise ValueError(f"cookies_file not found: {cookie_path}")
        ydl_opts["cookiefile"] = str(cookie_path)

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:  # type: ignore[arg-type]
        info = ydl.extract_info(config.source, download=False)
    if info is None:
        raise RuntimeError("yt-dlp returned no info")

    # playlists can return entries
    if "entries" in info:
        entries = [e for e in (info.get("entries") or []) if e]
        if not entries:
            raise RuntimeError("yt-dlp returned empty playlist")
        info = entries[0]

    url = info.get("url")
    if not url:
        # sometimes formats contain the url
        formats = info.get("formats") or []
        if formats:
            url = formats[-1].get("url")
    if not url:
        raise RuntimeError("yt-dlp did not return a playable URL")

    headers = dict(info.get("http_headers") or {})
    is_live = bool(info.get("is_live"))
    return ResolvedStream(
        original_source=config.source,
        playable_url=str(url),
        headers=headers,  # required for some signed CDN URLs; never log
        resolver_used="yt_dlp",
        is_live=is_live,
    )
