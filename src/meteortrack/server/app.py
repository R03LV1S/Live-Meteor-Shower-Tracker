from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
import threading
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response

from meteortrack import __version__
from meteortrack.analytics import AnalyticsDB
from meteortrack.astronomy import night_info
from meteortrack.auth import CONTROL, AccessControl
from meteortrack.camera import calibration, load_camera, save_camera
from meteortrack.contracts import (
    HealthStatus,
    MeteorEvent,
    ProviderStatus,
    StreamConfig,
    WSEnvelope,
)
from meteortrack.darkness_guard import DarknessGuard
from meteortrack.detection_grid import compute_grid
from meteortrack.events.store import EventStore
from meteortrack.export import events_csv, imo_report, summary_markdown
from meteortrack.gmn import build_bundle
from meteortrack.highlights import (
    _safe_export_name,
    _valid_date,
    abort_export,
    prepare_export,
    run_export,
)
from meteortrack.ingest.devices import list_devices
from meteortrack.ingest.multi_camera import MultiCameraManager
from meteortrack.ingest.resolver import check_browser_cookies, is_valid_netscape_cookies
from meteortrack.ingest.supervisor import StreamSupervisor
from meteortrack.manifest import build_manifest, write_manifest
from meteortrack.observer import load_observer, save_observer
from meteortrack.overlay_style import load_style, save_style
from meteortrack.profiles import delete_profile, load_profiles, save_profile
from meteortrack.redaction import redact_url
from meteortrack.runtime.capabilities import probe_capabilities
from meteortrack.runtime.providers import resolve_provider
from meteortrack.server.broadcaster import WSBroadcaster
from meteortrack.showers import active_showers, best_shower
from meteortrack.triangulation import TriangulationRequest, triangulate_events
from meteortrack.zhr import estimate_for_records

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"

# Local-only control plane: reject DNS-rebinding / cross-origin requests.
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

