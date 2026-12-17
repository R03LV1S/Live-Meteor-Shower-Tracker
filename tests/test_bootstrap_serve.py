from __future__ import annotations

import meteortrack.bootstrap as bs


def test_detect_extra_windows(monkeypatch) -> None:
    monkeypatch.setattr(bs.platform, "system", lambda: "Windows")
    assert bs.detect_extra().extra == "directml"


def test_detect_extra_macos(monkeypatch) -> None:
    monkeypatch.setattr(bs.platform, "system", lambda: "Darwin")
    assert bs.detect_extra().extra == "cpu"


def test_detect_extra_linux_nvidia(monkeypatch) -> None:
    monkeypatch.setattr(bs.platform, "system", lambda: "Linux")
    monkeypatch.setattr(
        bs.shutil, "which", lambda name: "/usr/bin/nvidia-smi" if name == "nvidia-smi" else None
    )
    assert bs.detect_extra().extra == "cuda"


def test_detect_extra_linux_cpu(monkeypatch) -> None:
    monkeypatch.setattr(bs.platform, "system", lambda: "Linux")
    monkeypatch.setattr(bs.shutil, "which", lambda name: None)
    assert bs.detect_extra().extra == "cpu"


def test_serve_runs_sync_then_server(monkeypatch) -> None:
    calls: list[list[str]] = []

    class FakeTimer:
        def start(self) -> None:
            pass

    monkeypatch.setattr(bs.platform, "system", lambda: "Windows")
    monkeypatch.setattr(bs.subprocess, "call", lambda cmd: calls.append(list(cmd)) or 0)
    monkeypatch.setattr(
        bs.shutil, "which", lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None
    )
    monkeypatch.setattr(bs.threading, "Timer", lambda *a, **k: FakeTimer())
    monkeypatch.setattr(bs.webbrowser, "open", lambda url: None)

    rc = bs.serve("127.0.0.1", 8765)
    assert rc == 0
    # First call: hardware-aware sync including streams resolver extra.
    assert calls[0][:4] == ["uv", "sync", "--extra", "directml"]
    assert "streams" in calls[0]
    assert "dev" in calls[0]
    # Second call: run the server on the requested host/port.
    assert calls[1][:3] == ["uv", "run", "meteor-track"]
    assert calls[1][calls[1].index("--host") + 1] == "127.0.0.1"
    assert calls[1][calls[1].index("--port") + 1] == "8765"


def test_serve_stops_on_sync_failure(monkeypatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(bs.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(bs.subprocess, "call", lambda cmd: calls.append(list(cmd)) or 1)
    monkeypatch.setattr(bs.shutil, "which", lambda name: None)

    rc = bs.serve("127.0.0.1", 8765, open_browser=False)
    assert rc == 1
    assert len(calls) == 1  # server never started


def test_serve_bad_port_exits_cleanly() -> None:
    import pytest

    with pytest.raises(SystemExit) as ei:
        bs.main(["--serve", "--port", "not-a-number"])
    assert ei.value.code == 2


def test_serve_missing_host_value_exits_cleanly() -> None:
    import pytest

    with pytest.raises(SystemExit) as ei:
        bs.main(["--serve", "--host"])
    assert ei.value.code == 2
