#!/bin/sh
APP="$HOME/.local/share/retro-power"
pkill -u "$(id -u)" -f "$APP/retro_power.py" 2>/dev/null
rm -rf "$APP" "${XDG_CACHE_HOME:-$HOME/.cache}/retro-power"
rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/retro-power.desktop"
rm -f "$HOME/.local/share/applications/retro-power.desktop"
echo "Retro Power removed."
