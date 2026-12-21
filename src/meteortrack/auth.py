from __future__ import annotations

import hmac
from dataclasses import dataclass
from typing import Any

CONTROL = "control"
VIEWER = "viewer"


@dataclass(frozen=True)
class AccessControl:
    """Token-based access with two roles.

    Tokens are supplied by the operator (CLI/env) and kept only in memory;
    nothing is written to disk. An empty token set disables auth (local-only
    mode).
    """

    control_token: str | None = None
    viewer_token: str | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.control_token or self.viewer_token)

    def role_for(self, token: str | None) -> str | None:
        if not token:
            return None
        raw = token.encode("utf-8")
        if self.control_token and hmac.compare_digest(raw, self.control_token.encode("utf-8")):
            return CONTROL
        if self.viewer_token and hmac.compare_digest(raw, self.viewer_token.encode("utf-8")):
            return VIEWER
        return None

    def role_for_http(self, headers: Any, query_token: str | None = None) -> str | None:
        """Token from ?token=, an Authorization bearer header, or the lmst_token cookie."""
        token = query_token
        auth = headers.get("authorization", "") or ""
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
        if not token:
            cookie = headers.get("cookie", "") or ""
            for part in cookie.split(";"):
                name, _, value = part.strip().partition("=")
                if name == "lmst_token":
                    token = value
                    break
        return self.role_for(token)
