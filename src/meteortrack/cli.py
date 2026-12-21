from __future__ import annotations

import argparse
import asyncio
import os
import sys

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
    p.add_argument(
        "--control-token",
        default=os.environ.get("LMST_CONTROL_TOKEN"),
        help="Control-role access token (or env LMST_CONTROL_TOKEN). Required for a non-local host.",
    )
    p.add_argument(
        "--viewer-token",
        default=os.environ.get("LMST_VIEWER_TOKEN"),
        help="Read-only access token (or env LMST_VIEWER_TOKEN).",
    )
    p.add_argument(
        "--tls-cert",
        default=os.environ.get("LMST_TLS_CERT"),
        help="TLS certificate (PEM) for HTTPS/WSS (or env LMST_TLS_CERT).",
    )
    p.add_argument(
        "--tls-key",
        default=os.environ.get("LMST_TLS_KEY"),
        help="TLS private key (PEM) (or env LMST_TLS_KEY).",
    )
    return p


async def _serve(args: argparse.Namespace) -> None:
    broadcaster = WSBroadcaster()
    app = create_app(
        data_dir=args.data_dir,
        snapshots_dir=args.snapshots_dir,
        broadcaster=broadcaster,
        initial_source=args.source,
        initial_source_type=args.source_type,
        control_token=args.control_token,
        viewer_token=args.viewer_token,
    )
    servers: list[uvicorn.Server] = []
    ssl_kwargs = {}
    if args.tls_cert and args.tls_key:
        ssl_kwargs = {"ssl_certfile": args.tls_cert, "ssl_keyfile": args.tls_key}

    main_config = uvicorn.Config(
        app, host=args.host, port=args.port, log_level="info", **ssl_kwargs
    )
    servers.append(uvicorn.Server(main_config))

    if args.overlay_only_port is not None:
        overlay_app = create_overlay_only_app(
            data_dir=args.data_dir,
            snapshots_dir=args.snapshots_dir,
            store=app.state.store,
            broadcaster=broadcaster,
            control_token=args.control_token,
            viewer_token=args.viewer_token,
        )
        overlay_config = uvicorn.Config(
            overlay_app,
            host=args.host,
            port=args.overlay_only_port,
            log_level="info",
            **ssl_kwargs,
        )
        servers.append(uvicorn.Server(overlay_config))

    await asyncio.gather(*(server.serve() for server in servers))


def main(argv: list[str] | None = None) -> int:
    from meteortrack.bootstrap import ensure_vendor_metdetpy

    args = build_parser().parse_args(argv)
    local = args.host in ("127.0.0.1", "localhost", "::1")
    if not local and not args.control_token:
        print(
            "[error] remote access needs --control-token (or LMST_CONTROL_TOKEN).",
            file=sys.stderr,
        )
        return 2
    if (args.tls_cert is None) != (args.tls_key is None):
        print("[error] --tls-cert and --tls-key must be given together.", file=sys.stderr)
        return 2
    if not local and not args.tls_cert:
        print(
            "[warning] remote access without TLS: tokens travel unencrypted on the network.",
            file=sys.stderr,
        )
    if not ensure_vendor_metdetpy():
        return 1
    asyncio.run(_serve(args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

