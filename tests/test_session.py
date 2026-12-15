from __future__ import annotations

from meteortrack.contracts import ResolvedStream, StreamConfig
from meteortrack.ingest import resolver
from meteortrack.ingest.session import ReconnectSession


def test_reconnect_re_resolves_original_source(monkeypatch):
    calls = {"n": 0}

    def fake_resolve(config: StreamConfig) -> ResolvedStream:
        calls["n"] += 1
        return ResolvedStream(
            original_source=config.source,
            playable_url=f"https://cdn.example.com/live.m3u8?token={calls['n']}",
            headers={},
            resolver_used="direct",
            is_live=True,
        )

    monkeypatch.setattr(resolver, "resolve_stream", fake_resolve)
    # Also patch the name used inside session.resolve
    import meteortrack.ingest.session as session_mod

    monkeypatch.setattr(session_mod, "resolve_stream", fake_resolve)

    cfg = StreamConfig(
        source_type="platform", source="https://www.tiktok.com/@x/live", reconnect=True
    )
    events = []
    session = ReconnectSession(
        cfg,
        on_state_change=lambda s, p: events.append(s),
        backoff_initial_s=0.01,
        backoff_max_s=0.02,
        healthy_reset_s=0.01,
    )

    r1 = session.resolve()
    assert "token=1" in r1.playable_url
    session.mark_opening()
    session.mark_streaming()

    # Simulate 403/EOF error
    assert session.should_reconnect(is_live=True, error="HTTP 403 Forbidden")
    assert session.backoff("HTTP 403 Forbidden") is True

    r2 = session.resolve()
    assert "token=2" in r2.playable_url
    assert r2.original_source == cfg.source
    assert "RESOLVING" in events
    assert "BACKOFF" in events
