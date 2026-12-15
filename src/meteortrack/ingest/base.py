from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from meteortrack.contracts import ResolvedStream, StreamConfig


@dataclass
class ProbeResult:
    ok: bool
    is_live: bool = True
    detail: str | None = None


class StreamResolver(Protocol):
    name: str

    def can_resolve(self, config: StreamConfig) -> bool: ...

    def resolve(self, config: StreamConfig) -> ResolvedStream: ...
