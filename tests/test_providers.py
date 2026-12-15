from __future__ import annotations

from meteortrack.runtime import providers


def test_provider_fallback_when_ort_missing(monkeypatch):
    monkeypatch.setattr(providers, "_safe_import_ort", lambda: None)
    status = providers.resolve_provider("cuda:0")
    assert status.selected == "CPUExecutionProvider"
    assert status.available == ["CPUExecutionProvider"]
    assert status.fallback_reason
    assert (
        "fell back" in status.fallback_reason.lower()
        or "fallback" in status.fallback_reason.lower()
    )


def test_provider_fallback_when_requested_unavailable(monkeypatch):
    class FakeORT:
        __version__ = "fake"

        @staticmethod
        def get_available_providers():
            return ["CPUExecutionProvider"]

    monkeypatch.setattr(providers, "_safe_import_ort", lambda: FakeORT())
    status = providers.resolve_provider("cuda:0")
    assert status.selected == "CPUExecutionProvider"
    assert status.available == ["CPUExecutionProvider"]
    assert status.fallback_reason is not None


def test_provider_uses_requested_when_available(monkeypatch):
    class FakeORT:
        __version__ = "fake"

        @staticmethod
        def get_available_providers():
            return ["CUDAExecutionProvider", "CPUExecutionProvider"]

    monkeypatch.setattr(providers, "_safe_import_ort", lambda: FakeORT())
    status = providers.resolve_provider("cuda:0")
    assert status.selected == "cuda:0"
    assert status.fallback_reason is None
    assert (
        status.available[-1] == "CPUExecutionProvider" or "CPUExecutionProvider" in status.available
    )


def test_provider_default_prefers_accelerated(monkeypatch):
    class FakeORT:
        __version__ = "fake"

        @staticmethod
        def get_available_providers():
            return ["DmlExecutionProvider", "CPUExecutionProvider"]

    monkeypatch.setattr(providers, "_safe_import_ort", lambda: FakeORT())
    status = providers.resolve_provider("default")
    assert status.selected in {"DmlExecutionProvider", "dml", "dml:0"}
    assert providers.provider_key_for_metdetpy(status) == "dml"
