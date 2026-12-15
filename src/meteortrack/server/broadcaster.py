from __future__ import annotations

import asyncio

from fastapi import WebSocket

from meteortrack.contracts import WSEnvelope


class WSBroadcaster:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()
        self.overlay_clients: set[WebSocket] = set()

    async def broadcast(self, envelope: WSEnvelope, *, overlay_only: bool = False) -> None:
        msg = envelope.model_dump(mode="json")
        targets = (
            list(self.overlay_clients)
            if overlay_only
            else (list(self.clients) + list(self.overlay_clients))
        )
        dead: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_json(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)
            self.overlay_clients.discard(ws)

    def schedule(
        self,
        loop: asyncio.AbstractEventLoop | None,
        envelope: WSEnvelope,
        *,
        overlay_only: bool = False,
    ) -> None:
        if loop and loop.is_running():
            asyncio.run_coroutine_threadsafe(
                self.broadcast(envelope, overlay_only=overlay_only), loop
            )
