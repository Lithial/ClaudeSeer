#!/usr/bin/env bash
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN="$REPO/plugin/claude-usage.60s.py"
chmod +x "$PLUGIN"

# SwiftBar plugin directory (from its preferences); fall back to a default.
DEST="${SWIFTBAR_PLUGIN_DIR:-$HOME/Library/Application Support/SwiftBar/Plugins}"
mkdir -p "$DEST"
ln -sf "$PLUGIN" "$DEST/claude-usage.60s.py"

echo "Linked: $DEST/claude-usage.60s.py -> $PLUGIN"
echo "Now open SwiftBar (brew install --cask swiftbar) and set its plugin folder to:"
echo "  $DEST"
echo "On first refresh, approve the Keychain prompt (Always Allow)."
