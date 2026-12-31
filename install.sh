#!/bin/sh
# Installs Retro Power for the current user and starts it. No root needed
# unless a system package is missing.
set -e
cd "$(dirname "$0")"

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user, not with sudo." >&2
    exit 1
fi

if ! /usr/bin/python3 -c 'import gi; gi.require_version("Gtk","3.0"); gi.require_version("XApp","1.0"); gi.require_version("PangoCairo","1.0"); import cairo; gi.require_foreign("cairo")' 2>/dev/null; then
    echo "Installing missing packages (asks for your password)..."
    sudo apt-get install -y python3-gi python3-gi-cairo librsvg2-common gir1.2-gtk-3.0 gir1.2-xapp-1.0
fi

APP="$HOME/.local/share/retro-power"
AUTOSTART="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
MENU="$HOME/.local/share/applications"
mkdir -p "$APP" "$AUTOSTART" "$MENU"
install -m 755 retro_power.py "$APP/retro_power.py"
/usr/bin/python3 "$APP/retro_power.py" --icon "$APP/retro-power.svg"

# menu entry: also gives the taskbar its icon
cat > "$MENU/retro-power.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Retro Power
Comment=AC adapter indicator
Exec=/usr/bin/python3 "$APP/retro_power.py" --show
Icon=$APP/retro-power.svg
StartupWMClass=retro-power
Categories=Utility;
Terminal=false
DESKTOP

cat > "$AUTOSTART/retro-power.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Retro Power
Comment=AC adapter indicator
Exec=/usr/bin/python3 "$APP/retro_power.py"
Icon=$APP/retro-power.svg
Terminal=false
X-GNOME-Autostart-enabled=true
X-GNOME-Autostart-Delay=5
DESKTOP

pkill -u "$(id -u)" -f "$APP/retro_power.py" 2>/dev/null && sleep 1 || true
nohup /usr/bin/python3 "$APP/retro_power.py" >/dev/null 2>&1 &
echo "Done. Look for the icon in your panel. It will start at every login."
