#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
EXT_DIR="$(cd "$SCRIPT_DIR/../companion_extension" && pwd)"

if [[ ! -f "$EXT_DIR/manifest.json" ]]; then
  echo "[ERROR] companion_extension not found at $EXT_DIR" >&2
  exit 1
fi

if command -v pbcopy >/dev/null 2>&1; then
  printf '%s' "$EXT_DIR" | pbcopy
elif command -v wl-copy >/dev/null 2>&1; then
  printf '%s' "$EXT_DIR" | wl-copy
elif command -v xclip >/dev/null 2>&1; then
  printf '%s' "$EXT_DIR" | xclip -selection clipboard
fi

echo "Extension folder: $EXT_DIR"
echo "1. Open brave://extensions (or chrome://extensions) and enable Developer mode."
echo "2. Click 'Load unpacked' and select the folder above."
echo "3. Pin 'Meteor Tracker Cookie Bridge' to your toolbar."

if [[ "$(uname)" == "Darwin" ]]; then
  open "$EXT_DIR" >/dev/null 2>&1 || true
elif command -v xdg-open >/dev/null 2>&1; then
  xdg-open "$EXT_DIR" >/dev/null 2>&1 || true
fi
