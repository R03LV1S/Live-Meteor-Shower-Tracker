#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
exec uv run meteor-track --host 127.0.0.1 --port 8765 "$@"

