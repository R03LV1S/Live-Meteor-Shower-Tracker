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


def test_ensure_vendor_metdetpy_already_ready(tmp_path, monkeypatch) -> None:
    vendor = tmp_path / "vendor" / "MetDetPy"
    (vendor / "MetLib").mkdir(parents=True)
    (vendor / "MetLib" / "__init__.py").write_text("# ok\n", encoding="utf-8")
    for rel in bs.METDETPY_WEIGHTS:
        wp = vendor / rel
        wp.parent.mkdir(parents=True, exist_ok=True)
        wp.write_bytes(b"ONNX_BINARY_DATA")

    monkeypatch.setattr(
        bs.urllib.request,
        "urlopen",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("unexpected network call")),
    )
    assert bs.ensure_vendor_metdetpy(tmp_path) is True


def test_ensure_vendor_metdetpy_downloads_zip_and_lfs_weights(tmp_path, monkeypatch) -> None:
    import io
    import zipfile

    buf = io.BytesIO()
    prefix = f"{bs.METDETPY_REPO}-{bs.METDETPY_COMMIT}"
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{prefix}/MetLib/__init__.py", "VERSION = 'test'\n")
        for rel in bs.METDETPY_WEIGHTS:
            zf.writestr(f"{prefix}/{rel}", bs.LFS_HEADER + b"\noid sha256:0000\nsize 123\n")
    zip_bytes = buf.getvalue()

    class FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

    requested_urls: list[str] = []

    def fake_urlopen(req, timeout=120.0):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        requested_urls.append(url)
        if url.endswith(".zip"):
            return FakeResp(zip_bytes)
        return FakeResp(b"REAL_ONNX_WEIGHT_BYTES_" + url.rsplit("/", 1)[-1].encode("ascii"))

    monkeypatch.setattr(bs.urllib.request, "urlopen", fake_urlopen)

    assert bs.ensure_vendor_metdetpy(tmp_path) is True
    vendor = tmp_path / "vendor" / "MetDetPy"
    assert (vendor / "MetLib" / "__init__.py").is_file()
    for rel in bs.METDETPY_WEIGHTS:
        data = (vendor / rel).read_bytes()
        assert data.startswith(b"REAL_ONNX_WEIGHT_BYTES_")
        assert not data.startswith(bs.LFS_HEADER)
    assert len(requested_urls) == 1 + len(bs.METDETPY_WEIGHTS)


def test_ensure_vendor_metdetpy_replaces_lfs_pointers_only(tmp_path, monkeypatch) -> None:
    import io

    vendor = tmp_path / "vendor" / "MetDetPy"
    (vendor / "MetLib").mkdir(parents=True)
    (vendor / "MetLib" / "__init__.py").write_text("# ok\n", encoding="utf-8")
    for rel in bs.METDETPY_WEIGHTS:
        wp = vendor / rel
        wp.parent.mkdir(parents=True, exist_ok=True)
        wp.write_bytes(bs.LFS_HEADER + b"\noid sha256:0000\n")

    class FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

    requested_urls: list[str] = []

    def fake_urlopen(req, timeout=120.0):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        requested_urls.append(url)
        return FakeResp(b"REAL_ONNX_DATA")

    monkeypatch.setattr(bs.urllib.request, "urlopen", fake_urlopen)

    assert bs.ensure_vendor_metdetpy(tmp_path) is True
    assert len(requested_urls) == len(bs.METDETPY_WEIGHTS)
    assert not any(u.endswith(".zip") for u in requested_urls)


def test_ensure_vendor_metdetpy_network_failure_returns_false(tmp_path, monkeypatch) -> None:
    def fail_urlopen(*a, **k):
        raise OSError("offline")

    monkeypatch.setattr(bs.urllib.request, "urlopen", fail_urlopen)
    assert bs.ensure_vendor_metdetpy(tmp_path) is False
    assert not list((tmp_path / "vendor" / "MetDetPy").rglob("*.tmp"))


def test_resolve_vendor_root_falls_back_to_cache_for_packaged_install(
    tmp_path, monkeypatch
) -> None:
    fake_site_pkg = tmp_path / "site-packages" / "meteortrack" / "bootstrap.py"
    fake_site_pkg.parent.mkdir(parents=True)
    fake_site_pkg.write_text("# stub\n", encoding="utf-8")
    monkeypatch.delenv("METEORTRACK_VENDOR_DIR", raising=False)
    monkeypatch.setattr(bs, "__file__", str(fake_site_pkg))
    monkeypatch.setattr(bs.platform, "system", lambda: "Linux")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg-cache"))

    resolved = bs.resolve_vendor_root()
    assert resolved == tmp_path / "xdg-cache" / "live-meteor-shower-tracker" / "vendor" / "MetDetPy"


def test_resolve_vendor_root_respects_env_override(tmp_path, monkeypatch) -> None:
    custom = tmp_path / "custom-metdetpy"
    monkeypatch.setenv("METEORTRACK_VENDOR_DIR", str(custom))
    assert bs.resolve_vendor_root() == custom.resolve()
