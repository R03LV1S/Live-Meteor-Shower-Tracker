from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit

SENSITIVE_HEADER_KEYS = {"user-agent", "referer", "cookie", "authorization", "proxy-authorization"}


def redact_url(url: str | None) -> str | None:
    """Redact credentials and query/fragment tokens from a URL-like string.

    Non-URL/local paths are returned unchanged.
    """
    if not url:
        return url
    try:
        parts = urlsplit(url)
    except Exception:
        return "<redacted-url>"
    if not parts.scheme or not parts.netloc:
        # likely local path or device identifier
        return url
    # Drop userinfo and query/fragment
    netloc = parts.hostname or ""
    if parts.port:
        netloc = f"{netloc}:{parts.port}"
    return urlunsplit((parts.scheme, netloc, parts.path, "", ""))


def sanitize_headers_for_log(headers: dict[str, str] | None) -> dict[str, str]:
    if not headers:
        return {}
    return {k: "<redacted>" for k in headers.keys()}
