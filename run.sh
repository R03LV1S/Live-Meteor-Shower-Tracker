#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"

# --- 0) One-time: offer a desktop/home shortcut ---
LMST_MARKER="$HOME/.config/live-meteor-shower-tracker/shortcut_prompted"
mkdir -p "$(dirname "$LMST_MARKER")" 2>/dev/null || true
if [ ! -f "$LMST_MARKER" ]; then
  if [ -t 0 ]; then
    printf 'Create a "Live Meteor Shower Tracker" desktop shortcut? [Y/n] '
    read -r ANSWER || ANSWER=""
    case "$ANSWER" in
      [nN]*) ;;
      *)
        PROJ="$(cd "$(dirname "$0")" && pwd)"
        if [ "$(uname)" = "Darwin" ] && [ -d "$HOME/Desktop" ]; then
          CMD="$HOME/Desktop/Live Meteor Shower Tracker.command"
          printf '#!/usr/bin/env sh\nexec "%s/run.sh" "$@"\n' "$PROJ" > "$CMD"
          chmod +x "$CMD"
          echo "Shortcut created: $CMD"
        elif [ -d "$HOME/Desktop" ]; then
          DESK="$HOME/Desktop/live-meteor-shower-tracker.desktop"
          printf '[Desktop Entry]\nType=Application\nName=Live Meteor Shower Tracker\nExec=%s/run.sh\nPath=%s\nTerminal=true\n' "$PROJ" "$PROJ" > "$DESK"
          chmod +x "$DESK"
          echo "Shortcut created: $DESK"
          echo "(On some Linux desktops, right-click the icon and choose 'Allow Launching' once.)"
        else
          echo "(No Desktop folder found; skipping shortcut.)"
        fi
        ;;
    esac
  fi
  touch "$LMST_MARKER" 2>/dev/null || true
fi

# --- 0.5) Ensure the detection engine (vendor submodule) is present ---
# MetLib lives in the vendored MetDetPy git submodule; ZIP downloads and plain
# clones without --recurse-submodules leave it empty (worker then fails with
# "No module named 'metlib'").
if [ ! -d "vendor/MetDetPy/MetLib" ]; then
  echo "[setup] Detection engine missing. Downloading it with git..."
  if ! command -v git >/dev/null 2>&1; then
    echo "[error] git is not installed, so the detection engine cannot be downloaded."
    echo "        Install git (https://git-scm.com) and run this file again, or re-clone with:"
    echo "        git clone --recurse-submodules https://github.com/R03LV1S/live-meteor-shower-tracker.git"
    echo "        Note: ZIP downloads from GitHub do NOT include the engine."
    exit 1
  fi
  git submodule update --init --recursive
  if [ ! -d "vendor/MetDetPy/MetLib" ]; then
    echo "[error] Could not download the detection engine. Check your internet connection,"
    echo "        then run: git submodule update --init --recursive"
    exit 1
  fi
fi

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
# A dragged file (or path) as first arg becomes the pre-filled source.
if [ $# -gt 0 ] && [ "${1#-}" = "$1" ]; then
  exec uv run python -m meteortrack.bootstrap --serve --port 8765 --source "$1"
else
  exec uv run python -m meteortrack.bootstrap --serve --port 8765 "$@"
fi