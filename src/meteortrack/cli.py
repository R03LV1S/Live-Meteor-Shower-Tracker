from __future__ import annotations

import argparse
import asyncio

import uvicorn

from meteortrack.server.app import create_app, create_overlay_only_app
from meteortrack.server.broadcaster import WSBroadcaster


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="meteor-track", description="Run Live Meteor Shower Tracker local server")
    p.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    p.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    p.add_argument("--data-dir", default="data")
    p.add_argument("--snapshots-dir", default="snapshots")
    p.add_argument("--overlay-only-port", type=int, default=None, help="Optional read-only overlay listener port")
    p.add_argument("--source", default=None, help="Pre-fill source (e.g. path dragged onto run.bat)")
    p.add_argument("--source-type", default=None, choices=["file", "network", "platform", "device"], help="Source type for --source")
    return p


async def _serve(args: argparse.Namespace) -> None:
    broadcaster = WSBroadcaster()
    app = create_app(
        data_dir=args.data_dir,
        snapshots_dir=args.snapshots_dir,
        broadcaster=broadcaster,
        initial_source=args.source,
        initial_source_type=args.source_type,
    )
    servers: list[uvicorn.Server] = []

    main_config = uvicorn.Config(app, host=args.host, port=args.port, log_level="info")
    servers.append(uvicorn.Server(main_config))

    if args.overlay_only_port is not None:
        overlay_app = create_overlay_only_app(
            data_dir=args.data_dir,
            snapshots_dir=args.snapshots_dir,
            store=app.state.store,
            broadcaster=broadcaster,
        )
        overlay_config = uvicorn.Config(
            overlay_app, host=args.host, port=args.overlay_only_port, log_level="info"
        )
        servers.append(uvicorn.Server(overlay_config))

    await asyncio.gather(*(server.serve() for server in servers))


def main(argv: list[str] | None = None) -> int:
    from meteortrack.bootstrap import ensure_vendor_metdetpy

    args = build_parser().parse_args(argv)
    if not ensure_vendor_metdetpy():
        return 1
    asyncio.run(_serve(args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