# Static shell pages that must load before a token can be entered.
_PUBLIC_PATHS = {
    "/",
    "/index.html",
    "/app.js",
    "/styles.css",
    "/i18n.json",
    "/overlay",
    "/overlay.html",
    "/favicon.ico",
}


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
    camera_factory: Callable[[], Any] | None = None,
    control_token: str | None = None,
    viewer_token: str | None = None,
) -> FastAPI:
    data_dir = Path(data_dir)
    snapshots_dir = Path(snapshots_dir)
    if store is None:
        store = EventStore(data_dir=data_dir, snapshots_dir=snapshots_dir)
    analytics = AnalyticsDB(data_dir)
    broadcaster = broadcaster or WSBroadcaster()
    access = AccessControl(control_token=control_token, viewer_token=viewer_token)
    if camera_factory is None:

        def camera_factory() -> StreamSupervisor:
            return StreamSupervisor(
                data_dir=str(data_dir),
                snapshots_dir=str(snapshots_dir),
                clips_dir=str(data_dir / "clips"),
            )

    camera_manager = MultiCameraManager(store=store, supervisor_factory=camera_factory)

    async def _darkness_guard_loop(guard: DarknessGuard) -> None:
        while True:
            try:
                action = await asyncio.to_thread(guard.tick)
                if action:
                    logger.info("darkness guard: %s", action)
            except Exception:
                logger.warning("darkness guard tick failed", exc_info=True)
            await asyncio.sleep(60)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.loop = asyncio.get_running_loop()
        guard_task = None
        if app.state.supervisor is not None:
            app.state.darkness_guard = DarknessGuard(
                supervisor=lambda: app.state.supervisor,
                settings=lambda: load_observer(app.state.data_dir),
                sky=lambda: app.state.sky,
            )
            guard_task = asyncio.create_task(_darkness_guard_loop(app.state.darkness_guard))
        try:
            yield
        finally:
            if guard_task is not None:
                guard_task.cancel()
                try:
                    await guard_task
                except asyncio.CancelledError:
                    pass
            try:
                camera_manager.stop_all()
            except Exception:
                pass
            try:
                app.state.supervisor.stop()
            except Exception:
                pass

    app = FastAPI(title="Live Meteor Shower Tracker", version=__version__, lifespan=lifespan)

    @app.middleware("http")
    async def _access_guard(request: Request, call_next):
        # Defense against DNS rebinding / cross-site control of the local API.
        # Remote hosts are only allowed once token access is enabled.
        if not _is_local_host(request.headers.get("host", "")) and not access.enabled:
            return JSONResponse(status_code=403, content={"detail": "forbidden host"})
        origin = request.headers.get("origin")
        if origin and not _is_local_origin(origin) and not access.enabled:
            return JSONResponse(status_code=403, content={"detail": "forbidden origin"})
        if access.enabled:
            public = request.method in ("GET", "HEAD") and request.url.path in _PUBLIC_PATHS
            if not public:
                role = access.role_for_http(
                    request.headers, request.query_params.get("token")
                )
                if role is None:
                    return JSONResponse(
                        status_code=401,
                        content={"detail": "access token required"},
                        headers={"WWW-Authenticate": "Bearer"},
                    )
                if role != CONTROL and request.method not in ("GET", "HEAD", "OPTIONS"):
                    return JSONResponse(status_code=403, content={"detail": "read-only access"})
        return await call_next(request)

    app.state.store = store
    app.state.initial_source = {"source": initial_source, "source_type": initial_source_type}
    app.state.data_dir = data_dir
    app.state.snapshots_dir = snapshots_dir
    app.state.broadcaster = broadcaster
    app.state.cameras = camera_manager
    app.state.analytics = analytics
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

    app.state.sky = {}

    def on_sky(metrics: dict[str, Any]) -> None:
        app.state.sky = metrics
        _broadcast(WSEnvelope(type="stats", payload=metrics))

    if supervisor is not None:
        supervisor.on_sky = on_sky

    def _latest_frame_size() -> tuple[int, int] | None:
        try:
            for ev in store.list_events(limit=50):
                vs = (ev.raw or {}).get("video_size")
                if isinstance(vs, (list, tuple)) and len(vs) == 2:
                    return int(vs[0]), int(vs[1])
        except Exception:
            pass
        return None

    def _write_run_manifest(
        config: StreamConfig,
        run_date: str,
        rid: str,
        mask_path: Path | None,
        cam: dict[str, Any],
    ) -> None:
        try:
            try:
                provider_info = resolve_provider(config.provider).model_dump(mode="json")
            except Exception:
                provider_info = {"requested": config.provider, "selected": None}
            manifest = build_manifest(
                run_id=rid,
                date=run_date,
                config=config,
                provider=provider_info,
                mask_path=mask_path if mask_path and mask_path.is_file() else None,
                repo_root=Path(__file__).resolve().parents[3],
                shower=best_shower(datetime.now(UTC).date()),
                camera=cam,
            )
            write_manifest(Path(app.state.data_dir) / "history" / run_date / rid, manifest)
        except Exception:
            logger.warning("could not write session manifest", exc_info=True)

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
        # HTTP middleware does not cover WebSocket scopes; enforce the same policy.
        if not _is_local_host(ws.headers.get("host", "")) and not access.enabled:
            await ws.close(code=1008)
            return
        origin = ws.headers.get("origin")
        if origin and not _is_local_origin(origin) and not access.enabled:
            await ws.close(code=1008)
            return
        if access.enabled and access.role_for_http(
            ws.headers, ws.query_params.get("token")
        ) is None:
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

    @app.get("/styles.css", include_in_schema=False)
    def styles_css() -> FileResponse:
        return FileResponse(STATIC_DIR / "styles.css", media_type="text/css")

    @app.get("/app.js", include_in_schema=False)
    def app_js() -> FileResponse:
        return FileResponse(STATIC_DIR / "app.js", media_type="application/javascript")

    @app.get("/api/initial-source")
    def initial_source_route() -> dict[str, Any]:
        return {
            "source": app.state.initial_source.get("source"),
            "source_type": app.state.initial_source.get("source_type"),
        }

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return app.state.health.model_dump(mode="json")

    @app.get("/api/capabilities")
    def capabilities() -> dict[str, Any]:
        cached = getattr(app.state, "capabilities_cache", None)
        if cached is None:
            cached = probe_capabilities()
            app.state.capabilities_cache = cached
        return cached

    @app.get("/api/sky")
    def sky() -> dict[str, Any]:
        return app.state.sky or {}

    @app.get("/api/analytics/summary")
    def analytics_summary(days: int = 30) -> dict[str, Any]:
        return analytics.summary(days=days or None)

    @app.post("/api/analytics/refresh")
    def analytics_refresh() -> dict[str, Any]:
        analytics.sync(force=True)
        return analytics.summary(days=None)

    @app.get("/api/events")
    def events(limit: int = 100) -> dict[str, Any]:
        items = store.list_events(limit=limit)
        return {"items": [e.model_dump(mode="json") for e in items]}

    @app.get("/api/export/events.csv")
    def export_events_csv(date: str | None = None) -> Response:
        if date is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")
        body = events_csv(store.records_for_date(date))
        name = f"meteors-{date or 'all'}.csv"
        return Response(
            content=body,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    @app.get("/api/export/imo.txt")
    def export_imo_report(
        date: str | None = None,
        observer: str = "",
        location: str = "",
        shower: str = "",
    ) -> Response:
        if date is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")
        day = date or datetime.now(UTC).strftime("%Y-%m-%d")
        body = imo_report(
            store.records_for_date(date),
            date=day,
            version=__version__,
            observer=observer,
            location=location,
            shower=shower,
        )
        return Response(
            content=body,
            media_type="text/plain",
            headers={"Content-Disposition": f'attachment; filename="imo-report-{day}.txt"'},
        )

    @app.get("/api/export/summary.md")
    def export_summary(date: str | None = None) -> Response:
        if date is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")
        day = date or datetime.now(UTC).strftime("%Y-%m-%d")
        day_date = datetime.strptime(day, "%Y-%m-%d").date()
        obs = load_observer(app.state.data_dir)
        night = None
        if obs.get("latitude") is not None and obs.get("longitude") is not None:
            try:
                night = night_info(day_date, float(obs["latitude"]), float(obs["longitude"]))
            except Exception:
                night = None
        body = summary_markdown(
            store.records_for_date(date),
            date=day,
            version=__version__,
            observer=obs,
            night=night,
            shower=best_shower(day_date),
        )
        return Response(
            content=body,
            media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="meteor-summary-{day}.md"'},
        )

    @app.get("/api/export/gmn/{date}")
    def export_gmn(date: str, station: str = "UNKNOWN") -> Response:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")
        blob = build_bundle(app.state.data_dir, date, station)
        return Response(
            content=blob,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="gmn-{date}.zip"'},
        )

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
        # ...and its progress-registry entry, so polling after a clear reports
        # "idle" instead of a stale result whose file no longer exists (audit #7).
        with app.state.export_registry_lock:
            app.state.export_registry.pop(date, None)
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

    @app.get("/api/observer")
    def observer_get() -> dict[str, Any]:
        return load_observer(app.state.data_dir)

    @app.put("/api/observer")
    def observer_put(payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return save_observer(app.state.data_dir, payload)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.get("/api/astronomy/night")
    def astronomy_night(date: str | None = None) -> dict[str, Any]:
        obs = load_observer(app.state.data_dir)
        lat, lon = obs.get("latitude"), obs.get("longitude")
        if lat is None or lon is None:
            raise HTTPException(status_code=400, detail="observer location not set")
        if date is None:
            day = (datetime.now(UTC) - timedelta(hours=12)).date()
        else:
            try:
                day = datetime.strptime(date, "%Y-%m-%d").date()
            except ValueError as e:
                raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD") from e
        return night_info(day, float(lat), float(lon))

    @app.get("/api/camera")
    def camera_get() -> dict[str, Any]:
        cam = load_camera(app.state.data_dir)
        return {**cam, "calibration": calibration(cam, _latest_frame_size())}

    @app.put("/api/camera")
    def camera_put(payload: dict[str, Any]) -> dict[str, Any]:
        try:
            cam = save_camera(app.state.data_dir, payload)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {**cam, "calibration": calibration(cam, _latest_frame_size())}

    @app.get("/api/showers")
    def showers(date: str | None = None) -> dict[str, Any]:
        if date is None:
            day = (datetime.now(UTC) - timedelta(hours=12)).date()
        else:
            try:
                day = datetime.strptime(date, "%Y-%m-%d").date()
            except ValueError as e:
                raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD") from e
        active = active_showers(day)
        return {"date": day.isoformat(), "active": active, "best": active[0] if active else None}

    @app.get("/api/zhr")
    def zhr_estimate(date: str | None = None) -> dict[str, Any]:
        if date is None:
            day = (datetime.now(UTC) - timedelta(hours=12)).date()
        else:
            try:
                day = datetime.strptime(date, "%Y-%m-%d").date()
            except ValueError as e:
                raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD") from e
        start = datetime(day.year, day.month, day.day, 12, tzinfo=UTC)
        end = start + timedelta(days=1)
        records = [
            e.model_dump(mode="json")
            for e in store.list_events(limit=2000)
            if start <= e.occurred_at_utc < end
        ]
        return estimate_for_records(
            records,
            shower=best_shower(day),
            observer=load_observer(app.state.data_dir),
        )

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

    # Per-date export progress registry (EGM cycle #3). Lives on app.state so
    # each TestClient/app instance is isolated; ephemeral by design — after a
    # server restart the progress endpoint honestly reports "idle".
    # Each entry carries a per-run token: the gate releases inside run_export
    # BEFORE this worker writes its terminal state, so a newer export for the
    # same date can register "running" in between — a stale worker must never
    # clobber it (Goldfish #4). Writers compare-and-set on the token.
    app.state.export_registry = {}
    app.state.export_registry_lock = threading.Lock()
    app.state.export_workers = []  # test seam: join workers to drain deterministically
    app.state._export_run_counter = 0

    @app.post(
        "/api/highlights/export",
        responses={
            202: {
                "description": (
                    "Export started; poll GET /api/highlights/export/progress/{date}"
                )
            }
        },
    )
    async def highlights_export(payload: dict[str, Any]) -> JSONResponse:
        date = str(payload.get("date") or "")
        if not _valid_date(date):
            raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")
        # Synchronous validation phase: every 400 case (bad date, busy, no
        # clips, cap) resolves before anything spawns; the gate is held from
        # here until the worker's finally, so 202 never lies about a queue.
        try:
            ctx = await asyncio.to_thread(prepare_export, app.state.data_dir, date)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        total = len(ctx["clips"])
        registry: dict[str, Any] = app.state.export_registry
        reg_lock: threading.Lock = app.state.export_registry_lock
        app.state._export_run_counter += 1
        token = app.state._export_run_counter

        def _entry_locked() -> dict[str, Any] | None:
            entry = registry.get(date)
            if entry is not None and entry.get("_token") != token:
                return None  # a newer export for this date owns the entry
            return entry

        with reg_lock:
            registry[date] = {
                "state": "running",
                "done": 0,
                "total": total,
                "_token": token,
            }

        def on_progress(done: int, tot: int) -> None:
            with reg_lock:
                entry = _entry_locked()
                if entry is not None and entry.get("state") == "running":
                    # (done, total) from the callback are authoritative: the
                    # probe phase may drop unreadable clips (Goldfish #9).
                    # High-water clamp: a stitch->zip fallback restarts its
                    # counter at 1 and must never show regression (audit #1).
                    entry["done"] = max(entry["done"], done)
                    entry["total"] = tot

        def worker(holder: dict[str, Any]) -> None:
            try:
                result = run_export(ctx, on_progress=on_progress)
            except Exception as e:  # noqa: BLE001 - any failure surfaces to the poller
                with reg_lock:
                    entry = _entry_locked()
                    if entry is not None:
                        entry.update({"state": "failed", "result": None, "error": str(e)})
                return
            finally:
                # Prune this finished thread from the test/drain seam so the
                # list cannot grow for the app's lifetime (audit #4).
                th = holder.get("th")
                if th is not None:
                    try:
                        app.state.export_workers.remove(th)
                    except ValueError:
                        pass
            with reg_lock:
                entry = _entry_locked()
                if entry is not None:
                    # Preserve the last authoritative done/total from progress.
                    entry.update({"state": "done", "result": result, "error": None})

        holder: dict[str, Any] = {}
        try:
            th = threading.Thread(
                target=worker, args=(holder,), name=f"highlights-export-{date}", daemon=True
            )
            app.state.export_workers.append(th)
            holder["th"] = th
            th.start()
        except Exception as spawn_err:
            # Thread spawn failed: release the gate and never keep a 202.
            try:
                app.state.export_workers.remove(th)
            except (NameError, ValueError):
                pass
            abort_export()
            with reg_lock:
                entry = _entry_locked()
                if entry is not None:
                    registry.pop(date, None)
            raise HTTPException(
                status_code=500, detail="could not start export worker"
            ) from spawn_err

        # NOTE: `total` here is the PREPARED clip count; once progress ticks
        # fire, the registry total (post-probe) is authoritative (audit #10).
        return JSONResponse(
            status_code=202, content={"started": True, "date": date, "total": total}
        )

    # Registered BEFORE the {date}/{filename} route so the literal "progress"
    # segment can never be captured as a date parameter (Goldfish #3).
    # Invalid date -> 404, consistent with the sibling file route.
    @app.get("/api/highlights/export/progress/{date}")
    def highlights_progress(date: str) -> dict[str, Any]:
        if not _valid_date(date):
            raise HTTPException(status_code=404, detail="not found")
        registry: dict[str, Any] = app.state.export_registry
        with app.state.export_registry_lock:
            entry = registry.get(date)
            entry = {k: v for k, v in entry.items() if not k.startswith("_")} if entry else None
        if entry is None:
            return {"date": date, "state": "idle", "done": 0, "total": 0}
        return {"date": date, **entry}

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

    _COOKIES_FILE_MAX_BYTES = 2 * 1024 * 1024

    def _stored_cookies_path() -> Path:
        return (Path(app.state.data_dir) / "cookies.txt").resolve()

    def _stored_cookies_status() -> dict[str, Any]:
        p = _stored_cookies_path()
        if not p.is_file():
            return {"loaded": False, "size_bytes": 0}
        try:
            raw = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return {"loaded": False, "size_bytes": 0}
        if not is_valid_netscape_cookies(raw):
            return {"loaded": False, "size_bytes": 0}
        return {"loaded": True, "size_bytes": p.stat().st_size}

    def _apply_cookies_file_payload(payload: dict[str, Any]) -> dict[str, Any]:
        out = dict(payload)
        use_file = bool(out.pop("use_cookies_file", False))
        if str(out.get("cookies_from_browser") or "").strip().lower() == "file":
            use_file = True
            out.pop("cookies_from_browser", None)
        if use_file:
            st = _stored_cookies_status()
            if not st["loaded"]:
                raise HTTPException(
                    status_code=400,
                    detail="No imported cookies.txt found. Click Import cookies.txt first.",
                )
            out["cookies_from_browser"] = None
            out["cookies_file"] = str(_stored_cookies_path())
        return out

    @app.get("/api/cookies/check")
    def cookies_check(browser: str = "") -> dict[str, Any]:
        return check_browser_cookies(browser)

    @app.get("/api/cookies/status")
    def cookies_status() -> dict[str, Any]:
        return _stored_cookies_status()

    @app.post("/api/cookies/upload")
    def cookies_upload(payload: dict[str, Any]) -> dict[str, Any]:
        content = payload.get("content")
        if not isinstance(content, str):
            raise HTTPException(status_code=400, detail="content must be text")
        raw = content.encode("utf-8")
        if len(raw) > _COOKIES_FILE_MAX_BYTES:
            raise HTTPException(status_code=413, detail="cookies.txt is too large (max 2 MB)")
        if not is_valid_netscape_cookies(content):
            raise HTTPException(
                status_code=400,
                detail="File does not look like a Netscape cookies.txt export. Export with a cookies.txt extension.",
            )
        target = _stored_cookies_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_bytes(raw)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, target)
        return {"loaded": True, "size_bytes": len(raw)}

    @app.delete("/api/cookies")
    def cookies_clear() -> dict[str, Any]:
        target = _stored_cookies_path()
        if target.is_file():
            try:
                target.write_text("", encoding="utf-8")
            except OSError as e:
                raise HTTPException(status_code=500, detail="could not clear cookies.txt") from e
        return {"loaded": False, "size_bytes": 0}

    @app.post("/api/cookies/setup-bridge")
    def cookies_setup_bridge() -> dict[str, Any]:
        ext_dir = (Path(__file__).resolve().parents[3] / "companion_extension").resolve()
        if not (ext_dir / "manifest.json").is_file():
            raise HTTPException(status_code=404, detail="companion_extension folder not found")
        if os.name == "nt":
            try:
                subprocess.Popen(["explorer.exe", str(ext_dir)])
            except OSError:
                pass
        elif sys.platform == "darwin":
            try:
                subprocess.Popen(["open", str(ext_dir)])
            except OSError:
                pass
        else:
            try:
                subprocess.Popen(["xdg-open", str(ext_dir)])
            except OSError:
                pass
        return {"ok": True, "path": str(ext_dir)}

    @app.post("/api/stream/start")
    async def stream_start(payload: dict[str, Any]) -> dict[str, Any]:
        config = StreamConfig.model_validate(_apply_cookies_file_payload(payload))
        # Attach the active exclusion mask (dashboard editor) unless one was given.
        mask_path = (Path(app.state.data_dir) / "mask.png").resolve()
        if mask_path.is_file() and not config.mask_path:
            config = config.model_copy(update={"mask_path": str(mask_path)})
        cam = load_camera(app.state.data_dir)
        scale = calibration(cam, _latest_frame_size()).get("pixel_scale_px_per_deg")
        if scale:
            config = config.model_copy(update={"plate_scale_px_per_deg": scale})
        run_id = store.begin_run()
        supervisor.snapshots_dir = str(store.current_snapshots_dir())
        supervisor.clips_dir = str(store.current_clips_dir())
        run_date, rid = store.current_run or ("", run_id)
        if run_date and rid:
            _write_run_manifest(config, run_date, rid, mask_path, cam)
        await asyncio.to_thread(supervisor.start, config)
        guard = getattr(app.state, "darkness_guard", None)
        if guard is not None:
            guard.user_started()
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
        guard = getattr(app.state, "darkness_guard", None)
        if guard is not None:
            guard.user_stopped()
        app.state.health = HealthStatus.model_validate(
            {**app.state.health.model_dump(mode="json"), "ingest_state": "STOPPED"}
        )
        _broadcast(WSEnvelope(type="health", payload=app.state.health.model_dump(mode="json")))
        return {"ok": True, "status": supervisor.status()}

    @app.get("/api/stream/status")
    def stream_status() -> dict[str, Any]:
        return supervisor.status()

    @app.get("/api/cameras")
    def cameras_list() -> dict[str, Any]:
        return {"items": camera_manager.list()}

    @app.post("/api/triangulate")
    def triangulate(payload: TriangulationRequest) -> dict[str, Any]:
        rec_a = store.get_record(payload.event_a)
        rec_b = store.get_record(payload.event_b)
        if rec_a is None or rec_b is None:
            raise HTTPException(status_code=404, detail="event not found")
        try:
            return triangulate_events(rec_a, rec_b, payload.camera_a, payload.camera_b)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.post("/api/cameras/start")
    async def cameras_start(payload: dict[str, Any]) -> dict[str, Any]:
        sid = str(payload.get("id") or "").strip()
        if not sid:
            raise HTTPException(status_code=400, detail="id is required")
        try:
            clean = _apply_cookies_file_payload({k: v for k, v in payload.items() if k != "id"})
            config = StreamConfig.model_validate(clean)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
        mask_path = (Path(app.state.data_dir) / "mask.png").resolve()
        if mask_path.is_file() and not config.mask_path:
            config = config.model_copy(update={"mask_path": str(mask_path)})
        cam = load_camera(app.state.data_dir)
        scale = calibration(cam, _latest_frame_size()).get("pixel_scale_px_per_deg")
        if scale:
            config = config.model_copy(update={"plate_scale_px_per_deg": scale})
        try:
            item = await asyncio.to_thread(camera_manager.start, sid, config)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        _write_run_manifest(config, item["date"], item["run_id"], mask_path, cam)
        return item

    @app.post("/api/cameras/stop")
    async def cameras_stop(payload: dict[str, Any]) -> dict[str, Any]:
        sid = str(payload.get("id") or "").strip()
        ok = await asyncio.to_thread(camera_manager.stop, sid)
        return {"ok": ok, "id": sid}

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
        # HTTP middleware does not cover WebSocket scopes; enforce the same policy.
        if not _is_local_host(ws.headers.get("host", "")) and not access.enabled:
            await ws.close(code=1008)
            return
        origin = ws.headers.get("origin")
        if origin and not _is_local_origin(origin) and not access.enabled:
            await ws.close(code=1008)
            return
        if access.enabled:
            role = access.role_for_http(ws.headers, ws.query_params.get("token"))
            if role != CONTROL:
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
    control_token: str | None = None,
    viewer_token: str | None = None,
) -> FastAPI:
    return create_app(
        data_dir=data_dir,
        snapshots_dir=snapshots_dir,
        overlay_only=True,
        store=store,
        broadcaster=broadcaster,
        control_token=control_token,
        viewer_token=viewer_token,
    )
