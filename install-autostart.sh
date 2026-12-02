#!/usr/bin/env bash
# Start Friday automatically at login (XDG autostart). Use --remove to undo.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
ENTRY="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/friday.desktop"

if [ "${1:-}" = "--remove" ]; then
  rm -f "$ENTRY"
  echo "Autostart removed."
  exit 0
fi

mkdir -p "$(dirname "$ENTRY")"
cat > "$ENTRY" <<EOF
[Desktop Entry]
Type=Application
Name=Friday
Comment=Voice assistant
Exec=$DIR/run.sh
Path=$DIR
Terminal=false
X-GNOME-Autostart-enabled=true
EOF
echo "Autostart installed: $ENTRY"
