from __future__ import annotations

from meteortrack.server.app import _is_local_host, _is_local_origin


def test_local_host_allowed():
    for h in (
        "127.0.0.1",
        "127.0.0.1:8765",
        "localhost",
        "localhost:8765",
        "[::1]:8765",
        "LOCALHOST",
    ):
        assert _is_local_host(h), h


def test_foreign_host_rejected():
    for h in ("", "evil.com", "192.168.1.10:8765", "meteor-tracker.evil.co.uk", "testclient"):
        assert not _is_local_host(h), h


def test_local_origin_allowed():
    assert _is_local_origin("http://127.0.0.1:8765")
    assert _is_local_origin("http://localhost:80")
    # No origin header (same-origin nav / non-browser client): Host check decides.
    assert _is_local_origin("")


def test_foreign_or_null_origin_rejected():
    assert not _is_local_origin("http://evil.com")
    assert not _is_local_origin("https://meteor.evil.co.uk")
    assert not _is_local_origin("null")
    assert not _is_local_origin("not a url at all")


def test_malformed_host_rejected() -> None:
    # Authority-smuggling attempts must not normalize to a local host.
    for h in (
        "127.0.0.1:8765@evil.com",
        "127.0.0.1@evil.com",
        "evil.com@127.0.0.1",
        "127.0.0.1:abc",
        "[::1",
        "[::1]x",
        "[::1]:abc",
        ":8765",
        "local host",
    ):
        assert not _is_local_host(h), h


def test_strict_hosts_still_accepted() -> None:
    # Trailing/leading whitespace is trimmed per HTTP OWS handling (not a bypass:
    # browsers cannot be coerced into sending attacker-controlled Host values).
    for h in (
        "127.0.0.1",
        "127.0.0.1:8765",
        "localhost:8765",
        "[::1]:8765",
        "[::1]",
        " 127.0.0.1 ",
    ):
        assert _is_local_host(h), h
