from __future__ import annotations

import base64
from pathlib import Path

from fastapi.testclient import TestClient

from meteortrack.server.app import create_app

# The server validates the PNG magic bytes only (pixels are decoded client-side).
_FAKE_PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


def _client(tmp_path: Path) -> TestClient:
    app = create_app(data_dir=tmp_path / "d", snapshots_dir=tmp_path / "s")
    # The local-only Host/Origin guard requires a local Host header.
    return TestClient(app, headers={"Host": "127.0.0.1"})


def test_mask_lifecycle(tmp_path: Path) -> None:
    client = _client(tmp_path)
    assert client.get("/api/mask").json() == {"active": False}

    png = base64.b64encode(_FAKE_PNG).decode()
    r = client.post("/api/mask", json={"png_base64": png})
    assert r.status_code == 200
    assert r.json()["active"] is True
    assert (tmp_path / "d" / "mask.png").exists()
    assert client.get("/api/mask").json()["active"] is True

    r = client.delete("/api/mask")
    assert r.json()["deleted"] is True
    assert client.get("/api/mask").json() == {"active": False}
    # deleting again is a no-op, not an error
    assert client.delete("/api/mask").json()["deleted"] is False


def test_mask_rejects_bad_payloads(tmp_path: Path) -> None:
    client = _client(tmp_path)
    assert client.post("/api/mask", json={"png_base64": "not base64!!"}).status_code == 400
    not_png = base64.b64encode(b"definitely-not-a-png").decode()
    assert client.post("/api/mask", json={"png_base64": not_png}).status_code == 400
    assert not (tmp_path / "d" / "mask.png").exists()


def test_mask_data_url_prefix_accepted(tmp_path: Path) -> None:
    client = _client(tmp_path)
    png = "data:image/png;base64," + base64.b64encode(_FAKE_PNG).decode()
    r = client.post("/api/mask", json={"png_base64": png})
    assert r.status_code == 200
    assert (tmp_path / "d" / "mask.png").exists()
