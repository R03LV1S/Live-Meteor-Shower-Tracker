from __future__ import annotations

import asyncio
import base64
import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response

from meteortrack.contracts import (
    HealthStatus,
    MeteorEvent,
    ProviderStatus,
    StreamConfig,
    WSEnvelope,
)
from meteortrack.detection_grid import compute_grid
from meteortrack.events.store import EventStore
from meteortrack.highlights import _safe_export_name, _valid_date, export_highlights
from meteortrack.ingest.devices import list_devices
from meteortrack.ingest.supervisor import StreamSupervisor
from meteortrack.overlay_style import load_style, save_style
from meteortrack.profiles import delete_profile, load_profiles, save_profile
from meteortrack.redaction import redact_url
from meteortrack.runtime.providers import resolve_provider
from meteortrack.server.broadcaster import WSBroadcaster

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"

# Local-only control plane: reject DNS-rebinding / cross-origin requests.
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _host_of(host_header: str) -> str:
    """Strictly parse the authority of a Host header; return lowercase host or "" if malformed."""
    h = (host_header or "").strip()
    if not h or "@" in h or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in h):
        return ""
    if h.startswith("["):  # bracketed IPv6 literal, e.g. "[::1]:8765"
        end = h.find("]")
        if end == -1:
            return ""
        rest = h[end + 1 :]
        if rest and not (rest.startswith(":") and rest[1:].isdigit()):
            return ""
        return h[1:end].lower()
    if ":" in h:
        host, _, port = h.rpartition(":")
        if not port.isdigit() or not host:
            return ""
        return host.lower()
    return h.lower()


def _is_local_host(host_header: str) -> bool:
    h = _host_of(host_header)
    return bool(h) and h in _LOCAL_HOSTS


def _is_local_origin(origin_header: str) -> bool:
    o = (origin_header or "").strip()
    if not o or o == "null":
        # No Origin (same-origin/non-browser) or opaque origin: allow Host check to decide.
        return not o
    try:
        from urllib.parse import urlparse

        hostname = (urlparse(o).hostname or "").lower()
    except Exception:
        return False
    return hostname in _LOCAL_HOSTS


def _safe_snapshot_name(filename: str) -> str:
    name = Path(filename).name
    if name != filename or "/" in filename or "\\" in filename:
        raise HTTPException(status_code=400, detail="invalid filename")
    if not name.lower().endswith(".png"):
        raise HTTPException(status_code=400, detail="invalid filename")
    for ch in name:
        if not (ch.isalnum() or ch in "._-"):
            raise HTTPException(status_code=400, detail="invalid filename")
    return name


