#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"

# --- 1) Ensure uv is installed (official installer, non-interactive) ---
if ! command -v uv >/dev/null 2>&1; then
  echo "[setup] uv not found. Installing uv..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
  if ! command -v uv >/dev/null 2>&1; then
    echo "[error] uv installation failed. See https://docs.astral.sh/uv/ and try again."
    exit 1
  fi
fi

# --- 2) Ensure FFmpeg is available (best effort) ---
if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "[setup] FFmpeg not found. Trying to install..."
  if command -v brew >/dev/null 2>&1; then
    brew install ffmpeg || true
  elif command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update -qq && sudo apt-get install -y ffmpeg || true
  fi
  if ! command -v ffmpeg >/dev/null 2>&1; then
    echo "[warning] FFmpeg not found. Some sources may fail to load."
    echo "          Install later: macOS 'brew install ffmpeg' / Ubuntu 'sudo apt install ffmpeg' / https://ffmpeg.org"
  fi
fi

# --- 3) Adaptive pipeline: detect hardware, install deps, start server, open browser ---
exec uv run python -m meteortrack.bootstrap --serve --port 8765 "$@"