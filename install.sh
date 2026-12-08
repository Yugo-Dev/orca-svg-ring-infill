#!/bin/sh
# Copy the plugin into OrcaSlicer's plugin folder (macOS / Linux).
# Windows: copy svg_ring_infill/svg_ring_infill.py to
#   %APPDATA%\OrcaSlicer\orca_plugins\svg_ring_infill\svg_ring_infill.py
set -e
cd "$(dirname "$0")"
case "$(uname)" in
  Darwin) DATA="$HOME/Library/Application Support/OrcaSlicer" ;;
  *)      DATA="${XDG_CONFIG_HOME:-$HOME/.config}/OrcaSlicer" ;;
esac
DEST="$DATA/orca_plugins/svg_ring_infill"
mkdir -p "$DEST"
cp svg_ring_infill/svg_ring_infill.py "$DEST/svg_ring_infill.py"
echo "installed: $DEST/svg_ring_infill.py"
echo "OrcaSlicer を再起動し、ファイル > プラグイン で SVG Ring Infill を有効にしてください。"
