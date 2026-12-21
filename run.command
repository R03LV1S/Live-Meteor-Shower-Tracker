#!/bin/sh
# macOS double-click launcher. After extracting the ZIP, make it executable once:
#   chmod +x run.command run.sh
# Then double-click this file in Finder (it opens Terminal and starts the app).
exec "$(dirname "$0")/run.sh" "$@"
