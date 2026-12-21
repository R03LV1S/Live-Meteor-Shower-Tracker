from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from meteortrack.auth import CONTROL, VIEWER, AccessControl
from meteortrack.server.app import create_app


def _client(tmp_path, **kwargs) -> TestClient:
    app = create_app(data_dir=tmp_path / "d", snapshots_dir=tmp_path / "s", **kwargs)
    return TestClient(app, headers={"Host": "127.0.0.1"})


def test_access_roles() -> None:
    ac = AccessControl(control_token="c", viewer_token="v")
    assert ac.enabled
    assert ac.role_for("c") == CONTROL
    assert ac.role_for("v") == VIEWER
    assert ac.role_for("x") is None
    assert ac.role_for(None) is None
    assert not AccessControl().enabled


def test_token_sources() -> None:
    ac = AccessControl(control_token="secret")
    assert ac.role_for_http({"authorization": "Bearer secret"}) == CONTROL
    assert ac.role_for_http({}, "secret") == CONTROL
    assert ac.role_for_http({"cookie": "a=1; lmst_token=secret"}) == CONTROL
    assert ac.role_for_http({"authorization": "Bearer nope"}) is None


def test_api_requires_token(tmp_path) -> None:
    client = _client(tmp_path, control_token="ctrl", viewer_token="view")
    assert client.get("/api/health").status_code == 401
    assert client.get("/api/health?token=view").status_code == 200
    assert (
        client.get("/api/health", headers={"Authorization": "Bearer ctrl"}).status_code == 200
    )
    assert client.get("/api/health?token=bad").status_code == 401
    assert client.get("/").status_code == 200  # static shell stays public


def test_viewer_is_read_only(tmp_path) -> None:
    client = _client(tmp_path, control_token="ctrl", viewer_token="view")
    assert client.post("/api/counter/adjust?token=view", json={"delta": 1}).status_code == 403
    assert client.post("/api/counter/adjust?token=ctrl", json={"delta": 1}).status_code == 200


def test_remote_host_requires_auth(tmp_path) -> None:
    remote = {"Host": "192.168.1.50:8765"}
    assert _client(tmp_path).get("/api/health", headers=remote).status_code == 403
    assert (
        _client(tmp_path, control_token="ctrl")
        .get("/api/health?token=ctrl", headers=remote)
        .status_code
        == 200
    )


def test_ws_roles(tmp_path) -> None:
    client = _client(tmp_path, control_token="ctrl", viewer_token="view")
    with client.websocket_connect("/ws/overlay?token=view") as ws:
        assert ws.receive_json()["type"] == "hello"
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws?token=view"):
            pass
    with client.websocket_connect("/ws?token=ctrl") as ws:
        assert ws.receive_json()["type"] == "hello"


def test_cli_refuses_unsafe_remote_config() -> None:
    from meteortrack.cli import main

    assert main(["--host", "0.0.0.0"]) == 2  # no control token
    assert main(["--tls-cert", "cert.pem"]) == 2  # cert without key