def create_app(
    *,
    data_dir: str | Path = "data",
    snapshots_dir: str | Path = "snapshots",
    overlay_only: bool = False,
    store: EventStore | None = None,
    supervisor: StreamSupervisor | None = None,
    broadcaster: WSBroadcaster | None = None,
    initial_source: str | None = None,
    initial_source_type: str | None = None,
) -> FastAPI:
    data_dir = Path(data_dir)
    snapshots_dir = Path(snapshots_dir)
    if store is None:
        store = EventStore(data_dir=data_dir, snapshots_dir=snapshots_dir)
    broadcaster = broadcaster or WSBroadcaster()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.loop = asyncio.get_running_loop()
        try:
            yield
        finally:
            try:
                app.state.supervisor.stop()
            except Exception:
                pass

    app = FastAPI(title="Live Meteor Shower Tracker", version="0.1.0", lifespan=lifespan)

    @app.middleware("http")
    async def _local_guard(request: Request, call_next):
        # Defense against DNS rebinding / cross-site control of the local API.
        if not _is_local_host(request.headers.get("host", "")):
            return JSONResponse(status_code=403, content={"detail": "forbidden host"})
        origin = request.headers.get("origin")
        if origin and not _is_local_origin(origin):
            return JSONResponse(status_code=403, content={"detail": "forbidden origin"})
        return await call_next(request)

    app.state.store = store
    app.state.initial_source = {"source": initial_source, "source_type": initial_source_type}
    app.state.data_dir = data_dir
    app.state.snapshots_dir = snapshots_dir
    app.state.broadcaster = broadcaster
    try:
        provider = resolve_provider("default")
    except Exception:
        provider = ProviderStatus(
            requested="default",
            selected="CPUExecutionProvider",
            available=["CPUExecutionProvider"],
            fallback_reason="provider probe failed",
        )
    app.state.health = HealthStatus(status="ok", ingest_state="STOPPED", provider=provider)
    app.state.loop = None

    def _broadcast(envelope: WSEnvelope, *, overlay_only_msg: bool = False) -> None:
        broadcaster.schedule(app.state.loop, envelope, overlay_only=overlay_only_msg)

    def on_event(event: MeteorEvent) -> None:
        stored, accepted = store.add_event(event)
        _broadcast(WSEnvelope(type="meteor_event", payload=stored.model_dump(mode="json")))
        _broadcast(WSEnvelope(type="counter_state", payload=store.counter.model_dump(mode="json")))

    def on_health(health: HealthStatus) -> None:
        app.state.health = health
        _broadcast(WSEnvelope(type="health", payload=health.model_dump(mode="json")))

    def on_state(state: str, payload: dict[str, Any]) -> None:
        h = app.state.health
        if h.ingest_state != state:
            app.state.health = HealthStatus.model_validate(
                {**h.model_dump(mode="json"), "ingest_state": state}
            )
        # health broadcast handled by on_health from supervisor; avoid duplicate

    if supervisor is None:
        supervisor = StreamSupervisor(
            on_event=on_event,
            on_health=on_health,
            on_state=on_state,
            data_dir=str(data_dir),
            snapshots_dir=str(snapshots_dir),
            clips_dir=str(data_dir / "clips"),
        )
    else:
        supervisor.on_event = on_event
        supervisor.on_health = on_health
        supervisor.on_state = on_state
        supervisor.data_dir = str(data_dir)
        supervisor.snapshots_dir = str(snapshots_dir)
    app.state.supervisor = supervisor

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> Response:
        # Browsers probe this by default; the page uses an inline SVG icon.
        return Response(status_code=204)

    @app.get("/overlay")
    def overlay() -> FileResponse:
        return FileResponse(STATIC_DIR / "overlay.html")

    @app.get("/api/overlay/state")
    def overlay_state() -> dict[str, Any]:
        return store.get_overlay_state()

    @app.get("/api/overlay/style")
    def overlay_style_get() -> dict[str, Any]:
        return load_style(app.state.data_dir)

    @app.put("/api/overlay/style")
    async def overlay_style_put(payload: dict[str, Any]) -> dict[str, Any]:
        try:
            style = save_style(app.state.data_dir, payload)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        _broadcast(WSEnvelope(type="overlay_style", payload=style))
        return style

    @app.websocket("/ws/overlay")
    async def ws_overlay(ws: WebSocket) -> None:
        # HTTP middleware does not cover WebSocket scopes; enforce the same local-only policy.
        if not _is_local_host(ws.headers.get("host", "")):
            await ws.close(code=1008)
            return
        origin = ws.headers.get("origin")
        if origin and not _is_local_origin(origin):
            await ws.close(code=1008)
            return
        await ws.accept()
        broadcaster.overlay_clients.add(ws)
        try:
            await ws.send_json(
                WSEnvelope(type="hello", payload={"message": "overlay"}).model_dump(mode="json")
            )
            await ws.send_json(
                WSEnvelope(
                    type="counter_state", payload=store.counter.model_dump(mode="json")
                ).model_dump(mode="json")
            )
            await ws.send_json(
                WSEnvelope(
                    type="health", payload=app.state.health.model_dump(mode="json")
                ).model_dump(mode="json")
            )
            while True:
                msg = await ws.receive()
                if msg.get("type") == "websocket.disconnect":
                    break
        except WebSocketDisconnect:
            pass
        finally:
            broadcaster.overlay_clients.discard(ws)

    if overlay_only:
        return app

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/i18n.json", include_in_schema=False)
    def i18n_json() -> FileResponse:
        return FileResponse(STATIC_DIR / "i18n.json", media_type="application/json")

    @app.get("/api/initial-source")
    def initial_source_route() -> dict[str, Any]:
        return {
            "source": app.state.initial_source.get("source"),
            "source_type": app.state.initial_source.get("source_type"),
        }

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return app.state.health.model_dump(mode="json")

    @app.get("/api/events")
    def events(limit: int = 100) -> dict[str, Any]:
        items = store.list_events(limit=limit)
        return {"items": [e.model_dump(mode="json") for e in items]}

    @app.delete("/api/history")
    async def history_clear() -> dict[str, Any]:
        c = store.clear_history()
        _broadcast(WSEnvelope(type="counter_state", payload=c.model_dump(mode="json")))
        return c.model_dump(mode="json")

    @app.delete("/api/history/date/{date}")
    async def history_clear_date(date: str) -> dict[str, Any]:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")
        c = store.clear_date(date)
        # Clearing a date also removes its highlights artifacts (adversarial
        # review #5): they live beside the run folders and would otherwise
        # linger as servable orphans.
        exports_dir = Path(app.state.data_dir) / "history" / date
        if exports_dir.is_dir():
            for art in exports_dir.glob("highlights-*"):
                try:
                    if art.is_file():
                        art.unlink()
                except OSError:
                    pass
        _broadcast(WSEnvelope(type="counter_state", payload=c.model_dump(mode="json")))
        return {"ok": True, "date": date, "counter": c.model_dump(mode="json")}

    @app.post("/api/history/delete")
    async def history_delete_selected(payload: dict[str, Any]) -> dict[str, Any]:
        ids = payload.get("ids") or []
        if not isinstance(ids, list):
            raise HTTPException(status_code=400, detail="ids must be a list")
        deleted = 0
        for event_id in ids[:1000]:
            if store.delete_event(str(event_id)) is not None:
                deleted += 1
        c = store.counter
        _broadcast(WSEnvelope(type="counter_state", payload=c.model_dump(mode="json")))
        return {"ok": True, "deleted": deleted, "counter": c.model_dump(mode="json")}

    @app.delete("/api/events/{event_id}")
    async def event_delete(event_id: str) -> dict[str, Any]:
        c = store.delete_event(event_id)
        if c is None:
            raise HTTPException(status_code=404, detail="event not found")
        _broadcast(WSEnvelope(type="counter_state", payload=c.model_dump(mode="json")))
        return c.model_dump(mode="json")

    @app.get("/api/profiles")
    def profiles_list() -> dict[str, Any]:
        return {"profiles": load_profiles(app.state.data_dir)}

    @app.put("/api/profiles/{name}")
    async def profiles_save(name: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            saved = save_profile(app.state.data_dir, name, payload)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ok": True, "profiles": saved}

    @app.delete("/api/profiles/{name}")
    def profiles_delete(name: str) -> dict[str, Any]:
        ok = delete_profile(app.state.data_dir, name)
        return {"ok": ok, "profiles": load_profiles(app.state.data_dir)}

    @app.get("/api/detection_grid")
    def detection_grid(rows: int = 6, cols: int = 6) -> dict[str, Any]:
        rows = max(1, min(rows, 26))
        cols = max(1, min(cols, 26))
        items = store.list_events(limit=500)
        return compute_grid([e.model_dump(mode="json") for e in items], rows=rows, cols=cols)

    @app.get("/api/sources/devices")
    def devices() -> dict[str, Any]:
        devs = list_devices()
        return {"devices": [d.__dict__ for d in devs]}

    @app.get("/api/snapshots/{filename}")
    def snapshot(filename: str) -> FileResponse:
        name = _safe_snapshot_name(filename)
        # Legacy flat directory.
        root = snapshots_dir.resolve()
        path = (root / name).resolve()
        if path.is_relative_to(root) and path.is_file():
            return FileResponse(path)
        # History run folders: history/<date>/<run>/snapshots/<name>
        hist_root = (Path(app.state.data_dir) / "history").resolve()
        if hist_root.is_dir():
            for snaps in hist_root.glob("*/*/snapshots"):
                cand = (snaps / name).resolve()
                if cand.is_relative_to(hist_root) and cand.is_file():
                    return FileResponse(cand)
        raise HTTPException(status_code=404, detail="not found")

    @app.get("/api/mask")
    def mask_status() -> dict[str, Any]:
        p = (Path(app.state.data_dir) / "mask.png").resolve()
        return {"active": p.is_file()}

    @app.post("/api/mask")
    async def mask_save(payload: dict[str, Any]) -> dict[str, Any]:
        b64 = str(payload.get("png_base64") or "")
        if "," in b64 and b64.startswith("data:"):
            b64 = b64.split(",", 1)[1]
        try:
            raw = base64.b64decode(b64, validate=True)
        except Exception as e:
            raise HTTPException(status_code=400, detail="png_base64 is not valid base64") from e
        if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise HTTPException(status_code=400, detail="not a PNG image")
        if len(raw) > 8 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="mask image too large (max 8 MB)")
        p = Path(app.state.data_dir) / "mask.png"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(raw)
        return {"ok": True, "active": True}

    @app.delete("/api/mask")
    def mask_delete() -> dict[str, Any]:
        p = Path(app.state.data_dir) / "mask.png"
        existed = p.is_file()
        if existed:
            p.unlink()
        return {"ok": True, "active": False, "deleted": existed}

    @app.get("/api/clips/{filename}")
    def clip(filename: str) -> FileResponse:
        name = Path(filename).name
        if name != filename or "/" in filename or "\\" in filename:
            raise HTTPException(status_code=400, detail="invalid filename")
        if not name.lower().endswith(".mp4"):
            raise HTTPException(status_code=400, detail="invalid filename")
        for ch in name:
            if not (ch.isalnum() or ch in "._-"):
                raise HTTPException(status_code=400, detail="invalid filename")
        # Legacy flat directory.
        root = (Path(app.state.data_dir) / "clips").resolve()
        path = (root / name).resolve()
        if path.is_relative_to(root) and path.is_file():
            return FileResponse(path)
        # History run folders: history/<date>/<run>/clips/<name>
        hist_root = (Path(app.state.data_dir) / "history").resolve()
        if hist_root.is_dir():
            for clips in hist_root.glob("*/*/clips"):
                cand = (clips / name).resolve()
                if cand.is_relative_to(hist_root) and cand.is_file():
                    return FileResponse(cand)
        raise HTTPException(status_code=404, detail="not found")

    @app.post("/api/highlights/export")
    async def highlights_export(payload: dict[str, Any]) -> dict[str, Any]:
        date = str(payload.get("date") or "")
        if not _valid_date(date):
            raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")
        try:
            return await asyncio.to_thread(export_highlights, app.state.data_dir, date)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.get("/api/highlights/export/{date}/{filename}")
    def highlights_file(date: str, filename: str) -> FileResponse:
        if not _valid_date(date):
            raise HTTPException(status_code=404, detail="not found")
        try:
            name = _safe_export_name(filename)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        root = (Path(app.state.data_dir) / "history" / date).resolve()
        path = (root / name).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise HTTPException(status_code=404, detail="not found")
        return FileResponse(path)

    @app.post("/api/stream/start")
    async def stream_start(payload: dict[str, Any]) -> dict[str, Any]:
        config = StreamConfig.model_validate(payload)
        # Attach the active exclusion mask (dashboard editor) unless one was given.
        mask_path = (Path(app.state.data_dir) / "mask.png").resolve()
        if mask_path.is_file() and not config.mask_path:
            config = config.model_copy(update={"mask_path": str(mask_path)})
        run_id = store.begin_run()
        supervisor.snapshots_dir = str(store.current_snapshots_dir())
        supervisor.clips_dir = str(store.current_clips_dir())
        await asyncio.to_thread(supervisor.start, config)
        app.state.health = HealthStatus.model_validate(
            {
                **app.state.health.model_dump(mode="json"),
                "source": redact_url(config.source),
                "ingest_state": "RESOLVING",
            }
        )
        _broadcast(WSEnvelope(type="health", payload=app.state.health.model_dump(mode="json")))
        return {"ok": True, "run_id": run_id, "status": supervisor.status()}

    @app.post("/api/stream/stop")
    async def stream_stop() -> dict[str, Any]:
        await asyncio.to_thread(supervisor.stop)
        app.state.health = HealthStatus.model_validate(
            {**app.state.health.model_dump(mode="json"), "ingest_state": "STOPPED"}
        )
        _broadcast(WSEnvelope(type="health", payload=app.state.health.model_dump(mode="json")))
        return {"ok": True, "status": supervisor.status()}

    @app.get("/api/stream/status")
    def stream_status() -> dict[str, Any]:
        return supervisor.status()

    @app.post("/api/events/{event_id}/confirm")
    async def confirm_event(event_id: str) -> dict[str, Any]:
        c = store.confirm_event(event_id)
        if c is None:
            raise HTTPException(status_code=404, detail="event not found")
        _broadcast(WSEnvelope(type="counter_state", payload=c.model_dump(mode="json")))
        return c.model_dump(mode="json")

    @app.post("/api/events/{event_id}/reject")
    async def reject_event(event_id: str) -> dict[str, Any]:
        c = store.reject_event(event_id)
        if c is None:
            raise HTTPException(status_code=404, detail="event not found")
        _broadcast(WSEnvelope(type="counter_state", payload=c.model_dump(mode="json")))
        return c.model_dump(mode="json")

    @app.post("/api/counter/offset")
    async def counter_offset(payload: dict[str, Any]) -> dict[str, Any]:
        c = store.adjust_counter(base_offset=int(payload.get("base_offset", 0)))
        _broadcast(WSEnvelope(type="counter_state", payload=c.model_dump(mode="json")))
        return c.model_dump(mode="json")

    @app.post("/api/counter/adjust")
    async def counter_adjust(payload: dict[str, Any]) -> dict[str, Any]:
        c = store.adjust_counter(delta=int(payload.get("delta", 0)))
        _broadcast(WSEnvelope(type="counter_state", payload=c.model_dump(mode="json")))
        return c.model_dump(mode="json")

    @app.post("/api/counter/reset")
    async def counter_reset(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        base_offset = payload.get("base_offset")
        c = store.adjust_counter(
            reset=True, base_offset=int(base_offset) if base_offset is not None else None
        )
        _broadcast(WSEnvelope(type="counter_state", payload=c.model_dump(mode="json")))
        return c.model_dump(mode="json")

    @app.patch("/api/counter/config")
    async def counter_config(payload: dict[str, Any]) -> dict[str, Any]:
        if "counting_mode" in payload:
            store.set_counting_mode(str(payload["counting_mode"]))
        if "format_template" in payload:
            try:
                store.set_format_template(str(payload["format_template"]))
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e)) from e
        c = store.counter
        _broadcast(WSEnvelope(type="counter_state", payload=c.model_dump(mode="json")))
        return c.model_dump(mode="json")

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        # HTTP middleware does not cover WebSocket scopes; enforce the same local-only policy.
        if not _is_local_host(ws.headers.get("host", "")):
            await ws.close(code=1008)
            return
        origin = ws.headers.get("origin")
        if origin and not _is_local_origin(origin):
            await ws.close(code=1008)
            return
        await ws.accept()
        broadcaster.clients.add(ws)
        try:
            await ws.send_json(
                WSEnvelope(
                    type="hello", payload={"message": "Live Meteor Shower Tracker"}
                ).model_dump(mode="json")
            )
            await ws.send_json(
                WSEnvelope(
                    type="counter_state", payload=store.counter.model_dump(mode="json")
                ).model_dump(mode="json")
            )
            await ws.send_json(
                WSEnvelope(
                    type="health", payload=app.state.health.model_dump(mode="json")
                ).model_dump(mode="json")
            )
            while True:
                msg = await ws.receive()
                if msg.get("type") == "websocket.disconnect":
                    break
        except WebSocketDisconnect:
            pass
        finally:
            broadcaster.clients.discard(ws)

    return app


def create_overlay_only_app(
    *,
    data_dir: str | Path = "data",
    snapshots_dir: str | Path = "snapshots",
    store: EventStore | None = None,
    broadcaster: WSBroadcaster | None = None,
) -> FastAPI:
    return create_app(
        data_dir=data_dir,
        snapshots_dir=snapshots_dir,
        overlay_only=True,
        store=store,
        broadcaster=broadcaster,
    )
